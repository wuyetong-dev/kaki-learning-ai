"""访客与正式账号共享同一学生 ID，转正时只设置凭据并轮换会话。"""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
import time
import unicodedata
from dataclasses import dataclass
from urllib.parse import urlsplit
from uuid import uuid4

import bcrypt
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, SecretStr
from starlette.concurrency import run_in_threadpool

from . import store

router = APIRouter()
LIFETIME = 30 * 86400
# 同一主机的不同端口共享 cookie，验收数据和日常数据需使用不同名称。
COOKIE = "kaki_session_" + hashlib.sha256(str(store.DB_PATH.resolve()).encode()).hexdigest()[:10]


@dataclass
class Session:
    uid: str
    digest: str
    cookie: str | None = None


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _issue(c: sqlite3.Connection, uid: str | None = None) -> Session:
    if not uid:
        uid = uuid4().hex
        c.execute("INSERT INTO student(id,created_at) VALUES (?,?)", (uid, store.now()))
    token = secrets.token_urlsafe(32)
    digest = _digest(token)
    c.execute(
        "INSERT INTO session(digest,user_id,expires_at) VALUES(?,?,?)",
        (digest, uid, int(time.time()) + LIFETIME),
    )
    return Session(uid, digest, token)


def open_session(cookie: str | None, *, expected: str | None = None) -> Session | None:
    if cookie:
        digest = _digest(cookie)
        with store.db() as c:
            row = c.execute(
                "SELECT user_id FROM session WHERE digest=? AND expires_at>?", (digest, int(time.time()))
            ).fetchone()
        if row:
            return Session(row["user_id"], digest)
    if expected:
        return None
    with store.db(write=True) as c:
        c.execute("DELETE FROM session WHERE expires_at<=?", (int(time.time()),))
        return _issue(c)


async def session_middleware(request: Request, call_next):
    if not request.url.path.startswith("/api/edu/") or request.url.path in {
        "/api/edu/health", "/api/edu/openapi.json", "/api/edu/docs"
    }:
        return await call_next(request)
    origin = request.headers.get("origin")
    try:
        host = urlsplit(origin).netloc if origin else request.headers.get("host")
    except ValueError:
        host = None
    if not host or host != request.headers.get("host"):
        return JSONResponse({"detail": "请在本站操作。"}, status_code=403)
    expected = request.headers.get("x-kaki-student")
    session = await run_in_threadpool(open_session, request.cookies.get(COOKIE), expected=expected)
    if not session or (expected and expected != session.uid):
        return JSONResponse({"detail": "登录状态已变化，请刷新页面。"}, status_code=409)
    request.state.session = session
    token = store.active_user.set(session.uid)
    try:
        response = await call_next(request)
    finally:
        store.active_user.reset(token)
    if request.state.session.cookie:
        response.set_cookie(
            COOKIE, request.state.session.cookie, max_age=LIFETIME, path="/api/edu",
            httponly=True, secure=request.url.scheme == "https", samesite="lax",
        )
    response.headers["Cache-Control"] = "private, no-store"
    return response


class Credentials(BaseModel):
    name: str
    password: SecretStr

    def checked(self) -> tuple[str, bytes]:
        name = unicodedata.normalize("NFKC", self.name).strip()
        password = self.password.get_secret_value()
        if not 2 <= len(name) <= 24 or not name.isprintable() or name == "访客":
            raise HTTPException(400, "请使用 2 至 24 个字的账户名，避开“访客”。")
        if not 8 <= len(password) <= 128 or not password.strip():
            raise HTTPException(400, "密码需为 8 至 128 个字符。")
        # bcrypt 的输入上限按字节计算，先摘要，保留长中文密码的全部区别。
        return name, _digest(password).encode("ascii")


@router.get("/me")
def me() -> dict:
    return store.current_user()


def _rotate(c: sqlite3.Connection, request: Request, uid: str | None) -> None:
    old = request.state.session
    result = c.execute("DELETE FROM session WHERE digest=?", (old.digest,))
    if not result.rowcount:
        raise HTTPException(409, "登录状态已变更，请刷新页面。")
    request.state.session = _issue(c, uid)


@router.post("/register")
def register(body: Credentials, request: Request) -> dict:
    name, password = body.checked()
    password_hash = bcrypt.hashpw(password, bcrypt.gensalt(rounds=12))
    uid = store.user_id()
    with store.db(write=True) as c:
        try:
            updated = c.execute(
                "UPDATE student SET name=?,password=? WHERE id=? AND name IS NULL",
                (name, password_hash, uid),
            )
        except sqlite3.IntegrityError as error:
            raise HTTPException(409, "这个账户名已有人使用。") from error
        if not updated.rowcount:
            raise HTTPException(409, "请先退出当前账号。")
        _rotate(c, request, uid)
    return store.current_user(uid)


@router.post("/login")
def login(body: Credentials, request: Request) -> dict:
    name, password = body.checked()
    with store.db() as c:
        row = c.execute("SELECT id,password FROM student WHERE name=?", (name,)).fetchone()
    if not row or not bcrypt.checkpw(password, row["password"]):
        raise HTTPException(401, "账户名或密码不正确。")
    with store.db(write=True) as c:
        # 停用与签发互斥。停用会在相同的写锁内撤销所有设备的已有会话。
        blocked = c.execute(
            "SELECT 1 FROM product_account WHERE user_id=? AND disabled=1", (row["id"],)
        ).fetchone()
        if blocked:
            raise HTTPException(403, "这个账号已停用，如有疑问请通过用户反馈联系管理员。")
        _rotate(c, request, row["id"])
    return store.current_user(row["id"])


@router.post("/logout")
def logout(request: Request) -> dict:
    with store.db(write=True) as c:
        _rotate(c, request, None)
    return store.current_user(request.state.session.uid)
