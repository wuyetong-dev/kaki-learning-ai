"""同一学生的学期课表、实际到课和练习回执在同一个事务里更新。"""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StringConstraints

from . import curriculum, material_plan, schedule, semester_planner, store

router = APIRouter(prefix="/semester")

SCHEMA = """
CREATE TABLE IF NOT EXISTS semester (
  user_id TEXT PRIMARY KEY REFERENCES student(id),
  revision INTEGER NOT NULL,
  plan TEXT,
  paused INTEGER NOT NULL,
  sessions TEXT NOT NULL,
  warnings TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
"""

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=70)]
Objective = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Clock = Annotated[str, StringConstraints(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")]
Week = Annotated[int, Field(ge=1, le=30)]


class Slot(BaseModel):
    day: int = Field(ge=1, le=7)
    start: Clock
    end: Clock
    fromWeek: Week | None = None
    toWeek: Week | None = None
    parity: Literal["odd", "even"] | None = None


class MaterialSource(BaseModel):
    lessonId: str = Field(min_length=1, max_length=80)
    days: int = Field(ge=1, le=100)
    goal: str = Field(default="", max_length=180)


class Course(BaseModel):
    course: Name
    chapters: list[Name] = Field(default_factory=list, max_length=100)
    objectives: dict[Name, Objective] = Field(default_factory=dict, max_length=100)
    level: Literal["weak", "normal", "strong"] = "normal"
    material: MaterialSource | None = None


class Plan(BaseModel):
    start: date
    weeks: Week | None = None
    goal: Annotated[str, StringConstraints(strip_whitespace=True, max_length=180)] = ""
    deadline: date | None = None
    daysOff: list[date] = Field(default_factory=list, max_length=210)
    minutes: int = Field(ge=10, le=120)
    major: str = Field(default="", max_length=60)
    level: str = Field(default="", max_length=30)
    courses: list[Course] = Field(min_length=1, max_length=12)
    free: list[Slot] = Field(min_length=1, max_length=100)
    busy: list[Slot] = Field(default_factory=list, max_length=100)

    def normalize(self, c: sqlite3.Connection, uid: str) -> dict:
        if self.start.weekday() or not 1900 <= self.start.year <= 9900:
            raise HTTPException(400, "请选择第一周的周一。")
        if self.deadline:
            days = (self.deadline - self.start).days
            if not 0 <= days < 30 * 7:
                raise HTTPException(400, "完成日期应在计划开始后的 30 周内，包含开始当天。")
            self.weeks = days // 7 + 1
        if not self.weeks:
            raise HTTPException(400, "请填写计划周数或具体完成日期。")
        last = self.deadline or self.start + timedelta(weeks=self.weeks, days=-1)
        if last < date.today():
            raise HTTPException(400, "这个学期已经结束，请核对开学日期和周数。")
        if any(day < self.start or day > last for day in self.daysOff):
            raise HTTPException(400, "请将临时休息日安排在计划日期范围内。")
        self.daysOff = sorted(set(self.daysOff))
        if len({item.course for item in self.courses}) != len(self.courses):
            raise HTTPException(400, "课程重名，请合并目录或给课程取不同的名字。")
        sources = [item.material.lessonId for item in self.courses if item.material]
        if len(sources) != len(set(sources)):
            raise HTTPException(400, "这份材料已经在计划里，请直接调整原有的学习天数。")
        for item in self.courses:
            if item.material:
                continue
            chapters = item.chapters or (curriculum.syllabus(item.course) or {}).get("chapters", [])
            item.chapters = list(dict.fromkeys(name.strip("《》").strip() for name in chapters))
            if not item.chapters or not all(item.chapters):
                raise HTTPException(400, f"请补充「{item.course}」的教材目录。")
            objectives = {title.strip("《》").strip(): value for title, value in item.objectives.items()}
            if len(objectives) != len(item.objectives) or not objectives.keys() <= set(item.chapters):
                raise HTTPException(400, f"请核对「{item.course}」的学习目标，每个目标应对应目录中的一个章节。")
            item.objectives = objectives
        for slot in self.free + self.busy:
            if slot.start >= slot.end or (slot.fromWeek or 1) > (slot.toWeek or 30):
                raise HTTPException(400, "请核对时段的起止时间和周次，跨午夜请分开填写。")
        plan = self.model_dump(mode="json", exclude_none=True)
        for course in plan["courses"]:
            if source := course.get("material"):
                # 选段坐标、章名和学习重点仅由本人的原件计算，不能直接采用浏览器提交的内容。
                selected = material_plan.course(c, uid, source["lessonId"], source["days"], source["goal"])
                course.update(selected, course=course["course"], level=course["level"])
        return plan


class Change(BaseModel):
    revision: int = Field(ge=0)


class Save(Change):
    plan: Plan


class Action(Change):
    action: Literal["pause", "resume", "end"]


class Move(Change):
    at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:00)?$")


class DayOff(Change):
    date: date


# 会话给出具体章节目标时保留原话。未逐章指定时，按学生希望练的能力给出练法和可核对的表现。
_PRACTICE = (
    (("背诵", "默写", "背熟", "背会"), "按意思分段记忆，合上书背诵或默写", "对照原文检查，能独立改正漏字、错字和顺序错误。"),
    (("朗读", "诵读", "朗诵", "停连", "重音"), "标出停顿和重音，再完整朗读一遍", "能读准字音，说明一处停顿或重音如何传达句意。"),
    (("论证", "论点", "论据", "说理"), "找出论点和论据，梳理论证步骤", "能指出一条论据，解释它如何支持论点。"),
    (("翻译", "译文", "词义", "实词", "虚词", "古今异义"), "结合上下文解释关键词，再翻译整句", "能说明关键词在句中的意思，译文准确保留原句关系。"),
    (("炼字", "用词", "换字", "遣词"), "替换一个关键词，比较原句和改句", "能引用原句，说清换字后画面或语气变在哪里。"),
    (("意象", "意境", "抒情", "情感", "借景"), "从具体意象和语句推断情感", "能引用一处景物描写，解释它与人物心情的联系。"),
    (("结构", "主旨", "段意", "概括"), "分层概括内容，找出前后衔接的线索", "能概括主旨，并举出两个层次说明它们的关系。"),
    (("写作", "仿写", "拟写", "写一段"), "按要求写一个短段，再修改一处表达", "能给出修改前后的文字并解释修改理由。"),
    (("句法", "句式", "语法", "短语"), "拆分例句，标出成分及其关系", "能独立分析一个新例句，并解释判断依据。"),
    (("比较", "对照", "异同"), "选择同一角度比较两处材料", "能分别举证，解释一处相同点或不同点。"),
)


def _describe(item: dict, plan: dict) -> None:
    title = item["title"]
    course = next((row for row in plan["courses"] if row["course"] == item["course"]), {})
    chapter = course.get("objectives", {}).get(title)
    focus = chapter or plan.get("goal", "")
    work = title in curriculum.WORKS or item["course"] == "自选篇目"
    name = f"《{title}》" if work else f"「{title}」"
    for cues, activity, criteria in _PRACTICE:
        if any(cue in focus for cue in cues):
            break
    else:
        activity = "找出关键语句，概括主要内容" if work else "结合实例解释本章的核心内容"
        criteria = "能引用原句，用自己的话说明依据。" if work else "能独立举例说明要点，完成一道练习并解释理由。"
    action = (chapter or activity).rstrip("。")
    if item["kind"] == "review":
        objective = f"不看提示复习{name}，{action}。"
        criteria = f"换一个例子再练，{criteria}"
    elif item["kind"] == "catchup":
        objective = f"补学{name}，{action}。"
        criteria = f"补齐遗漏后独立重试，{criteria}"
    else:
        objective = f"学习{name}，{action}。"
    item.update(objective=objective, successCriteria=criteria)


def _read(c: sqlite3.Connection, uid: str, revision: int | None = None) -> dict:
    row = c.execute("SELECT * FROM semester WHERE user_id=?", (uid,)).fetchone()
    current = row["revision"] if row else 0
    if revision is not None and revision != current:
        raise HTTPException(409, "课表已经更新，请刷新后再修改。")
    plan = json.loads(row["plan"]) if row and row["plan"] else None
    sessions = json.loads(row["sessions"]) if row else []
    for item in sessions:
        if "objective" not in item:
            _describe(item, plan)
    return {"revision": current, "plan": plan,
            "paused": bool(row and row["paused"]), "updatedAt": row["updated_at"] if row else "",
            "sessions": sessions,
            "warnings": json.loads(row["warnings"]) if row else []}


def _next(data: dict) -> dict | None:
    return next((s for s in data["sessions"] if s["state"] == "planned"), None)


def _goal(session: dict) -> str:
    verb = {"learn": "学习", "catchup": "补习", "review": "复习"}[session["kind"]]
    return f"{verb}{session['course']} · {session['title']}。{session['reason']}。"


def projection(c: sqlite3.Connection, uid: str) -> dict | None:
    """首页与老师手记共用下一次安排。周统计只取本周实际排进的日期。"""
    data = _read(c, uid)
    plan = data["plan"]
    if not plan:
        return None
    upcoming = _next(data)
    days = [None] * 7
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    days_off = set(plan.get("daysOff", []))
    for s in data["sessions"]:
        if s["at"][:10] in days_off:
            continue
        at = datetime.fromisoformat(s["at"])
        if 0 <= (at.date() - monday).days < 7 and not days[at.weekday()] and s["state"] != "skipped":
            days[at.weekday()] = at.strftime("%H:%M")
    return {"semester": True, "revision": data["revision"], "updatedAt": data["updatedAt"],
            "days": days, "minutes": plan["minutes"], "paused": data["paused"],
            "lessonId": upcoming["lessonId"] if upcoming else curriculum.profile(c, uid)["lesson_id"],
            "nextTask": _goal(upcoming).split("。")[0] if upcoming and not data["paused"] else None,
            "goal": plan.get("goal") or (_goal(upcoming) if upcoming else "学期计划暂无待上课程"),
            "deadline": plan.get("deadline"), "unplaced": plan.get("unplaced", 0),
            "nextAt": upcoming["at"] if upcoming and not data["paused"] else None}


def today_tasks(c: sqlite3.Connection, uid: str) -> list[dict]:
    data = _read(c, uid)
    today = date.today().isoformat()
    day_off = today in (data["plan"] or {}).get("daysOff", [])
    # 休息日可从课表自主续学，首页只展示已完成的记录。
    states = {"done"} if day_off else {"planned", "started", "done"}
    return [{"id": s["id"], "title": s["at"][11:16] + " " + _goal(s).split("。")[0],
             "minutes": s["minutes"], "done": s["state"] == "done", "bucket": "tonight",
             "lessonId": s.get("lessonId"), "reason": s["reason"], "kind": s["kind"]}
            for s in data["sessions"] if s["at"].startswith(today) and s["state"] in states]


def lesson_context(lesson_id: str) -> dict | None:
    with store.db() as c:
        data = _read(c, store.user_id())
    if not data["plan"] or data["paused"]:
        return None
    matches = [s for s in data["sessions"] if s.get("lessonId") == lesson_id]
    current = next((s for s in matches if s.get("opened") and s["state"] in ("planned", "started")), None)
    current = current or next((s for s in reversed(matches) if s["state"] == "started"), None)
    current = current or next((s for s in matches if s["state"] == "planned"), None)
    if not current:
        return None
    plan = data["plan"]
    course = next(row for row in plan["courses"] if row["course"] == current["course"])
    chapters = course["chapters"]
    index = chapters.index(current["title"])
    goal = course.get("material", {}).get("goal") or plan.get("goal") or _goal(current)
    deadline = (semester_planner.end_exclusive(plan).date() - timedelta(days=1)).isoformat()
    outline = {"课程": current["course"], "总章数": len(chapters), "本章序号": index + 1,
               "相邻目录": chapters[max(0, index - 2):index + 3], "起始基础": course["level"],
               "计划目标": goal, "完成日期": deadline, "课时日期": current["at"][:10],
               "本课目标": current["objective"], "验收建议": current["successCriteria"], "安排理由": current["reason"],
               "教学周": current["week"], "课型": current["kind"]}
    return {"goal": f"{goal} 本课目标是{current['objective']}", "deadline": deadline,
            "objective": current["objective"], "successCriteria": current["successCriteria"],
            "minutes": current["minutes"], "semesterOutline": outline}


def _topic(s: dict) -> tuple[str, str]:
    return s["course"], s["title"]


def _topics(plan: dict) -> set[tuple[str, str]]:
    return {(course["course"], title) for course in plan["courses"] for title in course["chapters"]}


def _section_keys(plan: dict) -> dict:
    return {(course["course"], section["title"]): material_plan.key(course["material"], section)
            for course in plan["courses"] if course.get("material")
            for section in course["material"]["sections"]}


def _known(c: sqlite3.Connection, uid: str, topics: set[tuple[str, str]], sections: dict | None = None) -> dict:
    known = {}
    sections = sections or {}
    selected_works = {}
    for row in c.execute("""SELECT id,title,course,upload_key FROM study_course
                            WHERE user_id=? ORDER BY rowid""", (uid,)):
        if row["upload_key"].startswith("section:"):
            if sections.get(_topic(row)) == row["upload_key"]:
                known[_topic(row)] = row["id"]
            continue
        if _topic(row) in topics and _topic(row) not in sections:
            known[_topic(row)] = row["id"]
        # 自选篇目可能已通过教材上传或点课学过，复用这名学生的原文与练习轮次。
        selected = ("自选篇目", row["title"])
        if selected in topics and selected not in sections and (row["upload_key"] or selected not in selected_works):
            selected_works[selected] = row["id"]
    for topic, lesson_id in selected_works.items():
        known.setdefault(topic, lesson_id)
    for topic in topics:
        if topic[1] == curriculum.BASE_TITLE:
            known.setdefault(topic, curriculum.BASE)
    return known


def _progress(c: sqlite3.Connection, uid: str, known: dict) -> dict:
    from . import practice

    progress = {}
    for topic, lesson_id in known.items():
        current = practice._current(c, lesson_id, uid=uid)
        if current.exercise or lesson_id == curriculum.BASE:
            first = store.answer(c, lesson_id, current.question("first")["id"], uid=uid)
            if first:
                step = practice.follow_up_kind(first)
                second = store.answer(c, lesson_id, current.question(step)["id"], uid=uid)
                progress[topic] = practice.assessment(current.topic, first, second)[0]
                continue
        pos = c.execute("SELECT * FROM lesson_position WHERE user_id=? AND lesson_id=?", (uid, lesson_id)).fetchone()
        if pos and (pos["done"] or pos["segment_index"] or pos["elapsed_ms"]):
            progress[topic] = "done" if pos["done"] else "started"
    return progress


def _fits(at: datetime, minutes: int, windows: list) -> bool:
    return any(start <= at and at + timedelta(minutes=minutes) <= end for start, end in windows)


def _elapsed(session: dict, now: datetime) -> bool:
    return (session["state"] == "planned" and
            datetime.fromisoformat(session["at"]) + timedelta(minutes=session["minutes"]) <= now)


def _rebuild(c: sqlite3.Connection, uid: str, data: dict, now: datetime) -> None:
    plan = data["plan"]
    start = datetime.fromisoformat(plan["start"])
    end = semester_planner.end_exclusive(plan)
    topics = _topics(plan)
    sections = _section_keys(plan)
    known = _known(c, uid, topics, sections)
    progress = _progress(c, uid, known)
    difficulties = [row["text"] for row in c.execute(
        "SELECT text FROM learning_memory WHERE user_id=? AND kind='difficulty'", (uid,)
    )]
    for topic in topics - progress.keys():
        if len(topic[1]) >= 2 and any(topic[1] in note for note in difficulties):
            progress[topic] = "weak"
    windows = semester_planner.windows(plan)
    history = []
    prior = {}
    released = 0
    for s in data["sessions"]:
        at = datetime.fromisoformat(s["at"])
        if _topic(s) in topics and s.get("section") != sections.get(_topic(s)):
            # 替换同名文件时不能把另一份原文的进度、课次或课堂复用到新课。
            continue
        if s["state"] != "done" and (_topic(s) not in topics or not start <= at < end):
            if s["state"] == "planned" and s.get("pinned"):
                released += 1
            continue
        # 手动调课可能先于定时器。保留已完成和缺席的记录，暂停期间的课不计缺席。
        if not data["paused"] and _elapsed(s, now):
            s.update(state="missed", reason="到课时间已过，没有收到播放或练习记录")
        s["week"] = (at - start).days // 7 + 1
        if s["state"] != "planned":
            history.append(s)
        elif s.get("pinned") or s.get("opened") or at <= now < at + timedelta(minutes=s["minutes"]):
            if (s["minutes"] == plan["minutes"] and _fits(at, s["minutes"], windows)
                    and at + timedelta(minutes=s["minutes"]) > now):
                _describe(s, plan)
                history.append(s)
            else:
                released += 1
        else:
            prior[(_topic(s), s["kind"], s["at"])] = s["id"]
    future, warnings, unplaced = semester_planner.build_with_capacity(plan, now, history, progress)
    plan["unplaced"] = unplaced
    for course in plan["courses"]:
        for warning in course.get("material", {}).get("warnings", []):
            warnings.append(f"「{course['course']}」{warning}")
    if not future and not history and topics and all(progress.get(t) == "mastered" for t in topics):
        warnings.append("这些章节的练习都已独立通过，请添加新章节或选择其他课程。")
    if released:
        warnings.append("原有改约或开课时段已失效，请核对新的安排。")
    for item in future:
        item["id"] = prior.get((_topic(item), item["kind"], item["at"])) or uuid4().hex
        item["state"] = "planned"
        if _topic(item) in sections:
            item["section"] = sections[_topic(item)]
        _describe(item, plan)
    data.update(sessions=sorted(history + future, key=lambda s: s["at"]), warnings=warnings)


def _lesson(c: sqlite3.Connection, uid: str, session: dict) -> str:
    if not session.get("lessonId") and session.get("section"):
        session["lessonId"] = material_plan.lesson(c, uid, session)
    if not session.get("lessonId"):
        topic = _topic(session)
        lesson_id = _known(c, uid, {topic}).get(topic)
        if not lesson_id or session["course"] == "自选篇目":
            choice = {"id": lesson_id, "course": session["course"], "title": session["title"],
                      "is_work": session["course"] == "自选篇目"}
            lesson_id = curriculum.select(c, uid, choice, activate=False)["id"]
        session["lessonId"] = lesson_id
    return session["lessonId"]


def _write(c: sqlite3.Connection, uid: str, data: dict, now: datetime) -> dict:
    upcoming = _next(data)
    if upcoming:
        _lesson(c, uid, upcoming)
    appointment = c.execute("SELECT * FROM appointment WHERE user_id=? AND state='planned'", (uid,)).fetchone()
    if appointment and any(s["id"] == appointment["semester_session"] and s["state"] == "missed"
                           for s in data["sessions"]):
        c.execute("UPDATE appointment SET state='missed' WHERE id=?", (appointment["id"],))
        c.execute("UPDATE invite SET state='missed' WHERE appointment_id=? AND state='pending'", (appointment["id"],))
    if not data["plan"] or data["paused"] or not upcoming:
        schedule.supersede(c, uid)
    elif not appointment or (appointment["semester_session"], appointment["at"]) != (upcoming["id"], upcoming["at"]):
        schedule.supersede(c, uid)
        schedule._new_appointment(c, uid, datetime.fromisoformat(upcoming["at"]), now,
                                  upcoming["lessonId"], semester_session=upcoming["id"])
    data["revision"] += 1
    data["updatedAt"] = now.isoformat(timespec="seconds")
    c.execute("""INSERT INTO semester(user_id,revision,plan,paused,sessions,warnings,updated_at)
                 VALUES(?,?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET revision=excluded.revision,
                 plan=excluded.plan,paused=excluded.paused,sessions=excluded.sessions,
                 warnings=excluded.warnings,updated_at=excluded.updated_at""",
              (uid, data["revision"], json.dumps(data["plan"], ensure_ascii=False) if data["plan"] else None,
               data["paused"], json.dumps(data["sessions"], ensure_ascii=False),
               json.dumps(data["warnings"], ensure_ascii=False), data["updatedAt"]))
    return data


def _find(data: dict, session_id: str) -> dict:
    item = next((s for s in data["sessions"] if s["id"] == session_id), None)
    if not item:
        raise HTTPException(409, "这次安排已调整，请刷新课表。")
    return item


def _open(c: sqlite3.Connection, uid: str, data: dict, item: dict) -> dict:
    from . import practice

    if data["paused"] or item["state"] not in ("planned", "started"):
        raise HTTPException(409, "请先恢复计划或选择一节待上的课。")
    lesson_id = _lesson(c, uid, item)
    curriculum.select(c, uid, {"id": lesson_id})
    current = practice._current(c, lesson_id)
    if not item.get("opened") or item.get("round") != current.number:
        state = practice._snapshot(c, current)
        if (state["followUp"] or {}).get("submitted"):
            current = practice.advance(c, current)
        for other in data["sessions"]:
            if other.get("lessonId") == lesson_id:
                other.pop("opened", None)
        item.update(opened=True, round=current.number)
        _write(c, uid, data, datetime.now())
    return {"lessonId": lesson_id}


def record(c: sqlite3.Connection, uid: str, lesson_id: str, number: int, *, done: bool,
           assessment: str = "") -> bool:
    """只用真实播放或交卷记录。重发进度和同一轮追问都不会消耗下一次复习。"""
    data = _read(c, uid)
    if not data["plan"]:
        return False
    if data["paused"]:
        return True
    known = _known(c, uid, _topics(data["plan"]), _section_keys(data["plan"]))
    topics = {topic for topic, known_id in known.items() if known_id == lesson_id}
    if not topics:
        return True
    sessions = [s for s in data["sessions"] if _topic(s) in topics]
    linked = [s for s in sessions if s.get("round") == number and s.get("lessonId") == lesson_id
              and s["state"] in ("planned", "started", "done")]
    item = next((s for s in linked if s.get("opened")), None) or next(iter(reversed(linked)), None)
    if not item:
        item = next((s for s in sessions if s["state"] == "planned"), None)
    now = datetime.now()
    if item is not None:
        for earlier in linked:
            if earlier is not item and earlier["state"] == "started":
                earlier.update(state="continued", reason="已转到后续课时继续学习")
        state = "done" if done or item["state"] == "done" else "started"
        if item["state"] == state and not assessment:
            return True
        item.update(state=state, lessonId=lesson_id, round=number)
        if assessment:
            item["assessment"] = assessment
        apt = c.execute("SELECT id FROM appointment WHERE user_id=? AND semester_session=? AND state='planned'",
                        (uid, item["id"])).fetchone()
        if apt:
            c.execute("UPDATE appointment SET state='attended' WHERE id=?", (apt["id"],))
            c.execute("UPDATE invite SET state='accepted' WHERE appointment_id=? AND state='pending'", (apt["id"],))
    elif not assessment and not done:
        return True
    _rebuild(c, uid, data, now)
    _write(c, uid, data, now)
    return True


def expire(c: sqlite3.Connection, uid: str, apt: sqlite3.Row, now: datetime) -> bool:
    """服务休眠跨过多节课时一次处理，正在进行的时段保留到原结束时间。"""
    data = _read(c, uid)
    if not data["plan"] or data["paused"]:
        schedule.supersede(c, uid)
        return True
    if not any(_elapsed(s, now) for s in data["sessions"]):
        return False
    _rebuild(c, uid, data, now)
    _write(c, uid, data, now)
    return True


def _move(data: dict, item: dict, at: datetime, now: datetime) -> None:
    plan = data["plan"]
    if data["paused"] or item["state"] != "planned" or at <= now:
        raise HTTPException(409, "请在计划生效时将待上的课改到未来的时间。")
    if not _fits(at, item["minutes"], semester_planner.windows(plan)):
        raise HTTPException(400, "该时间不在空闲范围内，或与学校课表冲突。")
    end = at + timedelta(minutes=item["minutes"])
    chapters = next(row["chapters"] for row in plan["courses"] if row["course"] == item["course"])
    count, minutes = 1, item["minutes"]
    for other in data["sessions"]:
        if item is other or other["state"] in ("missed", "skipped"):
            continue
        start = datetime.fromisoformat(other["at"])
        if (_topic(item) == _topic(other) and item["kind"] == "review"
                and other["kind"] != "review" and other["state"] == "planned" and at.date() <= start.date()):
            raise HTTPException(409, "请把复习安排在本章学习日之后。")
        # 自动安排的后续课程可以重排，保留已开课、正在进行和手动指定的时段。
        if other["state"] == "planned" and start > now and not (other.get("pinned") or other.get("opened")):
            continue
        if at.date() == start.date():
            count += 1
            minutes += other["minutes"]
        if at < start + timedelta(minutes=other["minutes"]) and start < end:
            raise HTTPException(409, "这段时间已有学习安排，请另选时间。")
        if (item["kind"] == other["kind"] == "learn" and item["course"] == other["course"]
                and other["state"] == "planned" and
                (chapters.index(item["title"]) < chapters.index(other["title"])) != (at < start)):
            raise HTTPException(409, "请按这门课的目录顺序改约，或先在编辑计划里调整章节顺序。")
        if (_topic(item) == _topic(other) and other["state"] == "planned" and other["kind"] == "review"
                and at.date() == start.date()):
            raise HTTPException(409, "请将同一章的学习和复习安排在不同日期。")
        if (_topic(item) == _topic(other) and other["state"] == "planned" and other["kind"] == "review"
                and item["kind"] != "review" and at > start):
            raise HTTPException(409, "本章已有改约的复习课，请先调整复习日期。")
    if count > 3 or minutes > 120:
        raise HTTPException(409, "当天学习安排已满，每天最多 3 节、合计 120 分钟。")
    item.update(at=at.isoformat(timespec="seconds"), week=(at.date() - date.fromisoformat(plan["start"])).days // 7 + 1,
                pinned=True)
    data["sessions"].sort(key=lambda s: s["at"])


def respond(c: sqlite3.Connection, uid: str, invite: sqlite3.Row, action: str) -> None:
    data = _read(c, uid)
    session = _find(data, invite["semester_session"])
    if action == "accepted":
        _open(c, uid, data, session)
        return
    now = datetime.now()
    c.execute("UPDATE appointment SET state=? WHERE id=?", (action, invite["appointment_id"]))
    if action == "deferred":
        after = (now + timedelta(minutes=31)).replace(second=0, microsecond=0)
        times = [max(start, after) for start, end in semester_planner.windows(data["plan"]) if end > after]
        times += [datetime.fromisoformat(s["at"]) + timedelta(minutes=s["minutes"]) for s in data["sessions"]]
        for at in sorted(t for t in times if t >= after):
            try:
                _move(data, session, at, now)
                break
            except HTTPException:
                continue
        else:
            raise HTTPException(409, "本章暂无可顺延的空闲时段，请在学期计划中调整。")
    else:
        session.update(state="skipped", reason="已主动跳过")
    _rebuild(c, uid, data, now)
    _write(c, uid, data, now)


@router.get("")
def view() -> dict:
    from . import dialogue

    with store.db() as c:
        uid = store.user_id()
        data = _read(c, uid)
        revision = data["revision"] if data["plan"] else (schedule.current_plan(c, uid) or {}).get("revision")
    for turn in reversed(dialogue._recent()):
        if turn["suppressed"] or turn["created_at"] < data["updatedAt"]:
            break
        if suggestion := turn["answer"].get("semester"):
            if turn["answer"].get("baseRevision") == revision:
                data["suggestion"] = suggestion
            break
    return data


class MaterialDraft(BaseModel):
    lessonId: str = Field(min_length=1, max_length=80)


@router.post("/material")
def prepare_material(body: MaterialDraft) -> dict:
    with store.db() as c:
        uid = store.user_id()
        current = _read(c, uid)
        plan = material_plan.draft(c, uid, body.lessonId, current["plan"])
        return {"plan": plan, "revision": current["revision"]}


class Recommendation(BaseModel):
    goal: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]


