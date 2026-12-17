"""学习画像。教师只能依据学生发言和正式作答归纳，学生的更正优先。"""
from __future__ import annotations

import re
import sqlite3
from threading import Lock
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from . import llm, open_practice, practice, store
from .lesson import PRACTICE, follow_up_kind

router = APIRouter(prefix="/memories")
_locks = [Lock() for _ in range(128)]
RECENT_TURNS = 6
HIDE_REPLY = 1
HIDE_TURN = 2


def student_lock():
    # 串行处理同一学生的对话、旧记录整理和手动更正，模型调用期间不占数据库写锁。
    return _locks[hash(store.user_id()) % len(_locks)]


def init_db(db: sqlite3.Connection) -> None:
    first_install = not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='learning_memory'"
    ).fetchone()
    db.execute("""
        CREATE TABLE IF NOT EXISTS learning_memory (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL REFERENCES student(id),
            kind TEXT NOT NULL,
            text TEXT NOT NULL,
            source TEXT NOT NULL,
            edited INTEGER NOT NULL DEFAULT 0,
            revision INTEGER NOT NULL DEFAULT 1,
            updated_at TEXT NOT NULL
        )
    """)
    db.execute("CREATE INDEX IF NOT EXISTS memory_by_user ON learning_memory(user_id, updated_at)")
    columns = {row["name"] for row in db.execute("PRAGMA table_info(learning_memory)")}
    if "practice_topic" not in columns:
        db.execute("ALTER TABLE learning_memory ADD COLUMN practice_topic TEXT")
        db.execute("ALTER TABLE learning_memory ADD COLUMN level TEXT")
        db.execute("""UPDATE learning_memory SET practice_topic='word',
                      level=CASE WHEN edited=0 THEN 'support' END WHERE source='practice'""")
    # 只留处理过的轮次和关联 ID，不复制原话。删掉记忆后也不再从这些旧发言里重建。
    db.execute("""
        CREATE TABLE IF NOT EXISTS memory_review (
            seq INTEGER NOT NULL REFERENCES dialogue_turn(seq) ON DELETE CASCADE,
            memory_id TEXT NOT NULL,
            suppressed INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(seq, memory_id)
        )
    """)
    if first_install:
        # 仅无画像的旧库从正式作答初始化。已有库内删掉的记忆不能从历史恢复。
        for row in db.execute("SELECT * FROM submission WHERE lesson_id=? ORDER BY rowid", (practice.LESSON,)):
            if row["practice_id"] != PRACTICE["id"]:
                continue
            first = {"correct": row["correct"], "usedHint": row["used_hint"]}
            follow = practice.Round(1, "word", 0).question(follow_up_kind(first))
            second = db.execute(
                "SELECT * FROM submission WHERE user_id=? AND lesson_id=? AND practice_id=?",
                (row["user_id"], practice.LESSON, follow["id"]),
            ).fetchone()
            latest = second or row
            extra = {"correct": second["correct"], "usedHint": second["used_hint"]} if second else None
            level, _ = practice.assessment("word", first, extra)
            record_practice(db, "word", level, {
                "at": latest["created_at"], "correct": latest["correct"], "usedHint": latest["used_hint"],
            }, step=follow_up_kind(first) if second else "first", uid=row["user_id"])


def topic_for(text: str) -> str | None:
    """只合并能明确归到一个课堂重点的记忆。"""
    patterns = {
        "imagery": "抒情|借景|思乡|意象|寄情|情景交融|景物.{0,10}(?:情感|感情|心情|情绪)|归期",
        "word": "炼字|换字|用字|动词|诗眼|颜色变化",
        "place": "地名|方位|地理|位置|远近|方向",
        "reading": "朗读|诵读|节奏|停顿|重音",
    }
    matches = [topic for topic, pattern in patterns.items() if re.search(pattern, text)]
    return matches[0] if len(matches) == 1 else None


