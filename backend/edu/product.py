"""产品统计的采集、管理会话和改进记录。学生接口只接收约定的枚举和计时。"""
from __future__ import annotations

import hashlib
import secrets
import sqlite3
import time
from datetime import date, datetime, timedelta
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from . import store

SCHEMA = """
CREATE TABLE IF NOT EXISTS product_collection (
    id INTEGER PRIMARY KEY CHECK(id=1), started TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS product_visitor (
    user_id TEXT PRIMARY KEY REFERENCES student(id) ON DELETE CASCADE,
    first_day TEXT NOT NULL, device INTEGER NOT NULL, source INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS product_event (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES product_visitor(user_id) ON DELETE CASCADE,
    visit_id TEXT NOT NULL, action_id TEXT NOT NULL, kind TEXT NOT NULL,
    day TEXT NOT NULL, hour INTEGER NOT NULL, elapsed_ms INTEGER,
    device INTEGER NOT NULL, source INTEGER NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS product_event_day ON product_event(day);
CREATE INDEX IF NOT EXISTS product_event_user ON product_event(user_id, visit_id);
CREATE TABLE IF NOT EXISTS product_access (
    digest TEXT PRIMARY KEY, purpose TEXT NOT NULL, expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS product_issue (
    id TEXT PRIMARY KEY, revision INTEGER NOT NULL, status INTEGER NOT NULL,
    device INTEGER NOT NULL, source INTEGER NOT NULL, changed_at TEXT,
    note TEXT NOT NULL, updated_at TEXT NOT NULL
);
"""
DEVICE = ("phone", "desktop", "tablet")
SOURCE = ("direct", "search", "share", "campus", "other")
COOKIE = "kaki_product_" + hashlib.sha256(str(store.DB_PATH.resolve()).encode()).hexdigest()[:10]
SESSION_SECONDS = 12 * 3600
events = APIRouter()


def init_db() -> None:
    with store.db() as c:
        c.executescript(SCHEMA)
        c.execute("INSERT OR IGNORE INTO product_collection VALUES (1,?)", (store.now(),))


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    visitId: UUID
    actionId: UUID | None = None
    device: Literal["phone", "desktop", "tablet"]
    source: Literal["direct", "search", "share", "campus", "other"]
    kind: Literal[
        "visit", "enter", "prepare_ready", "prepare_error", "click", "play", "muted",
        "finish", "submit", "audio_error", "play_error", "talk_start", "talk_done",
        "plan_start", "plan_done", "today_start", "today_done", "ask_start", "ask_done",
        "voice_start", "voice_done", "read_start", "read_done",
    ]
    elapsedMs: int | None = Field(default=None, strict=True, ge=0, le=86400000)


class Batch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    events: list[Event] = Field(min_length=1, max_length=32)


@events.post("/events", status_code=204)
def collect(body: Batch, request: Request) -> Response:
    uid = store.user_id()
    if request.headers.get("x-kaki-student") != uid:
        raise HTTPException(409, "登录状态已变化。")
    now = datetime.now()
    today = now.date().isoformat()
    first = body.events[0]
    if any(event.actionId is None and event.kind != "visit" for event in body.events):
        raise HTTPException(422, "事件缺少对应操作。")
    with store.db(write=True) as c:
        c.execute(
            "INSERT OR IGNORE INTO product_visitor VALUES (?,?,?,?)",
            (uid, today, DEVICE.index(first.device), SOURCE.index(first.source)),
        )
        c.executemany(
            """INSERT INTO product_event
               (id,user_id,visit_id,action_id,kind,day,hour,elapsed_ms,device,source,created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING""",
            [(str(e.id), uid, str(e.visitId), str(e.actionId or e.visitId), e.kind, today, now.hour,
              e.elapsedMs, DEVICE.index(e.device), SOURCE.index(e.source), now.isoformat())
             for e in body.events],
        )
    return Response(status_code=204)


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue_ticket() -> str:
    """由本机启动器调用。数据库只保存一次性票据的摘要。"""
    ticket = secrets.token_urlsafe(32)
    now = int(time.time())
    with store.db(write=True) as c:
        c.execute("DELETE FROM product_access WHERE expires<=?", (now,))
        c.execute("INSERT INTO product_access VALUES (?,'ticket',?)", (digest(ticket), now+120))
    return ticket


