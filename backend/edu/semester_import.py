"""把一份课表或教材目录转换为可核对的草稿，不写入学生课表。"""
from __future__ import annotations

import csv
import io
import re
import unicodedata
from pathlib import Path
from typing import Literal
from zipfile import ZipFile

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from lxml import etree

from . import course_files

router = APIRouter(prefix="/semester")

_DAYS = "一二三四五六日"
_DAY = re.compile(
    r"工作日|周末|每天|每日|周[一二三四五六日1-7](?:\s*[、,和及至到~-]\s*周?[一二三四五六日](?![点时]))*"
)
_PERIOD = r"(凌晨|清晨|早上|早晨|早|上午|中午|下午|傍晚|晚上|晚间|晚)?"
_NUMBER = r"(?:\d{1,2}|[零一二三四五六七八九十两]{1,3})"
_CLOCK = _PERIOD + r"[ \t]*(" + _NUMBER + r")(?::(\d{1,2})|[点时](半|一刻|三刻|" + _NUMBER + r")?分?)?"
_SPAN = re.compile(r"(?<![\d:])" + _CLOCK + r"\s*(?:至|到|[-~]+)\s*" + _CLOCK + r"(?![\d:节])")
_WEEK_ITEM = r"第?\d{1,2}(?:周?[-~至到]第?\d{1,2})?"
_WEEKS = re.compile(r"(?<![\d:])(" + _WEEK_ITEM + r"(?:[,、]" + _WEEK_ITEM + r")*)周")
_NO_CLOCK = "部分时段只有节次或缺少起止钟点，请按学校作息补充实际时间。"
_BAD_CLOCK = "有时段的钟点无效或结束不晚于开始。跨天时请按天拆开填写。"
_NO_DAY = "有时段缺少明确的星期，请补充周几后核对。"
_BAD_WEEK = "有行的周次范围或单双周标记无法确定，请核对第 1 至 30 周内的起止周次。"


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).replace("星期", "周").replace("礼拜", "周")
    text = text.replace("周天", "周日").replace("每晚", "每天晚").replace("每早", "每天早")
    text = re.sub(r"(周[一二三四五六日]) *(?=周[一二三四五六日])", r"\1、", text)
    text = re.sub(r"(?<=[一二三四五六日])/(?=周?[一二三四五六日])", "、", text)
    text = re.sub(r"(?<=[一二三四五六日末])每天(?=上午|下午|晚上|晚|早|\d)", "", text)
    text = re.sub(r"[—–−―﹣]", "-", text)
    text = re.sub(r"(?<=\d)\s*:\s*(?=\d)", ":", text)
    return re.sub(r"周([一二三四五六日]{2,7})(?![一二三四五六日点时])", lambda m: "周" + "、".join(m[1]), text)


def _day_numbers(label: str) -> list[int]:
    groups = {"每天": range(1, 8), "每日": range(1, 8), "周末": (6, 7), "工作日": range(1, 6)}
    if label in groups:
        return list(groups[label])
    days = []
    for part in re.split("[、,和及]", label):
        values = [_DAYS.index(c) + 1 if c in _DAYS else int(c) for c in part if c in _DAYS or c.isdigit()]
        if len(values) == 2:
            days.extend(range(values[0], values[1] + 1))
        else:
            days.extend(values)
    return days


def _number(value: str) -> int:
    digits = "零一二三四五六七八九"
    value = value.replace("两", "二")
    if value.isdecimal():
        return int(value)
    if value in ("一刻", "半", "三刻"):
        return {"一刻": 15, "半": 30, "三刻": 45}[value]
    if re.fullmatch("[一二三四五六七八九]?十[一二三四五六七八九]?", value):
        high, low = value.split("十", 1)
        return digits.index(high or "一") * 10 + digits.index(low or "零")
    if len(value) != 1:
        raise ValueError("invalid number")
    return digits.index(value)


def _clock(period: str | None, hour: str, minute: str | None, spoken: str | None) -> str:
    hour_value, minutes = _number(hour), _number(minute or spoken or "0")
    if period in {"下午", "晚上", "晚间", "晚", "傍晚"} and hour_value < 12:
        hour_value += 12
    if period == "中午" and 1 <= hour_value <= 5:
        hour_value += 12
    if period in {"凌晨", "晚上", "晚", "晚间"} and hour_value == 12:
        hour_value = 0
    if hour_value >= 24 or minutes >= 60:
        raise ValueError("invalid clock")
    return f"{hour_value:02d}:{minutes:02d}"


