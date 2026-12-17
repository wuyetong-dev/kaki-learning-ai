"""中文时间指令回归。直接测对话使用的解析器，避免依赖模型随机输出。"""
from unittest import TestCase

from edu.dialogue import _days_from_text


class TestWeeklyPlan(TestCase):
    def test_others_rest_does_not_cancel_last_period(self):
        prior = ["19:00"] * 7
        phrase = "请每周一晚上八点、周四晚上九点和我一起学，每次20分钟，其他天休息。"
        self.assertEqual(
            _days_from_text(phrase, prior),
            ["20:00", None, None, "21:00", None, None, None],
        )
        self.assertEqual(prior, ["19:00"] * 7)

    def test_cancel_only_named_day(self):
        slots = _days_from_text("周一、周四晚上八点半", None)
        self.assertEqual(
            _days_from_text("周四休息，周六改为下午两点", slots),
            ["20:30", None, None, None, None, "14:00", None],
        )

    def test_ambiguous_hour_needs_choice(self):
        self.assertIsNone(_days_from_text("周一八点见", None))
