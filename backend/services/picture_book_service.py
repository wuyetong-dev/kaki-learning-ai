"""Picture book artifacts — the server side of an otherwise browser-only loop.

The 教学绘本 itself is produced in the browser by the storybook web component
(`frontend/public/agent/*`), which owns the storyboard, the illustration calls
and the style-consistency pass. That component has no persistence of its own,
so a finished book used to vanish the moment its overlay closed.

The existing teaching-content gate reviews scripts before illustration and
checks the actual final text again at save. Storage and version authority stay
with GeneratedItem / GeneratedItemVersion. Illustration delivery is tracked
separately from text quality; missing pictures do not become a complete book.
"""
from __future__ import annotations

import base64
import copy
import binascii
import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import GeneratedItem
from schemas.canonical_artifacts import CreateArtifactReviewRequest
from services.canonical_artifacts import create_trusted_review
from services.workspace_artifact_versions import ensure_initial_version
from services.content_quality_gate import (
    KIND_PICTURE_BOOK, quality_receipt, run_content_quality_gate,
)

logger = logging.getLogger(__name__)

KIND = "picture_book"
ITEM_TYPE = "study_picture_book"
BOOK_CONTRACT_VERSION = "darya.picture_book.v1"

STATIC_ROOT = Path(__file__).resolve().parent.parent / "static"
IMAGE_DIR_NAME = "picture_books"
IMAGE_URL_PREFIX = f"/static/{IMAGE_DIR_NAME}/"

_MIN_PAGES = 1
_MAX_PAGES = 12
_MAX_PAGE_TITLE = 120
_MAX_PAGE_TEXT = 2000
_MAX_PAGE_FACT = 400
_MAX_QUIZ = 12
_MAX_QUIZ_OPTIONS = 6
_MAX_QUIZ_TEXT = 600
_MAX_SHORT_TEXT = 200
# The browser sends illustrations inline (it is the only side that can reach a
# third-party image through the authenticated storybook proxy), so the inbound
# payload is legitimately large.
_MAX_PAYLOAD_BYTES = 12 * 1024 * 1024
_MAX_IMAGE_BYTES = 4 * 1024 * 1024
_MAX_IMAGES = 16
# After illustrations are written to /static and replaced by short URLs, the
# stored book is only text. The public projection truncates any string value at
# 120,000 characters, so a book that keeps its images inline would be served
# back as invalid JSON; keeping this cap far below that limit is what makes the
# stored book survive the read path.
_MAX_CONTENT_BYTES = 512 * 1024
_MAX_CLIENT_REF = 64

_DATA_URI_RE = re.compile(r"^data:image/(jpeg|jpg|png|webp);base64,(.+)$", re.DOTALL | re.IGNORECASE)
# The declared media type is not proof, and it is not even reliable: the
# component labels some JPEG payloads as image/png. The bytes are the truth, so
# the format is sniffed from the signature and the stored extension follows it.
_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"\xff\xd8\xff", "jpg"),
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"RIFF", "webp"),
)


class PictureBookError(RuntimeError):
    code = "PICTURE_BOOK_ERROR"


def _clean_text(value: Any, limit: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, (str, int, float)):
        return ""
    return str(value).strip()[:limit]


def _clean_image(value: Any, *, index: int | None = None) -> tuple[str | None, str | None]:
    """Return `(stored_value, drop_reason)`.

    A reason is returned only when a picture we were given had to be dropped.
    A remote https illustration is kept as a link rather than discarded — the
    browser inlines what it can fetch, and losing the whole picture because one
    fetch failed would be worse — so it is counted as remote, not as a failure.
    """
    if value is None:
        return None, None
    if not isinstance(value, str):
        return None, "图片字段格式无效"
    candidate = value.strip()
    if not candidate:
        return None, None
    if _DATA_URI_RE.match(candidate):
        return candidate, None
    if candidate.startswith("https://"):
        return candidate[:2000], None
    return None, f"第 {index} 张插图形式不受支持" if index is not None else "插图形式不受支持"