def _weeks(text: str) -> list[dict]:
    text = re.sub(r"\s+", "", text).replace("单双周", "")
    if "周" not in text:
        return [{}]
    try:
        text = re.sub(r"[一二三四五六七八九十]{1,3}(?=周|[-~至到]第?[一二三四五六七八九十]{1,3}周)",
                      lambda m: str(_number(m[0])), text)
    except ValueError:
        return []
    parity = {}
    for word, code in (("单", "odd"), ("双", "even")):
        if re.search(rf"{word}数?周|\({word}\)|周{word}(?!周)", text):
            if parity:
                return []
            parity = {"parity": code}
    windows = []
    for match in _WEEKS.finditer(text):
        for item in re.split("[,、]", match[1]):
            values = [int(n) for n in re.findall(r"\d+", item)]
            if not 1 <= values[0] <= values[-1] <= 30:
                return []
            windows.append({"fromWeek": values[0], "toWeek": values[-1], **parity})
    if not windows and re.search(r"\d周|第[一二三四五六七八九十]+周", text):
        return []
    return windows or [parity]


def _explicit_time(match: re.Match) -> bool:
    if re.search(r"[:点时]", match[0]):
        return True
    return bool(match[1]) and not re.match(r"\s*[节周]", match.string[match.end():])


def _occupied(part: str) -> bool:
    part = re.sub(r"没有课|没课|不用上课|不上课", "有空", part)
    if re.search(r"没空|无空|不空|有课|忙碌|不方便|无法学习|不能学|不要排|不安排", part):
        return True
    return "上课" in part and not re.search(r"想|安排|可以|有空|空闲", part)


def _line_slots(line: str, warnings: set[str], *, free: bool):
    labels = list(_DAY.finditer(line))
    if not labels:
        if _SPAN.search(line) and ":" in line:
            warnings.add(_NO_DAY)
        if re.search(r"\d+\s*节", line):
            warnings.add(_NO_CLOCK)
        return
    prefix = line[:labels[0].start()]
    if free:
        # “这学期共 16 周”是学期长度，保留“第 16 周”和“1、3、5周”等限制。
        prefix = re.sub(r"(?:^|学期|共|总计|安排|计划|排)(?:\s*共)?\s*\d{1,2}\s*周(?!\s*[-~至到])", "", prefix)
    for index, label in enumerate(labels):
        stop = labels[index + 1].start() if index + 1 < len(labels) else len(line)
        part = line[label.end():stop]
        # 一行一个星期时，允许“08:00-09:40 周一”的倒序写法。
        context = (prefix if len(labels) == 1 else "") + part
        matches = [m for m in _SPAN.finditer(context) if _explicit_time(m)]
        if not matches:
            if re.search(r"节|[:点时]|\d+[-~至到]\d+", part):
                warnings.add(_NO_CLOCK)
            continue
        # 同一天可有不同周次的多门课，分别读取，避免把两组时段和周次做笛卡尔积。
        gaps = [context[a.end():b.start()] for a, b in zip(matches, matches[1:])]
        split_weeks = any("周" in gap for gap in gaps)
        common = (prefix if len(labels) > 1 else "") + context[:matches[0].start()] + context[matches[-1].end():]
        shared_windows = _weeks(common) if not split_weeks else []
        for number, match in enumerate(matches):
            windows = shared_windows
            if free or split_weeks:
                left = gaps[number - 1].rpartition(",")[-1] if number else context[:match.start()]
                right = gaps[number].partition(",")[0] if number < len(gaps) else context[match.end():]
                if free and _occupied(left + right):
                    continue
                if split_weeks:
                    windows = _weeks(left + right)
            if not windows:
                warnings.add(_BAD_WEEK)
                continue
            start_period, hour, minute, spoken, end_period, end_hour, end_minute, end_spoken = match.groups()
            try:
                start = _clock(start_period, hour, minute, spoken)
                end = _clock(end_period or start_period, end_hour, end_minute, end_spoken)
            except ValueError:
                warnings.add(_BAD_CLOCK)
                continue
            if start >= end:
                warnings.add(_BAD_CLOCK)
                continue
            for day in _day_numbers(label[0]):
                for window in windows:
                    yield {"day": day, "start": start, "end": end, **window}


