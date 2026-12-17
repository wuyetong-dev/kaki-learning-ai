"""产品看板。按首次来源与设备分组，访客、访问、开课尝试三种粒度分别计数。"""
from __future__ import annotations

import sqlite3
from bisect import bisect_left
from collections import Counter, defaultdict
from datetime import date, timedelta
from itertools import groupby
from math import ceil
from operator import itemgetter

from .product import DEVICE, SOURCE

FEATURES = (
    ("talk", "与先生交流", "发送一条消息", "收到有效答复"),
    ("plan", "目标计划", "预览每日任务", "确认学习计划"),
    ("today", "今日任务", "点击今日任务", "成功开播"),
    ("ask", "课堂提问", "课堂内发问", "收到有效答复"),
    ("voice", "语音输入", "开始录音", "识别出有效文字"),
    ("read", "学习资源", "进入资料库或详情", "打开材料或外链"),
)
RETURN_DAYS = (1, 3, 7, 14, 30)
WAIT_LIMITS = (1000, 3000, 5000)


def _rate(n: int, d: int) -> float | None:
    return n * 100 / d if d else None


def _p95(ms: list[int]) -> float | None:
    if not ms:
        return None
    ms.sort()
    return ms[ceil(len(ms) * .95) - 1] / 1000


def _stage(events: dict) -> int:
    # 同一尝试内检查完整证据链。网络重试可能让完成事件先抵达，按是否收到而非写入顺序判断。
    if "click" not in events:
        return 1
    if "play" not in events and "muted" not in events:
        return 2
    if "finish" not in events:
        return 3
    return 5 if "submit" in events else 4


class _Stats:
    """一组指标。集合元素只使用本次查询的访客顺序号。"""

    def __init__(self):
        self.funnel = [set() for _ in range(6)]
        self.hours = [0] * 24
        self.fresh = set()
        self.users = defaultdict(set)
        self.times = Counter()
        self.prepare_ms = []
        self.sound_ms = []
        self.waits = [{"count": 0, "finished": 0} for _ in range(4)]
        self.failures = [0, 0, 0]
        self.eligible = self.first_played = self.first_finished = 0
        self.returns = Counter()

    def visit(self, user: int, hour: int, fresh: bool):
        self.hours[hour] += 1
        if fresh:
            self.fresh.add(user)
        self.funnel[0].add(user)

    def feature(self, user: int, key: str, complete: bool):
        self.users[key].add(user)
        self.times[key] += 1
        if complete:
            self.users[key + "_done"].add(user)

    def lesson(self, user: int, events: dict, stage: int):
        for index in range(1, stage + 1):
            self.funnel[index].add(user)
        self.times["prepareCount"] += 1
        if "prepare_ready" in events:
            self.times["prepareReady"] += 1
            elapsed = events["prepare_ready"]["elapsed_ms"]
            if elapsed is not None:
                self.prepare_ms.append(elapsed)
        elif "prepare_error" in events:
            self.times["prepareFailed"] += 1
        if stage < 2:
            return
        self.times["clicks"] += 1
        if stage == 2:
            # 首次开播后再发生的故障不属于开播失败。未开播且无报错的尝试单列。
            reason = 0 if "audio_error" in events else 1 if "play_error" in events else 2
            self.failures[reason] += 1
            return
        self.times["playCount"] += 1
        if "play" not in events:
            self.times["muted"] += 1
            return
        elapsed = events["play"]["elapsed_ms"]
        if elapsed is None:
            self.times["unmeasured"] += 1
            return
        self.sound_ms.append(elapsed)
        band = self.waits[bisect_left(WAIT_LIMITS, elapsed)]
        band["count"] += 1
        band["finished"] += int(stage >= 4)

    def cohort(self, returns: list[int], first_stage: int):
        self.eligible += 1
        self.returns.update(returns)
        self.first_played += int(first_stage >= 3)
        self.first_finished += int(first_stage >= 4)

    def export(self, *, features: bool = True) -> dict:
        funnel = [len(users) for users in self.funnel]
        people, _, _, plays, finished, _ = funnel
        preview, confirmed = len(self.users["plan"]), len(self.users["plan_done"])
        failed = self.failures[0] + self.failures[1]
        slow = self.waits[-1]["count"]
        result = {
            "people": people, "fresh": len(self.fresh), "visits": sum(self.hours), "funnel": funnel,
            "plays": plays, "open": _rate(plays, people), "finish": _rate(finished, plays),
            "unfinished": _rate(plays - finished, plays),
            "preview": preview, "confirmed": confirmed, "planLoss": _rate(preview - confirmed, preview),
            "eligible": self.eligible, "back": self.returns[7], "d7": _rate(self.returns[7], self.eligible),
            "firstPlayed": self.first_played, "firstFinished": self.first_finished,
            "prepareCount": self.times["prepareCount"], "prepareFailed": self.times["prepareFailed"],
            "prepareReady": self.times["prepareReady"], "prepareP95": _p95(self.prepare_ms),
            "clicks": self.times["clicks"], "failed": failed, "failRate": _rate(failed, self.times["clicks"]),
            "playCount": self.times["playCount"], "muted": self.times["muted"],
            "unmeasured": self.times["unmeasured"], "audible": len(self.sound_ms),
            "long": slow, "slow": _rate(slow, len(self.sound_ms)), "p95": _p95(self.sound_ms),
        }
        if features:
            result["features"] = []
            for key, title, start, end in FEATURES:
                used = len(self.users[key])
                completed = len(self.users[key + "_done"])
                result["features"].append({
                    "key": key, "title": title, "start": start, "end": end, "times": self.times[key],
                    "used": used, "finished": completed, "rate": _rate(completed, used),
                    "penetration": _rate(used, people),
                })
        return result


