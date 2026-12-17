"""计划草案要以学生的范围和时间为准，模型只负责建议学习内容。"""
from datetime import date
from unittest import TestCase
from unittest.mock import patch

from edu import dialogue, goal_draft, llm


class TestGoalDraft(TestCase):
    def setUp(self):
        self.chat = self.enterContext(patch.object(llm, "_chat", return_value=None))

    def draft(self, text, previous=None, saved=None):
        result = dialogue._semester({
            "text": text, "active": {"title": "泊船瓜洲", "course": "古典诗词鉴赏"},
            "context": {"学习记忆": [], "已确认计划": saved}, "semester_draft": previous,
        })
        return result["result"]["semester"] if result else None

    def test_dates(self):
        today = date(2026, 12, 15)
        for text, end in [
            ("12月25日前", date(2026, 12, 25)), ("2027-01-09", date(2027, 1, 9)),
            ("1月9号", date(2027, 1, 9)), ("两周内", date(2026, 12, 28)),
            ("三十天内", date(2027, 1, 13)), ("三天后", date(2026, 12, 18)),
            ("下周日前", date(2026, 12, 27)), ("月底前", date(2026, 12, 31)),
            ("明天完成", date(2026, 12, 16)), ("2月30号", None),
            ("课表1-16周，19:00-20:00", None),
        ]:
            with self.subTest(text=text):
                self.assertEqual(goal_draft.deadline(text, today), end)

    def test_only_given_titles_and_explicit_free_time(self):
        self.chat.return_value = {"chapters": [
            {"title": "登高", "objective": "借两个意象解释悲秋之感"},
            {"title": "师说", "objective": "结合原句解释论证方式"},
        ]}
        plan = self.draft("我想在10天内读懂《登高》和《声声慢》，每晚19:00-20:00有空，每次20分钟。")
        self.assertEqual(plan["goal"], "读懂《登高》和《声声慢》")
        course, = plan["courses"]
        self.assertEqual(course["chapters"], ["登高", "声声慢"])
        self.assertEqual(list(course["objectives"]), ["登高"])
        self.assertEqual(len(plan["free"]), 7)
        self.assertEqual(plan["minutes"], 20)
        revised = self.draft("把完成日期改到2027年1月4日", previous=plan)
        self.assertEqual(revised["deadline"], "2027-01-04")
        self.assertEqual(revised["goal"], plan["goal"])
        self.assertEqual(revised["courses"], plan["courses"])
        self.assertEqual(self.chat.call_count, 1)

    def test_goal_only_is_limited_to_catalog(self):
        self.chat.return_value = {"chapters": [
            {"title": "登高", "objective": "用意象说明情感变化"},
            {"title": "虚构的课", "objective": "没有收录的目标课"},
            {"title": None, "objective": False},
        ]}
        plan = self.draft("我想在两周内学会借景抒情，每天晚上八点学二十分钟。")
        self.assertEqual(plan["courses"][0]["chapters"], ["登高"])
        self.assertEqual(plan["free"][-1], {"day": 7, "start": "20:00", "end": "20:20"})
        self.assertEqual(plan["goal"], "学会借景抒情")
        self.assertIsNone(self.draft("先不用排课，我只想查一下下周考什么。"))

    def test_poetry_goal_excludes_unrelated_prose_and_exercises(self):
        self.chat.return_value = {"chapters": [
            {"title": "师说", "objective": "用景物分析文中的论点"},
            {"title": "声声慢", "objective": "辨析叠字的音韵效果"},
            {"title": "登高", "objective": "从景物描写推断诗人心情"},
        ]}
        plan = self.draft("我想在两周内学会分析诗歌的借景抒情")
        self.assertEqual(plan["courses"][0]["chapters"], ["登高"])
        self.assertEqual(len(plan["courses"]), 1)

    def test_known_skill_has_a_catalog_path_if_model_unavailable(self):
        plan = self.draft("我想在两周内学会分析古诗的借景抒情")
        self.assertEqual(plan["courses"][0]["chapters"], ["泊船瓜洲", "登高", "声声慢"])
        self.assertFalse(self.draft("想在两周内学会弹吉他")["courses"])

    def test_reuse_confirmed_weekly_goal(self):
        plan = {"goal": "读懂《师说》", "days": [None] * 6 + ["17:20"], "minutes": 40, "revision": 7}
        draft = self.draft("我想在12月28日前完成", saved=plan)
        self.assertEqual(draft["courses"][0]["chapters"], ["师说"])
        self.assertEqual(draft["free"], [{"day": 7, "start": "17:20", "end": "18:00"}])
        self.assertEqual(draft["goal"], plan["goal"])
        self.chat.assert_not_called()