def _slots(text: str, warnings: set[str], free: bool) -> list[dict]:
    seen = {}
    heading = ""
    for line in re.split(r"[;\n。!?]", re.sub(r"[ \t]+", " ", _normalize(text))):
        line = line.strip()
        if _DAY.fullmatch(line):
            # 如果表头已丢失列边界，不把整张表误算到最后一个星期。
            heading = line if not heading else "?"
            continue
        if not line:
            continue
        if heading and heading != "?" and not _DAY.search(line):
            line = heading + " " + line
        heading = ""
        for row in _line_slots(line, warnings, free=free):
            seen[tuple(row.items())] = row
            if len(seen) > 100:
                warnings.add("超过 100 个时段，只列出前 100 个，请拆分或合并后再导入。")
                return list(seen.values())[:100]
    return list(seen.values())


def parse_slots(text: str) -> list[dict]:
    """主页只提交明确指定了星期和起止时间的空闲时段。"""
    return _slots(text, set(), free=True)


def _join_times(parts: list[str]) -> str:
    return re.sub(r"(\d{1,2}:\d{2})\s+(\d{1,2}:\d{2})", r"\1-\2", " ".join(parts))


def _table_lines(rows: list[list[str]], warnings: set[str]) -> list[str]:
    """将课程表格按星期/时段交叉读取；保留单元格内各自的周次和钟点。"""
    lines = []
    columns = {}
    header = []
    for cells in rows:
        cells = [_normalize(cell).strip() for cell in cells]
        markers = {i: cell for i, cell in enumerate(cells) if _DAY.fullmatch(cell)}
        if len(markers) >= 2 or (markers and cells[0] in {"节次", "时间", "时段", "课时"}):
            columns = markers
            header = cells
            continue
        if any(cell in {"星期", "周", "星期几", "周几", "日期"} for cell in cells):
            header = cells
            columns = {}
            continue
        normalized = []
        for index, value in enumerate(cells):
            column = header[index] if index < len(header) else ""
            if column in {"星期", "周", "周几", "星期几"} and re.fullmatch(r"[一二三四五六日天1-7]", value):
                value = "周" + value.replace("天", "日")
            if column in {"周次", "教学周", "起止周"} and re.fullmatch(r"[\d,、~-]+", value):
                value += "周"
            if column in {"单双周", "单双"} and value in {"单", "双"}:
                value += "周"
            normalized.append(value)

        if not columns:
            lines.append(_join_times(normalized))
            continue
        common = _join_times(normalized[:min(columns)])
        for index, marker in columns.items():
            if index >= len(normalized):
                continue
            cell = normalized[index]
            if cell in {"", "-", "无", "空", "休息", "无课"}:
                continue
            interval = "" if re.search(r"\d+:\d{2}", cell) else common
            if not re.search("[:点时]", interval + cell):
                warnings.add(_NO_CLOCK)
            lines.append(f"{marker} {interval} {cell}")
    return lines


