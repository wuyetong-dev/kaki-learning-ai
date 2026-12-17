"""学习服务数据库。旧版无账号的课堂记录保留原位，不归入任一新用户。"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterator
from uuid import uuid4

from . import schedule

DATA_DIR = Path(os.getenv("KAKI_DATA_DIR") or Path(__file__).resolve().parents[1] / "data" / "kaki-v2")
DB_PATH = DATA_DIR / "learning.db"
active_user: ContextVar[str] = ContextVar("kaki_student")


def user_id() -> str:
    return active_user.get()


SCHEMA = """
CREATE TABLE IF NOT EXISTS student (
  id           TEXT PRIMARY KEY,
  name         TEXT UNIQUE,
  password     BLOB,
  created_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS session (
  digest     TEXT PRIMARY KEY,
  user_id    TEXT NOT NULL REFERENCES student(id),
  expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS session_expiry ON session(expires_at);

CREATE TABLE IF NOT EXISTS lesson_position (
  user_id       TEXT NOT NULL REFERENCES student(id),
  lesson_id     TEXT NOT NULL,
  segment_index INTEGER NOT NULL,
  segment_id    TEXT NOT NULL,
  elapsed_ms    INTEGER NOT NULL,
  done          INTEGER NOT NULL,
  completed_at  TEXT,
  updated_at    TEXT NOT NULL,
  updated_ms    INTEGER NOT NULL,
  script_key    TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (user_id, lesson_id)
);

CREATE TABLE IF NOT EXISTS activity (
  user_id    TEXT NOT NULL REFERENCES student(id),
  day        TEXT NOT NULL,
  elapsed_ms INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (user_id, day)
);

CREATE TABLE IF NOT EXISTS submission (
  id           TEXT PRIMARY KEY,
  user_id      TEXT NOT NULL REFERENCES student(id),
  lesson_id    TEXT NOT NULL,
  practice_id  TEXT NOT NULL,
  option_id    TEXT NOT NULL,
  correct      INTEGER NOT NULL,
  used_hint    INTEGER NOT NULL,
  question     TEXT NOT NULL,
  created_at   TEXT NOT NULL,
  UNIQUE (user_id, lesson_id, practice_id)
);

CREATE TABLE IF NOT EXISTS practice_round (
  user_id      TEXT NOT NULL REFERENCES student(id),
  lesson_id    TEXT NOT NULL,
  number       INTEGER NOT NULL,
  topic        TEXT NOT NULL,
  variant      INTEGER NOT NULL,
  PRIMARY KEY (user_id, lesson_id, number)
);
CREATE TABLE IF NOT EXISTS practice_hint (
  user_id      TEXT NOT NULL REFERENCES student(id),
  lesson_id    TEXT NOT NULL,
  practice_id  TEXT NOT NULL,
  PRIMARY KEY (user_id, lesson_id, practice_id)
);

CREATE TABLE IF NOT EXISTS resource (
  id       TEXT PRIMARY KEY,
  title    TEXT NOT NULL,
  kind     TEXT NOT NULL,
  category TEXT NOT NULL,
  meta     TEXT NOT NULL,
  source   TEXT NOT NULL,
  license  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chunk (
  id          TEXT PRIMARY KEY,
  resource_id TEXT NOT NULL,
  ord         INTEGER NOT NULL,
  text        TEXT NOT NULL
);
"""


@contextmanager
def db(*, write: bool = False) -> Iterator[sqlite3.Connection]:
    """读后写的流程使用 BEGIN IMMEDIATE，串行化竞争同一条记录的请求。"""
    c = sqlite3.connect(DB_PATH, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    try:
        with c:
            if write:
                c.execute("BEGIN IMMEDIATE")
            yield c
    finally:
        c.close()


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def init_db() -> None:
    from . import curriculum, semester

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with db() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA + schedule.SCHEMA + curriculum.SCHEMA + semester.SCHEMA)
    # 持写锁检查旧表，避免多个进程同时加列。旧课位都来自原讲稿。
    with db(write=True) as c:
        if "is_work" not in {row["name"] for row in c.execute("PRAGMA table_info(study_course)")}:
            c.execute("ALTER TABLE study_course ADD COLUMN is_work INTEGER NOT NULL DEFAULT 0")
        if "semester_session" not in {row["name"] for row in c.execute("PRAGMA table_info(appointment)")}:
            c.execute("ALTER TABLE appointment ADD COLUMN semester_session TEXT")
        for table in ("plan_revision", "appointment"):
            if "lesson_id" not in {row["name"] for row in c.execute(f"PRAGMA table_info({table})")}:
                c.execute(f"ALTER TABLE {table} ADD COLUMN lesson_id TEXT NOT NULL DEFAULT 'bocaing-zhou'")
        columns = {row["name"] for row in c.execute("PRAGMA table_info(lesson_position)")}
        if "script_key" not in columns:
            c.execute("ALTER TABLE lesson_position ADD COLUMN script_key TEXT NOT NULL DEFAULT ''")
        if "exercise" not in {row["name"] for row in c.execute("PRAGMA table_info(practice_round)")}:
            c.execute("ALTER TABLE practice_round ADD COLUMN exercise TEXT")
        if "response" not in {row["name"] for row in c.execute("PRAGMA table_info(submission)")}:
            c.execute("ALTER TABLE submission ADD COLUMN response TEXT")
        _seed_resources(c)


def current_user(uid: str | None = None) -> dict:
    uid = uid or user_id()
    with db() as c:
        row = c.execute("SELECT name FROM student WHERE id=?", (uid,)).fetchone()
        return {"id": uid, "name": row["name"] or "访客", "guest": row["name"] is None,
                "plan": schedule.current_plan(c, uid)}


def current_plan() -> dict | None:
    with db() as c:
        return schedule.current_plan(c, user_id())


def _seed_resources(c: sqlite3.Connection) -> None:
    """资源样本：只放能打开的少量真样本，不批量生成媒体。"""
    rows = [
        (
            "r-hongmai",
            "容斋续笔·诗词改字",
            "阅读材料",
            "古代诗词",
            "节选 · 宋·洪迈",
            "洪迈《容斋续笔》卷八〈诗词改字〉",
            "古籍节选，底本与版本待核对",
        ),
        (
            "r-jiangyi",
            "泊船瓜洲·课堂讲义",
            "讲义",
            "古代诗词",
            "本课讲义 · 4 段",
            "DOT 据课堂脚本整理",
            "本站自建，可随课查看",
        ),
        (
            "r-lianxi",
            "炼字判断·随堂练习",
            "练习",
            "古代诗词",
            "1 题 · 形成性反馈",
            "DOT 据本课目标命制",
            "本站自建",
        ),
    ]
    for r in rows:
        c.execute(
            "INSERT OR IGNORE INTO resource (id,title,kind,category,meta,source,license) VALUES (?,?,?,?,?,?,?)", r
        )

    chunks = {
        "r-hongmai": [
            "王荆公绝句云：「京口瓜洲一水间，钟山只隔数重山。春风又绿江南岸，明月何时照我还。」",
            "吴中士人家藏其草，初云「又到江南岸」，圈去「到」字，注曰「不好」，改为「过」，复圈去，而改为「入」，旋改为「满」。凡如是十许字，始定为「绿」。",
            "黄鲁直诗：「归燕略无三月事，高蝉正用一枝鸣。」「用」字初曰「抱」，又改曰「占」，曰「在」，曰「带」、曰「要」，至「用」字始定。予闻于钱伸仲大夫如此。",
            "今豫章所刻本，乃作「残蝉犹占一枝鸣」。向巨原云：元不伐家有鲁直所书东坡念奴娇，与今人歌不同者数处，如浪淘尽为浪声沉，周郎赤壁为孙吴赤壁，乱石穿空为崩云，惊涛拍岸为掠岸，多情应笑我早生华发为多情应是笑我生华发，人生如梦为如寄，不知此本今何在也？",
        ],
        "r-jiangyi": [
            "本课目标：读懂《泊船瓜洲》四句之间的位置移动，说清「绿」字为什么比「到」「过」更好。",
            "第一、二句交代空间：京口与瓜洲只隔一条长江，钟山与诗人只隔几重山。地理上都不远。",
            "第三句是全诗的诗眼。「绿」作动词，把春风写成能染色的动作，同时给出结果与颜色。",
            "第四句从景回到人。「明月何时照我还」是一个没有答案的问句，全诗因此停在归思上。",
        ],
        "r-lianxi": [
            "题目：若把「春风又绿江南岸」的「绿」换回洪迈所记的初稿「到」，丢失的主要是什么？",
            "判分要点：能指出「到」只交代抵达这一结果，缺少「使……变绿」的过程与颜色；能联系诗眼与全诗情感者更佳。",
        ],
    }
    for rid, texts in chunks.items():
        for i, t in enumerate(texts, start=1):
            c.execute(
                "INSERT OR IGNORE INTO chunk (id,resource_id,ord,text) VALUES (?,?,?,?)",
                (f"{rid}-c{i}", rid, i, t),
            )


# ---------- 课位 ----------



def get_position(lesson_id: str) -> dict:
    with db() as c:
        row = c.execute(
            "SELECT * FROM lesson_position WHERE user_id=? AND lesson_id=?", (user_id(), lesson_id)
        ).fetchone()
    if not row:
        return {"segmentIndex": 0, "segmentId": "", "scriptKey": "", "elapsedMs": 0, "done": False,
                "updatedAt": None, "updatedMs": 0, "completedAt": None}
    return {
        "segmentIndex": row["segment_index"], "segmentId": row["segment_id"], "scriptKey": row["script_key"],
        "elapsedMs": row["elapsed_ms"], "done": bool(row["done"]),
        "updatedAt": row["updated_at"], "updatedMs": row["updated_ms"], "completedAt": row["completed_at"],
    }


def save_position(lesson_id: str, index: int, segment_id: str, elapsed_ms: int, done: bool,
                  updated_ms: int | None, script_key: str = "", round_number: int = 1) -> None:
    uid = user_id()
    with db(write=True) as c:
        current_round = c.execute(
            "SELECT MAX(number) FROM practice_round WHERE user_id=? AND lesson_id=?", (uid, lesson_id)
        ).fetchone()[0] or 1
        if round_number != current_round:
            return
        prev = c.execute(
            "SELECT * FROM lesson_position WHERE user_id=? AND lesson_id=?", (uid, lesson_id)
        ).fetchone()
        if not prev and not index and not elapsed_ms:
            return
        timestamp = updated_ms or max(time.time_ns() // 1_000_000, prev["updated_ms"] + 1 if prev else 0)
        if prev and timestamp <= prev["updated_ms"]:
            return
        c.execute(
            """INSERT INTO lesson_position
               (user_id,lesson_id,segment_index,segment_id,script_key,elapsed_ms,done,completed_at,updated_at,updated_ms)
               VALUES (?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(user_id,lesson_id) DO UPDATE SET
                 segment_index=excluded.segment_index,
                 segment_id=excluded.segment_id,
                 script_key=excluded.script_key,
                 elapsed_ms=excluded.elapsed_ms,
                 done=excluded.done,
                 completed_at=COALESCE(excluded.completed_at,lesson_position.completed_at),
                 updated_at=excluded.updated_at,
                 updated_ms=excluded.updated_ms""",
            (uid, lesson_id, index, segment_id, script_key, elapsed_ms, int(done),
             now() if done else None, now(), timestamp),
        )
        if elapsed_ms or index or done:
            from . import semester
            if not semester.record(c, uid, lesson_id, current_round, done=done):
                schedule.record_attendance(c, uid, timestamp, lesson_id)
        # 只累计实际播放位置向前移动的时长，刷新和离开页面的间隔不计入。
        same_track = prev and prev["segment_id"] == segment_id and prev["script_key"] == script_key
        prior = prev["elapsed_ms"] if same_track else 0
        if elapsed_ms > prior:
            c.execute(
                """INSERT INTO activity(user_id,day,elapsed_ms) VALUES(?,?,?)
                   ON CONFLICT(user_id,day) DO UPDATE SET elapsed_ms=elapsed_ms+excluded.elapsed_ms""",
                (uid, date.today().isoformat(), elapsed_ms - prior),
            )


def weekly_activity() -> dict:
    today = date.today()
    monday = (today - timedelta(days=today.weekday())).isoformat()
    with db() as c:
        row = c.execute(
            """SELECT COUNT(*) AS days, COALESCE(SUM(elapsed_ms),0) AS duration
               FROM activity WHERE user_id=? AND day>=?""", (user_id(), monday)
        ).fetchone()
    return {"daysThisWeek": row["days"], "hoursThisWeek": round(row["duration"] / 3_600_000, 3)}


def submit(c: sqlite3.Connection, lesson_id: str, practice: dict, option_id: str, used_hint: bool,
           response: dict | None = None) -> dict:
    """在同一事务里写入判分依据，调用方据此更新学习记忆。"""
    uid = user_id()
    correct = all(item["met"] for item in response["criteria"]) if response else option_id == practice["correct"]
    result = c.execute(
        """INSERT INTO submission
           (id,user_id,lesson_id,practice_id,option_id,correct,used_hint,question,created_at,response)
           VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(user_id,lesson_id,practice_id) DO NOTHING""",
        (uuid4().hex, uid, lesson_id, practice["id"], option_id, correct, used_hint,
         json.dumps(practice, ensure_ascii=False), now(), json.dumps(response, ensure_ascii=False) if response else None),
    )
    record = answer(c, lesson_id, practice["id"])
    return {**record, "duplicate": result.rowcount == 0}


def _submission(row: sqlite3.Row) -> dict:
    question = json.loads(row["question"])
    option = row["option_id"]
    legacy_titles = {"p-dao-vs-lv": "炼字 · 随堂练习", "p-you-vs-zheng": "炼字 · 迁移练习",
                     "p-guo-vs-lv": "炼字 · 巩固练习"}
    result = {
        "id": row["id"], "practiceId": row["practice_id"],
        "title": question.get("title") or legacy_titles.get(row["practice_id"], "随堂练习"),
        "optionId": option, "correct": bool(row["correct"]), "usedHint": bool(row["used_hint"]),
        "at": row["created_at"], "prompt": question["prompt"],
    }
    if row["response"]:
        return {**result, "verse": question.get("verse"), **json.loads(row["response"])}
    return {**result, "explain": question["explain"].get(option),
            "answer": next(item["text"] for item in question["options"] if item["id"] == option)}


def answer(c: sqlite3.Connection, lesson_id: str, practice_id: str, *, uid: str | None = None) -> dict | None:
    row = c.execute(
        "SELECT * FROM submission WHERE user_id=? AND lesson_id=? AND practice_id=?",
        (uid or user_id(), lesson_id, practice_id),
    ).fetchone()
    return _submission(row) if row else None


def has_submitted(lesson_id: str, practice_id: str) -> dict | None:
    with db() as c:
        return answer(c, lesson_id, practice_id)


def answer_history(lesson_id: str) -> list[dict]:
    with db() as c:
        return [_submission(row) for row in c.execute(
            "SELECT * FROM submission WHERE user_id=? AND lesson_id=? ORDER BY rowid DESC", (user_id(), lesson_id)
        )]


def evidence_summary() -> dict:
    with db() as c:
        row = c.execute(
            """SELECT COUNT(*) AS submissions, COALESCE(SUM(correct),0) AS correct,
                      COALESCE(SUM(used_hint),0) AS assisted, MAX(created_at) AS lastAt
               FROM submission WHERE user_id=?""", (user_id(),)
        ).fetchone()
    return {**row, "firstTry": row["submissions"] - row["assisted"]}
