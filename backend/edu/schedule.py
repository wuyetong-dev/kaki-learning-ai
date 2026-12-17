"""每位学生保留一条近期安排，改约、暂停和邀约回执在同一事务内推进。"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from uuid import uuid4

from fastapi import HTTPException

from . import curriculum, semester

SCHEMA = """
CREATE TABLE IF NOT EXISTS plan_revision (
  user_id    TEXT NOT NULL REFERENCES student(id),
  revision   INTEGER NOT NULL,
  goal       TEXT NOT NULL,
  minutes    INTEGER NOT NULL,
  days       TEXT NOT NULL,
  paused     INTEGER NOT NULL,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (user_id, revision)
);
CREATE TABLE IF NOT EXISTS appointment (
  id         TEXT PRIMARY KEY,
  user_id    TEXT NOT NULL REFERENCES student(id),
  at         TEXT NOT NULL,
  state      TEXT NOT NULL DEFAULT 'planned',
  created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS one_upcoming ON appointment(user_id) WHERE state='planned';
CREATE INDEX IF NOT EXISTS pending_time ON appointment(at) WHERE state='planned';

CREATE TABLE IF NOT EXISTS invite (
  id             TEXT PRIMARY KEY,
  user_id        TEXT NOT NULL REFERENCES student(id),
  appointment_id TEXT UNIQUE NOT NULL REFERENCES appointment(id),
  at             TEXT NOT NULL,
  title          TEXT NOT NULL,
  message        TEXT NOT NULL,
  state          TEXT NOT NULL DEFAULT 'pending',
  created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS invites_by_user ON invite(user_id, created_at);
"""


def appointment(c: sqlite3.Connection, uid: str) -> dict | None:
    row = c.execute(
        "SELECT id,at,state,lesson_id AS lessonId FROM appointment WHERE user_id=? AND state='planned'", (uid,)
    ).fetchone()
    return {**row, "label": curriculum.label(c, uid, row["lessonId"])} if row else None


def _plan(row: sqlite3.Row, upcoming: dict | None = None) -> dict:
    return {
        "lessonId": row["lesson_id"], "revision": row["revision"], "goal": row["goal"], "minutes": row["minutes"],
        "days": json.loads(row["days"]), "paused": bool(row["paused"]),
        "updatedAt": row["updated_at"], "nextAt": upcoming["at"] if upcoming else None,
    }


def current_plan(c: sqlite3.Connection, uid: str) -> dict | None:
    if active := semester.projection(c, uid):
        return active
    row = c.execute(
        "SELECT * FROM plan_revision WHERE user_id=? ORDER BY revision DESC LIMIT 1", (uid,)
    ).fetchone()
    return _plan(row, appointment(c, uid)) if row else None


def plans(c: sqlite3.Connection, uid: str) -> dict:
    rows = c.execute(
        "SELECT * FROM plan_revision WHERE user_id=? ORDER BY revision DESC", (uid,)
    ).fetchall()
    if active := semester.projection(c, uid):
        return {"plan": active, "history": [_plan(row) for row in rows]}
    return {"plan": _plan(rows[0], appointment(c, uid)) if rows else None,
            "history": [_plan(row) for row in rows[1:]]}


def _new_appointment(c: sqlite3.Connection, uid: str, at: datetime, now: datetime, lesson_id: str,
                     *, semester_session: str | None = None) -> None:
    c.execute(
        "INSERT INTO appointment(id,user_id,at,created_at,lesson_id,semester_session) VALUES(?,?,?,?,?,?)",
        (uuid4().hex, uid, at.isoformat(timespec="seconds"), now.isoformat(timespec="seconds"), lesson_id, semester_session),
    )


def _schedule_next(c: sqlite3.Connection, uid: str, plan: dict | None, now: datetime,
                   *, after_today: bool = False) -> None:
    if not plan or plan["paused"]:
        return
    for offset in range(1 if after_today else 0, 8):
        day = now + timedelta(days=offset)
        slot = plan["days"][day.weekday()]
        if slot:
            hour, minute = map(int, slot.split(":"))
            at = day.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if at >= now.replace(second=0, microsecond=0):
                _new_appointment(c, uid, at, now, plan["lessonId"])
                return


def supersede(c: sqlite3.Connection, uid: str) -> None:
    c.execute("UPDATE appointment SET state='superseded' WHERE user_id=? AND state='planned'", (uid,))
    c.execute("UPDATE invite SET state='superseded' WHERE user_id=? AND state='pending'", (uid,))


def save_plan(c: sqlite3.Connection, uid: str, data: dict) -> dict:
    old = current_plan(c, uid)
    if old and old.get("semester"):
        raise HTTPException(409, "请在学期计划中编辑课程，结束学期后可恢复单课计划。")
    data = dict(data)
    if not data.get("lessonId"):
        data["lessonId"] = old["lessonId"] if old else curriculum.profile(c, uid)["lesson_id"]
    curriculum.label(c, uid, data["lessonId"])
    revision = old["revision"] if old else 0
    if old and all(old[k] == data[k] for k in ("goal", "minutes", "days", "paused", "lessonId")):
        return plans(c, uid)
    if data["revision"] != revision:
        raise HTTPException(409, "计划已在别处更新，请刷新后再修改。")
    now = datetime.now()
    c.execute(
        """INSERT INTO plan_revision(user_id,revision,goal,minutes,days,paused,updated_at,lesson_id)
           VALUES(?,?,?,?,?,?,?,?)""",
        (uid, revision + 1, data["goal"], data["minutes"], json.dumps(data["days"]),
         data["paused"], now.isoformat(timespec="seconds"), data["lessonId"]),
    )
    supersede(c, uid)
    _schedule_next(c, uid, data, now)
    return plans(c, uid)


def reschedule(c: sqlite3.Connection, uid: str, at: datetime) -> None:
    now = datetime.now()
    plan = current_plan(c, uid)
    if plan and plan.get("semester"):
        raise HTTPException(409, "请到学期计划里选择要改约的课。")
    if plan and plan["paused"]:
        raise HTTPException(409, "学习计划暂停中，请先恢复计划。")
    current = appointment(c, uid)
    if current and current["at"] == at.isoformat(timespec="seconds"):
        return
    supersede(c, uid)
    _new_appointment(c, uid, at, now, plan["lessonId"] if plan else curriculum.profile(c, uid)["lesson_id"])


def record_attendance(c: sqlite3.Connection, uid: str, timestamp_ms: int, lesson_id: str = curriculum.BASE) -> None:
    """从课程入口直接赴约也算到场，防止已在课堂时重复邀请或标为缺席。"""
    current = appointment(c, uid)
    if not current or current["lessonId"] != lesson_id:
        return
    start = datetime.fromisoformat(current["at"])
    event_time = datetime.fromtimestamp(timestamp_ms / 1000)
    if not start <= event_time < start + timedelta(minutes=90):
        return
    c.execute("UPDATE appointment SET state='attended' WHERE id=?", (current["id"],))
    c.execute(
        "UPDATE invite SET state='accepted' WHERE appointment_id=? AND state='pending'",
        (current["id"],),
    )
    _schedule_next(c, uid, current_plan(c, uid), datetime.now(), after_today=True)


def process_due(c: sqlite3.Connection, now: datetime) -> None:
    """由服务端定时唤醒。失约只标记未响应，下一次按原计划安排。"""
    stamp = now.isoformat(timespec="seconds")
    due = c.execute(
        "SELECT * FROM appointment WHERE at <= ? AND state='planned'", (stamp,)
    ).fetchall()
    for apt in due:
        uid = apt["user_id"]
        if apt["semester_session"] and semester.expire(c, uid, apt, now):
            continue
        plan = current_plan(c, uid)
        at = datetime.fromisoformat(apt["at"])
        if not apt["semester_session"] and now >= at + timedelta(minutes=90):
            c.execute("UPDATE appointment SET state='missed' WHERE id=?", (apt["id"],))
            c.execute(
                "UPDATE invite SET state='missed' WHERE appointment_id=? AND state='pending'", (apt["id"],)
            )
            _schedule_next(c, uid, plan, now)
            continue
        if c.execute("SELECT 1 FROM invite WHERE appointment_id=?", (apt["id"],)).fetchone():
            continue
        duration = f"预留了 {plan['minutes']} 分钟。" if plan else ""
        title = curriculum.label(c, uid, apt["lesson_id"])
        message = f"到了约好的时间。{duration}今天一起学习{title}。"
        c.execute(
            """INSERT INTO invite(id,user_id,appointment_id,at,title,message,created_at)
               VALUES (?,?,?,?,?,?,?)""",
            (uuid4().hex, uid, apt["id"], apt["at"], title, message, stamp),
        )


def list_invites(c: sqlite3.Connection, uid: str) -> list[dict]:
    rows = c.execute(
        """SELECT i.id,i.at,i.title,i.message,i.state,a.lesson_id AS lessonId,a.semester_session IS NOT NULL AS semester
           FROM invite i JOIN appointment a ON a.id=i.appointment_id WHERE i.user_id=?
           ORDER BY i.created_at DESC,i.rowid DESC LIMIT 20""", (uid,)
    ).fetchall()
    return [{**row, "semester": bool(row["semester"])} for row in rows]


def respond(c: sqlite3.Connection, uid: str, invite_id: str, action: str) -> dict:
    row = c.execute(
        """SELECT i.*, a.lesson_id, a.semester_session FROM invite i JOIN appointment a ON i.appointment_id=a.id
           WHERE i.user_id=? AND i.id=?""", (uid, invite_id)
    ).fetchone()
    if not row:
        raise HTTPException(404, "没有这条邀请。")
    if row["state"] != "pending" and row["state"] != action:
        raise HTTPException(409, "这条邀请已经处理过了。")
    if row["state"] == "pending":
        c.execute("UPDATE invite SET state=? WHERE id=?", (action, invite_id))
        if row["semester_session"]:
            semester.respond(c, uid, row, action)
        else:
            c.execute("UPDATE appointment SET state=? WHERE id=?", (action, row["appointment_id"]))
            now = datetime.now()
            if action == "deferred":
                _new_appointment(c, uid, now + timedelta(minutes=30), now, row["lesson_id"])
            else:
                if action == "accepted":
                    curriculum.select(c, uid, {"id": row["lesson_id"]})
                _schedule_next(c, uid, current_plan(c, uid), now, after_today=True)
    return {"lessonId": row["lesson_id"], "id": invite_id, "at": row["at"], "title": row["title"],
            "message": row["message"], "state": action, "semester": bool(row["semester_session"])}
