"""在本地课表的空闲区间内，按章节进度编排一学期的学习和复习。"""
from __future__ import annotations

from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta

Interval = tuple[datetime, datetime]
Topic = tuple[str, str]
DAY = timedelta(days=1)
LEVELS = {"weak": 0, "normal": 1, "strong": 2}


def _merge(intervals: list[Interval]) -> list[Interval]:
    merged = []
    for start, end in sorted(intervals):
        if end <= start:
            continue
        if merged and start <= merged[-1][1] and start.date() == merged[-1][0].date():
            merged[-1] = merged[-1][0], max(merged[-1][1], end)
        else:
            merged.append((start, end))
    return merged


def _subtract(free: list[Interval], busy: list[Interval]) -> list[Interval]:
    available = []
    blocks = _merge(busy)
    index = 0
    for start, end in free:
        while index < len(blocks) and blocks[index][1] <= start:
            index += 1
        while index < len(blocks) and blocks[index][0] < end:
            left, right = blocks[index]
            if start < left:
                available.append((start, left))
            start = max(start, right)
            if start >= end:
                break
            index += 1
        if start < end:
            available.append((start, end))
    return available


def end_exclusive(plan: dict) -> datetime:
    if plan.get("deadline"):
        return datetime.fromisoformat(plan["deadline"]) + DAY
    return datetime.fromisoformat(plan["start"]) + timedelta(weeks=plan["weeks"])


def windows(plan: dict) -> list[Interval]:
    """展开周次，按左闭右开的实际时间段合并空闲、扣除占用。"""
    monday = datetime.fromisoformat(plan["start"])
    stop = end_exclusive(plan)
    days_off = set(plan.get("daysOff", []))

    def expand(slots: list[dict]) -> list[Interval]:
        intervals = []
        for slot in slots:
            first = max(1, slot.get("fromWeek") or 1)
            last = min(plan["weeks"], slot.get("toWeek") or plan["weeks"])
            for week in range(first, last + 1):
                if slot.get("parity") and slot["parity"] != ("odd" if week % 2 else "even"):
                    continue
                day = monday + timedelta(weeks=week - 1, days=slot["day"] - 1)
                if day >= stop or day.date().isoformat() in days_off:
                    continue
                intervals.append((_at(day, slot["start"]), _at(day, slot["end"])))
        return intervals

    return _subtract(_merge(expand(plan["free"])), expand(plan["busy"]))


def _at(day: datetime, clock: str) -> datetime:
    hour, minute = map(int, clock.split(":"))
    return day + timedelta(hours=hour, minutes=minute)


