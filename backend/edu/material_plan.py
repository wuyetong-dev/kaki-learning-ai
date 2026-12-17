"""按本人已上传的原文切分课程。课表只保存选段位置，第一次约课或开课时建立对应课堂。"""
from __future__ import annotations

from bisect import bisect_right
from datetime import datetime, timedelta
import re
import sqlite3

from fastapi import HTTPException

from . import curriculum, goal_draft, semester_import, semester_planner

_NUM = r"(?:\d{1,3}|[一二两三四五六七八九]?十[一二三四五六七八九]?|[一二两三四五六七八九])"
_DAYS = re.compile(rf"(?:分成?|用|安排|计划|拆成?|改成?|共|按)?\s*({_NUM})\s*天(?:学|复习|读|讲|完成|内|时间|安排|[，,。]|$)")
_CHAPTER = re.compile(rf"第\s*({_NUM})\s*章")
_HEADING = re.compile(rf"^[ \t#*]*第[ \t]*({_NUM})[ \t]*(章|单元|讲|课|节)[ \t:：、.*-]*([^\n]{{0,50}})$", re.M)
_PAGE = re.compile(r"^第 (\d{1,6}) ([页张])$", re.M)


def requested(text: str) -> bool:
    return bool(re.search(r"按天|分天|每日任务|每天的任务|按日", text) or _DAYS.search(text))


def _upload(c: sqlite3.Connection, uid: str, lesson_id: str) -> sqlite3.Row:
    row = c.execute(
        """SELECT sc.title, sc.goal, m.title AS file, m.body FROM study_course sc
           JOIN study_material m ON m.user_id=sc.user_id AND m.lesson_id=sc.id
           WHERE sc.user_id=? AND sc.id=? AND m.origin='upload' AND sc.upload_key NOT LIKE 'section:%'
           ORDER BY m.rowid LIMIT 1""", (uid, lesson_id),
    ).fetchone()
    if not row or not row["body"].strip():
        raise HTTPException(404, "没有找到这份上传材料，请回到我的课程重新选择。")
    return row


def _headings(text: str, pages: list[re.Match]) -> list[tuple[int, str, int | None]]:
    # 同一页的页码随章标题进入本课，避免把下一章的页码留在上一课末尾。
    page_by_end = {page.end() + 1: page.start() for page in pages}
    headings = []
    for hit in _HEADING.finditer(text):
        if re.search(r"[.…·]{2,}\s*\d+$|[。；？！]", hit[3]):
            continue
        start = page_by_end.get(hit.start(), hit.start())
        name = " ".join(hit[0].strip(" #*\t").split())[:16]
        number = semester_import._number(hit[1]) if hit[2] == "章" else None
        if not headings or name != headings[-1][1]:
            headings.append((start, name, number))
    if any(n for _, _, n in headings):
        headings = [item for item in headings if item[2] is not None]
    return headings