def _clean_page(entry: Any, position: int) -> dict[str, Any]:
    if not isinstance(entry, dict):
        raise PictureBookError("绘本页面格式无效。")
    title = _clean_text(entry.get("title"), _MAX_PAGE_TITLE)
    content = _clean_text(entry.get("content") or entry.get("narration"), _MAX_PAGE_TEXT)
    if not title and not content:
        raise PictureBookError("绘本页面既没有标题也没有正文。")
    image, image_reason = _clean_image(entry.get("image_url"), index=position)
    page = {
        "index": position,
        "title": title or f"第 {position} 页",
        "content": content,
        "stage_label": _clean_text(entry.get("stage_label"), _MAX_SHORT_TEXT),
        "fact": _clean_text(entry.get("fact"), _MAX_PAGE_FACT),
        "line": _clean_text(entry.get("line"), _MAX_PAGE_TEXT),
        "image_url": image,
        "image_fallback_reason": _clean_text(entry.get("image_fallback_reason"), 200) or None,
    }
    if image_reason:
        page["image_note"] = image_reason
    elif entry.get("image_note"):
        page["image_note"] = _clean_text(entry["image_note"], 200)
    return page


def _clean_quiz(entry: Any) -> dict[str, Any] | None:
    if not isinstance(entry, dict):
        return None
    question = _clean_text(entry.get("question"), _MAX_QUIZ_TEXT)
    if not question:
        return None
    raw_options = entry.get("options")
    options = [
        _clean_text(option, _MAX_SHORT_TEXT)
        for option in (raw_options if isinstance(raw_options, (list, tuple)) else [])
    ]
    options = [option for option in options if option][:_MAX_QUIZ_OPTIONS]
    answer = entry.get("answer")
    if isinstance(answer, int) and not isinstance(answer, bool):
        if answer < 0 or answer >= len(options):
            raise PictureBookError("绘本测评答案超出选项范围。")
        answer = options[answer]
    return {
        "question": question,
        "options": options,
        "answer": _clean_text(answer, _MAX_SHORT_TEXT),
        "explanation": _clean_text(entry.get("explanation"), _MAX_QUIZ_TEXT),
    }


def _write_inline_image(value: str, folder: Path, stem: str) -> tuple[str | None, str | None]:
    """Write one inline illustration to /static and return its public URL.

    Mirrors the audio-lesson precedent: real media lives under /static and the
    artifact keeps only a same-origin locator, so the stored book stays small
    and its illustrations do not depend on someone else's CDN.
    """
    match = _DATA_URI_RE.match(value)
    if match is None:
        return None, "插图数据无法识别"
    try:
        payload = base64.b64decode(match.group(2), validate=False)
    except (binascii.Error, ValueError):
        return None, "插图数据损坏"
    if not payload:
        return None, "插图数据为空"
    if len(payload) > _MAX_IMAGE_BYTES:
        return None, "插图超过单张上限"
    extension = next((name for marker, name in _SIGNATURES if payload.startswith(marker)), "")
    if not extension:
        return None, "插图数据不是有效图片"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{stem}.{extension}").write_bytes(payload)
    except OSError as exc:  # noqa: BLE001 - honest failure, no silent fallback
        logger.warning("[PictureBook] 插图写入失败: %s", exc)
        return None, "插图没能保存到服务器"
    return f"{IMAGE_URL_PREFIX}{folder.name}/{stem}.{extension}", None


