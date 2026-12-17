"""按学生、篇目和复习轮次保存课程。网络检索、模型和语音不占数据库写锁。"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path
from threading import Lock
from uuid import uuid4

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from . import course_files, curriculum, memories, practice, public_materials, store, tts
from .lesson import build_lesson

router = APIRouter(prefix="/courses")
_preparing = [Lock() for _ in range(128)]


class Selection(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    id: str = Field(default="", max_length=80)
    title: str = Field(default="", max_length=100)
    course: str = Field(default="", max_length=70)
    major: str = Field(default="", max_length=60)
    level: str = Field(default="", max_length=30)
    goal: str = Field(default="", max_length=180)


def current(lesson_id: str | None = None) -> dict:
    with store.db() as c:
        return curriculum.target(c, store.user_id(), lesson_id)


@router.get("")
def courses() -> dict:
    uid = store.user_id()
    with store.db() as c:
        c.execute("BEGIN")
        profile = curriculum.profile(c, uid)
        rows = c.execute("SELECT id FROM study_course WHERE user_id=? ORDER BY rowid DESC", (uid,))
        items = [curriculum.target(c, uid, row["id"]) for row in rows]
        items.append(curriculum.target(c, uid, curriculum.BASE))
        catalog = curriculum.catalog(c)
    return {"currentId": profile["lesson_id"], "major": profile["major"], "level": profile["level"],
            "items": items, "catalog": catalog}


@router.post("/select")
def select(body: Selection) -> dict:
    data = body.model_dump(exclude_unset=True)
    if not (body.id or body.title or body.course or "major" in data or "level" in data):
        raise HTTPException(400, "请填写想学的课程或篇目。")
    if body.course and not body.title:
        data["title"] = body.course
    with memories.student_lock(), store.db(write=True) as c:
        return curriculum.select(c, store.user_id(), data)


def _put_material(c: sqlite3.Connection, lesson_id: str, item: dict, origin: str, *, uid: str | None = None) -> None:
    uid = uid or store.user_id()
    url = item.get("url", "")
    if url and not url.startswith("https://"):
        return
    key = hashlib.sha256(json.dumps([uid, lesson_id, origin, url, item["title"]]).encode()).hexdigest()[:28]
    c.execute(
        """INSERT INTO study_material(id,user_id,lesson_id,title,kind,source,url,body,origin)
           VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET body=excluded.body,source=excluded.source""",
        ("mat-" + key, uid, lesson_id, item["title"], item["kind"], item["source"], url,
         item.get("text", ""), origin),
    )


@router.post("/upload")
def upload(file: UploadFile = File(...), title: str = Form("", max_length=100),
           course: str = Form("", max_length=70), major: str = Form("", max_length=60),
           level: str = Form("", max_length=30), goal: str = Form("", max_length=180)) -> dict:
    name = Path((file.filename or "").replace("\\", "/")).name
    data = file.file.read(course_files.FILE_LIMIT + 1)
    text = course_files.extract(data, name)
    image = Path(name).suffix.lower() in {".png", ".jpg", ".jpeg"}
    item = {"title": name[:140], "kind": "文件", "text": text,
            "source": "学生上传 · 文字识别" if image else "学生上传"}
    title = (title.strip() or Path(name).stem[:100]).strip("《》").strip()
    if not title:
        raise HTTPException(400, "请写下这份材料的课程标题。")
    choice = {"title": title, "course": course.strip() or "自选材料",
              "goal": goal.strip() or f"结合上传的材料学习{title}，理解重点并练习。"}
    if major.strip():
        choice["major"] = major
    if level.strip():
        choice["level"] = level
    key = hashlib.sha256(data)
    if goal.strip():
        # 一本教材可以按不同章节分别开课，同一选段重试时仍复用原进度。
        key.update(b"\x00" + goal.strip().encode())
    with memories.student_lock(), store.db(write=True) as c:
        selected = curriculum.select(c, store.user_id(), choice, upload_key=key.hexdigest())
        _put_material(c, selected["id"], item, "upload")
    return selected


def _chunks(row: sqlite3.Row | dict) -> list[dict]:
    body = row["body"].strip() or f"{row['title']} · {row['source']}"
    parts = []
    for paragraph in body.splitlines():
        paragraph = paragraph.strip()
        for at in range(0, len(paragraph), 450):
            part = paragraph[at:at+450]
            if parts and len(parts[-1]) + len(part) < 420:
                parts[-1] += "\n" + part
            else:
                parts.append(part)
    return [{"id": f"{row['id']}-{i}", "ord": i, "text": text} for i, text in enumerate(parts, 1)]


def _item(row: sqlite3.Row) -> dict:
    rights = {"upload": "仅自己的课程可见", "lecture": "根据本次课堂整理", "online": "详见原站"}
    return {"id": row["id"], "lessonId": row["lesson_id"], "title": row["title"], "category": row["category"],
            "kind": row["kind"], "url": row["url"], "source": row["source"],
            "meta": row["category"] + " · " + row["source"], "license": rights[row["origin"]]}


def _rows(lesson_id: str = "", rid: str = "") -> list[sqlite3.Row]:
    with store.db() as c:
        return c.execute(
            """SELECT m.*,sc.title AS category FROM study_material m
               JOIN study_course sc ON m.lesson_id=sc.id AND m.user_id=sc.user_id
               WHERE m.user_id=? AND (?='' OR m.lesson_id=?) AND (?='' OR m.id=?)
               ORDER BY m.rowid DESC""", (store.user_id(), lesson_id, lesson_id, rid, rid)
        ).fetchall()


def materials(lesson_id: str = "") -> list[dict]:
    shared = [public_materials.metadata(item) for item in public_materials.published(lesson_id)]
    return [_item(row) for row in _rows(lesson_id)] + shared


def detail(rid: str) -> dict:
    rows = _rows(rid=rid)
    if not rows:
        raise HTTPException(404, "没有这份资料。")
    return {**_item(rows[0]), "chunks": _chunks(rows[0])}


def searchable(lesson_id: str = ""):
    for row in _rows(lesson_id):
        if row["kind"] == "检索入口":
            continue
        for chunk in _chunks(row):
            yield {**chunk, "rid": row["id"], "title": row["title"]}


def _sources(target: dict) -> list[dict]:
    from . import course_sources

    lesson_id = target["id"]
    rows = _rows(lesson_id)
    saved = [{"title": row["title"], "kind": row["kind"], "source": row["source"],
              "url": row["url"], "text": row["body"]} for row in rows if row["origin"] != "lecture"]
    # 文件名、学生原文、专业和个性化目标不进入公共搜索。
    if target.get("uploaded"):
        return saved
    shared = public_materials.teaching_sources(lesson_id)
    if any(item["source"] == "原文" for item in shared):
        return shared
    if (shared and not target.get("is_work")) or any(
            item["kind"] in {"文件", "阅读材料", "讲义"} and item.get("text") for item in saved):
        return shared + saved
    if not all(re.fullmatch(r"[\w ·•—（）()《》、：:，,。？?！!「」“”‘’\-]{1,80}", v)
               and not re.search(r"\d{7}", v) for v in (target["title"], target["course"])):
        return shared
    results = course_sources.find_sources(target["title"], target["course"])
    with store.db(write=True) as c:
        for item in results:
            _put_material(c, lesson_id, item, "online")
    return results + shared


def snapshot(lesson_id: str) -> tuple[dict | None, dict]:
    with store.db() as c:
        c.execute("BEGIN")
        active = practice._current(c, lesson_id)
        return (active.exercise or {}).get("plan"), practice._snapshot(c, active)


def _inputs(lesson_id: str) -> tuple[dict, list, str, str]:
    from .dialogue import teaching_rules

    target = current(lesson_id)
    saved = memories.context()
    rules = teaching_rules().text
    plan = store.current_plan()
    if plan and plan.get("semester"):
        from . import semester
        if session := semester.lesson_context(lesson_id):
            target.update(session)
    elif plan and plan["lessonId"] == lesson_id and not plan["paused"]:
        target.update(goal=plan["goal"], minutes=plan["minutes"])
    if not target.get("uploaded"):
        versions = [(item["id"], item["revision"]) for item in public_materials.teaching_sources(lesson_id)]
        if versions:
            target["publishedVersions"] = versions
    fingerprint = json.dumps([{k: v for k, v in target.items() if k != "prepared"}, saved, rules], sort_keys=True)
    return target, saved, rules, hashlib.sha256(fingerprint.encode()).hexdigest()


def _previous(lesson_id: str, number: int) -> dict | None:
    if number <= 1:
        return None
    with store.db() as c:
        previous = c.execute(
            "SELECT exercise FROM practice_round WHERE user_id=? AND lesson_id=? AND number=?",
            (store.user_id(), lesson_id, number - 1),
        ).fetchone()
    if previous and previous["exercise"]:
        return json.loads(previous["exercise"])["plan"]
    return None


def prepare(lesson_id: str) -> tuple[dict, dict]:
    from . import course_teaching

    uid = store.user_id()
    # 主页预备、刷新及两种声线可以同时到达。网络等待只会挡住同课的重复备课。
    with _preparing[hash((uid, lesson_id)) % len(_preparing)]:
        for _ in range(2):
            with memories.student_lock():
                target, saved, rules, signature = _inputs(lesson_id)
                with store.db() as c:
                    active = practice._current(c, lesson_id)
                    state = practice._snapshot(c, active)
                if active.exercise and (
                    state["submitted"] or state["practice"].get("hintUsed")
                    or store.get_position(lesson_id)["done"] or active.exercise["signature"] == signature
                ):
                    return active.exercise["plan"], state
            sources = _sources(target)
            previous = _previous(lesson_id, active.number)
            if previous:
                previous["feedback"] = next((item["text"] for item in saved if item.get("topic") == lesson_id), "")
            try:
                plan = course_teaching.prepare(target, sources, saved, rules, previous)
            except HTTPException as error:
                # 已找到课文但引文校验失败时，换用同一版本的正文重备一次。
                originals = [s for s in sources if s.get("text") and (
                    s.get("source") in {"维基文库", "原文"} or s.get("source", "").startswith("学生上传"))]
                if error.status_code == 422 and originals:
                    sources = originals
                elif error.status_code != 503:
                    raise
                plan = course_teaching.prepare(target, sources, saved, rules, previous)
            exercise = {"title": target["title"], "plan": plan, "first": plan["practice"], "signature": signature}
            with memories.student_lock():
                if _inputs(lesson_id)[-1] != signature:
                    continue
                with store.db(write=True) as c:
                    if active != practice._current(c, lesson_id):
                        continue
                    assigned = practice._assign(c, active.number, lesson_id, exercise, lesson_id)
                    notes = "\n\n".join(s["label"] + "\n" + s["narration"] for s in plan["segments"][:-1])
                    _put_material(c, lesson_id, {"title": target["title"] + " · 课堂讲义", "source": "老师根据本次讲稿整理",
                                                  "kind": "讲义", "text": notes}, "lecture")
                    return plan, practice._snapshot(c, assigned)
    raise HTTPException(409, "学习目标刚刚发生了变化，请重新进入课堂。")


@router.post("/{lesson_id}/prepare")
def prepare_course(lesson_id: str) -> dict:
    if lesson_id != curriculum.BASE:
        prepare(lesson_id)
    return current(lesson_id)


def narrations() -> list[str]:
    with store.db() as c:
        rows = c.execute(
            """SELECT exercise FROM practice_round p WHERE user_id=? AND lesson_id<>? AND exercise IS NOT NULL
               AND number=(SELECT MAX(number) FROM practice_round WHERE user_id=p.user_id AND lesson_id=p.lesson_id)""",
            (store.user_id(), curriculum.BASE),
        )
        return [s["narration"] for row in rows for s in json.loads(row["exercise"])["plan"]["segments"]]


def lesson(lesson_id: str, voice: str) -> dict:
    from . import course_teaching

    plan, state = prepare(lesson_id)
    script = course_teaching.script(plan)
    tracks = tts.warm(script, voice=voice)
    data = build_lesson(
        {sid: (clip["audioUrl"], clip["audioMs"]) for sid, clip in tracks.items()},
        {sid: clip["speechMarks"] for sid, clip in tracks.items()}, script=script,
    )
    data["localVoice"] = any(clip.get("localVoice") for clip in tracks.values())
    for segment in data["segments"]:
        segment["speechMarksUrl"] = tracks[segment["id"]].get("speechMarksUrl")
    target = current(lesson_id)
    return {**data, **state, "id": lesson_id, "title": target["title"], "author": plan.get("author") or target["course"],
            "dynasty": plan.get("dynasty") or "", "goal": plan["goal"], "preparation": plan.get("source", "model"),
            "position": store.get_position(lesson_id), "materials": materials(lesson_id),
            "sourceNote": plan.get("basis", "")}
