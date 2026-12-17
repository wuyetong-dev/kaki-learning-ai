"""运营端维护课程目录和公共资料。学生上传与学习证据不进入公开编辑流程。"""
from __future__ import annotations

import json
import sqlite3
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from . import curriculum, product, public_materials, store

router = APIRouter(prefix="/api/product/catalog",
                   dependencies=[Depends(product.same_site), Depends(product.authorized)])

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=70)]


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    revision: int = Field(ge=0)


class Course(Change):
    course: Name
    track: Literal["汉语言文学", "大学语文通识"]
    chapters: list[Name] = Field(min_length=1, max_length=100)
    prerequisites: list[Name] = Field(max_length=24)
    status: Literal["published", "offline"]


class Resource(Change):
    title: str = Field(min_length=1, max_length=140)
    courseId: Name
    chapter: str = Field(default="", max_length=70)
    kind: Literal["阅读材料", "讲义", "教学视频", "文件"]
    url: str = Field(default="", max_length=1600)
    source: str = Field(min_length=1, max_length=160)
    license: str = Field(min_length=1, max_length=100)
    body: str = Field(default="", max_length=40000)
    original: bool = False


class Review(Change):
    status: Literal["published", "returned", "offline"]
    note: str = Field(default="", max_length=400)


def _check(entries: dict, key: str, revision: int) -> dict:
    if key == "new" and revision == 0:
        return {}
    if key not in entries:
        raise HTTPException(404, "没有这条记录。")
    if entries[key]["revision"] != revision:
        raise HTTPException(409, "另一处已经更新，请刷新页面核对最新版本。")
    return entries[key]


def _save(c: sqlite3.Connection, kind: str, key: str, revision: int, status: str,
          data: dict, note: str = "") -> dict:
    if key == "new":
        key = ("pub-" if kind == "resource" else "course-") + uuid4().hex
    c.execute(
        """INSERT INTO catalog_revision(id,revision,kind,state,data,note,changed)
           VALUES (?,?,?,?,?,?,?)""",
        (key, revision + 1, kind, status, json.dumps(data, ensure_ascii=False), note, store.now()))
    return {"id": key, "revision": revision + 1, "status": status}


@router.get("")
def index() -> dict:
    with store.db() as c:
        c.execute("BEGIN")
        courses = curriculum.course_entries(c)
        current = public_materials.entries(c, live=True)
        resources = public_materials.entries(c)
        for key, row in resources.items():
            active = current.get(key)
            row["online"] = bool(active and active["status"] == "published")
            row["visible"] = bool(active and public_materials.visible(active, courses))
            if row["online"] and row["revision"] != active["revision"]:
                row["publishedTitle"] = active["title"]
            if key.startswith("r-"):
                row["body"] = "\n\n".join(part["text"] for part in c.execute(
                    "SELECT text FROM chunk WHERE resource_id=? ORDER BY ord", (key,)))
        return {"courses": list(courses.values()), "resources": list(resources.values())}


@router.put("/courses/{key}")
def save_course(key: str, body: Course) -> dict:
    data = body.model_dump(exclude={"revision", "status"})
    chapters = [name.strip("《》").strip() for name in body.chapters]
    if not all(chapters) or len(set(chapters)) != len(chapters):
        raise HTTPException(400, "章节名称要填写完整，同一门课内不能重名。")
    if body.course in body.prerequisites or len(body.prerequisites) != len(set(body.prerequisites)):
        raise HTTPException(400, "先修内容不能重复或包含本课名称。")
    data["chapters"] = chapters
    with store.db(write=True) as c:
        courses = curriculum.course_entries(c)
        old = _check(courses, key, body.revision)
        if key.startswith("base-") and body.course != old["course"]:
            raise HTTPException(400, "内置课程名称已与历史教学关联，可修改章节和先修内容。")
        if body.course in curriculum.ALIASES or any(
                item["course"] == body.course and item["id"] != key for item in courses.values()):
            raise HTTPException(409, "这个课程名已使用，请编辑原课程或换一个名称。")
        if (curriculum.BASE_TITLE in chapters) != (body.course == curriculum.BASE_COURSE):
            raise HTTPException(400, "《泊船瓜洲》与基础课堂关联，请保留在古典诗词鉴赏中。")
        return _save(c, "course", key, body.revision, body.status, data)


def _check_link(url: str) -> None:
    try:
        parts = urlsplit(url)
        if (parts.scheme == "https" and parts.hostname and parts.username is None
                and parts.port != 0 and "\\" not in url and not any(ord(ch) < 33 for ch in url)):
            return
    except ValueError:
        pass
    raise HTTPException(400, "请填写完整的 HTTPS 链接，去掉空格和账号信息。")


def _check_lesson(c: sqlite3.Connection, item: dict, *, publish: bool = False) -> None:
    subject = curriculum.course_entries(c).get(item["courseId"])
    if not subject or item["chapter"] and item["chapter"] not in subject["chapters"]:
        raise HTTPException(400, "课程目录已调整，请重新选择章节。")
    if publish and subject["status"] != "published":
        raise HTTPException(400, "请先上架这门课，再发布资料。")


@router.put("/resources/{key}")
def submit_resource(key: str, body: Resource) -> dict:
    if key.startswith("r-"):
        raise HTTPException(400, "配套原件的段落与练习相互关联，可管理上架状态。")
    if body.url:
        _check_link(body.url)
    if body.kind in {"教学视频", "文件"} and not body.url:
        raise HTTPException(400, "请填写视频播放页或文件的 HTTPS 链接。")
    if not body.body and not body.url:
        raise HTTPException(400, "请填写正文或原站链接。")
    if body.original and (body.kind != "阅读材料" or not body.chapter or not body.body):
        raise HTTPException(400, "精读原文应为指定章节的阅读材料，且必须填写正文。")
    data = body.model_dump(exclude={"revision"})
    with store.db(write=True) as c:
        _check(public_materials.entries(c), key, body.revision)
        _check_lesson(c, data)
        return _save(c, "resource", key, body.revision, "pending", data)


@router.post("/resources/{key}/review")
def review_resource(key: str, body: Review) -> dict:
    with store.db(write=True) as c:
        old = _check(public_materials.entries(c), key, body.revision)
        if not old:
            raise HTTPException(404, "请先提交资料。")
        if body.status == "published":
            if old["status"] not in {"pending", "offline"}:
                raise HTTPException(409, "请先提交待审版本。")
            _check_lesson(c, old, publish=True)
        elif body.status == "returned":
            if old["status"] != "pending" or not body.note:
                raise HTTPException(400, "请为待审版本填写退回原因。")
        elif public_materials.entries(c, live=True).get(key, {}).get("status") != "published":
            raise HTTPException(409, "资料当前没有上架版本。")
        data = {} if key.startswith("r-") else {
            field: old[field] for field in Resource.model_fields if field != "revision"
        }
        return _save(c, "resource", key, body.revision, body.status, data, body.note)