def same_site(request: Request, response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"
    origin = request.headers.get("origin")
    try:
        host = urlsplit(origin).netloc if origin else request.headers.get("host")
    except ValueError:
        host = None
    if (not host or host != request.headers.get("host") or request.headers.get("x-kaki-admin") != "1"
            or request.headers.get("sec-fetch-site") == "cross-site"):
        raise HTTPException(403, "请从产品管理端访问。")


router = APIRouter(prefix="/api/product", dependencies=[Depends(same_site)])


def authorized(request: Request) -> None:
    value = request.cookies.get(COOKIE)
    if value:
        with store.db() as c:
            row = c.execute(
                "SELECT 1 FROM product_access WHERE digest=? AND purpose='session' AND expires>?",
                (digest(value), int(time.time())),
            ).fetchone()
        if row:
            return
    raise HTTPException(401, "请从本机启动产品管理端。")


class Ticket(BaseModel):
    ticket: SecretStr


@router.post("/session")
def redeem(body: Ticket, request: Request, response: Response) -> dict:
    now = int(time.time())
    token = secrets.token_urlsafe(32)
    with store.db(write=True) as c:
        used = c.execute(
            "DELETE FROM product_access WHERE digest=? AND purpose='ticket' AND expires>?",
            (digest(body.ticket.get_secret_value()), now),
        )
        if not used.rowcount:
            raise HTTPException(401, "本次授权已失效，请重新打开管理端。")
        c.execute("DELETE FROM product_access WHERE digest=? AND purpose='session'",
                  (digest(request.cookies.get(COOKIE, "")),))
        c.execute("INSERT INTO product_access VALUES (?,'session',?)",
                  (digest(token), now+SESSION_SECONDS))
    response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True,
                        path="/api/product", secure=request.url.scheme == "https", samesite="strict")
    return {"ok": True}


@router.delete("/session")
def logout(request: Request, response: Response) -> dict:
    with store.db(write=True) as c:
        c.execute("DELETE FROM product_access WHERE digest=? AND purpose='session'",
                  (digest(request.cookies.get(COOKIE, "")),))
    response.delete_cookie(COOKIE, path="/api/product")
    return {"ok": True}


IssueId = Literal["failRate", "planLoss", "slow", "unfinished"]