def _extract_images(book: dict[str, Any]) -> dict[str, Any]:
    """Move every inline illustration out of the book and into /static.

    The book keeps short same-origin URLs; `image_status` is recomputed from
    what actually survived, so a page whose illustration could not be written
    says so instead of showing a silent gap.
    """
    folder = STATIC_ROOT / IMAGE_DIR_NAME / uuid4().hex[:12]
    pages: list[dict[str, Any]] = book["pages"]
    written = 0
    dropped = 0
    notes: list[str] = []

    # Illustrations already refused during validation (an unusable form such as
    # a blob: URL) carry their own reason and must be counted here too, so
    # `missing` means "we were given a picture and could not keep it".
    if book.get("cover_note"):
        dropped += 1
        notes.append(f"封面{book['cover_note']}")
    for position, page in enumerate(pages, start=1):
        if page.get("image_note"):
            dropped += 1
            notes.append(f"第 {position} 页{page['image_note']}")

    cover = book.get("cover_image")
    if isinstance(cover, str) and _DATA_URI_RE.match(cover):
        url, reason = _write_inline_image(cover, folder, "cover")
        book["cover_image"] = url
        if url:
            written += 1
        else:
            dropped += 1
            notes.append(f"封面{reason}")

    for position, page in enumerate(pages, start=1):
        value = page.get("image_url")
        if not (isinstance(value, str) and _DATA_URI_RE.match(value)):
            continue
        url, reason = _write_inline_image(value, folder, f"page-{position:02d}")
        if url:
            page["image_url"] = url
            written += 1
        else:
            page["image_url"] = None
            page["image_note"] = reason
            dropped += 1
            notes.append(f"第 {position} 页{reason}")

    remote = 0
    if str(book.get("cover_image") or "").startswith("https://"):
        remote += 1
        notes.append("封面插图仍是远端链接，原图失效时会显示不出来")
    for position, page in enumerate(pages, start=1):
        if str(page.get("image_url") or "").startswith("https://"):
            remote += 1
            notes.append(f"第 {position} 页插图仍是远端链接，原图失效时会显示不出来")

    if not written:
        # Nothing was kept: do not leave an empty directory behind.
        try:
            folder.rmdir()
        except OSError:
            pass

    book["image_status"] = {
        "stored": written,
        "remote": remote,
        "missing": dropped,
        "notes": notes[:_MAX_PAGES + 2],
    }
    return book


def validate_picture_book(payload: Any) -> dict[str, Any]:
    """Validate the browser component's payload into the stored book shape."""
    if not isinstance(payload, dict):
        raise PictureBookError("绘本数据格式无效。")

    raw_pages = payload.get("pages")
    if not isinstance(raw_pages, (list, tuple)) or not raw_pages:
        raise PictureBookError("绘本没有可保存的页面。")
    if len(raw_pages) > _MAX_PAGES:
        raise PictureBookError(f"绘本页数超过上限（{_MAX_PAGES} 页）。")
    if len(raw_pages) < _MIN_PAGES:
        raise PictureBookError("绘本页数不足。")

    pages = [_clean_page(entry, position) for position, entry in enumerate(raw_pages, start=1)]

    raw_quiz = payload.get("quiz")
    quiz = [
        cleaned
        for cleaned in (
            _clean_quiz(entry)
            for entry in (raw_quiz if isinstance(raw_quiz, (list, tuple)) else [])
        )
        if cleaned
    ][:_MAX_QUIZ]

    cover, cover_reason = _clean_image(payload.get("cover_image"))
    title = _clean_text(payload.get("title"), _MAX_PAGE_TITLE) or "教学绘本"

    # Inbound size is bounded before anything touches the artifact table; the
    # stored size is checked after illustrations move to /static, because that
    # is what the read path actually has to serve.
    encoded = json.dumps(payload, ensure_ascii=False, default=str)
    if len(encoded.encode("utf-8")) > _MAX_PAYLOAD_BYTES:
        raise PictureBookError("绘本体积超过上限，请减少页数或插图后重试。")

    book: dict[str, Any] = {
        "contract": BOOK_CONTRACT_VERSION,
        "title": title,
        "topic": _clean_text(payload.get("topic"), _MAX_SHORT_TEXT),
        "grade_text": _clean_text(payload.get("grade_text"), _MAX_SHORT_TEXT),
        "style": _clean_text(payload.get("style"), _MAX_SHORT_TEXT),
        "difficulty": _clean_text(payload.get("difficulty"), _MAX_SHORT_TEXT),
        "summary": _clean_text(payload.get("summary"), _MAX_PAGE_TEXT),
        "thinking_question": _clean_text(payload.get("thinking_question"), _MAX_PAGE_TEXT),
        "cover_image": cover,
        "pages": pages,
        "quiz": quiz,
        "storyboard_degraded": bool(payload.get("degraded")),
        "illustration_note": _clean_text(payload.get("illustration_note"), 200),
    }
    if cover_reason:
        book["cover_note"] = cover_reason
    elif payload.get("cover_note"):
        book["cover_note"] = _clean_text(payload["cover_note"], 200)
    return book


def _teaching_candidate(book: dict[str, Any]) -> dict[str, Any]:
    """Review the visible text, without sending illustration bytes to a model."""
    return {
        "title": book.get("title"),
        "summary": book.get("summary"),
        "thinking_question": book.get("thinking_question"),
        "pages": [
            {key: page.get(key, "") for key in ("title", "content", "line", "fact", "image_prompt")}
            for page in book.get("pages") or []
        ],
        "quiz": book.get("quiz") or [],
    }