def _xlsx(data: bytes, warnings: set[str]) -> str:
    """只读 Office Open XML 中可见的单元格值，拒绝外部引用与过大的解压数据。"""
    with ZipFile(io.BytesIO(data)) as archive:
        names = archive.namelist()
        if len(names) > 3000 or sum(entry.file_size for entry in archive.infolist()) > 64 * 1024 * 1024:
            raise HTTPException(413, "课表解压后过大，请只保留要导入的工作表。")
        parser = etree.XMLParser(no_network=True, resolve_entities=False)

        def xml(name: str):
            return etree.fromstring(archive.read(name), parser)

        def words(node):
            return "".join(t.text or "" for t in node.iter("{*}t"))

        strings = []
        if "xl/sharedStrings.xml" in names:
            strings = [words(si) for si in xml("xl/sharedStrings.xml").findall("{*}si")]
        time_styles = set()
        if "xl/styles.xml" in names:
            style = xml("xl/styles.xml")
            ids = {18, 19, 20, 21, 45, 46, 47}
            for fmt in style.findall("{*}numFmts/{*}numFmt"):
                if re.search("h+.*m+", fmt.get("formatCode", ""), re.I):
                    ids.add(int(fmt.get("numFmtId")))
            time_styles = {i for i, fmt in enumerate(style.findall("{*}cellXfs/{*}xf"))
                           if int(fmt.get("numFmtId", "0")) in ids}
        sheets = sorted((name for name in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name)),
                        key=lambda name: int(re.search(r"\d+", name)[0]))
        if len(sheets) > 24:
            raise HTTPException(413, "工作表太多，请只保留要导入的课表。")
        hidden = set()
        if "xl/workbook.xml" in names:
            hidden = {i for i, sheet in enumerate(xml("xl/workbook.xml").findall("{*}sheets/{*}sheet"))
                      if sheet.get("state", "visible") != "visible"}

        def position(ref: str) -> tuple[int, int]:
            name, number = re.fullmatch(r"([A-Z]+)(\d+)", ref).groups()
            col = 0
            for letter in name:
                col = col * 26 + ord(letter) - 64
            return int(number), col - 1

        output = []
        size = 0
        for index, name in enumerate(sheets):
            if index in hidden:
                continue
            sheet = xml(name)
            rows = {}
            for cell in sheet.iter("{*}c"):
                value = cell.findtext("{*}v") or ""
                if cell.find("{*}f") is not None:
                    warnings.add("表格中含有公式，仅读取文件中已保存的值，请核对。")
                if cell.get("t") == "s":
                    value = strings[int(value)]
                elif cell.get("t") == "inlineStr":
                    value = words(cell)
                elif value and int(cell.get("s", "0")) in time_styles and 0 <= float(value) < 1:
                    h, m = divmod(round(float(value) * 1440), 60)
                    value = f"{h:02d}:{m:02d}"
                if not value.strip():
                    continue
                row, col = position(cell.get("r", ""))
                if row > 5000 or col > 127:
                    raise HTTPException(413, "表格范围过大，请只保留所需的课表或目录。")
                size += len(value)
                if size > course_files.TEXT_LIMIT:
                    raise HTTPException(413, "表格内容过长，请只保留所需的课表或目录。")
                rows.setdefault(row, {})[col] = " ".join(value.split())
            for merged in sheet.iter("{*}mergeCell"):
                start, end = merged.get("ref").split(":")
                top, col = position(start)
                bottom, right = position(end)
                if top != bottom and col == right and col in rows.get(top, {}):
                    for row in range(top + 1, min(bottom, 5000) + 1):
                        if row in rows and col not in rows[row]:
                            size += len(rows[top][col])
                            if size > course_files.TEXT_LIMIT:
                                raise HTTPException(413, "合并单元格过多，请只保留所需的课表或目录。")
                            rows[row][col] = rows[top][col]
                elif col != right:
                    warnings.add("部分单元格横跨多列，请核对覆盖的星期。")
            for row in sorted(rows):
                cells = rows[row]
                output.append("\t".join(cells.get(i, "") for i in range(max(cells) + 1)))
    return "\n".join(output)


def _positioned_grid(boxes: list[tuple[float, float, float, str]]) -> str:
    """用同行的星期列和最左侧的钟点行定位课程，空白格不向左挤。"""
    headings = [box for box in boxes if re.fullmatch(r"周[一二三四五六日]", _normalize(box[3]))]
    if len(headings) < 2:
        return ""
    _, top, height, _ = min(headings, key=lambda box: box[1])
    header = sorted(box for box in headings if abs(box[1] - top) < height)
    if not 2 <= len(header) <= 7 or len({box[3] for box in header}) != len(header):
        return ""
    gap = (header[-1][0] - header[0][0]) / (len(header) - 1)
    left = header[0][0] - gap / 2
    times = sorted((y, value) for x, y, _, value in boxes if x < left and y > top
                   and any(_explicit_time(m) for m in _SPAN.finditer(_normalize(value))))
    if not times or len(times) > 100:
        return ""
    # 仅接收时段附近的文字，避免把页脚、图例等当作最后一节课。
    tolerance = (times[-1][0] - times[0][0]) / (len(times) - 1) / 2 if len(times) > 1 else height * 2
    rows = [[clock] + [""] * len(header) for _, clock in times]
    for x, y, _, value in boxes:
        if x < left or x > header[-1][0] + gap / 2 or y < top + height:
            continue
        index = min(range(len(times)), key=lambda i: abs(times[i][0] - y))
        if abs(times[index][0] - y) > tolerance:
            continue
        col = 1 + min(range(len(header)), key=lambda i: abs(header[i][0] - x))
        rows[index][col] = (rows[index][col] + " " + value).strip()
    if not any(any(row[1:]) for row in rows):
        return ""
    rows.insert(0, ["时间", *(box[3] for box in header)])
    return "\n".join("\t".join(row) for row in rows)


