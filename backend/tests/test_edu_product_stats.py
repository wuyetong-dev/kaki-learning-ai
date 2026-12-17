"""用内存库验证产品看板的去重、统计窗口、漏斗和留存口径。"""
import json
import sqlite3
from datetime import date, timedelta
from unittest import TestCase

from edu.product import SCHEMA
from edu.product_stats import snapshot


END = date(2026, 12, 17)


def day(ago):
    return (END - timedelta(days=ago)).isoformat()


class TestProductStats(TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.serial = 0

    def emit(self, *events, user="sample-user", visit="sample-visit", action="sample-action",
             ago=0, hour=10, device=0, source=0):
        self.db.execute("INSERT OR IGNORE INTO product_visitor VALUES (?,?,?,?)",
                        (user, day(ago), device, source))
        for event in events:
            self.serial += 1
            kind, ms = event if isinstance(event, tuple) else (event, None)
            self.db.execute(
                "INSERT INTO product_event VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (f"sample-event-{self.serial}", user, visit, action, kind, day(ago), hour, ms,
                 device, source, f"{day(ago)}T{hour:02}:00:00"),
            )

    def test_empty_period(self):
        data = snapshot(self.db, END, 90)
        now, prev = data["now"], data["prev"]
        self.assertEqual((now["start"], now["end"]), (day(89), day(0)))
        self.assertEqual((prev["start"], prev["end"]), (day(179), day(90)))
        self.assertEqual(len(prev["daily"]), 90)
        self.assertEqual(now["hours"], [0] * 24)
        self.assertEqual(now["funnel"], [0] * 6)
        self.assertEqual(now["features"][0]["times"], 0)
        for field in ("open", "finish", "unfinished", "planLoss", "d7", "failRate",
                      "slow", "p95", "prepareP95"):
            self.assertIsNone(now[field], field)
        self.assertIsNone(now["features"][0]["rate"])
        self.assertIsNone(now["features"][0]["penetration"])

    def test_unique_visitors_and_first_device_and_source(self):
        self.emit("visit", "visit", ago=3, hour=9, visit="z", device=2, source=4)
        self.emit("visit", ago=3, hour=18, visit="z")
        self.emit("visit", ago=3, hour=19, visit="y")
        self.emit("visit", hour=21, visit="a")
        self.emit("visit", user="other")
        data = snapshot(self.db, END, 7)
        self.assertNotIn("sample-", json.dumps(data))
        now = data["now"]
        self.assertEqual((now["people"], now["fresh"], now["visits"]), (2, 2, 4))
        self.assertEqual(now["daily"][-1]["fresh"], 1)
        self.assertEqual([i for i, count in enumerate(now["hours"]) if count], [9, 10, 19, 21])
        selected = snapshot(self.db, END, 7, 2, 4)["now"]
        self.assertEqual((selected["people"], selected["fresh"], selected["visits"]), (1, 1, 3))
        self.assertEqual([g["people"] for g in selected["byDevice"]], [0, 0, 1])
        self.assertEqual([g["people"] for g in selected["bySource"]], [0, 0, 0, 0, 1])
        self.assertEqual(snapshot(self.db, END, 7, 2, 0)["now"]["people"], 0)

    def test_each_feature_requires_a_matching_action_in_the_same_visit(self):
        self.emit("enter", "click", "muted", action="lesson")
        self.emit("plan_start", "plan_start", "ask_start", "ask_done", "ask_done")
        self.emit("plan_done", "ask_start", "voice_start", action="other")
        self.emit("plan_done", "voice_done", visit="other")
        self.emit("plan_done", user="other")
        self.emit("plan_done", "plan_start", user="third")
        self.emit("talk_start", "talk_done", "read_start", "read_done", "today_start", "today_done")
        self.emit("finish", "submit", action="lesson")
        now = snapshot(self.db, END, 7)["now"]
        self.assertEqual(now["funnel"], [3, 1, 1, 1, 1, 1])
        self.assertEqual((now["preview"], now["confirmed"], now["planLoss"]), (2, 1, 50))
        self.assertEqual([r["key"] for r in now["features"]], ["talk", "plan", "today", "ask", "voice", "read"])
        self.assertEqual([r["times"] for r in now["features"]], [1, 2, 1, 2, 1, 1])
        self.assertEqual([r["finished"] for r in now["features"]], [1, 1, 1, 1, 0, 1])
        self.assertEqual(now["byDevice"][0]["features"][3]["rate"], 100)
        self.assertAlmostEqual(now["features"][3]["penetration"], 100 / 3)

    def test_playback_and_failures_require_evidence_per_attempt(self):
        self.emit("enter", "prepare_error")
        self.emit("enter", "click", "click", "audio_error", "play_error", action="audio")
        self.emit("enter", "click", "play_error", action="player")
        self.emit("enter", "click", "finish", "submit", action="silent-drop")
        self.emit("submit", "finish", ("play", 1123), "click", "enter", ("prepare_ready", 2600),
                  "audio_error", action="retry")
        self.emit("enter", "click", "play", user="unknown")
        self.emit("enter", "click", "muted", user="mute")
        self.emit("enter", user="partial")
        self.emit("click", "play", "finish", "submit", user="partial", visit="other")
        now = snapshot(self.db, END, 1)["now"]
        self.assertEqual(now["funnel"], [4, 4, 3, 3, 1, 1])
        self.assertEqual((now["prepareCount"], now["prepareFailed"], now["prepareReady"]), (8, 1, 1))
        self.assertEqual(now["prepareP95"], 2.6)
        self.assertEqual((now["clicks"], now["failed"], now["playCount"]), (6, 2, 3))
        self.assertEqual(now["failures"], [1, 1, 1])
        self.assertEqual((now["muted"], now["unmeasured"], now["audible"]), (1, 1, 1))
        self.assertEqual(now["p95"], 1.123)
        self.assertAlmostEqual(now["failRate"], 100 / 3)

    def test_audio_wait_boundaries_and_nearest_rank_p95(self):
        for i, ms in enumerate([0, 1000, 1001, 3000, 3001, 5000] + [5001] * 13 + [9000]):
            self.emit("enter", "click", ("play", ms), "finish", action=str(i))
        now = snapshot(self.db, END, 7)["now"]
        self.assertEqual(now["p95"], 5.001)
        self.assertEqual((now["long"], now["slow"], now["audible"]), (14, 70, 20))
        self.assertEqual(now["waits"], [{"count": n, "finished": n} for n in (2, 2, 2, 14)])
        self.assertEqual((now["plays"], now["playCount"]), (1, 20))

    def test_midnight_and_comparison_cutoff(self):
        self.emit("enter", "click", "plan_start", ago=1, hour=23)
        self.emit("muted", "finish", "plan_done", hour=0)
        now = snapshot(self.db, END, 2)["now"]
        self.assertEqual((now["people"], now["visits"], now["confirmed"]), (1, 2, 1))
        self.assertEqual([d["people"] for d in now["daily"]], [1, 1])
        self.assertEqual([d["plays"] for d in now["daily"]], [1, 0])
        data = snapshot(self.db, END, 1, brief=True)
        self.assertEqual(data["prev"]["funnel"], [1, 1, 1, 0, 0, 0])
        self.assertEqual(data["prev"]["planLoss"], 100)
        self.assertEqual((data["now"]["people"], data["now"]["fresh"]), (1, 0))
        self.assertNotIn("daily", data["now"])

    def test_exact_return_day_first_day_play_and_mature_groups(self):
        self.emit("enter", "click", "muted", ago=7, device=1)
        self.emit("finish", ago=6)
        self.emit("ask_start")
        self.emit("visit", ago=7, user="missed")
        self.emit("visit", ago=1, user="missed")
        self.emit("enter", "click", "muted", "finish", ago=14, user="old")
        self.emit("visit", ago=7, user="old")
        data = snapshot(self.db, END, 7)
        now, prev = data["now"], data["prev"]
        self.assertEqual((now["eligible"], now["back"], now["d7"]), (2, 1, 50))
        self.assertEqual((now["firstPlayed"], now["firstFinished"]), (1, 0))
        self.assertEqual((prev["eligible"], prev["back"], prev["firstFinished"]), (1, 1, 1))
        self.assertEqual(now["daily"][-1]["d7"], 50)
        self.assertEqual(now["byDevice"][1]["d7"], 100)
        self.assertEqual(now["cohorts"][0]["rates"], [50, 0, 50, None, None])
        weekly = snapshot(self.db, END, 30)["now"]["cohorts"]
        self.assertEqual(len(weekly), 5)
        self.assertEqual((weekly[0]["start"], weekly[0]["end"]), (day(13), day(7)))
        self.assertEqual(weekly[1]["rates"], [0, 0, 100, 0, None])
        self.assertEqual(weekly[-1]["start"], day(36))
