"""按教学内容版本抽查。原稿依旧由学习库管理，后台仅保存复核结论。"""
from __future__ import annotations

import json
import re
import sqlite3
from typing import Literal

from fastapi import HTTPException

from . import curriculum, preparation, product
from .lesson import PRACTICE

SampleKind = Literal["lesson", "question", "grade"]
_PRIVATE = re.compile(
    r"[\w.+-]+@[\w.-]+\.[a-zA-Z]+|https?://[^\s，。]+|(?:\+?86[ -]?)?1[3-9](?:[ -]?\d){9}"
    r"|\d{6,}[xX]?|(?:(?:姓名|学号|我叫|电话|微信|QQ|邮箱|住址|身份证|token|api[_ -]?key)\s*[:：是=]?"
    r"|(?:账号|密码)(?:\s*[:：是=]|\s+|(?=[A-Za-z0-9])))\s*[^\s，。；、]+"
    r"|(?:sk-|Bearer\s+)[a-zA-Z0-9_.-]{8,}|[a-zA-Z0-9_-]{24,}", re.I,
)


def scrub(text: str, name: str | None = None) -> str:
    if name:
        text = re.sub(re.escape(name), "〔已隐去〕", text, flags=re.I)
    return _PRIVATE.sub("〔已隐去〕", text)


def _object(value: str | None) -> dict:
    try:
        parsed = json.loads(value) if value else {}
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


# 只读现有教学产物。上传课与无法确认来源的自选课不进入抽查。
_UNLOCKED = """
    LEFT JOIN study_course sc ON sc.user_id=r.user_id AND sc.id=r.lesson_id
    WHERE (r.lesson_id=:base OR sc.upload_key='')
"""
_COURSE = "CASE WHEN r.lesson_id=:base THEN '泊船瓜洲' ELSE sc.title END"
_QUERIES = {
    "lesson": f"""
        SELECT r.rowid AS seq,r.user_id,{_COURSE} AS course,'课堂讲义' AS label,
               json_extract(r.exercise,'$.plan.segments') AS payload,NULL AS stamp
        FROM practice_round r {_UNLOCKED}
        AND CASE WHEN json_valid(r.exercise) THEN json_type(r.exercise,'$.plan.segments')='array' END
        UNION ALL
        SELECT rowid,user_id,'泊船瓜洲','备课讲稿',plan,NULL FROM prepared_lesson
        WHERE json_valid(plan)
    """,
    "question": f"""
        SELECT r.rowid AS seq,r.user_id,{_COURSE} AS course,
               CASE q.key WHEN 'first' THEN '随堂练习' WHEN 'transfer' THEN '迁移练习' ELSE '巩固练习' END AS label,
               q.value AS payload,NULL AS stamp
        FROM practice_round r JOIN json_each(CASE WHEN json_valid(r.exercise) THEN r.exercise END) q
        {_UNLOCKED} AND q.key IN ('first','transfer','reinforce') AND q.type='object'
    """,
    "grade": f"""
        SELECT r.rowid AS seq,r.user_id,{_COURSE} AS course,'批改记录' AS label,r.id AS payload,r.created_at AS stamp
        FROM submission r {_UNLOCKED}
    """,
}


def _key(kind: str, uid: str, seq: int, data: str) -> str:
    # 交卷后题目可能增加追问，原题复核仍有效。重新备课产生的新讲稿另行复核。
    return product.digest(f"{kind}:{uid}:{seq}:{data}")[:32]


def sample_options(c: sqlite3.Connection, uid: str) -> list[dict]:
    rows = c.execute(
        f"""SELECT r.rowid AS seq, r.id, r.created_at, {_COURSE} AS course FROM submission r
            {_UNLOCKED} AND r.user_id=:uid ORDER BY r.rowid DESC LIMIT 20""",
        {"base": curriculum.BASE, "uid": uid},
    ).fetchall()
    return [{"id": _key("grade", uid, row["seq"], row["id"]),
             "label": f"{row['course']} · {row['created_at'].replace('T', ' ')}"} for row in rows]


def _query(c: sqlite3.Connection, kind: SampleKind) -> str:
    c.create_function("sample_key", 4, _key, deterministic=True)
    return f"""WITH source AS ({_QUERIES[kind]}),
        samples AS (
            SELECT sample_key(:kind,user_id,seq,payload) AS ref,* FROM source
        )
    """


def _title(row: sqlite3.Row) -> str:
    return scrub(row["course"], row["name"]) + " · " + row["label"]