@router.post("/recommend")
def recommend_courses(body: Recommendation) -> dict:
    from . import courses, goal_draft, memories

    names = goal_draft.course_names(body.goal)
    scope = goal_draft.course_list(body.goal, names, courses.current())
    for item in scope:
        if not item["chapters"]:
            item["chapters"] = (curriculum.syllabus(item["course"]) or {}).get("chapters", [])
    model = goal_draft.recommend(body.goal, scope, memories.context())
    proposed = model or scope or goal_draft.catalog_match(body.goal)
    if not proposed:
        raise HTTPException(422, "暂时没能选出合适的课。可补充想学的篇目，或手动从目录添加。")
    return {"courses": proposed, "source": "model" if model else "catalog"}


@router.post("/preview")
def preview(body: Plan) -> dict:
    uid = store.user_id()
    with store.db() as c:
        data = _read(c, uid)
        data["plan"] = body.normalize(c, uid)
        _rebuild(c, uid, data, datetime.now())
        return data


@router.put("")
def confirm(body: Save) -> dict:
    uid = store.user_id()
    with store.db(write=True) as c:
        data = _read(c, uid, body.revision)
        data["plan"] = body.plan.normalize(c, uid)
        now = datetime.now()
        _rebuild(c, uid, data, now)
        if not data["sessions"] and data["warnings"]:
            raise HTTPException(400, data["warnings"][0])
        curriculum.select(c, uid, {"major": body.plan.major, "level": body.plan.level})
        return _write(c, uid, data, now)


