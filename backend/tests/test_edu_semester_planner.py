"""学期排程只依赖给定日期、空闲时间与学习记录。"""
from collections import Counter
from copy import deepcopy
from datetime import datetime, timedelta
from unittest import TestCase

from edu.semester_planner import build, windows

START = datetime(2026, 9, 7)


def slot(day=1, start="19:00", end="19:40", **options):
    return {"day": day, "start": start, "end": end, **options}


def plan(weeks=16):
    return {
        "start": START.date().isoformat(), "weeks": weeks, "minutes": 40,
        "major": "汉语言文学", "level": "大二",
        "courses": [
            {"course": "写作", "level": "strong", "chapters": ["叙事", "描写", "议论"]},
            {"course": "古汉语", "level": "weak", "chapters": ["实词", "虚词", "句法"]},
            {"course": "语言学", "level": "normal", "chapters": ["语音", "词汇", "语法"]},
        ],
        "free": [slot(1), slot(3), slot(5)], "busy": [],
    }


def record(title, day, state, kind="learn", hour=19):
    at = START + timedelta(days=day, hours=hour)
    return {"course": "古汉语", "title": title, "week": day // 7 + 1, "minutes": 40,
            "kind": kind, "at": at.isoformat(), "state": state}


class SemesterPlannerTest(TestCase):
    def test_free_union_busy_subtraction_and_week_filters(self):
        p = plan(4)
        p["free"] = [slot(start="18:00", end="19:00", fromWeek=None, toWeek=None, parity=None),
                     slot(start="18:30", end="20:00"), slot(start="20:00", end="21:00"),
                     slot(2, fromWeek=2, toWeek=3, parity="odd")]
        p["busy"] = [slot(start="17:00", end="18:20", parity="even"),
                     slot(start="19:00", end="20:00", fromWeek=2),
                     slot(start="19:30", end="22:00", fromWeek=4)]
        pairs = [(a.strftime("%m-%d %H:%M"), b.strftime("%H:%M")) for a, b in windows(p)]
        self.assertEqual(pairs, [
            ("09-07 18:00", "21:00"),
            ("09-14 18:20", "19:00"), ("09-14 20:00", "21:00"),
            ("09-21 18:00", "19:00"), ("09-21 20:00", "21:00"),
            ("09-22 19:00", "19:40"), ("09-28 18:20", "19:00"),
        ])

    def test_course_order_priority_spacing_and_stable_rebuild(self):
        p = plan()
        unchanged = deepcopy(p)
        rows, warnings = build(p, START, [], {})
        self.assertEqual(build(p, START, [], {}), (rows, warnings))
        self.assertEqual(p, unchanged)
        self.assertFalse(warnings)
        self.assertEqual(rows[0]["course"], "古汉语")
        self.assertEqual({row["course"] for row in rows[:3]}, {c["course"] for c in p["courses"]})
        self.assertGreaterEqual(rows[-1]["week"], 14)
        repeats = Counter()
        for course in p["courses"]:
            lessons = [row for row in rows if row["course"] == course["course"] and row["kind"] == "learn"]
            self.assertEqual([row["title"] for row in lessons], course["chapters"])
            self.assertGreater(lessons[-1]["week"], 8)
            for lesson in lessons:
                topic = [r for r in rows if r["title"] == lesson["title"]]
                self.assertEqual(topic[0], lesson)
                self.assertEqual(len({r["at"][:10] for r in topic}), len(topic))
                self.assertGreaterEqual(len(topic), 2)
                repeats[lesson["course"]] += len(topic) - 1
        self.assertGreater(repeats["古汉语"], repeats["语言学"])
        self.assertGreater(repeats["语言学"], repeats["写作"])

    def test_multiple_missed_weeks_recover_once_and_follow_actual_progress(self):
        p = plan()
        now = START + timedelta(weeks=5)
        history = [record("实词", 7, "missed"), record("实词", 0, "missed"),
                   record("虚词", 14, "skipped"), record("句法", 21, "missed")]
        progress = {("古汉语", "句法"): "mastered", ("写作", "叙事"): "support",
                    ("写作", "描写"): "pending", ("语言学", "语音"): "done",
                    ("语言学", "词汇"): "review", ("语言学", "语法"): "started"}
        rows, _ = build(p, now, history, progress)
        self.assertTrue(all(datetime.fromisoformat(r["at"]) >= now for r in rows))
        self.assertEqual({r["title"] for r in rows[:3]}, {"实词", "叙事", "语法"})
        self.assertEqual([r["title"] for r in rows if r["kind"] == "catchup"].count("实词"), 1)
        self.assertFalse(any(r["title"] in {"虚词", "句法"} for r in rows))
        for title in ["描写", "语音", "词汇"]:
            self.assertEqual([r["kind"] for r in rows if r["title"] == title], ["review"])
        self.assertTrue(all(r["reason"] for r in rows))

    def test_moved_lesson_holds_position_and_does_not_duplicate_pending_practice(self):
        p = plan()
        p["courses"] = [p["courses"][1]]
        moved = record("虚词", 12 * 7, "planned")
        rows, _ = build(p, START, [moved], {})
        reviews = [r for r in rows if r["title"] == "虚词"]
        self.assertTrue(reviews)
        self.assertTrue(all(r["kind"] == "review" and r["at"][:10] > moved["at"][:10] for r in reviews))
        lessons = {r["title"]: r["at"] for r in rows if r["kind"] == "learn"}
        self.assertLess(lessons["实词"], moved["at"])
        self.assertGreater(lessons["句法"], moved["at"])
        locked = [record("实词", 7, "planned", "catchup"), record("虚词", 14, "planned", "review")]
        progress = {("古汉语", "实词"): "support", ("古汉语", "虚词"): "pending"}
        rows, _ = build(p, START, locked, progress)
        self.assertEqual({r["title"] for r in rows}, {"实词", "句法"})
        self.assertTrue(all(r["kind"] == "review" for r in rows if r["title"] == "实词"))

    def test_moved_review_keeps_the_prerequisite_and_reserves_its_time(self):
        p = plan()
        moved = record("虚词", 7, "planned", "review")
        rows, _ = build(p, START, [moved], {})
        self.assertNotIn(moved["at"], [r["at"] for r in rows])
        lessons = [r for r in rows if r["title"] == "虚词"]
        self.assertEqual([r["kind"] for r in lessons], ["learn"])
        self.assertLess(lessons[0]["at"][:10], moved["at"][:10])
        first = next(r for r in rows if r["title"] == "实词")
        self.assertLess(first["at"], lessons[0]["at"])

    def test_missed_first_lesson_before_locked_review_is_recovered(self):
        p = plan()
        review = record("实词", 21, "planned", "review")
        history = [record("实词", 0, "missed"), review]
        rows, _ = build(p, START + timedelta(days=1), history, {})
        same_topic = [r for r in rows if r["title"] == "实词"]
        self.assertEqual([r["kind"] for r in same_topic], ["catchup"])
        self.assertLess(same_topic[0]["at"], review["at"])

    def test_early_completion_does_not_delay_follow_up_until_future_appointment(self):
        p = plan()
        history = [record("实词", 42, "done")]
        rows, _ = build(p, START, history, {("古汉语", "实词"): "pending"})
        review = next(r for r in rows if r["title"] == "实词")
        self.assertEqual(review["kind"], "review")
        self.assertEqual(review["week"], 1)

    def test_capacity_is_real_even_on_a_long_day_or_mid_window(self):
        p = plan(1)
        p["free"] = [slot(start="10:00", end="20:00"), slot(start="12:00", end="16:00")]
        p["busy"] = [slot(start="13:00", end="14:00")]
        now = START + timedelta(hours=11, minutes=15, seconds=1)
        locked = record("实词", 0, "done", hour=12)
        rows, warnings = build(p, now, [locked], {})
        self.assertTrue(warnings)
        self.assertEqual(len(rows), 2)
        for row in rows:
            at = datetime.fromisoformat(row["at"])
            self.assertGreaterEqual(at, now)
            end = at + timedelta(minutes=row["minutes"])
            self.assertTrue(end <= START + timedelta(hours=12) or at >= START + timedelta(hours=14))
        self.assertEqual(len({r["at"] for r in rows}), len(rows))

    def test_no_full_slot_or_expired_term_returns_warning(self):
        p = plan(1)
        p["busy"] = [slot(1), slot(3), slot(5, start="19:39")]
        for data, now in [(p, START), (plan(1), START + timedelta(weeks=1))]:
            rows, warnings = build(data, now, [], {})
            self.assertFalse(rows)
            self.assertTrue(warnings)

    def test_midweek_deadline_and_single_day_off_limit_all_kinds_of_tasks(self):
        p = plan()
        p.update(deadline="2026-09-16", daysOff=["2026-09-09"])
        allowed = ["2026-09-07", "2026-09-11", "2026-09-14", "2026-09-16"]
        self.assertEqual([start.date().isoformat() for start, _ in windows(p)], allowed)
        rows, warnings = build(p, START, [], {("古汉语", "实词"): "support", ("写作", "描写"): "review"})
        self.assertEqual([r["at"][:10] for r in rows], allowed)
        self.assertEqual(rows[0]["kind"], "catchup")
        self.assertIn(p["deadline"], warnings[0])
        self.assertIn("5 章", warnings[0])
        self.assertIn("句法", "".join(warnings))

    def test_missing_first_slot_on_final_day_can_still_use_an_evening_slot(self):
        p = plan(1)
        p.update(deadline="2026-09-07", courses=[{"course": "古汉语", "chapters": ["实词"], "level": "normal"}],
                 free=[slot(), slot(start="20:00", end="20:40")])
        absent = record("实词", 0, "missed")
        rows, warnings = build(p, START + timedelta(hours=19, minutes=45), [absent], {})
        self.assertEqual([(r["kind"], r["at"]) for r in rows], [("catchup", "2026-09-07T20:00:00")])
        self.assertIn("隔日复习", warnings[0])