def record_practice(db: sqlite3.Connection, topic: str, level: str, record: dict, *,
                    step: str, uid: str | None = None, course_title: str = "") -> None:
    """按专题逐条更新。个人更正优先，独立答对首题后等待迁移题。"""
    if level == "pending":
        return
    uid = uid or store.user_id()
    title = practice.TITLES.get(topic, course_title)
    if topic not in practice.TITLES:
        skills = "、".join(item["label"] for item in record["criteria"] if item["met"])
        missing = "、".join(item["label"] for item in record["criteria"] if not item["met"])
        if level == "mastered":
            text = f"学习{title}时，已能在不同情境独立完成{skills}，可进一步深入。"
        elif level == "review":
            text = f"学习{title}时，巩固后能完成{skills}，下次换个例子再检验。"
        elif missing:
            progress = f"能说明{skills}，" if skills else ""
            text = f"学习{title}时，{progress}还需加强{missing}。"
        else:
            text = f"学习{title}时，借助提示能完成{skills}，还需要独立练习。"
    elif record.get("criteria"):
        text = open_practice.learning_note(title, level, record)
    elif level == "mastered":
        text = f"《泊船瓜洲》的{title}已初步掌握。首题和迁移题都独立答对，能{practice.SKILLS[topic]}。"
    elif level == "review":
        text = f"《泊船瓜洲》的{title}巩固题已独立答对。下次换个情境，再练习{practice.SKILLS[topic]}。"
    else:
        outcome = "借助提示答对" if record["correct"] else "还没答对"
        label = {"first": "首题", "reinforce": "巩固题", "transfer": "迁移题"}[step]
        text = f"《泊船瓜洲》的{title}{label}{outcome}，还需要练习{practice.SKILLS[topic]}。"
    kind = "progress" if level == "mastered" else "difficulty"
    rows = db.execute(
        """SELECT * FROM learning_memory WHERE user_id=? AND
           (practice_topic=? OR (practice_topic IS NULL AND kind='difficulty' AND edited=0))
           ORDER BY practice_topic IS NOT NULL DESC, updated_at DESC""", (uid, topic)
    )
    previous = next((row for row in rows if row["practice_topic"] == topic or topic_for(row["text"]) == topic), None)
    if previous:
        if previous["edited"]:
            return
        db.execute(
            """UPDATE learning_memory SET text=?,kind=?,source='practice',practice_topic=?,level=?,
               updated_at=?,revision=revision+1 WHERE id=?""",
            (text, kind, topic, level, record["at"], previous["id"]),
        )
    else:
        db.execute(
            """INSERT INTO learning_memory(id,user_id,kind,text,source,practice_topic,level,updated_at)
               VALUES (?,?,?,?,'practice',?,?,?)""",
            (uuid4().hex, uid, kind, text, topic, level, record["at"]),
        )


def _items(db: sqlite3.Connection) -> list[dict]:
    rows = db.execute(
        """SELECT id,kind,text,source,edited,revision,updated_at AS updatedAt,practice_topic AS topic,level FROM learning_memory
           WHERE user_id=? ORDER BY updated_at DESC, rowid DESC""", (store.user_id(),)
    )
    return [{**row, "edited": bool(row["edited"])} for row in rows]


def context() -> list[dict]:
    with store.db() as db:
        items = _items(db)
    return [{key: item[key] for key in ("id", "kind", "text", "source", "edited", "topic", "level")
             if item[key] is not None and not (item["edited"] and key in ("topic", "level"))} for item in items]


def _pending(db: sqlite3.Connection, limit: int) -> list[sqlite3.Row]:
    return db.execute(
        """SELECT seq,question,channel,created_at FROM dialogue_turn AS t
           WHERE user_id=? AND NOT EXISTS(SELECT 1 FROM memory_review WHERE seq=t.seq AND memory_id='')
           ORDER BY seq DESC LIMIT ?""", (store.user_id(), limit),
    ).fetchall()


def _snapshot(db: sqlite3.Connection) -> dict:
    return {"items": _items(db), "pending": bool(_pending(db, 1))}


def _compact(text: str) -> str:
    return re.sub(r"[\s，。！？、；：‘’“”「」,.!?;:'\"·]+", "", text).casefold()