@router.post("/state")
def change(body: Action) -> dict:
    uid = store.user_id()
    with store.db(write=True) as c:
        data = _read(c, uid, body.revision)
        if not data["plan"]:
            raise HTTPException(409, "学期计划已结束，请刷新。")
        now = datetime.now()
        if body.action == "end":
            data.update(plan=None, paused=False, sessions=[], warnings=[])
            _write(c, uid, data, now)
            schedule._schedule_next(c, uid, schedule.current_plan(c, uid), now)
            return data
        paused = body.action == "pause"
        if data["paused"] == paused:
            return data
        if not paused:
            _rebuild(c, uid, data, now)
        data["paused"] = paused
        return _write(c, uid, data, now)


@router.post("/day/off")
def day_off(body: DayOff) -> dict:
    uid = store.user_id()
    with store.db(write=True) as c:
        data = _read(c, uid, body.revision)
        plan = data["plan"]
        if not plan or data["paused"]:
            raise HTTPException(409, "请先启用计划，再调整休息日。")
        now = datetime.now()
        first = max(now.date(), date.fromisoformat(plan["start"]))
        if not first <= body.date < semester_planner.end_exclusive(plan).date():
            raise HTTPException(400, "请选择计划范围内的今天或将来日期。")
        day = body.date.isoformat()
        if day in plan.get("daysOff", []):
            return data
        plan["daysOff"] = sorted([*plan.get("daysOff", []), day])
        _rebuild(c, uid, data, now)
        return _write(c, uid, data, now)


@router.post("/session/{session_id}/move")
def move(session_id: str, body: Move) -> dict:
    try:
        at = datetime.fromisoformat(body.at)
    except ValueError:
        raise HTTPException(400, "日期或时间无效。")
    uid = store.user_id()
    with store.db(write=True) as c:
        data = _read(c, uid, body.revision)
        now = datetime.now()
        _move(data, _find(data, session_id), at, now)
        _rebuild(c, uid, data, now)
        return _write(c, uid, data, now)


@router.post("/session/{session_id}/open")
def open_session(session_id: str) -> dict:
    from . import memories

    uid = store.user_id()
    with memories.student_lock(), store.db(write=True) as c:
        data = _read(c, uid)
        return _open(c, uid, data, _find(data, session_id))
