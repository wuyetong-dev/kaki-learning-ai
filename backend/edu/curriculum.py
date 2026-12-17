"""大学语文学习方向、学生当前选择和已确认的课程标识。"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from uuid import uuid4

from fastapi import HTTPException

BASE = "bocaing-zhou"
BASE_TITLE = "泊船瓜洲"
BASE_COURSE = "古典诗词鉴赏"

# 可选的教学路径，未备课的章节只显示选题，不计入已有资源。
def _course(course: str, chapters: str, prerequisite: str = "", *, general: bool = False) -> dict:
    return {"track": "大学语文通识" if general else "汉语言文学", "course": course,
            "chapters": chapters.split("、"), "prerequisites": prerequisite.split("、") if prerequisite else []}


CATALOG = [
    _course(BASE_COURSE, "泊船瓜洲、诗经·蒹葭、春江花月夜、登高、声声慢、念奴娇·赤壁怀古", general=True),
    _course("文言文精读", "师说、劝学、鸿门宴、兰亭集序、赤壁赋、项脊轩志", general=True),
    _course("现代文学阅读", "背影、故乡、荷塘月色、边城、雷雨、再别康桥", general=True),
    _course("阅读与表达", "段落结构与主旨、叙事视角、论点与论据、读书报告、演讲与口头表达", general=True),
    _course("应用写作", "通知与请示、求职信、调查报告、学术摘要与引用", general=True),
    _course("古代汉语", "汉字的结构与六书、古今异义、通假字、词类活用、文言虚词、判断句与被动句、宾语前置、古籍断句与翻译"),
    _course("现代汉语", "普通话语音、汉字与书写、语素与构词、词类辨析、短语结构、句法分析、复句、修辞"),
    _course("古文字学", "甲骨文、金文、简帛文字、篆书与隶变、汉字源流", "古代汉语"),
    _course("中国古代文学", "先秦文学、诗经与楚辞、诸子散文、史记、汉赋、魏晋南北朝文学、唐诗、宋词、元杂剧、明清小说"),
    _course("中国现当代文学", "五四新文学、鲁迅小说、阿Q正传、现代诗歌、现代戏剧、乡土文学、当代小说"),
    _course("外国文学", "古希腊悲剧、莎士比亚戏剧、浪漫主义文学、现实主义小说、现代主义文学"),
    _course("文学理论", "文学与审美、意象与意境、叙事学、文学接受、文学批评方法"),
    _course("语言学概论", "语言符号、音位与音系、语义关系、语言接触与演变、社会语言学", "现代汉语"),
    _course("古典文献学", "目录学、版本学、校勘学、训诂学、古籍整理", "古代汉语"),
    _course("基础写作", "观察与选材、记叙与描写、议论文写作、文学评论、论文选题与提纲"),
    _course("汉语史", "上古汉语、中古汉语、近代汉语、语音演变、汉语语法史", "古代汉语、现代汉语"),
]
CHAPTERS = {title: entry["course"] for entry in CATALOG for title in entry["chapters"]}
WORKS = {title for title, course in CHAPTERS.items() if course in (BASE_COURSE, "文言文精读", "现代文学阅读")}
ALIASES = ["大学语文", "中国古代文学史", "中国现代文学", "中国当代文学", "古代文学史", "古代文学", "写作学", "汉字学", "音韵学"]
BOOK = re.compile(r"《([^《》\r\n]{1,70})》")
INTENT = re.compile(r"想学|想读|复习|自学|预习|要学|想上|上课|备课|学习|想听|带我|讲解|给我讲|精读|教我|学的是|请讲|课上|换成|换到|排课|安排|选修|在学|这门课|讲讲|上.+课|读一下|学一下|学一学|上次学的|找.{0,30}(?:资料|视频|课件)")
NEGATED = re.compile(r"不(?:想|要|再|用)?(?:学|读|讲|上)|取消|假如|举例来说|如果我")


def course_id(name: str) -> str:
    return "base-" + hashlib.sha256(name.encode()).hexdigest()[:16]


def versions(c: sqlite3.Connection, kind: str, *, live: bool = False) -> dict[str, dict]:
    """待审修订不覆盖学生正在读的版本。下架操作也有独立的版本号。"""
    rows = c.execute(
        """SELECT id, revision, state, data, note, changed FROM catalog_revision cr
           WHERE kind=? AND revision=(
               SELECT MAX(revision) FROM catalog_revision
               WHERE id=cr.id AND (?=0 OR state IN ('published','offline'))
           ) ORDER BY rowid""", (kind, live))
    return {row["id"]: {**json.loads(row["data"]), "id": row["id"], "revision": row["revision"],
                        "status": row["state"], "note": row["note"], "changed": row["changed"]} for row in rows}


def course_entries(c: sqlite3.Connection) -> dict[str, dict]:
    rows = {course_id(item["course"]): {**item, "id": course_id(item["course"]), "status": "published",
                                       "revision": 0} for item in CATALOG}
    rows.update(versions(c, "course"))
    return rows


def catalog(c: sqlite3.Connection | None = None) -> list[dict]:
    if c is None:
        from . import store
        if not store.active_user.get(None):
            return CATALOG
        with store.db() as conn:
            return catalog(conn)
    return [{key: item[key] for key in ("course", "track", "chapters", "prerequisites")}
            for item in course_entries(c).values() if item["status"] == "published"]


def chapter_map(items: list[dict] | None = None) -> dict[str, str]:
    return {title: entry["course"] for entry in (catalog() if items is None else items)
            for title in entry["chapters"]}


def course_names(items: list[dict] | None = None) -> list[str]:
    return [entry["course"] for entry in (catalog() if items is None else items)] + ALIASES


def syllabus(course: str) -> dict | None:
    """整门课程交给老师分次安排，具体篇目仍以学生本次选择为准。"""
    items = catalog()
    if course == "大学语文":
        return {"course": course, "prerequisites": [],
                "chapters": [item["course"] for item in items if item["track"] == "大学语文通识"]}
    return next((item for item in items if item["course"] == course), None)

SCHEMA = """
CREATE TABLE IF NOT EXISTS study_profile (
    user_id TEXT PRIMARY KEY REFERENCES student(id), major TEXT NOT NULL,
    level TEXT NOT NULL, lesson_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS study_course (
    id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES student(id),
    title TEXT NOT NULL, course TEXT NOT NULL, goal TEXT NOT NULL, upload_key TEXT NOT NULL,
    created_at TEXT NOT NULL, is_work INTEGER NOT NULL DEFAULT 0, UNIQUE(user_id,title,course,upload_key)
);
CREATE TABLE IF NOT EXISTS study_material (
    id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES student(id), lesson_id TEXT NOT NULL,
    title TEXT NOT NULL, kind TEXT NOT NULL, source TEXT NOT NULL, url TEXT NOT NULL,
    body TEXT NOT NULL, origin TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS materials_by_user ON study_material(user_id,lesson_id);
CREATE TABLE IF NOT EXISTS catalog_revision (
    id TEXT NOT NULL, revision INTEGER NOT NULL, kind TEXT NOT NULL,
    state TEXT NOT NULL, data TEXT NOT NULL, note TEXT NOT NULL, changed TEXT NOT NULL,
    PRIMARY KEY(id,revision)
);
"""


def profile(c: sqlite3.Connection, uid: str) -> dict:
    row = c.execute("SELECT * FROM study_profile WHERE user_id=?", (uid,)).fetchone()
    return dict(row) if row else {"major": "", "level": "", "lesson_id": BASE}


def label(c: sqlite3.Connection, uid: str, lesson_id: str) -> str:
    if lesson_id == BASE:
        return "泊船瓜洲 · 诗词炼字"
    row = c.execute("SELECT title,course FROM study_course WHERE user_id=? AND id=?", (uid, lesson_id)).fetchone()
    if not row:
        raise HTTPException(404, "没有这节课。")
    return " · ".join(dict.fromkeys(row))


def target(c: sqlite3.Connection, uid: str, lesson_id: str | None = None) -> dict:
    student = profile(c, uid)
    lesson_id = lesson_id or student["lesson_id"]
    if lesson_id == BASE:
        data = {"id": BASE, "title": BASE_TITLE, "course": BASE_COURSE,
                "goal": "读懂四句之间的位置移动，说清「绿」字为什么比「到」「过」更好。", "prepared": True}
    else:
        row = c.execute(
            """SELECT id,title,course,goal,upload_key,is_work,
               (SELECT exercise IS NOT NULL FROM practice_round WHERE user_id=? AND lesson_id=sc.id
                ORDER BY number DESC LIMIT 1) AS prepared FROM study_course sc WHERE user_id=? AND id=?""",
            (uid, uid, lesson_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "没有这节课，请在我的课程里重新选择。")
        data = {**row, "prepared": bool(row["prepared"]), "uploaded": bool(row["upload_key"]),
                "is_work": bool(row["is_work"]) or row["title"] in WORKS}
        if row["upload_key"].startswith("section:"):
            data["materialSection"] = True
        del data["upload_key"]
    return {**data, "major": student["major"], "level": student["level"]}


def select(c: sqlite3.Connection, uid: str, choice: dict, *, upload_key: str = "", activate: bool = True) -> dict:
    old = profile(c, uid)
    major = choice.get("major", old["major"]).strip()[:60]
    level = choice.get("level", old["level"]).strip()[:30]
    lesson_id = choice.get("id")
    raw_title = choice.get("title", "").strip()
    title = raw_title.strip("《》").strip()[:100]
    is_work = bool(choice.get("is_work") or BOOK.fullmatch(raw_title) or title in WORKS)
    goal = choice.get("goal", "").strip()[:180]
    if lesson_id:
        label(c, uid, lesson_id)
        if goal and lesson_id != BASE:
            c.execute("UPDATE study_course SET goal=? WHERE id=? AND user_id=?", (goal, lesson_id, uid))
    elif title == BASE_TITLE and not upload_key:
        lesson_id = BASE
    elif title:
        course = choice.get("course", "").strip()[:70]
        if not course and not upload_key:
            # 先前在专业课下点过的篇目，再提篇名时复用同一份进度。
            known = c.execute(
                """SELECT course FROM study_course WHERE user_id=? AND title=? AND upload_key=''
                   ORDER BY rowid DESC LIMIT 1""", (uid, title)
            ).fetchone()
            course = known["course"] if known else ""
        if not course:
            items = catalog(c)
            course = chapter_map(items).get(title) or (title if title in course_names(items) else "大学语文")
        row = c.execute(
            "SELECT id,goal FROM study_course WHERE user_id=? AND title=? AND course=? AND upload_key=?",
            (uid, title, course, upload_key),
        ).fetchone()
        if row:
            lesson_id = row["id"]
            if goal and goal != row["goal"]:
                c.execute("UPDATE study_course SET goal=? WHERE id=? AND user_id=?", (goal, lesson_id, uid))
        else:
            from .store import now
            lesson_id = "study-" + uuid4().hex
            goal = goal or f"学习{title}，用自己的话解释重点并完成练习。"
            c.execute("""INSERT INTO study_course(id,user_id,title,course,goal,upload_key,created_at,is_work)
                         VALUES(?,?,?,?,?,?,?,?)""", (lesson_id, uid, title, course, goal, upload_key, now(), is_work))
    else:
        lesson_id = old["lesson_id"]
    if is_work and lesson_id != BASE:
        c.execute("UPDATE study_course SET is_work=1 WHERE id=? AND user_id=? AND is_work=0", (lesson_id, uid))
    if not activate:
        return target(c, uid, lesson_id)
    c.execute(
        """INSERT INTO study_profile(user_id,major,level,lesson_id) VALUES(?,?,?,?)
           ON CONFLICT(user_id) DO UPDATE SET major=excluded.major,level=excluded.level,lesson_id=excluded.lesson_id""",
        (uid, major, level, lesson_id),
    )
    return target(c, uid, lesson_id)


def _explicit(text: str, candidates: list[str]) -> str:
    return next((item for item in sorted(candidates, key=len, reverse=True) if item in text), "")


def _named_topic(request: str) -> str:
    """允许直接点目录外的短标题，避免把疑问、时间和个人叙述发给检索网站。"""
    match = re.search(
        r"(?:想要?学(?:习)?|要学|自学|选修|想读|预习|复习|讲讲|讲解|换成|换到|教我)"
        r"\s*([\u3400-\u9fffA-Za-z·]{2,32})(?:[，；。！,]|$)", request,
    )
    if not match:
        return ""
    title = re.sub(r"(?:这门课|这篇文章|这篇课文|这首诗|的入门课|吧|吗)$", "", match[1])
    if re.search(r"我|你|他|老师|专业|学校|姓名|时间|每周|每天|小时|分钟|计划|安排|一下|这[个篇道首节]|怎么|什么|为何|为什么|能不能|上次|哪[里个篇门]|^习|^会", title):
        return ""
    return title


def request_from(text: str, current: dict, parsed: dict | None = None) -> dict:
    """模型解析自由表达。专业、课程和篇名必须在本次学生发言中有直接依据。"""
    parsed = parsed or {}
    fields = {k: v.strip() for k, v in parsed.items() if isinstance(v, str) and v.strip() and v.strip() in text}
    result = {}
    major = re.search(r"(?:我是|我读的是|我的专业是|我学的是|我就读于|我在读|专业是)(?:一名)?(?:大[一二三四])?([\u3400-\u9fff]{2,24}?)专业", text)
    level = re.search(r"大[一二三四五]|研[一二三]|本科[一二三四]年级|研究生", text)
    if major:
        result["major"] = major[1]
    elif fields.get("major") and re.search(r"我|本人|专业", text):
        result["major"] = fields["major"][:60]
    elif "汉语言文学" in text and re.search(r"我是|专业|我读|我学", text):
        result["major"] = "汉语言文学"
    if level or fields.get("level"):
        result["level"] = level[0] if level else fields["level"][:30]

    clauses = [s for s in re.split(r"[。；，,！\n]", text) if not NEGATED.search(s)]
    request = "，".join(clauses)
    books = BOOK.findall(request)
    items = catalog()
    names = course_names(items)
    chapters = chapter_map(items)
    course = _explicit(request, names) or fields.get("course", "")
    if course not in request:
        course = ""
    chapter = _explicit(request, list(chapters))
    standalone = request.strip(" ，。？！")
    if not (INTENT.search(request) or re.search(r"(?:^|，|今天|我们|现在|开始|请|先|点|点半)(?:学|读|讲)", request)
            or standalone in chapters or standalone in names or BOOK.fullmatch(standalone) or fields.get("title")):
        return result
    if len(books) > 1:
        return result
    title = books[0] if books else ""
    if not title and fields.get("title") and fields["title"] in request:
        title = fields["title"].strip("《》")[:70]
    if not title and chapter and (not course or chapter not in course):
        title = chapter
    if not title and course:
        title = course
    if not title:
        title = _named_topic(request)
    if not title or not re.search(r"[\u3400-\u9fffA-Za-z]", title):
        return result
    if title in {"语文", "汉语言文学", "借景抒情", "炼字", "朗读", "古诗", "古诗词", "阅读理解", "诗词鉴赏",
                 "今天", "之前的内容", "重点", "课文", "阅读", "内容", "文章", "资料", "课程", "古文", "这门课"}:
        return result
    same = current["title"] == title
    if books and title not in names:
        result["is_work"] = True
    if same and (not course or current.get("course") == course):
        return {**result, "id": current["id"]}
    result.update(title=title, course=course)
    return result
