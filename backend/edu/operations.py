"""管理端账号、反馈和教学抽查。学生只可读写本人的反馈。"""
from __future__ import annotations

import sqlite3
import unicodedata
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from . import product, store
from .teaching_review import SampleKind, get_sample, page_samples, sample_options, scrub

router = APIRouter(prefix="/api/product", dependencies=[Depends(product.same_site), Depends(product.authorized)])


def require_student(request: Request) -> None:
    if request.headers.get("x-kaki-student") != store.user_id():
        raise HTTPException(409, "请刷新页面后再查看反馈。")


student = APIRouter(dependencies=[Depends(require_student)])

SCHEMA = """
CREATE TABLE IF NOT EXISTS product_account (
    user_id TEXT PRIMARY KEY REFERENCES student(id),
    disabled INTEGER NOT NULL, revision INTEGER NOT NULL,
    note TEXT NOT NULL, changed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS product_feedback (
    id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES student(id), request_id TEXT NOT NULL,
    category TEXT NOT NULL, message TEXT NOT NULL, sample TEXT NOT NULL, created_at TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT '待受理', reply TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
    revision INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL, UNIQUE(user_id,request_id)
);
CREATE INDEX IF NOT EXISTS product_feedback_owner ON product_feedback(user_id,updated_at);
CREATE TABLE IF NOT EXISTS product_review (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, verdict TEXT NOT NULL,
    note TEXT NOT NULL, action TEXT NOT NULL, revision INTEGER NOT NULL, updated_at TEXT NOT NULL
);
"""


def init_db() -> None:
    with store.db() as c:
        c.executescript(SCHEMA)