def _image_grid(data: bytes) -> str:
    import numpy as np
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(data)) as raw:
        image = ImageOps.exif_transpose(raw).convert("RGB")
        image.thumbnail((1900, 1900))
        with course_files._ocr_lock:
            detected, _ = course_files._engine()(np.asarray(image)[:, :, ::-1].copy())
    boxes = []
    for quad, text, confidence in detected or []:
        if confidence < 0.5:
            continue
        x, y = zip(*quad)
        boxes.append((sum(x) / len(x), sum(y) / len(y), max(y) - min(y), text.strip()))
    return _positioned_grid(boxes)


def _pdf_grid(data: bytes, text: str) -> str:
    import fitz

    # 有文本层时直接用 PDF 中的词坐标；扫描页才需要 OCR 坐标。
    pages = re.split(r"(?m)^第 (\d{1,5}) 页\n", text)
    with fitz.open(stream=data, filetype="pdf") as pdf:
        for index in range(1, len(pages), 2):
            body = pages[index + 1]
            number = int(pages[index])
            if not 1 <= number <= len(pdf) or len(_DAY.findall(_normalize(body))) < 2:
                continue
            page = pdf[number - 1]
            boxes = [((x1 + x2) / 2, (y1 + y2) / 2, y2 - y1, word)
                     for x1, y1, x2, y2, word, *_ in page.get_text("words")]
            grid = _positioned_grid(boxes)
            if not grid and len(boxes) < 3 and page.get_images():
                scale = 1700 / max(1, page.rect.width, page.rect.height)
                pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB, alpha=False)
                grid = _image_grid(pixmap.tobytes("png"))
            if grid:
                pages[index + 1] = grid + "\n"
    return "\n".join(pages[::2]).strip()


def _file(file: UploadFile, warnings: set[str], *, timetable: bool) -> str:
    data = file.file.read(course_files.FILE_LIMIT + 1)
    if not data or len(data) > course_files.FILE_LIMIT:
        raise HTTPException(413, "请上传非空且不超过 15 MB 的材料。")
    name = file.filename or ""
    suffix = Path(name).suffix.lower()
    if suffix == ".xlsx":
        try:
            return _xlsx(data, warnings)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(422, "无法读取 XLSX，请检查工作簿是否完整，或另存为 CSV。") from exc
    if suffix == ".xls":
        raise HTTPException(415, "请先将旧版 XLS 工作簿另存为 XLSX 或 CSV。")
    if suffix in {".jpg", ".jpeg", ".png", ".pdf"}:
        warnings.add("图片或扫描页可能存在错字、漏行和错列，请对照原件核对。")
    if suffix == ".csv":
        text = course_files.extract(data, "课表.txt")
        try:
            rows = csv.reader(io.StringIO(text))
            return "\n".join("\t".join(" ".join(cell.split()) for cell in row) for row in rows)
        except csv.Error as exc:
            raise HTTPException(422, "无法读取 CSV，请检查分隔符和引号。") from exc
    text = course_files.extract(data, name)
    if timetable and len(_DAY.findall(_normalize(text))) >= 2:
        if suffix in {".jpg", ".jpeg", ".png"}:
            return _image_grid(data) or text
        if suffix == ".pdf":
            return _pdf_grid(data, text)
        if suffix == ".docx":
            from docx import Document

            document = Document(io.BytesIO(data))
            if document.tables:
                from docx.table import Table

                lines = []
                for block in document.iter_inner_content():
                    if isinstance(block, Table):
                        for row in block.rows:
                            lines.append("\t".join(" ".join(cell.text.split()) for cell in row.cells))
                    else:
                        lines.append(block.text)
                return "\n".join(lines)
    return text