def _readable_storyboard(story: dict[str, Any], *, quiz_count: int) -> dict[str, Any]:
    """Keep the reviewed text identical to what the browser reader can show."""
    result = {**story}
    result["pages"] = [{**page,
        "title": _clean_text(page.get("title"), 24),
        "content": _clean_text(page.get("content"), _MAX_PAGE_TEXT),
        "line": _clean_text(page.get("line"), 400),
        "fact": _clean_text(page.get("fact"), _MAX_PAGE_FACT),
    } for page in story.get("pages") or []]
    quiz = story.get("quiz") or []
    if not isinstance(quiz, list) or len(quiz) != quiz_count or len(quiz) > 3:
        raise PictureBookError("绘本测评题数发生变化，请重新生成。")
    normalized = []
    for entry in quiz:
        options = entry.get("options") if isinstance(entry, dict) else None
        if not isinstance(options, list) or not 2 <= len(options) <= 4:
            raise PictureBookError("绘本测评缺少完整选项，请重新生成。")
        cleaned = _clean_quiz(entry)
        answer = entry.get("answer")
        if not isinstance(answer, int) and isinstance(answer, str) and options.count(answer) == 1:
            answer = options.index(answer)
        if (not cleaned or len(cleaned["options"]) != len(options)
                or isinstance(answer, bool) or not isinstance(answer, int)
                or not 0 <= answer < len(options)):
            raise PictureBookError("绘本测评答案无法对应选项，请重新生成。")
        normalized.append({**cleaned, "answer": answer})
    result["quiz"] = normalized
    return result