def _times(plan: dict, now: datetime, history: list[dict]) -> list[datetime]:
    blocked = []
    counts = Counter()
    minutes = Counter()
    for row in history:
        start = datetime.fromisoformat(row["at"])
        blocked.append((start, start + timedelta(minutes=row["minutes"])))
        if row["state"] not in {"missed", "skipped"}:
            counts[start.date()] += 1
            minutes[start.date()] += row["minutes"]

    # 已锁定的课也占用当天的学习量。短课每天最多三节，长课合计不超过两小时。
    duration = timedelta(minutes=plan["minutes"])
    daily = defaultdict(list)
    for start, end in _subtract(windows(plan), blocked):
        start = max(start, now)
        if start.second or start.microsecond:
            start = start.replace(second=0, microsecond=0) + timedelta(minutes=1)
        day = start.date()
        # 优先使用当天不同的时间段，其次才在同一段内连排。
        for offset in range(min(3, (end - start) // duration)):
            daily[day].append((offset, start + offset * duration))
    times = []
    for day, options in daily.items():
        limit = max(0, min(3 - counts[day], (120 - minutes[day]) // plan["minutes"]))
        times.extend(sorted(at for _, at in sorted(options)[:limit]))
    return times


@dataclass(frozen=True)
class _Task:
    topic: Topic
    level: str
    kind: str
    reason: str
    due: date
    earliest: datetime
    before: datetime


def _need(state: str, progress: str, level: str) -> tuple[str, str]:
    if state == "missed":
        return "catchup", "上次缺席，先补上这一章"
    if progress == "support":
        return "catchup", "上次作答还有薄弱点，先补讲再练"
    if progress == "started" or (state == "started" and not progress):
        return "catchup", "上次还没学完，接着上次的位置学习"
    if progress == "pending":
        return "review", "首题已答对，换个情境确认能否独立运用"
    if progress == "review":
        return "review", "上次需要提示或追问，再独立练一次"
    if progress == "done" or state == "done":
        return "review", "已经听过这章，用练习检查理解"
    if progress == "weak":
        return "learn", "画像里提过这一章有困难，讲解后多做一次巩固"
    if level == "weak":
        return "learn", "基础较弱，优先按章节打好基础"
    return "learn", "按课程顺序学习，给后续章节留出时间"


def _tasks(plan: dict, now: datetime, history: list[dict], progress: dict[Topic, str],
           times: list[datetime]) -> list[_Task]:
    start = datetime.fromisoformat(plan["start"])
    end = end_exclusive(plan)
    latest = {}
    moved = {}
    reviews = {}
    studied = {topic for topic, state in progress.items() if state != "weak"}
    for row in sorted(history, key=lambda item: item["at"]):
        topic = row["course"], row["title"]
        if row["state"] == "planned":
            at = datetime.fromisoformat(row["at"])
            if row["kind"] == "review":
                reviews.setdefault(topic, at)
            else:
                moved[topic] = at
        else:
            latest[topic] = row
            if row["state"] in {"started", "done"}:
                studied.add(topic)

    # 中途首次启用按剩余可用周次分配。已经开课则保留学期节奏，避免每次重排都提前上下一章。
    first = times[0] if times and not latest else start
    last_slot = times[-1] if times else end
    tasks = []
    for course in plan["courses"]:
        topics = [(course["course"], title) for title in course["chapters"]]
        topics = [t for t in topics if t in latest or progress.get(t) != "mastered"]
        earliest = start
        # 改约复习不应阻塞下一章，尚未学过的章节仍须在约定复习日前先学。
        before = {}
        limit = end
        for topic in reversed(topics):
            if topic in moved:
                limit = min(limit, moved[topic])
            elif topic in reviews and topic not in studied:
                limit = min(limit, reviews[topic])
            before[topic] = limit
        for index, topic in enumerate(topics):
            if topic in moved:
                earliest = max(earliest, moved[topic])
                continue
            last = latest.get(topic, {})
            state = last.get("state", "")
            result = progress.get(topic, "")
            if state == "skipped" or result == "mastered":
                continue
            level = "weak" if result == "weak" else course["level"]
            kind, reason = _need(state, result, level)
            if topic in reviews and topic in studied:
                continue
            if kind == "learn":
                due = first + (last_slot - first) * index / len(topics)
                if course.get("material"):
                    due = first
                    reason = "按上传材料的原文顺序，每个学习日读一个新选段"
                due = min(due, before[topic] - DAY)
                tasks.append(_Task(topic, level, kind, reason, due.date(), earliest, before[topic]))
            else:
                # 学生可以提前打开未来的课。进度已发生时，原预约时间不应推迟跟进。
                last_at = min(now, datetime.fromisoformat(last["at"])) if last else start - DAY
                # 缺席还没上课，可用当天剩余的空档补上。已学过再练则至少隔日。
                after = now if state == "missed" else (last_at + DAY).replace(hour=0, minute=0, second=0, microsecond=0)
                tasks.append(_Task(topic, level, kind, reason, after.date(), after, reviews.get(topic, end)))
    return tasks


def _place(tasks: list[_Task], times: list[datetime], occupied: dict[str, set[date]]) -> tuple[list[tuple[datetime, _Task]], list[datetime]]:
    """临近容量上限时提前开课。其他时段按学期进度留给复习或机动。"""
    placements = []
    spare = []
    by_course = Counter()
    by_day = Counter()
    deadlines = Counter(task.before for task in tasks)
    for index, at in enumerate(times):
        # 到下一个固定课位前，是否必须开始安排尚未学过的前置章节？
        needed = 0
        urgent = None
        for limit in sorted(deadlines):
            if limit <= at:
                continue
            needed += deadlines[limit]
            if needed >= bisect_left(times, limit) - index:
                urgent = limit
                break
        candidates = [task for task in tasks if task.earliest <= at < task.before and
                      (task.kind == "review" or at.date() not in occupied.get(task.topic[0], ())) and
                      (task.before <= urgent if urgent else task.due <= at.date())]
        if not candidates:
            spare.append(at)
            continue

        def priority(task: _Task) -> tuple:
            course = task.topic[0]
            return (task.kind != "catchup", by_day[at.date(), course], task.kind != "review",
                    task.due, by_course[course], LEVELS[task.level])

        chosen = min(candidates, key=priority)
        if chosen.kind != "review" and chosen.topic[0] in occupied:
            occupied[chosen.topic[0]].add(at.date())
        tasks.remove(chosen)
        deadlines[chosen.before] -= 1
        by_course[chosen.topic[0]] += 1
        by_day[at.date(), chosen.topic[0]] += 1
        placements.append((at, chosen))
    return placements, spare


def _reviews(placements: list[tuple[datetime, _Task]], spare: list[datetime], end: datetime,
             plan: dict, history: list[dict]) -> int:
    """每章先争取一次隔日复习。基础较弱的再向学期中后段多安排一次。"""
    fixed = {(s["course"], s["title"]) for s in history if s["state"] == "planned" and s["kind"] == "review"}
    anchors = [(at, task.topic, task.level) for at, task in placements
               if task.kind != "review" and task.topic not in fixed]
    # 改约、已打开或正在上课的固定时段都要保留后续复习。
    levels = {course["course"]: course["level"] for course in plan["courses"]}
    for s in history:
        topic = s["course"], s["title"]
        if s["state"] == "planned" and s["kind"] != "review" and topic not in fixed:
            anchors.append((datetime.fromisoformat(s["at"]), topic, levels[s["course"]]))
    anchors.sort(key=lambda item: (LEVELS[item[2]], item[0]))
    missed = 0
    for round_number in range(3):
        following = []
        for previous, topic, level in anchors:
            if round_number >= 3 - LEVELS[level]:
                continue
            days = (end.date() - previous.date()).days
            if round_number == 0:
                delay = min((3, 7, 12)[LEVELS[level]], max(1, days // 2))
                gap = 1
            else:
                delay = round(days * (.45 if level == "weak" and round_number == 1 else .85))
                gap = 7
            target = previous.date() + timedelta(days=delay)
            choices = (t for t in spare if (t.date() - previous.date()).days >= gap)
            at = min(choices, key=lambda t: abs((t.date() - target).days), default=None)
            if at is None:
                if round_number == 0:
                    missed += 1
                continue
            spare.remove(at)
            interval = (at.date() - previous.date()).days
            reason = f"间隔 {interval} 天，独立练习巩固这一章"
            placements.append((at, _Task(topic, level, "review", reason, target, previous, end)))
            following.append((at, topic, level))
        anchors = following
    return missed


def build(plan: dict, now: datetime, history: list[dict],
          progress: dict[Topic, str]) -> tuple[list[dict], list[str]]:
    sessions, warnings, _ = build_with_capacity(plan, now, history, progress)
    return sessions, warnings


def build_with_capacity(plan: dict, now: datetime, history: list[dict],
                        progress: dict[Topic, str]) -> tuple[list[dict], list[str], int]:
    start = datetime.fromisoformat(plan["start"])
    end = end_exclusive(plan)
    times = _times(plan, now, history)
    tasks = _tasks(plan, now, history, progress, times)
    # 多个空闲时段可用于其他课程、巩固练习，但避免一天塞入同一课件的多份新内容。
    occupied = {course["course"]: set() for course in plan["courses"] if course.get("material")}
    for row in history:
        if row["course"] in occupied and row["state"] in {"planned", "started", "done"} and row["kind"] != "review":
            occupied[row["course"]].add(datetime.fromisoformat(row["at"]).date())
    placements, spare = _place(tasks, times, occupied)
    missed = _reviews(placements, spare, end, plan, history)
    warnings = []
    if tasks:
        titles = "、".join(t.topic[1] for t in tasks[:3]) + ("等" if len(tasks) > 3 else "")
        limit = (end - DAY).date()
        warnings.append(f"截至 {limit}，还有 {len(tasks)} 章排不进可用时间（{titles}）。"
                        "请增加空闲时段、延后完成日期或缩短每次学习时间。")
    if missed:
        warnings.append(f"有 {missed} 章缺少隔日复习时段，可在其他日期增加空闲时间。")
    sessions = []
    for at, task in sorted(placements):
        sessions.append({
            "week": (at - start).days // 7 + 1, "at": at.isoformat(timespec="seconds"),
            "minutes": plan["minutes"], "course": task.topic[0], "title": task.topic[1],
            "kind": task.kind, "reason": task.reason,
        })
    return sessions, warnings, len(tasks)
