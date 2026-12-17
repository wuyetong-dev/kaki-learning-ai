"""从真实的学生会话验证备课、分支练习和掌握记忆，只替换模型和语音。"""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from app_edu import app
from edu import llm, store, tts
from edu.practice_bank import BANK

LESSON_ID = "bocaing-zhou"
LESSON = f"/api/edu/lesson/{LESSON_ID}"
MEMORIES = "/api/edu/memories"
LEARN = "/api/edu/learn"
PLAN = {
    "topic": "imagery",
    "lead": "先把眼前看到的景和心里想到的人分别找出来。",
    "bridge": "放学路上看见别人家窗前的灯光，会不会一下想起家里等你吃饭的人？",
    "cue": "窗前的灯光",
}


def warm(segments, voice="male"):
    return {
        part["id"]: {"audioUrl": f"/{voice}/{part['id']}.mp3", "audioMs": 13000, "speechMarks": []}
        for part in segments
    }


class TestAdaptivePractice(TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.multiple(store, DATA_DIR=directory, DB_PATH=directory / "learning.db"))
        self.enterContext(patch.object(tts, "warm", side_effect=warm))
        self.plan = self.enterContext(patch.object(llm, "plan_lesson", return_value=PLAN.copy()))
        self.enterContext(patch.object(llm, "_chat", return_value=None))  # 覆盖离线选题和旧题回看
        self.client = self.enterContext(TestClient(app))
        self.student = self.get("/api/edu/me")["id"]
        notes = [
            {"kind": "difficulty", "text": "理解借景抒情有困难", "evidence": "总是看不懂借景抒情"},
            {"kind": "preference", "text": "喜欢生活化的例子", "evidence": "喜欢生活化的例子"},
        ]
        message = {"text": "我总是看不懂借景抒情，喜欢生活化的例子。", "requestId": "imagery"}
        with patch.object(llm, "complete", return_value=llm.Answer(reply="我们一起试试。", memories=notes)):
            self.client.post("/api/edu/dialogue", json=message).raise_for_status()
        self.lesson = self.get(LESSON)
        self.first = self.lesson["practice"]
        self.finish_lecture(self.lesson)

    def get(self, url):
        response = self.client.get(url)
        response.raise_for_status()
        return response.json()

    def finish_lecture(self, lesson):
        last = lesson["segments"][-1]
        point = {
            "round": lesson["round"],
            "segmentIndex": len(lesson["segments"]) - 1, "segmentId": last["id"],
            "scriptKey": last["scriptKey"], "elapsedMs": last["audioMs"], "done": True,
        }
        self.client.post(LESSON + "/position", json=point).raise_for_status()

    def submit(self, question, branch="first", *, wrong=False, hint=False, round_index=0):
        expected = BANK["imagery"][round_index][branch]
        self.assertEqual(question["prompt"], expected["prompt"])
        self.assertNotIn("correct", question)
        self.assertNotIn("explain", question)
        choice = expected["correct"]
        if wrong:
            choice = next(option["id"] for option in question["options"] if option["id"] != expected["correct"])
        payload = {"lessonId": LESSON_ID, "practiceId": question["id"], "optionId": choice, "usedHint": hint}
        response = self.client.post("/api/edu/practice/submit", json=payload)
        response.raise_for_status()
        result = response.json()
        self.assertEqual(result["correct"], not wrong)
        self.assertEqual(result["assisted"], hint)
        return result

    def practice_notes(self):
        return [note for note in self.get(MEMORIES)["items"] if note["source"] == "practice"]

    def test_memory_selects_matching_question_and_another_student_starts_fresh(self):
        saved = self.plan.call_args.args[0]
        self.assertCountEqual([note["kind"] for note in saved], ["difficulty", "preference"])
        self.assertIn(PLAN["bridge"], self.lesson["segments"][4]["narration"])
        self.assertIn(self.first["prompt"], self.lesson["segments"][-1]["narration"])
        self.assertEqual(self.first["id"], "p-imagery-1-first")
        self.assertIsNone(self.lesson["followUp"])
        self.submit(self.first, wrong=True)
        self.assertNotEqual(self.client.post("/api/edu/logout").json()["id"], self.student)
        self.assertEqual(self.get(MEMORIES)["items"], [])
        self.assertEqual(self.get(LEARN)["history"], [])
        other = self.get(LESSON)
        self.assertNotEqual(other["practice"]["id"], self.first["id"])
        self.assertIsNone(other["submitted"])

    def test_wrong_answer_retry_and_refresh_preserve_the_original_evidence(self):
        result = self.submit(self.first, wrong=True)
        follow = result["followUp"]
        self.assertEqual(follow["kind"], "reinforce")
        self.assertTrue(result["feedback"].strip())
        note, = self.practice_notes()
        self.assertEqual(note["kind"], "difficulty")
        duplicate = self.submit(self.first, wrong=True)
        self.assertEqual(duplicate["evidence"]["submissionId"], result["evidence"]["submissionId"])
        self.assertEqual(self.practice_notes(), [note])
        reloaded = self.get(LESSON)
        self.assertEqual(reloaded["submitted"]["optionId"], result["optionId"])
        self.assertEqual(reloaded["followUp"]["practice"], follow["practice"])
        self.assertEqual(len(self.get(LEARN)["history"]), 1)

    def test_assisted_first_answer_then_independent_reinforcement_is_not_mastery(self):
        follow = self.submit(self.first, hint=True)["followUp"]
        self.assertEqual(follow["kind"], "reinforce")
        self.submit(follow["practice"], "reinforce")
        history = self.get(LEARN)["history"]
        self.assertEqual(len(history), 2)
        self.assertTrue(all(answer["correct"] for answer in history))
        self.assertEqual([answer["prompt"] for answer in history if answer["usedHint"]], [self.first["prompt"]])
        self.assertNotIn("progress", [note["kind"] for note in self.practice_notes()])

    def test_transfer_requires_an_independent_answer(self):
        follow = self.submit(self.first)["followUp"]
        self.assertEqual(follow["kind"], "transfer")
        self.assertNotIn("progress", [note["kind"] for note in self.practice_notes()])
        self.submit(follow["practice"], "transfer", hint=True)
        self.assertTrue(self.get(LESSON)["followUp"]["submitted"]["usedHint"])
        self.assertNotIn("progress", [note["kind"] for note in self.practice_notes()])

    def test_saved_hint_counts_across_tabs_and_cannot_skip_first_question(self):
        question = {"practiceId": self.first["id"]}
        body = {**question, "lessonId": LESSON_ID, "optionId": BANK["imagery"][0]["first"]["correct"]}
        invalid = {**body, "practiceId": BANK["imagery"][0]["transfer"]["id"]}
        self.assertEqual(self.client.post("/api/edu/practice/submit", json=invalid).status_code, 409)
        self.client.post("/api/edu/practice/hint", json=question).raise_for_status()
        self.assertTrue(self.get(LESSON)["practice"]["hintUsed"])
        self.assertEqual(self.get(LEARN)["history"], [])
        result = self.client.post("/api/edu/practice/submit", json=body).json()
        self.assertTrue(result["assisted"])
        self.assertEqual(result["followUp"]["kind"], "reinforce")
        self.assertEqual(self.client.post(LESSON + "/review", json=question).status_code, 409)

    def test_review_rotates_questions_and_independent_transfer_updates_difficulty(self):
        follow = self.submit(self.first, wrong=True)["followUp"]
        self.submit(follow["practice"], "reinforce", wrong=True)
        old_answers = self.get(LEARN)["history"]
        self.assertEqual(len(old_answers), 2)
        self.assertIn("difficulty", [note["kind"] for note in self.practice_notes()])
        completed = self.get(LESSON)
        self.assertEqual(completed["practice"]["id"], self.first["id"])
        self.assertFalse(completed["followUp"]["submitted"]["correct"])

        self.client.post(LESSON + "/review", json={"practiceId": self.first["id"]}).raise_for_status()
        self.client.post(LESSON + "/review", json={"practiceId": self.first["id"]}).raise_for_status()
        self.finish_lecture(self.lesson)  # 旧标签页迟到的课位
        review = self.get(LESSON)
        self.assertEqual(review["round"], 2)
        self.assertFalse(review["position"]["done"])
        self.assertIn("分两步", review["segments"][0]["narration"])
        self.assertIn(review["practice"]["prompt"], review["segments"][-1]["narration"])
        self.assertNotEqual(review["practice"]["id"], self.first["id"])
        self.assertIsNone(review["submitted"])
        self.assertIsNone(review["followUp"])
        self.assertEqual(self.get(LEARN)["history"], old_answers)
        self.finish_lecture(review)
        transfer = self.submit(review["practice"], round_index=1)["followUp"]
        self.assertEqual(transfer["kind"], "transfer")
        self.submit(transfer["practice"], "transfer", round_index=1)
        self.assertEqual([note["kind"] for note in self.practice_notes()], ["progress"])
        learn = self.get(LEARN)
        self.assertIn("借景抒情", learn["topicTitle"])
        self.assertTrue(learn["feedback"].strip())
        self.assertEqual(len(learn["history"]), 4)
        for answer in old_answers:
            self.assertIn(answer, learn["history"])
        self.client.post(LESSON + "/review", json={"practiceId": review["practice"]["id"]}).raise_for_status()
        advanced = self.get(LESSON)
        self.assertNotEqual(advanced["topicTitle"], "借景抒情")
        self.assertNotIn("借景抒情", advanced["goal"])

    def test_manual_edit_survives_follow_up_and_retried_submission_cannot_restore_deletion(self):
        follow = self.submit(self.first, wrong=True)["followUp"]
        note, = self.practice_notes()
        url = f"{MEMORIES}/{note['id']}"
        change = {"revision": note["revision"], "text": "想再比较两首借月抒情的诗。"}
        self.client.put(url, json=change).raise_for_status()
        self.submit(follow["practice"], "reinforce", wrong=True)
        edited = next(item for item in self.practice_notes() if item["id"] == note["id"])
        self.assertTrue(edited["edited"])
        self.assertEqual(edited["text"], change["text"])
        self.client.delete(url, params={"revision": edited["revision"]}).raise_for_status()
        remaining = self.practice_notes()
        self.submit(follow["practice"], "reinforce", wrong=True)
        self.assertEqual(self.practice_notes(), remaining)
        self.assertEqual(len(self.get(LEARN)["history"]), 2)