def page_samples(c: sqlite3.Connection, kind: SampleKind, status: str, page: int) -> dict:
    query = _query(c, kind)
    rows = c.execute(
        query + """
        SELECT s.ref,s.course,s.label,s.stamp,u.name,r.verdict,r.updated_at,COUNT(*) OVER() AS total
        FROM samples s JOIN student u ON u.id=s.user_id LEFT JOIN product_review r ON r.id=s.ref
        WHERE :status='' OR COALESCE(r.verdict,'待复核')=:status
        ORDER BY r.verdict IS NOT NULL,s.seq DESC,s.label LIMIT 20 OFFSET :offset""",
        {"base": curriculum.BASE, "kind": kind, "status": status, "offset": (page-1)*20},
    ).fetchall()
    return {"items": [
        {"id": row["ref"], "kind": kind, "title": _title(row), "created": row["stamp"],
         "verdict": row["verdict"] or "待复核", "updated": row["updated_at"]} for row in rows
    ], "total": rows[0]["total"] if rows else 0}


def _lesson(payload: str, label: str) -> list:
    if label == "备课讲稿":
        try:
            plan = preparation.Plan.model_validate_json(payload)
        except ValueError:
            return []
        return preparation.script_for(plan, PRACTICE)[:-1]
    return json.loads(payload)


def _question_fields(item: dict) -> list[tuple]:
    verse = item.get("verse") if isinstance(item.get("verse"), dict) else {}
    # 迁移题可能使用其他诗篇，保留出题时存档的出处。
    title = verse.get("title")
    source = f"{verse.get('author') or ''}《{title}》" if isinstance(title, str) and title else ""
    fields = [
        ("题目", item.get("prompt")), ("原题", item.get("originalPrompt")),
        ("选段出处", source), ("选段", verse.get("text")),
    ]
    for option in item.get("options") or []:
        if isinstance(option, dict):
            label = "正确选项" if option.get("id") == item.get("correct") else "选项"
            fields.append((label, option.get("text")))
    fields += [("解题提示", item.get("hint")), ("参考依据", item.get("guide"))]
    rubric = item.get("rubric")
    if isinstance(rubric, dict):
        fields.extend((f"标准 · {key}", value) for key, value in rubric.items())
    return fields


def _grading_fields(c: sqlite3.Connection, uid: str, submission: str) -> list[tuple]:
    grade = c.execute(
        "SELECT question,response,correct,used_hint,option_id FROM submission WHERE user_id=? AND id=?",
        (uid, submission),
    ).fetchone()
    if not grade:
        return []
    question = _object(grade["question"])
    result = _object(grade["response"])
    fields = _question_fields(question)
    if result:
        fields.append(("作答节选", str(result.get("answer") or "")[:500]))
        for part in result.get("criteria") or []:
            if isinstance(part, dict):
                state = "达到" if part.get("met") else "未达到"
                fields.append((f"{part.get('label','')} · {state}", part.get("comment") or state))
        fields.append(("评语", result.get("explain")))
    else:
        choice = grade["option_id"]
        for option in question.get("options") or []:
            if isinstance(option, dict) and option.get("id") == choice:
                fields.append(("学生选择", option.get("text")))
        explanation = question.get("explain")
        if isinstance(explanation, dict):
            fields.append(("评语", explanation.get(choice)))
    fields.append(("批改结果", "答对" if grade["correct"] else "未答对"))
    fields.append(("提示使用", "已使用" if grade["used_hint"] else "未使用"))
    return fields


def get_sample(c: sqlite3.Connection, kind: SampleKind, ref: str) -> dict:
    row = c.execute(
        _query(c, kind) + """
        SELECT s.*,u.name,r.note,r.verdict,r.action,r.revision,r.updated_at
        FROM samples s JOIN student u ON u.id=s.user_id LEFT JOIN product_review r ON s.ref=r.id
        WHERE s.ref=:ref""",
        {"base": curriculum.BASE, "kind": kind, "ref": ref},
    ).fetchone()
    if not row:
        raise HTTPException(404, "这份教学内容已变更或不可用，请刷新列表。")
    if kind == "lesson":
        fields = []
        for part in _lesson(row["payload"], row["label"]):
            if isinstance(part, dict):
                fields.append((part.get("label") or "讲稿", part.get("narration")))
                lines = part.get("lines")
                if isinstance(lines, list):
                    fields.append(("板书", "\n".join(line for line in lines if isinstance(line, str))))
    elif kind == "question":
        fields = _question_fields(_object(row["payload"]))
    else:
        fields = _grading_fields(c, row["user_id"], row["payload"])
    content = [{"label": scrub(label, row["name"]), "text": scrub(text, row["name"])}
               for label, text in fields if isinstance(label, str) and isinstance(text, str) and text]
    return {"id": ref, "kind": kind, "title": _title(row), "content": content,
            "revision": row["revision"] or 0, "verdict": row["verdict"] or "",
            "note": row["note"] or "", "action": row["action"] or "", "updated": row["updated_at"]}
