"""从主页选课到赴约、练习、画像和下一轮备课。使用临时学生库，替代外部服务。"""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient

from app_edu import app
from edu import course_sources, course_teaching, curriculum, llm, store, tts

API = "/api/edu/"
PASSAGE = "师者，所以传道受业解惑也。人非生而知之者，孰能无惑？"
GOAL = "学习《师说》，读懂文言虚词和判断句。"


def question():
    return {"id": uuid4().hex, "format": "open", "source": "model", "prompt": "请用自己的话解释所以在这里的用法。",
            "hint": "试试替换法。", "options": [], "guide": "用来", "rubric": {"字义": "用来"}}


def prepare(target, sources, saved, rules, previous=None):
    sections = [
        {"label": "读原文", "narration": sources[0]["text"], "lines": ["师者", "判断"]},
        {"label": "练习", "narration": question()["prompt"], "lines": ["所以", "古今义"]},
    ]
    return {"goal": target["goal"], "segments": sections, "practice": question(), "basis": "材料讲解"}


def grade(_question, answer):
    return {"answer": answer, "explain": "看看句子里的具体含义。",
            "criteria": [{"label": label, "met": "用来" in answer, "comment": "想一想替换说法。"}
                         for label in ("句意", "字义", "依据")]}


class TestCourses(TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.multiple(store, DATA_DIR=directory, DB_PATH=directory / "learning.db"))
        self.search = self.enterContext(patch.object(course_sources, "find_sources", return_value=[
            {"title": "师说", "kind": "阅读材料", "source": "课文", "url": "https://example.org/", "text": PASSAGE},
        ]))
        self.prepare = self.enterContext(patch.object(course_teaching, "prepare", side_effect=prepare))
        self.enterContext(patch.object(course_teaching, "evaluate", side_effect=grade))
        self.enterContext(patch.object(course_teaching, "follow_up", side_effect=lambda *_: question()))
        self.enterContext(patch.object(tts, "warm", side_effect=lambda script, voice: {
            seg["id"]: {"audioUrl": "/audio", "audioMs": 10000, "speechMarks": []} for seg in script
        }))
        self.answer = self.enterContext(patch.object(llm, "complete", return_value=llm.Answer(reply="我们来学这篇。")))
        self.client = self.enterContext(TestClient(app))
        self.call("me")

    def call(self, path, payload=None, method=None):
        response = self.client.request(method or ("GET" if payload is None else "POST"), API + path, json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_clear_course_and_time_can_create_a_draft_even_if_model_only_replies(self):
        response = self.call("dialogue", {"requestId": "college", "text": "我是新闻学专业，想学大学语文，每周三晚上七点，每次二十分钟。"})
        offer = response["suggestion"]
        facts = self.answer.call_args.args[1]
        self.assertEqual(facts["课程"]["title"], "大学语文")
        self.assertEqual(facts["课程"]["major"], "新闻学")
        self.assertNotIn("绿", str(facts))
        self.assertEqual(offer["minutes"], 20)
        self.assertEqual(offer["days"], [None, None, "19:00", None, None, None, None])
        self.assertEqual(offer["lessonId"], response["target"]["id"])
        self.assertIsNone(self.call("plan")["plan"])

    def test_retry_on_unusable_draft_reuses_the_source_lookup(self):
        selected = self.call("courses/select", {"title": "师说"})
        self.prepare.side_effect = [HTTPException(503, "重试"), prepare(selected, self.search.return_value, [], "")]
        self.assertTrue(self.call("courses/" + selected["id"] + "/prepare", {})["prepared"])
        self.assertEqual(self.prepare.call_count, 2)
        self.assertEqual(self.search.call_count, 1)

    def test_plan_and_attendance_are_bound_to_the_chosen_course(self):
        self.answer.return_value = llm.Answer(reply="确认一下时间。", suggestion={"goal": GOAL, "minutes": 20})
        draft = self.call("dialogue", {"requestId": uuid4().hex, "text": "我是汉语言文学专业大一学生，每周一和周三晚上八点学古代汉语《师说》。"})
        course = draft["target"]
        self.assertEqual((course["major"], course["level"], course["course"]), ("汉语言文学", "大一", "古代汉语"))
        self.assertEqual(draft["suggestion"]["lessonId"], course["id"])
        self.call("plan", draft["suggestion"], "PUT")
        self.assertEqual(self.call("overview")["current"]["goal"], GOAL)
        other = self.call("courses/select", {"title": "兰亭集序"})
        self.assertNotEqual(course["id"], other["id"])
        self.assertEqual(self.call("appointment")["lessonId"], course["id"])
        self.call("appointment", {"minutesFromNow": 0})
        invite = self.call("invites")["items"][0]
        self.assertIn("师说", invite["title"])
        self.assertEqual(self.call("learn")["lessonId"], other["id"])
        self.call("invites/" + invite["id"] + "/respond", {"action": "accepted"})
        self.assertEqual(self.call("learn")["lessonId"], course["id"])
        self.call("courses/select", {"id": other["id"]})
        self.assertEqual(self.call("dialogue", {"requestId": uuid4().hex, "text": "复习《师说》"})["lessonId"], course["id"])
        self.assertEqual(len(self.call("courses")["items"]), 3)
        self.assertEqual(self.call("lesson/" + course["id"])["title"], "师说")
        self.assertEqual(self.prepare.call_args.args[0]["minutes"], 20)
        self.search.assert_called_once_with("师说", "古代汉语")

    def test_profile_and_practice_continue_across_switch_and_review(self):
        self.answer.return_value = llm.Answer(reply="好。", memories=[
            {"kind": "preference", "text": "更喜欢生活化的例子", "evidence": "喜欢生活化的例子"},
        ])
        target = self.call("dialogue", {"requestId": uuid4().hex, "text": "我是数学专业大二学生，想学《师说》，我喜欢生活化的例子。"})["target"]
        course = target["id"]
        self.call("courses/" + course + "/prepare", {})
        lesson = self.call("lesson/" + course)
        self.assertEqual(self.prepare.call_count, 1)
        self.assertEqual(self.prepare.call_args.args[0]["major"], "数学")
        self.assertEqual(self.prepare.call_args.args[2][0]["kind"], "preference")
        first = lesson["practice"]
        self.assertNotIn("guide", first)
        body = {"lessonId": course, "practiceId": first["id"], "answer": "表示原因。"}
        receipt = self.call("practice/submit", body)
        self.assertFalse(receipt["correct"])
        self.assertEqual(receipt["followUp"]["kind"], "reinforce")
        self.assertEqual(self.call("practice/submit", body)["evidence"], receipt["evidence"])
        self.assertEqual(self.call("memories")["items"][0]["level"], "support")
        next_id = receipt["followUp"]["practice"]["id"]
        supplement = {**body, "practiceId": next_id, "answer": "这里是用来的意思。"}
        accepted = self.call("practice/submit", supplement)
        replay = self.call("practice/submit", {**supplement, "answer": "不一样的重试。"})
        self.assertEqual(replay["evidence"], accepted["evidence"])
        self.assertEqual(replay["answer"], supplement["answer"])
        self.call("courses/select", {"title": "甲骨文"})
        self.assertFalse(self.call("learn")["history"])
        self.call("courses/select", {"id": course})
        self.assertEqual(len(self.call("learn")["history"]), 2)
        self.call("lesson/" + course + "/review", {"practiceId": first["id"]})
        second = self.call("lesson/" + course)
        self.assertEqual(second["round"], 2)
        self.assertNotEqual(second["practice"]["id"], first["id"])
        self.assertIn("巩固后", self.prepare.call_args.args[4]["feedback"])
        self.assertEqual(self.search.call_count, 1)
        first_ok = self.call("practice/submit", {**body, "practiceId": second["practice"]["id"], "answer": "用来"})
        self.assertEqual(first_ok["followUp"]["kind"], "transfer")
        self.call("practice/submit", {**body, "practiceId": first_ok["followUp"]["practice"]["id"], "answer": "用来"})
        self.assertEqual(self.call("memories")["items"][0]["level"], "mastered")

    def test_uploads_stay_private_and_are_reusable_per_chapter(self):
        def upload(goal):
            res = self.client.post(API + "courses/upload", data={"title": "校本教材", "goal": goal},
                                   files={"file": ("教材.txt", PASSAGE.encode(), "text/plain")})
            res.raise_for_status()
            return res.json()["id"]

        lesson_id = upload("读第一章")
        self.assertEqual(upload("读第一章"), lesson_id)
        self.assertNotEqual(upload("读第二章"), lesson_id)
        self.call("lesson/" + lesson_id)
        self.assertEqual(self.prepare.call_args.args[0]["goal"], "读第一章")
        self.assertEqual(self.prepare.call_args.args[1][0]["text"], PASSAGE)
        self.search.assert_not_called()
        rows = self.call("resources?lessonId=" + lesson_id)["items"]
        self.assertEqual({r["kind"] for r in rows}, {"讲义", "文件"})
        self.client.cookies.clear()
        self.call("me")
        self.assertEqual(self.call("courses")["currentId"], curriculum.BASE)
        self.assertFalse(self.call("resources?lessonId=" + lesson_id)["items"])
        for path in ("resources/" + rows[-1]["id"], "lesson/" + lesson_id):
            self.assertEqual(self.client.get(API + path).status_code, 404)
        self.assertEqual(self.client.post(API + "courses/select", json={"id": lesson_id}).status_code, 404)

    def test_selection_requires_explicit_text_and_follows_the_student(self):
        old = {"id": curriculum.BASE, "title": curriculum.BASE_TITLE}
        for text, title in [("《明湖居听书》", "明湖居听书"), ("古代汉语", "古代汉语"),
                            ("帮我讲讲新闻导语的信息取舍，重点是如何写好第一句。", "新闻导语的信息取舍"),
                            ("我是建筑学专业，想学大学语文", "大学语文"), ("我想学古文字学里的甲骨文", "甲骨文")]:
            self.assertEqual(curriculum.request_from(text, old)["title"], title)
        for text in ("我不想学习《师说》", "我喜欢生活化的例子", "我昨天看过《故乡》"):
            self.assertFalse(curriculum.request_from(text, old, {"title": "赤壁赋"}))

    def test_unknown_work_cannot_become_a_generic_lecture_after_selecting_another_class(self):
        item = self.call("dialogue", {"requestId": "unknown", "text": "想读校刊的《山雨送春》"})["target"]
        self.call("courses/select", {"title": "甲骨文"})
        self.assertTrue(self.call("courses/select", {"id": item["id"]})["is_work"])
