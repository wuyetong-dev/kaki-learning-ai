"""从真实学生会话备课，替换外部模型和语音合成。"""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from app_edu import app
from edu import llm, store, tts
from edu.lesson import PRACTICE, SEGMENTS

LESSON = "/api/edu/lesson/bocaing-zhou"
MEMORIES = "/api/edu/memories"
STANDARD = {part["id"]: part["narration"] for part in SEGMENTS}
PLAN = {
    "topic": "imagery",
    "lead": "先把诗画成两幅画，再想想两幅画里的人各在等谁。",
    "bridge": "想象放学路上看见家家户户亮起灯火，忽然就想起自家窗前那盏灯。",
    "cue": "亮起灯火",
}


class TestPreparation(TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.multiple(store, DATA_DIR=directory, DB_PATH=directory / "learning.db"))
        self.plan = self.enterContext(patch.object(llm, "plan_lesson", return_value=PLAN.copy()))
        self.enterContext(patch.object(llm, "_chat", return_value=None))  # 覆盖离线选题和旧题回看
        self.enterContext(patch.object(tts, "warm", side_effect=self.warm))
        self.client = self.enterContext(TestClient(app))
        self.student = self.client.get("/api/edu/me").json()["id"]

    def warm(self, segments, voice="male"):
        self.spoken = {part["id"]: part["narration"] for part in segments}
        return {
            key: {"audioUrl": f"/{voice}/{key}.mp3", "audioMs": 13000, "speechMarks": []}
            for key in self.spoken
        }

    def remember(self):
        note = {"kind": "preference", "text": "喜欢把诗句想象成画面", "evidence": "把诗句想象成画面"}
        message = {"text": "我喜欢把诗句想象成画面。", "requestId": "preference"}
        with patch.object(llm, "complete", return_value=llm.Answer(reply="好。", memories=[note])):
            self.assertEqual(self.client.post("/api/edu/dialogue", json=message).status_code, 200)
        item, = self.client.get(MEMORIES).json()["items"]
        return item

    def lesson(self, voice="male"):
        response = self.client.get(LESSON, params={"voice": voice})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        if data["preparation"] == "standard":
            self.assertEqual(data["practice"], {key: PRACTICE[key] for key in ("id", "prompt", "hint", "options")})
        else:
            self.assertNotIn("correct", data["practice"])
            self.assertNotIn("explain", data["practice"])
        parts = data["segments"]
        self.assertEqual(len(parts), 8)
        self.assertEqual([(s["id"], s["label"]) for s in parts], [(s["id"], s["label"]) for s in SEGMENTS])
        for part in parts:
            self.assertEqual(part["audioUrl"], f"/{voice}/{part['id']}.mp3")
            self.assertEqual(part["narration"], self.spoken[part["id"]])
        return {part["id"]: part for part in parts}

    def test_empty_profile_keeps_standard_lesson_without_planning(self):
        self.lesson()
        self.plan.assert_not_called()
        self.assertEqual(self.spoken, STANDARD)

    def test_plan_goal_guides_focus_even_without_memory(self):
        goal = "能从原诗分析借景抒情"
        with patch("edu.preparation._lesson_goal", return_value=goal):
            self.lesson()
            self.assertEqual(self.plan.call_args.kwargs, {"goal": goal, "focus": "imagery"})
            self.lesson()
            self.assertEqual(self.plan.call_count, 1)
        with patch("edu.preparation._lesson_goal", return_value="独立说明炼字的效果"):
            self.lesson()
            self.assertEqual(self.plan.call_args.kwargs["focus"], "word")
            self.assertEqual(self.plan.call_count, 2)

    def test_same_preparation_for_both_voices_and_matching_blackboard(self):
        self.remember()
        first = self.lesson()
        self.assertIn(PLAN["lead"], first["s1"]["narration"])
        self.assertIn(PLAN["bridge"], first["s5"]["narration"])
        board = [el["render"].get("text", "") for el in first["s5"]["boardAfter"]]
        self.assertIn(PLAN["cue"], "".join(board))
        second = self.lesson("female")
        self.plan.assert_called_once()
        for key in ("s1", "s5", "s7"):
            self.assertNotEqual(first[key]["narration"], STANDARD[key])
            self.assertTrue(first[key]["scriptKey"])
            self.assertEqual(first[key]["scriptKey"], second[key]["scriptKey"])
            self.assertEqual(first[key]["narration"], second[key]["narration"])

    def test_edit_refreshes_script_and_deletion_restores_standard_lesson(self):
        item = self.remember()
        before = self.lesson()
        url = f"{MEMORIES}/{item['id']}"
        change = {"text": "喜欢先找画面里的颜色再读诗", "revision": item["revision"]}
        edited, = self.client.put(url, json=change).json()["items"]
        lead = "先找找诗里写了哪些颜色，再想想月光照在了哪里。"
        self.plan.return_value = {**PLAN, "lead": lead}
        after = self.lesson()
        self.assertEqual(self.plan.call_count, 2)
        self.assertIn(lead, after["s1"]["narration"])
        self.assertNotEqual(before["s1"]["scriptKey"], after["s1"]["scriptKey"])
        self.assertEqual(self.client.delete(url, params={"revision": edited["revision"]}).status_code, 200)
        self.lesson()
        self.assertEqual(self.spoken, STANDARD)
        self.assertEqual(self.plan.call_count, 2)

    def test_new_student_does_not_receive_previous_students_lesson(self):
        self.remember()
        first = self.lesson()
        self.assertIn(PLAN["lead"], first["s1"]["narration"])
        self.assertNotEqual(self.client.post("/api/edu/logout").json()["id"], self.student)
        self.lesson()
        self.assertEqual(self.spoken, STANDARD)
        self.plan.assert_called_once()

    def test_question_can_add_memory_without_losing_current_example(self):
        self.remember()
        segment = self.lesson()["s5"]
        request = {"lessonId": "bocaing-zhou", "segmentId": "s5", "scriptKey": segment["scriptKey"]}
        note = {"kind": "difficulty", "text": "读诗时常拿不准停顿", "evidence": "拿不准停顿"}
        with patch.object(tts, "audio_info", return_value={}), patch.object(llm, "complete") as answer:
            answer.return_value = llm.Answer(reply="先听最后一句。", memories=[note])
            self.client.post("/api/edu/ask", json={**request, "question": "我总是拿不准停顿，怎么读？"}).raise_for_status()
            answer.return_value = llm.Answer(reply="想起自家的灯。", memories=[])
            self.client.post("/api/edu/ask", json={**request, "question": "刚才的例子呢？"}).raise_for_status()
            self.assertEqual(answer.call_args.args[1]["这段课的讲稿"], segment["narration"])
        self.lesson()
        self.assertEqual(self.plan.call_count, 2)
        self.assertIn(note["text"], [item["text"] for item in self.plan.call_args.args[0]])

    def test_invalid_plan_falls_back_to_matching_example_then_retries(self):
        notes = [
            {"kind": "difficulty", "text": "借景抒情还需要练习", "evidence": "看不懂借景抒情"},
            {"kind": "preference", "text": "喜欢生活化的比方", "evidence": "生活化的比方"},
        ]
        message = {"text": "看不懂借景抒情，喜欢生活化的比方。", "requestId": "example"}
        with patch.object(llm, "complete", return_value=llm.Answer(reply="好。", memories=notes)):
            self.client.post("/api/edu/dialogue", json=message).raise_for_status()
        self.plan.side_effect = [None, {**PLAN, "cue": "无关内容"}, PLAN]
        for _ in range(2):
            data = self.client.get(LESSON).json()
            self.assertEqual(data["preparation"], "local")
            self.assertIn("亮着灯的窗", data["segments"][4]["narration"])
            self.assertIn("借景抒情", self.spoken["s5"])
        self.assertIn(PLAN["bridge"], self.lesson()["s5"]["narration"])
