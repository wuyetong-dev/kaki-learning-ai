"""已审核公共资料按课程、章节挂接，不复制进个人材料表。"""
from __future__ import annotations

import sqlite3

from . import curriculum, store

def entries(c: sqlite3.Connection, *, live: bool = False) -> dict[str, dict]:
    # 基础课配套原件有固定段号和交卷条件，运营端仅管理其发布状态。
    items = {
        row["id"]: {**row, "revision": 0, "courseId": curriculum.course_id(curriculum.BASE_COURSE),
                    "chapter": curriculum.BASE_TITLE, "status": "published", "body": "", "url": ""}
        for row in c.execute("SELECT * FROM resource")
    }
    for rid, version in curriculum.versions(c, "resource", live=live).items():
        items[rid] = {**items.get(rid, {}), **version}
    return items


def visible(item: dict, courses: dict[str, dict]) -> bool:
    course = courses.get(item["courseId"])
    return bool(course and course["status"] == "published" and item["status"] == "published"
                and (not item["chapter"] or item["chapter"] in course["chapters"]))


def published(lesson_id: str = "", rid: str = "") -> list[dict]:
    """学生只可按自己的课位查询；全部课程可浏览其他已发布的公共资料。"""
    with store.db() as c:
        c.execute("BEGIN")
        lessons = {(curriculum.BASE_COURSE, curriculum.BASE_TITLE): curriculum.BASE}
        lessons.update({
            (row["course"], row["title"]): row["id"]
            for row in c.execute(
                "SELECT id,course,title FROM study_course WHERE user_id=? AND upload_key=''",
                (store.user_id(),))
        })
        subject = next((pair for pair, key in lessons.items() if key == lesson_id), None)
        if lesson_id and not subject:
            return []
        courses = curriculum.course_entries(c)
        result = []
        for item in entries(c, live=True).values():
            if (rid and item["id"] != rid) or not visible(item, courses):
                continue
            course = courses[item["courseId"]]["course"]
            chapter = item["chapter"]
            if subject and (subject[0] != course or chapter and subject[1] != chapter):
                continue
            result.append({**item, "course": course,
                           "lessonId": lesson_id or lessons.get((course, chapter or course))})
        return result


def metadata(item: dict) -> dict:
    # 仅投影学生字段，审核笔记、内部版本及退回原因不出现在资源详情或检索结果中。
    course, chapter = item["course"], item["chapter"]
    category = " · ".join(filter(None, (course, chapter)))
    return {
        "id": item["id"], "lessonId": item["lessonId"], "kind": item["kind"],
        "title": item["title"], "url": item["url"], "source": item["source"], "license": item["license"],
        "category": item.get("category", category), "meta": item.get("meta", category),
        "publicCourse": course, "publicChapter": chapter,
    }


def chunks(item: dict) -> list[dict]:
    if item["id"].startswith("r-"):
        with store.db() as c:
            return [dict(row) for row in c.execute(
                "SELECT id,ord,text FROM chunk WHERE resource_id=? ORDER BY ord", (item["id"],))]
    from .courses import _chunks
    return _chunks({**item, "id": f"{item['id']}-v{item['revision']}"}) if item["body"] else []


def teaching_sources(lesson_id: str) -> list[dict]:
    result = []
    for item in published(lesson_id):
        if item["kind"] not in {"阅读材料", "讲义"} or not item["body"]:
            continue
        # 只有经过原文审核的章节材料可以作为精读篇目的文本依据。
        source = "原文" if item["original"] else "公共资料 · " + item["source"]
        result.append({"title": item["title"], "source": source, "kind": item["kind"],
                       "text": item["body"], "id": item["id"], "revision": item["revision"]})
    return sorted(result, key=lambda row: row["source"] != "原文")