_OUTLINE = re.compile(
    r"^(?:第\s*[\d零〇一二三四五六七八九十百两]+\s*(?:章|节|单元|讲|篇|课|编|部分|部)|"
    r"Chapter\s+\d+|[一二三四五六七八九十百]+[、. ]|[（(][\d一二三四五六七八九十百]+[）)]|"
    r"\d+(?:\.\d+)*(?:[.、)]|\s+))\s*[：:、.\-]*\s*", re.I
)
_PAGENO = re.compile(r"\s*(?:[.…·_—]{2,}|\s+|\t)\s*[\(（]?\d{1,4}[\)）]?\s*$")


def _chapters(text: str, warnings: set[str], *, plain: bool) -> list[str]:
    marked, unnumbered = [], []
    next_title = False
    for raw in text.splitlines():
        line = re.sub(r"^(?:#{1,6}\s*|[-*•]\s+)", "", " ".join(raw.split())).strip()
        if not line or re.fullmatch(r"目\s*录|contents|第\s*\d+\s*[页张]|\d+", line, re.I):
            continue
        heading = _OUTLINE.match(line)
        candidate = _PAGENO.sub("", line[heading.end():] if heading else line).strip()
        if heading and not candidate:
            next_title = True
            continue
        numbered = bool(heading or next_title or _PAGENO.search(line) or raw.lstrip().startswith("#"))
        next_title = False
        if not candidate or re.search(r"[。；;]|[？！!?].+[\u4e00-\u9fff]{6}", candidate):
            continue
        if len(candidate) > 70:
            if numbered or plain:
                warnings.add("有标题超过 70 字，已跳过，请缩短后补充。")
            continue
        work = re.fullmatch(r"《([^《》]+)》(?:[（(]节选[）)])?(?:[\s/／]+[\u3400-\u9fff·]{2,8})?", candidate)
        title = work[1] if work else candidate
        (marked if plain or numbered or work else unnumbered).append(title)
    if not marked and not plain and unnumbered:
        if len(unnumbered) > 100 or any(len(line) > 24 for line in unnumbered):
            unnumbered = []
        else:
            warnings.add("未找到章节编号，暂按短行提取标题，请核对是否为教材目录。")
    values = list(dict.fromkeys(marked or unnumbered))
    if len(values) > 100:
        warnings.add("目录超过 100 章，只列出前 100 章，请按教材范围调整。")
    if not values:
        warnings.add("未识别出章节标题，请上传目录页，或按每行一章粘贴。")
    return values[:100]


@router.post("/import")
def preview(kind: Literal["busy", "free", "chapters"] = Form(...),
            text: str = Form(""), file: UploadFile | None = File(None)) -> dict:
    if bool(file) == bool(text.strip()):
        raise HTTPException(422, "请选择一个文件或粘贴一份文字。")
    warnings = set()
    extracted = _file(file, warnings, timetable=kind != "chapters") if file else text.strip("\r\n")
    if len(extracted) > course_files.TEXT_LIMIT:
        raise HTTPException(413, "材料超过 18 万字，请只提供课表或目录页。")
    slots, chapters = [], []
    if kind == "chapters":
        plain = not file or Path(file.filename or "").suffix.lower() in {".txt", ".md", ".xlsx", ".csv"}
        chapters = _chapters(extracted, warnings, plain=plain)
    else:
        source = extracted
        if "\t" in source:
            rows = [line.split("\t") for line in source.splitlines()]
            source = "\n".join(_table_lines(rows, warnings))
        elif re.search(r"(?m)^(?:时间|节次|星期|周几|时段),", source):
            rows = list(csv.reader(io.StringIO(source)))
            source = "\n".join(_table_lines(rows, warnings))
        slots = _slots(source, warnings, free=kind == "free")
        if not slots:
            warnings.add("没有识别到完整时段，请补充星期和起止时间，例如周一 08:00-09:40。")
    return {"slots": slots, "chapters": chapters, "warnings": sorted(warnings), "extracted": extracted}