def _apply_teaching_edits(candidate: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Revise only named teaching fields; page structure and media stay fixed."""
    edits = patch.get("edits")
    if not isinstance(edits, list) or len(edits) > 40:
        raise PictureBookError("教学修订格式无效。")
    result = copy.deepcopy(candidate)
    for edit in edits:
        path = edit.get("path") if isinstance(edit, dict) else None
        if not isinstance(path, list):
            raise PictureBookError("教学修订位置无效。")
        if len(path) == 1 and path[0] in {"title", "summary", "thinking_question"}:
            target, key = result, path[0]
        elif len(path) == 3 and path[0] in {"pages", "quiz"}:
            collection, index, key = path
            allowed = {"title", "content", "line", "fact", "image_prompt"} if collection == "pages" else {"question", "options", "answer", "explanation"}
            if (key not in allowed or isinstance(index, bool) or not isinstance(index, int)
                    or not 0 <= index < len(result.get(collection) or [])):
                raise PictureBookError("教学修订位置超出范围。")
            target = result[collection][index]
        else:
            raise PictureBookError("教学修订不得改变页面结构或插图。")
        target[key] = edit.get("value")
    return result


async def _check_teaching_content(book: dict[str, Any], *, topic: str, grade: str,
                                  allow_revision: bool) -> dict[str, Any]:
    candidate = _teaching_candidate(book)
    page_count = len(candidate["pages"])
    quiz_count = len(candidate["quiz"])

    async def revise(**kwargs):
        from services.llm_service import get_llm_service
        from services.content_quality_gate import _generate_review_json

        llm = await get_llm_service()
        prompt = (
            "你是教学绘本编辑。只修订独立评审指出的具体问题，不重写整本。只输出字段修改JSON。\n"
            f"主题与具体要求：{topic}\n学段：{grade}\n正文页数必须保持{page_count}页。\n"
            "逐页保留title/content/line/fact/image_prompt字段；知识便签、正文和测评答案分别核算。"
            "保持原有的适用范围和成立条件，不把局部阶段写成全过程，不为扩充篇幅引入无关的新知识。"
            '输出格式：{"edits":[{"path":["pages",0,"fact"],"value":"修改后的完整字段文本"}]}。数组下标从0开始。'
            "可修改title/summary/thinking_question、pages下的title/content/line/fact/image_prompt、quiz下的question/options/answer/explanation。"
            "只列出确需修订的字段，其他字段绝不修改；不要改页面或题目数量。"
            "不得改成通用学习建议，不得省掉用户点名的例子。若需要图示，用image_prompt给出准确的绘制内容，"
            "不宣称图片已经生成。保留quiz/summary/thinking_question。\n"
            f"quiz必须仍为{quiz_count}题；每题保留question/options/answer/explanation，options为2到4个字符串，answer为从0开始的整数索引。\n"
            + "修订要求：" + json.dumps(kwargs["constraints"], ensure_ascii=False)
            + "\n原稿：" + json.dumps(kwargs["existing_candidate"], ensure_ascii=False)
        )
        patch = await _generate_review_json(llm, prompt, max_tokens=3000)
        value = _apply_teaching_edits(kwargs["existing_candidate"], patch)
        if not isinstance(value.get("pages"), list) or len(value["pages"]) != page_count:
            raise PictureBookError("修订稿页数与请求不符，请重新生成。")
        validate_picture_book({**value, "topic": topic})
        return _readable_storyboard(value, quiz_count=quiz_count)

    try:
        quiz_goal = "已有测评题的答案正确。" if quiz_count else "本稿不含测评，用户未要求时无需增加。"
        gate = await run_content_quality_gate(
            kind=KIND_PICTURE_BOOK, candidate=candidate, topic=topic,
            learning_goal=f"{grade}教学绘本；正文与知识便签正确，满足用户的具体讲解要求。{quiz_goal}",
            revise=revise if allow_revision else None, max_rounds=3 if allow_revision else 1,
        )
    except Exception as exc:
        logger.warning("Picture book teaching review unavailable: %s", type(exc).__name__)
        raise PictureBookError("教学内容检查暂未完成，请重试；这版尚未作为成品保存。") from exc
    if gate.get("status") != "passed":
        issues = gate.get("issues") or []
        reason = next((str(issue.get("description") or "") for issue in issues
                       if issue.get("severity") in {"high", "blocking"}), "")
        raise PictureBookError("教学内容尚未通过检查：" + (reason or str(gate.get("summary") or "请重试生成。"))[:500])
    if len((gate.get("candidate") or {}).get("pages") or []) != page_count:
        raise PictureBookError("教学内容检查后的页数不符，请重试。")
    return gate


async def review_picture_book_storyboard(*, story: dict[str, Any], topic: str,
                                        difficulty: str = "middle") -> dict[str, Any]:
    """Use the shared content gate before spending time on illustrations."""
    if len(json.dumps(story, ensure_ascii=False).encode("utf-8")) > 100_000:
        raise PictureBookError("绘本脚本超过检查上限。")
    validate_picture_book({**story, "topic": topic})
    story = _readable_storyboard(story, quiz_count=len(story.get("quiz") or []))
    grade = {"elementary": "小学", "middle": "初中", "high": "高中"}.get(difficulty, difficulty)
    gate = await _check_teaching_content(story, topic=topic, grade=grade, allow_revision=True)
    accepted = gate["candidate"]
    revised = {**story, **{key: accepted.get(key) for key in ("title", "summary", "thinking_question", "quiz")}}
    revised["pages"] = [{**old, **new} for old, new in zip(story["pages"], accepted["pages"])]
    return {"story": revised, "content_quality": quality_receipt(gate)}


def _assert_storable(book: dict[str, Any]) -> None:
    """Refuse a book the public projection could not serve back intact.

    The read path truncates any string value at 120,000 characters. A book
    whose illustrations are still inline would be stored as megabytes of base64
    and come back as invalid JSON, so this bound is what keeps "saved" honest.
    """
    size = len(json.dumps(book, ensure_ascii=False).encode("utf-8"))
    if size > _MAX_CONTENT_BYTES:
        raise PictureBookError("绘本正文超过可保存上限，请减少页数后重试。")


def _client_reference(payload: Any) -> str:
    if not isinstance(payload, dict):
        return ""
    return _clean_text(payload.get("artifact_id") or payload.get("client_ref"), _MAX_CLIENT_REF)


async def save_picture_book(
    db: AsyncSession, *, user_id: int, payload: Any, thread_id: str | None = None,
) -> GeneratedItem:
    """Store one generated book as an owned artifact version.

    Re-submitting the same component-side book returns the stored artifact
    instead of stacking duplicates, so a repeated event cannot quietly create
    two copies of one book.
    """
    book = validate_picture_book(payload)
    if book.get("storyboard_degraded"):
        raise PictureBookError("通用模板没有完成当前主题的教学内容，不能保存为成品。")
    client_ref = _client_reference(payload)

    if client_ref:
        # Only the metadata columns are read: a stored book's content can be
        # large, and the dedupe only needs the client reference.
        rows = (await db.execute(select(GeneratedItem.id, GeneratedItem.raw_data).where(
            GeneratedItem.user_id == int(user_id),
            GeneratedItem.type == ITEM_TYPE,
        ))).all()
        for row_id, raw in rows:
            if str(dict(raw or {}).get("client_ref") or "") == client_ref:
                stored = await db.get(GeneratedItem, row_id)
                if stored is not None:
                    if dict((stored.raw_data or {}).get("content_quality") or {}).get("verdict") != "pass":
                        raise PictureBookError("这份旧稿尚未通过教学内容检查，请重新生成后保存。")
                    return stored

    # Browser receipts are not authority: review the actual final text before
    # storing it. Do not revise here, because the illustrations already exist.
    gate = await _check_teaching_content(
        book, topic=book.get("topic") or book["title"],
        grade=book.get("grade_text") or book.get("difficulty") or "", allow_revision=True,
    )
    accepted = gate["candidate"]
    updated = validate_picture_book({**book, **accepted, "pages": [
        {**old, **new} for old, new in zip(book["pages"], accepted["pages"])
    ]})
    text_keys = ("title", "content", "line", "fact")
    changed = any(updated.get(key) != book.get(key) for key in ("title", "summary", "thinking_question", "quiz")) or any(
        any(old.get(key) != new.get(key) for key in text_keys)
        for old, new in zip(book["pages"], updated["pages"])
    )
    if changed and (book.get("cover_image") or any(page.get("image_url") for page in book["pages"])):
        updated["cover_image"] = None
        for page in updated["pages"]:
            page["image_url"] = None
            page["image_fallback_reason"] = "TEXT_REVISED"
        updated["illustration_note"] = "正文已按审核修订，原插图待重新核对。"
    book = updated
    receipt = quality_receipt(gate)
    book["content_quality"] = receipt

    # Illustrations leave the book before it is stored: the read path truncates
    # long strings, and a book that keeps its pictures inline would come back as
    # unparseable JSON. Failures here are recorded per illustration, not raised.
    book = _extract_images(book)
    unillustrated = sum(1 for page in book["pages"] if not page.get("image_url"))
    book["delivery_status"] = "partial" if unillustrated or not book.get("cover_image") else "ready"
    book["unillustrated_pages"] = unillustrated
    _assert_storable(book)

    now = datetime.now(timezone.utc)
    page_count = len(book["pages"])
    style = str(book.get("style") or "")
    digest = hashlib.sha256(
        json.dumps(book, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:16]

    item = GeneratedItem(
        user_id=int(user_id),
        type=ITEM_TYPE,
        title=book["title"][:200],
        # The list read model surfaces `chapter` as the row summary; page count
        # and style are what a learner actually needs to recognise a book.
        chapter=(f"{page_count} 页 · {style}" if style else f"{page_count} 页")[:120],
        content=json.dumps(book, ensure_ascii=False),
        raw_data={
            "kind": KIND,
            "status": book["delivery_status"],
            "content_quality": receipt,
            "unillustrated_pages": unillustrated,
            "thread_id": str(thread_id or ""),
            "client_ref": client_ref or None,
            "book_digest": digest,
            "generation_provenance": {
                "mode": "browser_storybook_component",
                "component": "darya-storybook",
                "contract": BOOK_CONTRACT_VERSION,
            },
            "created_at": now.isoformat(),
        },
    )
    db.add(item)
    await db.flush()
    version = await ensure_initial_version(db, item)
    await create_trusted_review(
        db, user_id=user_id, artifact_id=item.id,
        request=CreateArtifactReviewRequest(
            artifact_version_id=version.id, version_digest=f"sha256:{version.content_digest}",
            round=1, reviewer_role="PLATFORM_REVIEWER", verdict="PASS",
            scores=receipt.get("scores") or {},
            safe_summary="绘本正文已完成教学内容检查；插图交付状态另行显示。",
            issues=[], preserve=[], idempotency_key=f"picture-book:{item.id}:{version.id}:content-review",
        ),
        provider="darya-content-quality-gate",
    )
    await db.commit()
    await db.refresh(item)
    return item
