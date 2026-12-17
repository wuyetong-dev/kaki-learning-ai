"""学生提供的课本和课件。只保存本人可读的提取文本，不执行嵌入内容。"""
from __future__ import annotations

import io
import re
from functools import lru_cache
from pathlib import Path
from threading import Lock
from zipfile import ZipFile

from fastapi import HTTPException

FILE_LIMIT = 15 * 1024 * 1024
TEXT_LIMIT = 180_000
_ocr_lock = Lock()


@lru_cache(maxsize=1)
def _engine():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)


def _ocr(image) -> str:
    import numpy as np
    from PIL import ImageOps

    if image.width * image.height > 36_000_000:
        raise HTTPException(413, "图片过大，请裁剪到需要讲解的部分。")
    image = ImageOps.exif_transpose(image).convert("RGB")
    image.thumbnail((1900, 1900))
    with _ocr_lock:
        result, _ = _engine()(np.asarray(image)[:, :, ::-1].copy())
    return "\n".join(line[1] for line in (result or []) if line[2] >= 0.5)


def _pdf(data: bytes):
    import fitz
    from PIL import Image

    with fitz.open(stream=data, filetype="pdf") as pdf:
        if pdf.needs_pass:
            raise HTTPException(422, "请先解除 PDF 的阅读密码。")
        scans = 0
        for page in pdf:
            text = page.get_text("text", sort=True).strip()
            # 扫描件有时只有页眉、页码可选中，正文整页是图片。
            images = page.get_image_info() if len(text) < 120 else []
            large_scan = any(fitz.Rect(item["bbox"]).get_area() >= page.rect.get_area() * 0.5 for item in images)
            if images and (len(text) < 12 or large_scan):
                scans += 1
                if scans > 12:
                    raise HTTPException(413, "扫描版 PDF 请分成每份不超过 12 页的章节。")
                scale = 1700 / max(1, page.rect.width, page.rect.height)
                pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB, alpha=False)
                recognized = _ocr(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
                if text:
                    existing = set(text.splitlines())
                    recognized = "\n".join(line for line in recognized.splitlines() if line not in existing)
                text = (text + "\n" + recognized).strip()
            if text:
                yield f"第 {page.number + 1} 页\n{text}"


def _slide_lines(shapes):
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    for shape in shapes:
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from _slide_lines(shape.shapes)
        elif shape.has_text_frame:
            yield shape.text
        elif shape.has_table:
            for row in shape.table.rows:
                yield " ".join(cell.text for cell in row.cells)


def _office(data: bytes, suffix: str):
    with ZipFile(io.BytesIO(data)) as archive:
        if sum(info.file_size for info in archive.infolist()) > 100 * 1024 * 1024:
            raise HTTPException(413, "解压后内容过大，请分章节上传。")
    if suffix == ".docx":
        from docx import Document
        from docx.table import Table

        document = Document(io.BytesIO(data))
        for block in document.iter_inner_content():
            if isinstance(block, Table):
                for row in block.rows:
                    yield " ".join(cell.text for cell in row.cells)
            else:
                yield block.text
    else:
        from pptx import Presentation
        slides = Presentation(io.BytesIO(data)).slides
        for number, slide in enumerate(slides, 1):
            lines = list(_slide_lines(slide.shapes))
            if any(lines):
                yield f"第 {number} 张\n" + "\n".join(lines)


def extract(data: bytes, name: str) -> str:
    suffix = Path(name).suffix.lower()
    if not data or len(data) > FILE_LIMIT:
        raise HTTPException(413, "请上传非空且不超过 15 MB 的材料。")
    try:
        if suffix in {".txt", ".md"}:
            encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
            try:
                parts = [data.decode(encoding)]
            except UnicodeDecodeError:
                parts = [data.decode("gb18030")]
        elif suffix == ".pdf":
            parts = _pdf(data)
        elif suffix in {".docx", ".pptx"}:
            parts = _office(data, suffix)
        elif suffix in {".jpg", ".jpeg", ".png"}:
            from PIL import Image
            with Image.open(io.BytesIO(data)) as image:
                parts = [_ocr(image)]
        else:
            raise HTTPException(415, "请上传 PDF、DOCX、PPTX、TXT、MD 或 JPG、PNG 图片。")
        lines = []
        length = 0
        for part in parts:
            part = part.replace("\r\n", "\n").replace("\r", "\n")
            line = re.sub(r"[\x00-\x08\x0b-\x1f]", " ", part).strip()
            if not line:
                continue
            length += len(line) + (1 if lines else 0)
            if length > TEXT_LIMIT:
                raise HTTPException(413, "材料超过 18 万字，请选择需要学习的章节上传。")
            lines.append(line)
        content = "\n".join(lines)
        if not re.search(r"[\u3400-\u9fffA-Za-z]{2}", content):
            raise HTTPException(422, "没有读到足够的正文，请换用文字版课件或清晰的书页照片。")
        return content
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, "无法读取这份材料，请检查格式和文件是否完整。") from exc
