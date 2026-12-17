"""单独替换模型输出与语音合成，验证开放题的出题、阅卷、证据和跨轮回看。"""

import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from app_edu import app
from edu import llm, store, tts

LESSON_ID = "bocaing-zhou"
LESSON = f"/api/edu/lesson/{LESSON_ID}"
MEMORIES = "/api/edu/memories"
LEARN = "/api/edu/learn"
SUBMIT = "/api/edu/practice/submit"
PLAN = {
    "topic": "imagery",
    "lead": "试试先找眼前的景，再找诗人心里想的人。",
    "bridge": "想想放学时路过一扇亮着灯的窗，忽然就记起了自家的饭桌。",
    "cue": "亮着灯的窗",
}
PROMPT = "请用自己的话说说诗里有哪些景物，表达了什么感情，怎样看出来的？"
HINT = "找一处景物，再圈出你最在意的词。"
PARTIAL = "我看到了眼前的景物，还没想明白诗人为什么要写它。"


def complete_answer(question):
    line = question["verse"]["text"].split("，")[0]
    return f"从「{line}」读出了眼前的景物。诗人想念远方的人，借眼前的景寄托心里的思念。"


def assessment(*, partial=False):
    return {
        "criteria": [
            {"met": True, "evidence": "眼前的景物", "comment": "你先留意了眼前所见。"},
            {"met": not partial, "evidence": "" if partial else "想念远方的人",
             "comment": "可以再说说诗人的心情。" if partial else "你读出了牵挂。"},
            {"met": not partial, "evidence": "" if partial else "借眼前的景寄托心里的思念",
             "comment": "再找一个词支撑判断。" if partial else "你把写景和抒情连了起来。"},
        ],
        "explain": "先写出了所见，还可以说说为什么动情。" if partial else "你解释了景物怎样牵出诗人的心事。",
    }