class Input(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class AccountSearch(Input):
    scope: Literal["全部", "正式账号", "已停用", "访客"] = "全部"
    keyword: str = Field(default="", max_length=50)
    page: int = Field(default=1, ge=1, le=1000000)


class AccessChange(Input):
    disabled: bool = Field(strict=True)
    revision: int = Field(ge=0)
    note: str = Field(min_length=1, max_length=400)


def _account_id(uid: str) -> str:
    return product.digest("account:" + uid)[:24]


def _check_revision(body: AccessChange | FollowUp | Review, revision: int | None) -> None:
    if body.revision != (revision or 0):
        raise HTTPException(409, "记录已变更，请关闭窗口并刷新列表后再操作。")


@router.post("/accounts/search")
def accounts(body: AccountSearch) -> dict:
    # 搜索词可包含完整账号名，放在请求体内，避免写入访问日志。
    scope = {
        "全部": "1", "正式账号": "s.name IS NOT NULL", "已停用": "a.disabled=1", "访客": "s.name IS NULL"
    }[body.scope]
    key = unicodedata.normalize("NFKC", body.keyword).strip().casefold()
    with store.db() as c:
        c.create_function("account_id", 1, _account_id, deterministic=True)
        # SQLite lower 仅转换 ASCII。与已规范化的搜索词统一大小写规则。
        c.create_function("casefold", 1, str.casefold, deterministic=True)
        rows = c.execute(
            f"""SELECT account_id(s.id) AS ref, s.name,s.created_at, a.disabled,a.note,a.revision,a.changed_at,
                       (SELECT COUNT(DISTINCT visit_id) FROM product_event WHERE user_id=s.id) AS visits,
                       (SELECT MAX(created_at) FROM product_event WHERE user_id=s.id) AS last_seen,
                       (SELECT SUM(elapsed_ms) FROM activity WHERE user_id=s.id) AS duration,
                       (SELECT COUNT(*) FROM submission WHERE user_id=s.id) AS submissions,
                       COUNT(*) OVER() AS total
                FROM student s LEFT JOIN product_account a ON a.user_id=s.id
                WHERE {scope} AND (?='' OR instr(casefold(COALESCE(s.name,'')),?)>0 OR instr(account_id(s.id),?)=1)
                ORDER BY s.created_at DESC,s.rowid DESC LIMIT 20 OFFSET ?""",
            (key, key, key, (body.page-1)*20),
        ).fetchall()
    items = []
    for row in rows:
        name = row["name"]
        label = "访客" if not name else name[:1] + "··" + (name[-1] if len(name) > 2 else "")
        items.append({
            "id": row["ref"], "label": label, "guest": not name, "disabled": bool(row["disabled"]),
            "created": row["created_at"], "lastVisit": row["last_seen"], "visits": row["visits"],
            "duration": row["duration"] or 0, "submissions": row["submissions"], "note": row["note"] or "",
            "changed": row["changed_at"], "revision": row["revision"] or 0,
        })
    return {"items": items, "total": rows[0]["total"] if rows else 0}


@router.put("/accounts/{ref}")
def change_access(ref: str, body: AccessChange) -> dict:
    with store.db(write=True) as c:
        c.create_function("account_id", 1, _account_id, deterministic=True)
        row = c.execute(
            """SELECT s.id,s.name,a.revision,a.disabled FROM student s
               LEFT JOIN product_account a ON a.user_id=s.id WHERE account_id(s.id)=?""", (ref,)
        ).fetchone()
        if not row or not row["name"]:
            raise HTTPException(404, "请选择正式账号。")
        _check_revision(body, row["revision"])
        if bool(row["disabled"]) == body.disabled:
            raise HTTPException(409, "账号状态已变化，请刷新。")
        c.execute(
            """INSERT INTO product_account(user_id,disabled,revision,note,changed_at) VALUES(?,?,?,?,?)
               ON CONFLICT(user_id) DO UPDATE SET disabled=excluded.disabled,revision=excluded.revision,
               note=excluded.note,changed_at=excluded.changed_at""",
            (row["id"], int(body.disabled), body.revision+1, scrub(body.note, row["name"]), store.now()),
        )
        if body.disabled:
            c.execute("DELETE FROM session WHERE user_id=?", (row["id"],))
    return {"ok": True}


class Feedback(Input):
    requestId: UUID
    category: Literal["学习计划", "课程与资料", "课堂体验", "练习批改", "账号问题", "意见建议", "其他"]
    message: str = Field(min_length=1, max_length=1000)
    sample: str = Field(default="", max_length=64)


class FollowUp(Input):
    state: Literal["待受理", "处理中", "已解决", "已关闭"]
    reply: str = Field(max_length=1000)
    note: str = Field(max_length=500)
    revision: int = Field(ge=0)


def _feedback(row: sqlite3.Row) -> dict:
    return {k: row[k] for k in ("id", "category", "message", "created_at", "state", "reply", "updated_at")}


@student.get("/feedback")
def personal_feedback(page: int = Query(1, ge=1, le=1000000)) -> dict:
    uid = store.user_id()
    with store.db() as c:
        rows = c.execute(
            """SELECT * FROM product_feedback WHERE user_id=?
               ORDER BY updated_at DESC,rowid DESC LIMIT 11 OFFSET ?""", (uid, (page-1)*10)
        ).fetchall()
        return {"items": [_feedback(row) for row in rows[:10]], "more": len(rows) > 10,
                "samples": sample_options(c, uid)}


@student.post("/feedback")
def submit_feedback(body: Feedback) -> dict:
    uid = store.user_id()
    with store.db(write=True) as c:
        name = c.execute("SELECT name FROM student WHERE id=?", (uid,)).fetchone()[0]
        message = scrub(body.message, name)
        previous = c.execute(
            "SELECT * FROM product_feedback WHERE user_id=? AND request_id=?", (uid, str(body.requestId))
        ).fetchone()
        if previous:
            if (previous["category"], previous["message"], previous["sample"]) != (body.category, message, body.sample):
                raise HTTPException(409, "上一条反馈已送达，请重新打开反馈窗口。")
            return _feedback(previous)
        if body.sample and not any(item["id"] == body.sample for item in sample_options(c, uid)):
            raise HTTPException(400, "关联练习不可用，请重新选择。")
        when = store.now()
        ticket = uuid4().hex
        c.execute(
            """INSERT INTO product_feedback(id,user_id,request_id,category,message,sample,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?)""",
            (ticket, uid, str(body.requestId), body.category, message, body.sample, when, when),
        )
        return _feedback(c.execute("SELECT * FROM product_feedback WHERE id=?", (ticket,)).fetchone())


@router.get("/feedback")
def inbox(state: str = "", category: str = "", page: int = Query(1, ge=1, le=1000000)) -> dict:
    with store.db() as c:
        rows = c.execute(
            """SELECT *, COUNT(*) OVER() AS total FROM product_feedback
               WHERE (?='' OR state=?) AND (?='' OR category=?)
               ORDER BY CASE state WHEN '待受理' THEN 0 WHEN '处理中' THEN 1 ELSE 2 END,
                        updated_at DESC,rowid DESC LIMIT 20 OFFSET ?""",
            (state, state, category, category, (page-1)*20),
        ).fetchall()
    return {"items": [
        {**_feedback(row), "revision": row["revision"], "sample": row["sample"], "note": row["note"],
         "account": _account_id(row["user_id"])[:10]} for row in rows
    ], "total": rows[0]["total"] if rows else 0}


@router.put("/feedback/{ticket}")
def follow_up(ticket: str, body: FollowUp) -> dict:
    if body.state in {"已解决", "已关闭"} and not body.reply:
        raise HTTPException(400, "请填写给学生的处理结果。")
    with store.db(write=True) as c:
        row = c.execute(
            """SELECT f.revision,s.name FROM product_feedback f JOIN student s ON f.user_id=s.id
               WHERE f.id=?""", (ticket,)
        ).fetchone()
        if not row:
            raise HTTPException(404, "反馈不存在。")
        _check_revision(body, row["revision"])
        c.execute(
            """UPDATE product_feedback SET state=?,reply=?,note=?,updated_at=?,revision=revision+1 WHERE id=?""",
            (body.state, scrub(body.reply, row["name"]), scrub(body.note, row["name"]), store.now(), ticket),
        )
    return {"ok": True}


class Review(Input):
    verdict: Literal["通过", "需修订", "已处理"]
    note: str = Field(min_length=1, max_length=1000)
    action: str = Field(max_length=500)
    revision: int = Field(ge=0)


@router.get("/reviews")
def reviews(kind: SampleKind, status: str = "", page: int = Query(1, ge=1, le=1000000)) -> dict:
    with store.db() as c:
        return page_samples(c, kind, status, page)


@router.get("/reviews/{kind}/{ref}")
def sample(kind: SampleKind, ref: str) -> dict:
    with store.db() as c:
        return get_sample(c, kind, ref)


@router.put("/reviews/{kind}/{ref}")
def review(kind: SampleKind, ref: str, body: Review) -> dict:
    if body.verdict != "通过" and not body.action:
        raise HTTPException(400, "请填写处置措施。")
    with store.db(write=True) as c:
        item = get_sample(c, kind, ref)
        _check_revision(body, item["revision"])
        c.execute(
            """INSERT INTO product_review(id,kind,title,verdict,note,action,revision,updated_at)
               VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET verdict=excluded.verdict,
               note=excluded.note,action=excluded.action,revision=excluded.revision,updated_at=excluded.updated_at""",
            (ref, kind, item["title"], body.verdict, scrub(body.note), scrub(body.action), body.revision+1, store.now()),
        )
    return {"ok": True}