class _Window:
    def __init__(self, end: date, size: int, brief: bool):
        self.end = end
        self.start = end - timedelta(days=size - 1)
        self.dates = [(self.start + timedelta(days=i)).isoformat() for i in range(size)]
        self.total = _Stats()
        self.brief = brief
        if not brief:
            self.devices = [_Stats() for _ in DEVICE]
            self.sources = [_Stats() for _ in SOURCE]
            self.daily = {day: _Stats() for day in self.dates}

    def targets(self, day: str, device: int, source: int):
        if self.brief:
            return (self.total,)
        return self.total, self.devices[device], self.sources[source], self.daily[day]

    def action(self, user: int, device: int, source: int, kind: str, events: dict):
        # 按开始日归组；比较期末之后才完成的操作不能提前计入比较期。
        targets = self.targets(events[kind]["day"], device, source)
        observed = {k: row for k, row in events.items() if row["day"] <= self.dates[-1]}
        if kind == "enter":
            stage = _stage(observed)
            for stats in targets:
                stats.lesson(user, observed, stage)
        else:
            key = kind.removesuffix("_start")
            for stats in targets:
                stats.feature(user, key, key + "_done" in observed)

    def cohorts(self) -> list[dict]:
        """以回访日所在窗口倒推首访组。整组尚未观察满 N 天时不报该格。"""
        groups = []
        width = 7 if len(self.dates) > 7 else 1
        for stop in range(len(self.dates), 0, -width):
            dates = self.dates[max(0, stop - width):stop]
            start = date.fromisoformat(dates[0]) - timedelta(days=7)
            end = date.fromisoformat(dates[-1]) - timedelta(days=7)
            total = sum(self.daily[d].eligible for d in dates)
            rates = []
            for offset in RETURN_DAYS:
                back = sum(self.daily[d].returns[offset] for d in dates)
                rates.append(_rate(back, total) if (self.end - end).days >= offset else None)
            groups.append({"start": start.isoformat(), "end": end.isoformat(), "total": total, "rates": rates})
        return groups

    def export(self) -> dict:
        result = self.total.export(features=not self.brief)
        result.update(start=self.dates[0], end=self.dates[-1], size=len(self.dates))
        if not self.brief:
            result.update(
                byDevice=[stats.export() for stats in self.devices],
                bySource=[stats.export() for stats in self.sources],
                daily=[{"date": day, **stats.export(features=False)} for day, stats in self.daily.items()],
                hours=self.total.hours, waits=self.total.waits, failures=self.total.failures,
                cohorts=self.cohorts(),
            )
        return result


def _visits(rows):
    """逐次访问去重。同一访问跨午夜，次日确有活动时才计入次日访问与回访。"""
    for _, visit in groupby(rows, itemgetter("visit_id")):
        hours = {}
        actions = defaultdict(dict)
        for row in visit:
            hours.setdefault(row["day"], row["hour"])
            if row["kind"] != "visit":
                actions[row["action_id"]].setdefault(row["kind"], row)
        yield hours, actions.values()


def snapshot(c: sqlite3.Connection, end: date, size: int, device: int = -1, source: int = -1,
             *, brief: bool = False) -> dict:
    """一次读取本期、前期和回访所需的七天前置数据。返回值不含学生、会话或操作标识。"""
    if not 1 <= size <= 90 or not -1 <= device < len(DEVICE) or not -1 <= source < len(SOURCE):
        raise ValueError("无效的统计范围。")
    now = _Window(end, size, brief)
    prev = _Window(end - timedelta(days=size), size, brief)
    calendar = {day: window for window in (now, prev) for day in window.dates}
    oldest = (prev.start - timedelta(days=7)).isoformat()
    rows = c.execute(
        """SELECT e.user_id, e.visit_id, e.action_id, e.kind, e.day, e.hour, e.elapsed_ms,
                  v.first_day, v.device, v.source
             FROM product_event e JOIN product_visitor v ON e.user_id=v.user_id
            WHERE e.day BETWEEN ? AND ?
              AND (?=-1 OR v.device=?) AND (?=-1 OR v.source=?)
            ORDER BY e.user_id, e.visit_id, e.day, e.created_at""",
        (oldest, end.isoformat(), device, device, source, source),
    )
    profile = itemgetter("user_id", "first_day", "device", "source")
    for user, (identity, visits) in enumerate(groupby(rows, profile)):
        _, first_day, visitor_device, visitor_source = identity
        active_days = set()
        first_stage = 0
        for hours, actions in _visits(visits):
            active_days.update(hours)
            for day, hour in hours.items():
                if window := calendar.get(day):
                    for stats in window.targets(day, visitor_device, visitor_source):
                        stats.visit(user, hour, first_day == day)
            for events in actions:
                for kind, start in events.items():
                    if kind != "enter" and not kind.endswith("_start"):
                        continue
                    day = start["day"]
                    if day == first_day and kind == "enter":
                        first = {k: row for k, row in events.items() if row["day"] == first_day}
                        first_stage = max(first_stage, _stage(first))
                    if window := calendar.get(day):
                        window.action(user, visitor_device, visitor_source, kind, events)
        first_date = date.fromisoformat(first_day)
        expected = (first_date + timedelta(days=7)).isoformat()
        if window := calendar.get(expected):
            returns = [n for n in RETURN_DAYS if (first_date + timedelta(days=n)).isoformat() in active_days]
            for stats in window.targets(expected, visitor_device, visitor_source):
                stats.cohort(returns, first_stage)
    return {"now": now.export(), "prev": prev.export()}