def record_notes(
    db: sqlite3.Connection, messages: list[sqlite3.Row], notes: list[llm.MemoryNote], *, historical: bool = False,
) -> None:
    """核对每条摘要的原文依据，只保存本次确有证据的变化。"""
    uid = store.user_id()
    saved = {item["id"]: item for item in _items(db)}
    texts = {_compact(item["text"]): item["id"] for item in saved.values()}
    for note in notes:
        evidence = _compact(note.evidence)
        text = _compact(note.text)
        if len(evidence) < 2 or len(text) < 3:
            continue
        matches = [row for row in messages if evidence in _compact(row["question"])]
        if not matches:
            continue
        latest = matches[0]
        memory_id = texts.get(text) or note.id
        if memory_id:
            original = saved.get(memory_id)
            if not original or original["kind"] != note.kind:
                continue
            if not historical and not original["edited"] and original["source"] != "practice" and text not in texts:
                db.execute(
                    """UPDATE learning_memory SET text=?,source=?,updated_at=?,revision=revision+1
                       WHERE user_id=? AND id=?""",
                    (note.text, latest["channel"], latest["created_at"], uid, memory_id),
                )
        else:
            memory_id = uuid4().hex
            db.execute(
                """INSERT INTO learning_memory(id,user_id,kind,text,source,updated_at)
                   VALUES (?,?,?,?,?,?)""",
                (memory_id, uid, note.kind, note.text, latest["channel"], latest["created_at"]),
            )
        texts[text] = memory_id
        db.executemany(
            "INSERT OR IGNORE INTO memory_review(seq,memory_id) VALUES (?,?)",
            [(row["seq"], memory_id) for row in matches],
        )
    # 空结果也标记已整理。模型暂时不可用时不会走到这里，保留稍后重试的机会。
    db.executemany(
        "INSERT OR IGNORE INTO memory_review(seq,memory_id) VALUES (?,'')",
        [(row["seq"],) for row in messages],
    )


@router.get("")
def read_memories() -> dict:
    with store.db() as db:
        return _snapshot(db)


@router.post("/review")
def review() -> dict:
    with student_lock():
        with store.db() as db:
            pending = _pending(db, 30)
            if not pending:
                return _snapshot(db)
        notes = llm.review_memories([row["question"] for row in reversed(pending)], context())
        if notes is None:
            raise HTTPException(503, "暂时无法整理之前的交流，请稍后重试。")
        with store.db(write=True) as db:
            record_notes(db, pending, notes, historical=True)
            return _snapshot(db)


class EditMemory(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, strict=True)
    text: str = Field(min_length=1, max_length=120)
    revision: int = Field(ge=1)


def _change(memory_id: str, revision: int, text: str | None) -> dict:
    uid = store.user_id()
    with student_lock(), store.db(write=True) as db:
        row = db.execute(
            "SELECT text,revision FROM learning_memory WHERE user_id=? AND id=?", (uid, memory_id)
        ).fetchone()
        if not row:
            raise HTTPException(404, "这条记忆已不存在，请重新读取。")
        if row["text"] == text:
            return _snapshot(db)
        if row["revision"] != revision:
            raise HTTPException(409, "这条记忆已在别处更新，请重新读取。")
        if text is None:
            db.execute("DELETE FROM learning_memory WHERE user_id=? AND id=?", (uid, memory_id))
        else:
            db.execute(
                """UPDATE learning_memory SET text=?, edited=1, level=NULL, revision=revision+1, updated_at=?
                   WHERE user_id=? AND id=?""", (text, store.now(), uid, memory_id)
            )
        # 更正或删除后，原始证据和老师可能复述过偏好的旧回复都退出短期上下文。
        # 聊天记录仍可回看，其他学生问题、课表和作答依据继续可用。
        db.execute("UPDATE memory_review SET suppressed=? WHERE memory_id=?", (HIDE_TURN, memory_id))
        db.execute(
            """INSERT OR IGNORE INTO memory_review(seq,memory_id,suppressed)
               SELECT seq,'reply',? FROM dialogue_turn WHERE user_id=? ORDER BY seq DESC LIMIT ?""",
            (HIDE_REPLY, uid, RECENT_TURNS),
        )
        return _snapshot(db)


@router.put("/{memory_id}")
def edit_memory(memory_id: str, body: EditMemory) -> dict:
    return _change(memory_id, body.revision, body.text)


@router.delete("/{memory_id}")
def delete_memory(memory_id: str, revision: int = Query(ge=1)) -> dict:
    return _change(memory_id, revision, None)
