from __future__ import annotations

import math
import re
import time
from datetime import date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from . import courses, curriculum, dialogue, llm, practice, preparation, schedule, semester, semester_import, store, tts
from .lesson import PRACTICE, SEGMENTS, build_ask_ops, build_lesson
from . import public_materials

router = APIRouter()
router.include_router(courses.router)
router.include_router(semester.router)
router.include_router(semester_import.router)
Voice = Literal["male", "female"]
LESSON_ID = practice.LESSON


@router.get("/health")
def health() -> dict:
    return {"ok": True, "model": llm.available(), "tts": tts.available()}


def _ago(ts: str | None) -> str:
    if not ts:
        return "还没开始"
    dt = datetime.fromisoformat(ts)
    minutes = int((datetime.now() - dt).total_seconds() // 60)
    if minutes < 1:
        return "刚刚"
    if minutes < 60:
        return f"{minutes} 分钟前"
    if minutes < 60 * 24:
        return f"{minutes // 60} 小时前"
    return f"{minutes // (60 * 24)} 天前"


def _follow_title(follow: dict, title: str) -> str:
    return ("迁移练习" if follow["kind"] == "transfer" else "巩固练习") + " · " + title


def _today(plan: dict | None, upcoming: dict | None, pos: dict, title: str,
           follow: dict | None) -> list[dict]:
    if plan and plan["paused"]:
        return []
    today = date.today().isoformat()
    with store.db() as c:
        if plan and plan.get("semester"):
            return semester.today_tasks(c, store.user_id())
        scheduled = c.execute(
            """SELECT state,lesson_id FROM appointment WHERE user_id=? AND at>=? AND at<?
               AND state<>'superseded' ORDER BY rowid DESC LIMIT 1""",
            (store.user_id(), today, (date.today() + timedelta(days=1)).isoformat()),
        ).fetchone()
    if not scheduled or scheduled["state"] in {"skipped", "missed"}:
        return []
    if scheduled["state"] == "deferred" and not (upcoming and upcoming["at"].startswith(today)):
        return []
    scheduled_id = scheduled["lesson_id"]
    scheduled_course = courses.current(scheduled_id)
    if scheduled_id != courses.current()["id"]:
        other = practice.current(scheduled_id)
        pos = store.get_position(scheduled_id)
        title, follow = other["topicTitle"], other["followUp"]
    extra = follow and follow["submitted"]
    review = pos["done"] and extra and extra["at"][:10] < today
    minutes = plan["minutes"] if plan else 10
    done = (pos["completedAt"] or "")[:10] == today
    if review:
        return [{"id": "review", "title": "复习" + scheduled_course["title"], "minutes": minutes,
                 "done": done, "bucket": "tonight"}]
    task = _follow_title(follow, title) if follow else title + "随堂练习"
    if minutes == 1:
        return [{"id": "practice", "title": task, "minutes": 1,
                 "done": bool(extra), "bucket": "tonight"}]
    exercise = min(3, minutes // 2)
    return [
        {"id": "lesson", "title": "学习" + scheduled_course["title"], "minutes": minutes - exercise,
         "done": pos["done"], "bucket": "tonight"},
        {"id": "practice", "title": task, "minutes": exercise,
         "done": bool(extra), "bucket": "tonight"},
    ]


def _summary(target: dict) -> tuple[dict, dict, dict]:
    if target["id"] == LESSON_ID:
        script, durations = preparation.current_script()
        return build_lesson(tts.preview(SEGMENTS), script=script), durations, practice.current()
    plan, state = courses.snapshot(target["id"])
    segments = (plan or {}).get("segments") or [{"label": "等待备课"}]
    return {**target, **(plan or {}), "segments": segments}, {}, state


@router.get("/overview")
def overview() -> dict:
    active = courses.current()
    lesson, durations, exercises = _summary(active)
    pos = store.get_position(active["id"])
    segments = lesson["segments"]
    index = min(pos["segmentIndex"], len(segments) - 1)
    segment = segments[index]
    duration = durations.get(segment.get("scriptKey"), segment.get("audioMs", 0))
    fraction = min(1, pos["elapsedMs"] / duration) if duration and pos["scriptKey"] == segment.get("scriptKey") else 0
    pct = 100 if pos["done"] else min(99, round((index + fraction) * 100 / len(segments)))
    sub, follow, title = exercises["submitted"], exercises["followUp"], exercises["topicTitle"]
    user = store.current_user()
    with store.db() as c:
        upcoming = schedule.appointment(c, user["id"])
    weekly = store.weekly_activity()
    plan = user["plan"]
    goal = lesson["goal"]
    if plan and plan["lessonId"] == active["id"] and not plan["paused"]:
        goal = plan["goal"]
    target = sum(bool(slot) for slot in plan["days"]) if plan and not plan["paused"] else 0
    recent = []
    if pos["updatedAt"]:
        recent.append({
            "id": active["id"], "title": active["title"], "subtitle": active["course"],
            "status": "done" if pos["done"] else "doing", "progressPct": pct,
            "detail": pos["updatedAt"][:10],
        })
    if sub:
        recent.append({
            "id": sub["id"], "title": title + " · 随堂练习", "subtitle": "已提交",
            "status": "done", "detail": sub["at"][:10],
        })
    if follow and follow["submitted"]:
        extra = follow["submitted"]
        recent.insert(0, {
            "id": extra["id"], "title": _follow_title(follow, title), "subtitle": "已提交",
            "status": "done", "detail": extra["at"][:10],
        })
    return {
        "learner": {"name": user["name"], "stage": active["level"], "major": active["major"], **weekly},
        "current": {
            "lessonId": active["id"], "title": active["title"],
            "author": " · ".join(x for x in (lesson.get("dynasty"), lesson.get("author")) if x),
            "domain": active["course"], "goal": goal, "progressPct": pct,
            "lastSegment": segment["label"] if pos["updatedAt"] else "还没开始",
            "lastSeenLabel": _ago(pos["updatedAt"]),
        },
        "today": _today(plan, upcoming, pos, title, follow),
        "recent": sorted(recent, key=lambda item: item["detail"], reverse=True),
        "stats": {"weekDone": weekly["daysThisWeek"], "weekTarget": target},
        "appointment": upcoming,
    }


@router.get("/lesson/{lesson_id}")
def lesson(lesson_id: str, voice: Voice = "male") -> dict:
    from .progress import study_guide

    data = _base_lesson(voice) if lesson_id == LESSON_ID else courses.lesson(lesson_id, voice)
    data["studyGuide"] = study_guide(lesson_id, data)
    return data


def _base_lesson(voice: Voice) -> dict:
    script, source, exercises = preparation.prepare()
    audio = tts.warm(script, voice=voice)
    preparation.remember_durations(script, audio)
    data = build_lesson(
        {sid: (clip["audioUrl"], clip["audioMs"]) for sid, clip in audio.items()},
        {sid: clip["speechMarks"] for sid, clip in audio.items()},
        script=script,
    )
    for segment in data["segments"]:
        segment["speechMarksUrl"] = audio[segment["id"]].get("speechMarksUrl")
    data["localVoice"] = any(clip.get("localVoice") for clip in audio.values())
    data["preparation"] = source
    data["materials"] = courses.materials(LESSON_ID)
    data["position"] = store.get_position(LESSON_ID)
    data.update(exercises)
    return data


class PositionBody(BaseModel):
    round: int = Field(default=1, ge=1)
    segmentIndex: int = Field(ge=0, lt=len(SEGMENTS))
    segmentId: str
    scriptKey: str = Field(default="", pattern=r"^(?:[0-9a-fA-F]{16})?$")
    elapsedMs: int = Field(default=0, ge=0, le=3_600_000)
    done: bool = False
    updatedMs: int | None = Field(default=None, gt=0)


@router.post("/lesson/{lesson_id}/position")
def save_position(lesson_id: str, body: PositionBody) -> dict:
    segments = SEGMENTS
    if lesson_id != LESSON_ID:
        from .course_teaching import script

        plan, state = courses.snapshot(lesson_id)
        if body.round != state["round"]:
            return {"ok": True, "position": store.get_position(lesson_id)}
        if not plan:
            raise HTTPException(409, "请先开始上课。")
        segments = script(plan)
    if body.segmentIndex >= len(segments) or body.segmentId != segments[body.segmentIndex]["id"]:
        raise HTTPException(400, "请核对课堂段落。")
    if lesson_id != LESSON_ID and body.scriptKey != segments[body.segmentIndex]["scriptKey"]:
        raise HTTPException(409, "讲稿已更新，请重新进入课堂。")
    if body.done and body.segmentIndex != len(segments) - 1:
        raise HTTPException(400, "尚未到最后一段。")
    if body.updatedMs and body.updatedMs > time.time_ns() // 1_000_000 + 300_000:
        raise HTTPException(400, "请检查设备时间。")
    store.save_position(lesson_id, body.segmentIndex, body.segmentId, body.elapsedMs, body.done,
                        body.updatedMs, body.scriptKey, body.round)
    return {"ok": True, "position": store.get_position(lesson_id)}


class AskBody(BaseModel):
    lessonId: str
    segmentId: str
    scriptKey: str = Field(default="", pattern=r"^(?:[0-9a-f]{16})?$")
    question: str = Field(max_length=600)
    requestId: str | None = Field(default=None, max_length=96)
    voice: Voice = "male"
    streamAudio: bool = False


@router.post("/ask")
def ask(body: AskBody, response: Response) -> dict:
    question = body.question.strip()
    if not question:
        raise HTTPException(400, "问题不能为空")
    segments = SEGMENTS
    if body.lessonId != LESSON_ID:
        from .course_teaching import script

        plan, _ = courses.snapshot(body.lessonId)
        segments = script(plan) if plan else []
    segment = next((s for s in segments if s["id"] == body.segmentId), None)
    if not segment:
        raise HTTPException(404, "没有这一段课程。")
    with tts.preconnect(body.streamAudio) as pending:
        start = time.perf_counter()
        result = dialogue.ask(question, segment["label"], body.requestId, body.scriptKey, body.lessonId)
        answer = result["reply"]
        ready = time.perf_counter()
        audio = tts.audio_info(answer, body.voice, pending)
        response.headers["Server-Timing"] = (
            f"dialogue;dur={(ready - start)*1000:.1f}, speech;dur={(time.perf_counter() - ready)*1000:.1f}"
        )
    elements, ops = build_ask_ops(question, answer, segment["id"])
    return {
        "question": question, "answer": answer, **audio, "ops": ops,
        "boardAfter": elements, "resumeSegmentId": segment["id"],
        "citations": result["citations"], "source": result["source"], "actionId": result["actionId"],
    }


class SubmitBody(BaseModel):
    lessonId: str
    practiceId: str
    optionId: str = ""
    answer: str = Field(default="", max_length=600)
    usedHint: bool = False


@router.post("/practice/submit")
def submit(body: SubmitBody) -> dict:
    return practice.submit(body.practiceId, body.optionId, body.usedHint, body.answer, body.lessonId)


class PracticeBody(BaseModel):
    lessonId: str = LESSON_ID
    practiceId: str = Field(min_length=1, max_length=100)


@router.post("/practice/hint")
def reveal_hint(body: PracticeBody) -> dict:
    return practice.hint(body.practiceId, body.lessonId)


@router.post("/lesson/{lesson_id}/review")
def review(lesson_id: str, body: PracticeBody) -> dict:
    return practice.review(body.practiceId, lesson_id)


@router.get("/learn")
def learn() -> dict:
    active = courses.current()
    lesson_id = active["id"]
    pos = store.get_position(lesson_id)
    if lesson_id == LESSON_ID:
        exercises = practice.current()
        segments = SEGMENTS
    else:
        plan, exercises = courses.snapshot(lesson_id)
        segments = (plan or {}).get("segments") or [{"label": "等待备课"}]
    sub, follow, title = exercises["submitted"], exercises["followUp"], exercises["topicTitle"]
    history = store.answer_history(lesson_id)
    with store.db() as c:
        upcoming = schedule.appointment(c, store.user_id())
    extra = follow and follow["submitted"]
    records = [{
        "id": answer["id"], "lessonId": lesson_id, "title": answer["title"],
        "subtitle": "已提交 · " + ("使用提示" if answer["usedHint"] else "独立作答"),
        "status": "done", "when": answer["at"], "action": "复习",
    } for answer in history]
    if pos["updatedAt"]:
        records.append({
            "id": "lesson", "lessonId": lesson_id, "title": active["title"], "subtitle": active["course"],
            "status": "done" if pos["done"] else "doing", "when": pos["updatedAt"],
            "action": "复习" if pos["done"] else "继续学习",
        })
    review_note = _follow_title(follow, title) if follow else "完成随堂练习后，按作答情况复习。"
    return {
        "lessonId": lesson_id, "title": active["title"], "practiceId": exercises["practice"]["id"],
        "topicTitle": title, "history": history, "feedback": exercises["feedback"],
        "path": [
            {"id": "lesson", "title": "精读" if lesson_id == LESSON_ID else "讲解",
             "state": "done" if pos["done"] else "active",
             "note": " · ".join(dict.fromkeys([active["title"], active["course"]]))},
            {"id": "practice", "title": "练习",
             "state": "done" if sub else ("active" if pos["done"] else "todo"),
             "note": title + "随堂练习"},
            {"id": "review", "title": "复习", "state": "done" if extra else ("active" if sub else "todo"),
             "note": review_note},
        ],
        "records": sorted(records, key=lambda item: item["when"], reverse=True),
        "schedule": [{"id": upcoming["id"], "title": upcoming["label"], "when": upcoming["at"]}]
                    if upcoming else [],
        "review": [{"id": "review", "title": review_note, "subtitle": active["title"] + " · " + active["course"]}]
                  if sub else [],
        "submission": sub, "followUp": follow, "evidence": store.evidence_summary(),
        "position": {**pos, "totalSegments": len(segments),
                     "segmentLabel": segments[min(pos["segmentIndex"], len(segments)-1)]["label"]},
    }


# ---------- 资源库 ----------


def _can_read_feedback() -> bool:
    return store.has_submitted(LESSON_ID, PRACTICE["id"]) is not None


@router.get("/resources")
def resources(q: str = "", lessonId: str = "") -> dict:
    items = courses.materials(lessonId)
    if q.strip():
        ql = q.strip().lower()
        items = [i for i in items if ql in (i["title"] + i["meta"] + i["kind"] + i["source"]).lower()]
    return {"items": items, "total": len(items)}


@router.get("/resources/{rid}")
def resource(rid: str) -> dict:
    if rid.startswith("mat-"):
        return courses.detail(rid)
    items = public_materials.published(rid=rid)
    if not items:
        raise HTTPException(404, "没有这份资料，可能已下架。")
    chunks = public_materials.chunks(items[0])
    if rid == "r-lianxi" and not _can_read_feedback():
        chunks = [ch for ch in chunks if ch["ord"] == 1]
    return {**public_materials.metadata(items[0]), "chunks": chunks}


def _grams(text: str) -> set[str]:
    t = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", text)
    if len(t) < 2:
        return {t} if t else set()
    return {t[i : i + 2] for i in range(len(t) - 1)}


def search_chunks(q: str, lesson_id: str = "") -> list[dict]:
    qg = _grams(q)
    plain = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", q)
    if not qg and not plain:
        return []
    rows = [{**chunk, "title": item["title"], "rid": item["id"]}
            for item in public_materials.published(lesson_id) for chunk in public_materials.chunks(item)]
    if lesson_id != LESSON_ID:
        rows.extend(courses.searchable(lesson_id))
    hits = []
    feedback = _can_read_feedback()
    for r in rows:
        if r["rid"] == "r-lianxi" and r["ord"] > 1 and not feedback:
            continue
        text = r["text"]
        if len(plain) == 1:
            # 单字查询（「绿」「过」这种）按子串算，bigram 里没有单字
            score = 1.0 if plain in text else 0.0
            if score == 0:
                continue
        else:
            tg = _grams(text)
            if not tg:
                continue
            overlap = len(qg & tg)
            if overlap == 0:
                continue
            score = overlap / (len(qg) ** 0.5) / math.log(2 + len(text) / 120)
        # 摘要：取命中词附近的一段，而不是整段丢过去
        anchor = min([text.find(g) for g in (qg | {plain}) if g and g in text] or [0])
        start = max(0, anchor - 24)
        snippet = ("…" if start > 0 else "") + text[start : start + 92] + ("…" if len(text) > start + 92 else "")
        hits.append(
            {
                "resourceId": r["rid"],
                "chunkId": r["id"],
                "title": r["title"],
                "ord": r["ord"],
                "text": text,
                "snippet": snippet,
                "score": round(score, 4),
            }
        )
    hits.sort(key=lambda h: -h["score"])
    return hits[:8]


@router.get("/search")
def search(q: str = "", lessonId: str = "") -> dict:
    return {"hits": search_chunks(q, lessonId)}


class PlanBody(BaseModel):
    lessonId: str = ""
    goal: str = Field(max_length=180)
    minutes: int = Field(ge=1, le=180)
    days: list[str | None] = Field(min_length=7, max_length=7)
    paused: bool = False
    revision: int = Field(default=0, ge=0)


@router.get("/plan")
def plan() -> dict:
    with store.db() as c:
        return schedule.plans(c, store.user_id())


@router.put("/plan")
def confirm_plan(body: PlanBody) -> dict:
    body.goal = body.goal.strip()
    if not body.goal:
        raise HTTPException(400, "请写下学习目标。")
    if not any(body.days):
        raise HTTPException(400, "请至少选择一个学习日。")
    for slot in body.days:
        if slot is not None and not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", slot):
            raise HTTPException(400, "请使用 24 小时制时间，如 20:00。")
    from . import memories

    uid = store.user_id()
    with memories.student_lock(), store.db(write=True) as c:
        active = curriculum.target(c, uid, body.lessonId or None)
        previous = schedule.current_plan(c, uid)
        if not previous or previous["goal"] != body.goal:
            books = curriculum.BOOK.findall(body.goal)
            if len(books) == 1 and books[0] != active["title"] and not active.get("uploaded"):
                active = curriculum.select(c, uid, {"title": books[0], "goal": body.goal,
                                                    "is_work": books[0] not in curriculum.course_names()})
            elif not body.lessonId:
                choice = curriculum.request_from("学习" + body.goal, active)
                if choice.get("title"):
                    active = curriculum.select(c, uid, {**choice, "goal": body.goal})
        return schedule.save_plan(c, uid, {**body.model_dump(), "lessonId": active["id"]})


@router.get("/appointment")
def get_appointment() -> dict:
    with store.db() as c:
        return schedule.appointment(c, store.user_id()) or {"at": "", "label": "", "state": "none"}


class AppointmentBody(BaseModel):
    at: str = ""
    minutesFromNow: int | None = Field(default=None, ge=0, le=525600)


@router.post("/appointment")
def set_appointment(body: AppointmentBody) -> dict:
    now = datetime.now()
    if body.minutesFromNow is not None:
        at = now + timedelta(minutes=body.minutesFromNow)
    else:
        try:
            at = datetime.fromisoformat(body.at.strip())
            if at.tzinfo:
                at = at.astimezone().replace(tzinfo=None)
        except (ValueError, OverflowError):
            raise HTTPException(400, "时间格式不正确。")
        if at < now - timedelta(minutes=1):
            raise HTTPException(400, "请选择以后的时间。")
    with store.db(write=True) as c:
        schedule.reschedule(c, store.user_id(), at)
        if at <= now:
            schedule.process_due(c, now)
    return {"ok": True, "at": at.isoformat(timespec="seconds")}


@router.get("/invites")
def invites() -> dict:
    with store.db() as c:
        return {"items": schedule.list_invites(c, store.user_id())}


class RespondBody(BaseModel):
    action: Literal["accepted", "deferred", "skipped"]


@router.post("/invites/{invite_id}/respond")
def respond(invite_id: str, body: RespondBody) -> dict:
    with store.db(write=True) as c:
        inv = schedule.respond(c, store.user_id(), invite_id, body.action)
    return {"ok": True, "invite": inv}
