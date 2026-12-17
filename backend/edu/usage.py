"""按日汇总实际调用。只保存计量值，不保存学生标识、提示词、音频或服务地址。"""
from __future__ import annotations

import logging
import sqlite3
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import product, store

_metered_db: Path | None = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS usage_start (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1), started TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS usage_daily (
    day TEXT NOT NULL, kind TEXT NOT NULL, provider TEXT NOT NULL,
    calls INTEGER NOT NULL, failed INTEGER NOT NULL, unknown INTEGER NOT NULL,
    units_in INTEGER NOT NULL, units_out INTEGER NOT NULL, audio_ms INTEGER NOT NULL,
    PRIMARY KEY (day,kind,provider)
);
CREATE TABLE IF NOT EXISTS usage_rate (
    kind TEXT NOT NULL, provider TEXT NOT NULL,
    input TEXT, output TEXT, revision INTEGER NOT NULL,
    PRIMARY KEY (kind,provider)
);
"""
router = APIRouter(prefix="/api/product/usage", dependencies=[Depends(product.same_site), Depends(product.authorized)])


def init_db() -> None:
    global _metered_db
    with store.db() as c:
        c.executescript(SCHEMA)
        c.execute("INSERT OR IGNORE INTO usage_start VALUES(1,?)", (store.now(),))
    _metered_db = store.DB_PATH


def _count(kind: str, provider: str, failed: bool, unknown: bool, units_in: int, units_out: int, ms: int) -> None:
    # 计量失败不能阻塞课堂。未启动服务的离线工具不新建学习库。
    if store.DB_PATH != _metered_db or not store.DB_PATH.is_file():
        return
    try:
        with store.db() as c:
            c.execute("PRAGMA busy_timeout=500")
            c.execute(
                """INSERT INTO usage_daily VALUES(?,?,?,1,?,?,?,?,?)
                   ON CONFLICT(day,kind,provider) DO UPDATE SET calls=calls+1,
                   failed=failed+excluded.failed, unknown=unknown+excluded.unknown,
                   units_in=units_in+excluded.units_in, units_out=units_out+excluded.units_out,
                   audio_ms=audio_ms+excluded.audio_ms""",
                (date.today().isoformat(), kind, provider, int(failed), int(unknown), units_in, units_out, ms),
            )
    except sqlite3.Error as exc:
        logging.getLogger(__name__).warning("本次用量未写入 (%s)", type(exc).__name__)


def model(provider: str, data: object, *, success: bool) -> None:
    usage = data.get("usage") if isinstance(data, dict) else None
    if not isinstance(usage, dict):
        usage = {}
    tokens = [usage.get("prompt_tokens", usage.get("input_tokens")),
              usage.get("completion_tokens", usage.get("output_tokens"))]
    known = all(type(value) is int and 0 <= value <= 10**10 for value in tokens)
    _count("model", provider, not success, not known, *(tokens if known else (0, 0)), 0)


def speech(provider: str, characters: int, ms: int) -> None:
    _count("speech", provider, not ms, False, characters if ms else 0, 0, ms)


def _providers() -> set[tuple[str, str]]:
    from .llm import MODEL
    return {("model", MODEL), ("speech", "Edge TTS"), ("speech", "Windows")}


class Rate(BaseModel):
    kind: Literal["model", "speech"]
    provider: str = Field(min_length=1, max_length=256)
    input: Decimal | None = Field(ge=0, le=10**7, decimal_places=6)
    output: Decimal | None = Field(ge=0, le=10**7, decimal_places=6)
    revision: int = Field(ge=0)


@router.put("/rate")
def price(body: Rate) -> dict:
    key = body.kind, body.provider
    with store.db(write=True) as c:
        if key not in _providers() and not c.execute(
            "SELECT 1 FROM usage_daily WHERE kind=? AND provider=? LIMIT 1", key
        ).fetchone():
            raise HTTPException(404, "尚未采集到该服务。")
        previous = c.execute("SELECT revision FROM usage_rate WHERE kind=? AND provider=?", key).fetchone()
        if (previous[0] if previous else 0) != body.revision:
            raise HTTPException(409, "单价已被修改，请刷新后核对。")
        rates = [str(value) if value is not None else None for value in (body.input, body.output)]
        c.execute("""INSERT INTO usage_rate VALUES (?,?,?,?,1)
                     ON CONFLICT(kind,provider) DO UPDATE SET input=excluded.input,
                     output=excluded.output, revision=revision+1""", (*key, *rates))
    return {"revision": body.revision + 1}


@router.get("")
def report(size: int = 30) -> dict:
    if size not in (7, 30, 90):
        raise HTTPException(400, "请选择近 7、30 或 90 天。")
    today = date.today()
    start = (today - timedelta(days=size-1)).isoformat()
    with store.db() as c:
        c.execute("BEGIN")
        began = c.execute("SELECT started FROM usage_start").fetchone()[0]
        rates = {(r["kind"], r["provider"]): dict(r) for r in c.execute("SELECT * FROM usage_rate")}
        records = c.execute("SELECT * FROM usage_daily WHERE day BETWEEN ? AND ? ORDER BY day DESC",
                            (start, today.isoformat())).fetchall()
        materials = c.execute("SELECT count(*),coalesce(sum(length(cast(body AS blob))),0) FROM study_material").fetchone()
        db_bytes = c.execute("PRAGMA page_count").fetchone()[0] * c.execute("PRAGMA page_size").fetchone()[0]
    providers = _providers() | {(r["kind"], r["provider"]) for r in records}
    result = {}
    for key in sorted(providers):
        rate = rates.get(key, {"input": None, "output": None, "revision": 0})
        result[key] = {**rate, "kind": key[0], "provider": key[1], "calls": 0, "failed": 0,
                       "unknown": 0, "units_in": 0, "units_out": 0, "audio_ms": 0}
    for record in records:
        row = result[record["kind"], record["provider"]]
        for field in ("calls", "failed", "unknown", "units_in", "units_out", "audio_ms"):
            row[field] += record[field]
    for row in result.values():
        cost = None
        if row["input"] is not None and (row["kind"] == "speech" or row["output"] is not None):
            divisor = 1_000_000 if row["kind"] == "model" else 10_000
            cost = (Decimal(row["input"]) * row["units_in"] + Decimal(row["output"] or 0) * row["units_out"]) / divisor
        row["cost"] = cost if row["calls"] > row["unknown"] and (row["kind"] == "model" or row["units_in"]) else None
    return {"started": began, "start": start, "end": today.isoformat(), "items": list(result.values()),
            "daily": [dict(r) for r in records], "dbBytes": db_bytes,
            "materials": materials[0], "materialBytes": materials[1]}