def _cuts(text: str, days: int, headings: list, pages: list, focus: set[int]) -> list[int]:
    # 优先保留整章。天数多于章节数时，先拆分重点章、长章，再依次尝试按页、段、句切分。
    starts = {0, *(start for start, _, _ in headings[1:])}
    if len(starts) > days:
        ordered = sorted(starts)
        return [ordered[i * len(ordered) // days] for i in range(days)] + [len(text)]
    starts.add(len(text))
    choices = {page.start() for page in pages}
    if len(choices | starts) < days + 1:
        choices.update(match.start() for match in re.finditer(r"(?m)^(?=\S)", text)
                       if not text.endswith((" 页\n", " 张\n"), 0, match.start()))
        # 章标题需要和第一段正文一起上课。
        choices.difference_update(m.end() + 1 for m in _HEADING.finditer(text))
    if len(choices | starts) < days + 1:
        choices.update(match.end() for match in re.finditer(r"[。！？；][”」』]?(?=[^\s])", text))
    bounds = sorted(starts)
    pieces = []
    weights = []
    for i, (start, stop) in enumerate(zip(bounds, bounds[1:])):
        pieces.append([start, *sorted(p for p in choices if start < p < stop)])
        important = headings and headings[i][2] in focus
        weights.append((stop - start) * (2 if important else 1))
    # 按每一天分到的阅读量分配额外天数，再均分章内的页或段，避免连续对半切留下过短的一天。
    counts = [1] * len(pieces)
    for _ in range(days - len(pieces)):
        eligible = [i for i, group in enumerate(pieces) if counts[i] < len(group)]
        if not eligible:
            break
        index = max(eligible, key=lambda i: weights[i] / counts[i])
        counts[index] += 1
    for group, count in zip(pieces, counts):
        starts.update(group[i * len(group) // count] for i in range(1, count))
    return sorted(starts)


def _sections(text: str, days: int, goal: str) -> tuple[list[dict], list[str]]:
    pages = list(_PAGE.finditer(text))
    headings = _headings(text, pages)
    focus = {semester_import._number(m[1]) for m in _CHAPTER.finditer(goal)}
    missing = focus.difference(n for _, _, n in headings)
    warnings = []
    if pages and any(int(p[1]) > (int(pages[i - 1][1]) if i else 0) + 1 for i, p in enumerate(pages)):
        warnings.append("有些页面没有读到文字，仅按可读内容安排学习。请核对原文件是否有遗漏。")
    if missing:
        names = "、".join(f"第{n}章" for n in sorted(missing))
        warnings.append(f"未识别到{names}的章标题，请核对下方选段，或上传有明确章节的材料。")
    bounds = _cuts(text, days, headings, pages, focus)
    if len(bounds) - 1 < days:
        warnings.append(f"正文只够分成 {len(bounds) - 1} 个完整选段，其余时间可用于复习。")
    starts = [p.start() for p in pages]
    parts = []
    for index, (start, stop) in enumerate(zip(bounds, bounds[1:]), 1):
        relevant = [(label, n) for i, (at, label, n) in enumerate(headings)
                    if at < stop and (i + 1 == len(headings) or headings[i + 1][0] > start)]
        important = any(n in focus for _, n in relevant)
        heading = relevant[0][0] if relevant else ""
        if len(relevant) > 1:
            heading += " 至 " + relevant[-1][0]
        if pages and pages[0].start() == 0:
            first = pages[bisect_right(starts, start) - 1]
            last = pages[bisect_right(starts, stop - 1) - 1]
            numbers = first[1] if first == last else first[1] + "–" + last[1]
            locator = f"第{numbers}{first[2]}"
        else:
            locator = f"第{start + 1}–{stop}字"
        name = " · ".join(filter(None, [f"选段{index}", heading, locator]))
        parts.append({"title": name, "start": start, "stop": stop, "focus": important})
    return parts, warnings


def course(c: sqlite3.Connection, uid: str, lesson_id: str, days: int | None = None, goal: str | None = None) -> dict:
    row = _upload(c, uid, lesson_id)
    goal = row["goal"] if goal is None else goal.strip()
    if not days:
        match = _DAYS.search(goal)
        days = semester_import._number(match[1]) if match else 5
        if not 1 <= days <= 100:
            raise HTTPException(400, "每份材料可分 1 至 100 天，请在学习目标中调整天数。")
    sections, warnings = _sections(row["body"], days, goal)
    objectives = {s["title"]: "精读本段，结合原句说明重点，并完成一道独立练习"
                  for s in sections if s["focus"]}
    return {"course": row["title"][:70], "level": "normal", "objectives": objectives,
            "chapters": [s["title"] for s in sections],
            "material": {"lessonId": lesson_id, "days": days, "goal": goal,
                         "sections": sections, "warnings": warnings}}


def draft(c: sqlite3.Connection, uid: str, lesson_id: str, existing: dict | None, request: str = "") -> dict:
    from .dialogue import _days_from_text, _study_minutes

    item = course(c, uid, lesson_id, goal=request or None)
    goal = item["material"]["goal"]
    now = datetime.now()
    today = now.date()
    if existing:
        plan = dict(existing)
        items = list(plan["courses"])
        for index, previous in enumerate(items):
            if previous.get("material", {}).get("lessonId") == lesson_id:
                if request:
                    items[index] = {**item, "course": previous["course"], "level": previous["level"]}
                    if len(items) == 1:
                        plan["goal"] = goal
                return {**plan, "courses": items}
        if len(items) >= 12:
            raise HTTPException(400, "当前计划已有 12 门课，请先移除一门再加入材料。")
        names = {entry["course"] for entry in items}
        title = item["course"]
        for n in range(2, 14):
            if item["course"] not in names:
                break
            item["course"] = title[:64] + f"（{n}）"
        return {**plan, "courses": [*items, item]}

    minutes = _study_minutes(goal) or 20
    if not 10 <= minutes <= 120:
        raise HTTPException(400, "每次时长需在 10 至 120 分钟之间，请调整学习目标。")
    slots = semester_import.parse_slots(goal) or goal_draft.duration_slots(
        _days_from_text(goal, None) or ["20:00"] * 7, minutes)
    monday = today - timedelta(days=today.weekday())
    profile = curriculum.profile(c, uid)
    plan = {"goal": goal, "start": monday.isoformat(), "weeks": 30, "minutes": minutes,
            "major": profile["major"], "level": profile["level"],
            "courses": [item], "free": slots, "busy": []}
    due = goal_draft.deadline(goal, today)
    if not due:
        dates = sorted({a.date() for a, b in semester_planner.windows(plan)
                        if b - max(a, now) >= timedelta(minutes=minutes)})
        days = item["material"]["days"]
        due = dates[min(days, len(dates)) - 1] if dates else today + timedelta(days=days)
    plan.update(deadline=due.isoformat(), weeks=(due - monday).days // 7 + 1)
    return plan


def key(material: dict, section: dict) -> str:
    return f"section:{material['lessonId']}:{section['start']}:{section['stop']}"


def lesson(c: sqlite3.Connection, uid: str, session: dict) -> str:
    from .courses import _put_material

    _, parent, start, stop = session["section"].split(":")
    row = _upload(c, uid, parent)
    body = row["body"][int(start):int(stop)]
    if not body.strip():
        raise HTTPException(422, "找不到本次选段，请重新核对上传材料。")
    target = curriculum.select(c, uid, {"title": session["title"], "course": session["course"],
                                       "goal": session["objective"]},
                               upload_key=session["section"], activate=False)
    _put_material(c, target["id"], {"title": row["file"] + " · " + session["title"],
                  "kind": "文件", "source": "学生上传 · 本课选段", "text": body}, "upload", uid=uid)
    return target["id"]