class Update(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    revision: int = Field(ge=0)
    status: Literal[0, 1, 2]
    device: int = Field(ge=-1, le=2)
    source: int = Field(ge=-1, le=4)
    changed_on: date | None = Field(default=None, alias="date")
    note: str = Field(max_length=500)


def _read_issues(c: sqlite3.Connection) -> dict:
    return {
        row["id"]: {
            "status": row["status"], "note": row["note"], "date": row["changed_at"],
            "filter": {"device": row["device"], "source": row["source"]},
            "revision": row["revision"], "updatedAt": row["updated_at"],
        }
        for row in c.execute("SELECT * FROM product_issue ORDER BY updated_at DESC")
    }


@router.put("/issues/{issue_id}", dependencies=[Depends(authorized)])
def update_issue(issue_id: IssueId, body: Update) -> dict:
    when = body.changed_on
    if body.status and (not when or not date(2000, 1, 1) <= when <= date.today()):
        raise HTTPException(400, "请选择已实施调整的日期。")
    if body.status == 2 and not body.note:
        raise HTTPException(400, "请填写复盘结论。")
    with store.db(write=True) as c:
        existing = c.execute("SELECT revision FROM product_issue WHERE id=?", (issue_id,)).fetchone()
        if body.revision != (existing["revision"] if existing else 0):
            raise HTTPException(409, "这项记录已被修改，请先刷新后再编辑。")
        changed = when.isoformat() if body.status and when else None
        c.execute(
            """INSERT INTO product_issue (id,revision,status,device,source,changed_at,note,updated_at)
               VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET revision=excluded.revision,
               status=excluded.status, device=excluded.device, source=excluded.source,
               changed_at=excluded.changed_at, note=excluded.note, updated_at=excluded.updated_at""",
            (issue_id, body.revision+1, body.status, body.device, body.source, changed, body.note, store.now()),
        )
        return _read_issues(c)[issue_id]


def _history(c: sqlite3.Connection, start: str, end: str) -> dict:
    """原库有播放与交卷记录，没有历史访问来源，故只汇总全站实际活动。"""
    activity = c.execute(
        """SELECT COUNT(DISTINCT user_id), COALESCE(SUM(elapsed_ms),0)
           FROM activity WHERE day>=? AND day<? AND elapsed_ms>0""", (start, end)
    ).fetchone()
    answers = c.execute(
        """SELECT COUNT(DISTINCT user_id), COUNT(*) FROM submission
           WHERE created_at>=? AND created_at<?""", (start, end)
    ).fetchone()
    learners = dict(c.execute(
        """SELECT day, COUNT(DISTINCT user_id) FROM activity
           WHERE day>=? AND day<? AND elapsed_ms>0 GROUP BY day""", (start, end)
    ))
    submissions = dict(c.execute(
        """SELECT substr(created_at,1,10) AS day, COUNT(*) FROM submission
           WHERE created_at>=? AND created_at<? GROUP BY day""", (start, end)
    ))
    first = date.fromisoformat(start)
    dates = [(first + timedelta(days=i)).isoformat() for i in range((date.fromisoformat(end)-first).days)]
    daily = [{"date": d, "learners": learners.get(d, 0), "answers": submissions.get(d, 0)} for d in dates]
    return {"learners": activity[0], "durationMs": activity[1], "students": answers[0],
            "answers": answers[1], "daily": daily}


def _review(c: sqlite3.Connection, record: dict, today: date, first: date) -> dict:
    from .product_stats import snapshot

    when = date.fromisoformat(record["date"])
    # 前后都用完整天，今天仍在变化，尚未到期的日子不作为零样本参与比较。
    days = min(7, (today-when).days, (when-first).days)
    if days < 1:
        return {"days": 0}
    end = when + timedelta(days=days-1)
    data = snapshot(c, end, days, brief=True, **record["filter"])
    keys = ("failRate", "planLoss", "slow", "unfinished", "open", "finish", "funnel",
            "failed", "clicks", "preview", "confirmed", "long", "audible", "plays")
    result = {"days": days}
    for key in ("now", "prev"):
        result[key] = {name: data[key][name] for name in keys}
    return result


@router.get("/dashboard", dependencies=[Depends(authorized)])
def dashboard(size: int = 30, device: int = -1, source: int = -1) -> dict:
    from .product_stats import snapshot

    if size not in (7, 30, 90) or device not in range(-1, len(DEVICE)) or source not in range(-1, len(SOURCE)):
        raise HTTPException(400, "筛选项无效。")
    today = date.today()
    with store.db() as c:
        c.execute("BEGIN")
        started = c.execute("SELECT started FROM product_collection WHERE id=1").fetchone()[0]
        first = date.fromisoformat(started[:10])
        if datetime.fromisoformat(started).time() != datetime.min.time():
            first += timedelta(days=1)
        data = snapshot(c, today, size, device, source)
        records = _read_issues(c)
        for record in records.values():
            if record["status"]:
                record["review"] = _review(c, record, today, first)
        history = None
        if device == source == -1:
            history = _history(c, data["now"]["start"], (today+timedelta(days=1)).isoformat())
    return {**data, "today": today.isoformat(), "started": started, "firstFullDay": first.isoformat(), "asOf": store.now(),
            "history": history, "records": records}