class TestOpenPractice(TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.multiple(store, DATA_DIR=directory, DB_PATH=directory / "learning.db"))
        self.generated = []
        self.graded = []
        self.assessment = assessment()
        self.enterContext(patch.object(llm, "_chat", side_effect=self.chat))
        self.enterContext(patch.object(llm, "plan_lesson", return_value=PLAN.copy()))
        self.enterContext(patch.object(tts, "warm", side_effect=self.warm))
        self.client = self.enterContext(TestClient(app))
        self.student = self.get("/api/edu/me")["id"]
        notes = [
            {"kind": "difficulty", "text": "理解借景抒情有困难", "evidence": "总是看不懂借景抒情"},
            {"kind": "preference", "text": "喜欢生活化的例子", "evidence": "喜欢生活化的例子"},
        ]
        message = {"text": "我的笔记本叫石榴夹页。我总是看不懂借景抒情，喜欢生活化的例子。", "requestId": "scene"}
        with patch.object(llm, "complete", return_value=llm.Answer(reply="一起找找诗里的景。", memories=notes)):
            self.client.post("/api/edu/dialogue", json=message).raise_for_status()
        lesson = self.get(LESSON)
        self.first = lesson["practice"]
        last = lesson["segments"][-1]
        position = {
            "round": lesson["round"], "segmentIndex": len(lesson["segments"]) - 1, "segmentId": last["id"],
            "scriptKey": last["scriptKey"], "elapsedMs": last["audioMs"], "done": True,
        }
        self.client.post(LESSON + "/position", json=position).raise_for_status()

    def warm(self, segments, voice="male"):
        self.spoken = [part["narration"] for part in segments]
        return {
            part["id"]: {"audioUrl": f"/{voice}/{part['id']}.mp3", "audioMs": 13000, "speechMarks": []}
            for part in segments
        }

    def chat(self, instruction, context, *args, **kwargs):
        if "备选诗句" in context:
            self.generated.append(deepcopy(context))
            chosen = context["备选诗句"][0]
            prompt = PROMPT if len(self.generated) == 1 else "哪一处景物最能让你读出诗人的心情？请结合诗句解释。"
            return {"key": chosen["key"], "prompt": prompt, "hint": HINT}
        self.assertIn("学生作答", context)
        self.graded.append(deepcopy(context))
        return deepcopy(self.assessment)

    def get(self, path):
        response = self.client.get(path)
        response.raise_for_status()
        return response.json()

    def submit(self, question, answer, status=200):
        payload = {"lessonId": LESSON_ID, "practiceId": question["id"], "answer": answer}
        response = self.client.post(SUBMIT, json=payload)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def assert_open_question(self, question):
        self.assertEqual(question["format"], "open")
        self.assertEqual(question["source"], "model")
        self.assertEqual(question["options"], [])
        self.assertTrue(all(question["verse"][key] for key in ("text", "title", "author")))
        for key in ("correct", "answer", "explain", "criteria", "evidence", "referenceAnswer",
                    "guide", "rubric", "verseKey", "lecture"):
            self.assertNotIn(key, question)

    def test_question_uses_current_script_and_memories_without_exposing_other_data(self):
        self.assert_open_question(self.first)
        self.assertEqual(self.first["prompt"], PROMPT)
        self.assertEqual(self.first["hint"], HINT)
        self.assertIn(PLAN["bridge"], self.spoken[4])
        self.assertIn(PROMPT, self.spoken[-1])
        self.assertEqual(self.get(LESSON + "?voice=female")["practice"], self.first)
        context, = self.generated
        self.assertIn(PLAN["bridge"], context["课堂讲稿"])
        self.assertIn("生活化", json.dumps(context["学习记忆"], ensure_ascii=False))
        self.assertNotIn("石榴夹页", json.dumps(context, ensure_ascii=False))
        self.assertNotIn(self.student, json.dumps(context))
        self.assertEqual(self.first["verse"]["text"], context["备选诗句"][0]["text"])
        self.assertEqual(self.get(LEARN)["history"], [])
        self.assertNotEqual(self.client.post("/api/edu/logout").json()["id"], self.student)
        self.submit(self.first, PARTIAL, status=409)
        self.assertEqual(self.graded, [])
        self.assertEqual(self.get(LEARN)["history"], [])

    def test_partial_understanding_stays_on_same_verse_and_duplicate_does_not_regrade(self):
        self.assessment = assessment(partial=True)
        result = self.submit(self.first, PARTIAL)
        self.assertFalse(result["correct"])
        self.assertFalse(result["assisted"])
        self.assertEqual(result["answer"], PARTIAL)
        self.assertEqual(result["verse"], self.first["verse"])
        self.assertEqual([c["met"] for c in result["criteria"]], [True, False, False])
        self.assertEqual([c["evidence"] for c in result["criteria"]], ["眼前的景物", "", ""])
        self.assertTrue(all(c["label"] and c["comment"] for c in result["criteria"]))
        self.assertEqual(result["explain"], self.assessment["explain"])
        follow = result["followUp"]
        self.assertEqual(follow["kind"], "reinforce")
        self.assert_open_question(follow["practice"])
        self.assertTrue(follow["practice"]["revise"])
        self.assertEqual(self.generated[-1]["上题"]["需要补充"], ["情感", "景与情的联系"])
        self.assertEqual(follow["practice"]["verse"], self.first["verse"])
        self.assertNotEqual(follow["practice"]["id"], self.first["id"])
        duplicate = self.submit(self.first, PARTIAL)
        self.assertEqual(duplicate["evidence"]["submissionId"], result["evidence"]["submissionId"])
        self.assertEqual(self.get(LESSON)["followUp"]["practice"], follow["practice"])
        self.assertEqual(len(self.generated), 2)
        grading, = self.graded
        self.assertEqual(grading["学生作答"], PARTIAL)
        self.assertEqual(grading["诗句"]["text"], self.first["verse"]["text"])
        self.assertNotIn("石榴夹页", json.dumps(grading, ensure_ascii=False))
        recorded, = self.get(LEARN)["history"]
        self.assertEqual(recorded["answer"], PARTIAL)
        self.assertEqual(recorded["criteria"], result["criteria"])
        note, = [item for item in self.get(MEMORIES)["items"] if item["source"] == "practice"]
        self.assertIn("景与情的联系", note["text"])
        self.assertNotIn(PARTIAL, note["text"])
        self.assertEqual(note["level"], "support")

    def test_invalid_answer_never_reaches_grading(self):
        for fields in [{"answer": "  "}, {"optionId": "a"}, {"answer": PARTIAL, "optionId": "b"},
                       {"answer": "字" * 601}]:
            payload = {"lessonId": LESSON_ID, "practiceId": self.first["id"], **fields}
            result = self.client.post(SUBMIT, json=payload)
            self.assertIn(result.status_code, (400, 422))
        self.assertEqual(self.graded, [])
        self.assertEqual(self.get(LEARN)["history"], [])

    def test_nested_model_key_and_full_quote_do_not_repeat_the_passage_in_speech(self):
        question = self.generated[0]["备选诗句"][0]
        follow_prompt = f"“{question['text'].rstrip('。')}”，请结合“孤帆”说说景物如何带出心情。"
        draft = {question["key"]: {"prompt": follow_prompt, "hint": HINT}}
        with patch.object(llm, "_chat", side_effect=[assessment(partial=True), draft]):
            follow = self.submit(self.first, PARTIAL)["followUp"]["practice"]
        self.assertEqual(follow["source"], "model")
        self.assertEqual(follow["prompt"], "请结合“孤帆”说说景物如何带出心情。")
        self.assertEqual(follow["verse"], self.first["verse"])

    def test_review_excludes_covered_poem_and_rotates_past_exercises(self):
        self.assessment = assessment(partial=True)
        same = self.submit(self.first, PARTIAL)["followUp"]["practice"]
        self.submit(same, PARTIAL)
        self.client.post(LESSON + "/review", json={"practiceId": self.first["id"]}).raise_for_status()
        discussed = self.generated[0]["备选诗句"][1]
        text = "这句怎么读？" + discussed["text"].split("，")[0] + "。"
        with patch.object(llm, "complete", return_value=llm.Answer(reply="先读前半句。", memories=[])):
            self.client.post("/api/edu/dialogue", json={"requestId": "read", "text": text}).raise_for_status()
        again = self.get(LESSON)
        self.assert_open_question(again["practice"])
        offered = [v["text"] for v in self.generated[-1]["备选诗句"]]
        self.assertNotIn(discussed["text"], offered)
        self.assertNotIn(self.first["verse"]["text"], offered)
        self.assertIn("分两步", self.generated[-1]["课堂讲稿"])
        self.assertIn("景与情的联系", str(self.generated[-1]["学习记忆"]))

    def test_hint_is_remembered_even_if_client_omits_hint_flag(self):
        self.client.post("/api/edu/practice/hint", json={"practiceId": self.first["id"]}).raise_for_status()
        self.assertTrue(self.get(LESSON)["practice"]["hintUsed"])
        result = self.submit(self.first, complete_answer(self.first))
        self.assertTrue(result["correct"])
        self.assertTrue(result["assisted"])
        self.assertEqual(result["followUp"]["kind"], "reinforce")
        question = result["followUp"]["practice"]
        self.assertEqual(question["verse"], self.first["verse"])
        self.submit(question, complete_answer(question))
        self.assertNotIn("progress", [note["kind"] for note in self.get(MEMORIES)["items"]])

    def test_failed_grading_and_fabricated_evidence_leave_question_retryable(self):
        before = self.get(MEMORIES)
        fabricated = assessment()
        fabricated["criteria"][1]["evidence"] = "从未作答的陌生短语"
        answer = complete_answer(self.first)
        for invalid in (None, fabricated):
            self.assessment = invalid
            self.submit(self.first, answer, status=503)
            self.assertEqual(self.get(LEARN)["history"], [])
            self.assertEqual(self.get(MEMORIES), before)
            refreshed = self.get(LESSON)
            self.assertEqual(refreshed["practice"], self.first)
            self.assertIsNone(refreshed["submitted"])
            self.assertIsNone(refreshed["followUp"])
        self.assessment = assessment()
        self.assertTrue(self.submit(self.first, answer)["correct"])
        self.assertEqual(len(self.get(LEARN)["history"]), 1)

    def test_independent_transfer_uses_another_poem_and_preserves_both_answers(self):
        first = self.submit(self.first, complete_answer(self.first))
        self.assertTrue(first["correct"])
        self.assertFalse(first["assisted"])
        self.assertNotIn("progress", [note["kind"] for note in self.get(MEMORIES)["items"]])
        self.assertEqual(first["followUp"]["kind"], "transfer")
        transfer = first["followUp"]["practice"]
        self.assert_open_question(transfer)
        self.assertNotIn("revise", transfer)
        self.assertNotEqual(transfer["verse"]["text"], self.first["verse"]["text"])
        second = self.submit(transfer, complete_answer(transfer))
        self.assertTrue(second["correct"])
        self.assertTrue(second["feedback"].strip())
        notes = [note for note in self.get(MEMORIES)["items"] if note["source"] == "practice"]
        self.assertEqual([note["kind"] for note in notes], ["progress"])
        reloaded = self.get(LESSON)
        self.assertEqual(reloaded["submitted"]["answer"], first["answer"])
        self.assertEqual(reloaded["followUp"]["submitted"]["answer"], second["answer"])
        self.client.post(LESSON + "/review", json={"practiceId": self.first["id"]}).raise_for_status()
        history = self.get(LEARN)["history"]
        self.assertEqual(len(history), 2)
        for result in (first, second):
            saved = next(item for item in history if item["id"] == result["evidence"]["submissionId"])
            for key in ("answer", "verse", "criteria", "explain"):
                self.assertEqual(saved[key], result[key])
