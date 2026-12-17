"""课堂内容与板面几何。

约定沿用旧黑板的思路：坐标在这里算好，前端只负责按时间落笔 ——
所以"讲的"和"写的"共用同一份数据，不会各说各话。
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

BOARD = {"w": 1600, "h": 880}

CHALK_WHITE = "#f2f4ee"
CHALK_AMBER = "#e8b06a"
CHALK_RED = "#d9793f"
CHALK_GREY = "#c8cec4"

AUDIO_DIR = Path(__file__).resolve().parent.parent / "static" / "edu" / "audio"

# ---------- 元素构造 ----------


def _seed(text: str) -> int:
    return int(hashlib.md5(text.encode("utf-8")).hexdigest()[:8], 16)


def text_el(eid: str, x: float, y: float, text: str, size: float, color: str = CHALK_WHITE) -> dict:
    """y 是文字顶部；行高与前端一致（size × 1.34）"""
    lines = text.split("\n")
    w = max(len(line) for line in lines) * size
    h = len(lines) * size * 1.34
    return {
        "id": eid,
        "type": "text",
        "render": {"x": x, "y": y, "text": text, "size": size},
        "bbox": {"x": x, "y": y, "w": w, "h": h},
        "color": color,
        "seed": _seed(eid),
    }


def circle_el(eid: str, cx: float, cy: float, rx: float, ry: float, color: str = CHALK_RED) -> dict:
    return {
        "id": eid,
        "type": "annotate",
        "render": {"cx": cx, "cy": cy, "rx": rx, "ry": ry, "style": "circle"},
        "bbox": {"x": cx - rx, "y": cy - ry, "w": rx * 2, "h": ry * 2},
        "color": color,
        "width": 4,
        "seed": _seed(eid),
    }


def line_el(eid: str, points: list[list[float]], color: str = CHALK_GREY, width: float = 3) -> dict:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return {
        "id": eid,
        "type": "polyline",
        "render": {"points": points},
        "bbox": {"x": min(xs), "y": min(ys), "w": max(xs) - min(xs), "h": max(ys) - min(ys)},
        "color": color,
        "width": width,
        "seed": _seed(eid),
    }


def arrow_el(eid: str, points: list[list[float]], color: str = CHALK_RED) -> dict:
    el = line_el(eid, points, color, 3.6)
    el["type"] = "arrow"
    return el


def underline_el(eid: str, x: float, y: float, w: float, color: str = CHALK_RED) -> dict:
    return {
        "id": eid,
        "type": "annotate",
        "render": {"points": [[x, y], [x + w, y]], "style": "underline"},
        "bbox": {"x": x, "y": y - 4, "w": w, "h": 8},
        "color": color,
        "width": 4,
        "seed": _seed(eid),
    }


def add(el: dict, at: int) -> dict:
    return {"kind": "add", "element": el, "at": at}


# ---------- 板面布局 ----------
# 左列为题目、诗句和小结，右列上方是改字对比，下方保留给每一次插问。
TITLE_SIZE = 86
TITLE_X = 224
TITLE_Y = 52

POEM_SIZE = 74
POEM_X = 116
POEM_Y = 252
POEM_LINE = POEM_SIZE * 1.34  # 与前端行高一致

POEM_LINES = ["京口瓜洲一水间，", "钟山只隔数重山。", "春风又绿江南岸，", "明月何时照我还？"]

CMP_X = 862
CMP_Y = 80
DIVIDER_X = 800


def _poem_y(i: int) -> float:
    return POEM_Y + i * POEM_LINE


def _green_center() -> tuple[float, float, float, float]:
    """「绿」在第三句的第四个字：圈住它，尺寸跟字走"""
    line = POEM_LINES[2]
    idx = line.index("绿")
    cx = POEM_X + idx * POEM_SIZE + POEM_SIZE / 2
    cy = _poem_y(2) + POEM_SIZE * 1.34 * 0.48
    return cx, cy, POEM_SIZE * 0.60, POEM_SIZE * 0.58


def _poem_el(i: int) -> dict:
    return text_el(f"poem-{i+1}", POEM_X, _poem_y(i), POEM_LINES[i], POEM_SIZE, CHALK_WHITE)


# ---------- 脚本 ----------

SEGMENTS = [
    {
        "id": "s1",
        "label": "读一遍，先看位置",
        "narration": "先不看注释，我们从头读一遍。读的时候留意一件事：诗里的人站在哪儿，眼睛看向哪儿。四句话，位置一直在动。",
        "build": lambda: [
            text_el("title", TITLE_X, TITLE_Y, "泊船瓜洲", TITLE_SIZE, CHALK_WHITE),
            underline_el("title-line", TITLE_X + 8, TITLE_Y + TITLE_SIZE * 1.34 - 2, TITLE_SIZE * 4.15, CHALK_AMBER),
            text_el("author", TITLE_X + 62, TITLE_Y + TITLE_SIZE * 1.34 + 8, "北宋 · 王安石", 39, CHALK_GREY),
            line_el("divider", [[DIVIDER_X, 70], [DIVIDER_X, 808]], CHALK_GREY, 2),
            text_el("focus", CMP_X, CMP_Y, "读诗，先辨方位", 53, CHALK_AMBER),
            text_el("focus-question", CMP_X, CMP_Y + 102, "他站在哪儿？望向何处？", 44, CHALK_WHITE),
        ],
        "keys": [("先不看", 0.06), ("注释", 0.14), ("从头", 0.19), ("读一遍", 0.26), ("留意", 0.36), ("站在", 0.56)],
    },
    {
        "id": "s2",
        "label": "京口与瓜洲",
        "narration": "第一句交代位置。京口在长江南岸，瓜洲在北岸，中间只隔一条水。一水间三个字，把这段路说得很近。",
        "build": lambda: [_poem_el(0)],
        "keys": [("京口瓜洲一水间", 0.52)],
    },
    {
        "id": "s3",
        "label": "钟山只在回头处",
        "narration": "第二句往回看。钟山是他住过很多年的地方，数一数，中间只隔几重山。地理上都不远，可是他还是回不去——这才有了后面那句问。",
        "build": lambda: [_poem_el(1)],
        "keys": [("钟山只隔数重山", 0.54)],
    },
    {
        "id": "s4",
        "label": "「绿」是全诗的诗眼",
        "narration": "第三句是全诗的眼。注意这个绿字，春风又绿江南岸。它不说到了，也不说过了，它说绿。一个字，把颜色写进来，把时间写进来，也把整个江南的春天写进来了。",
        "build": lambda: [_poem_el(2), circle_el("green-circle", *_green_center(), CHALK_RED)],
        "keys": [("第三句", 0.06), ("春风又绿江南岸", 0.35)],
    },
    {
        "id": "s5",
        "label": "从景回到人",
        "narration": "最后一句从景回到人。明月什么时候照着我回家？这个问题没有答案，所以整首诗就停在这里，停在一个问句上。",
        "build": lambda: [_poem_el(3)],
        "keys": [("明月何时照我还", 0.54)],
    },
    {
        "id": "s6",
        "label": "洪迈记下的改字过程",
        "narration": "这个绿字不是一下就写定的。洪迈在容斋续笔里记过王安石的手稿：先写又到江南岸，圈掉到字，批了两个字，不好；改成过，又圈掉；后来试过入，试过满，前后十来个字，最后才定在绿。差别我写在旁边。",
        "build": lambda: [
            text_el("focus", CMP_X, CMP_Y, "炼字 · 春风又绿江南岸", 50, CHALK_AMBER),
            text_el("focus-question", CMP_X, CMP_Y + 102, "到　写春风抵达", 44, CHALK_WHITE),
            text_el("cmp-guo", CMP_X, CMP_Y + 180, "过　写春风经过", 44, CHALK_WHITE),
            text_el("cmp-lv", CMP_X, CMP_Y + 258, "绿　写春风染绿了江岸", 44, CHALK_AMBER),
        ],
        "keys": [
            ("容斋续笔", 0.20),
            ("又到江南岸", 0.40),
            ("改成过", 0.52),
            ("定在绿", 0.84),
        ],
    },
    {
        "id": "s7",
        "label": "为什么是「绿」",
        "narration": "所以到只是抵达，过只是经过，绿是使江南变绿。它给的不只是动作，还有结果和颜色。这就是它比另外十几个字都好的地方，也是这首诗的诗眼。",
        "build": lambda: [
            text_el("conclusion-1", POEM_X, 669, "「绿」让无形的春风有了颜色", 42, CHALK_RED),
        ],
        "keys": [("诗眼", 0.58)],
    },
    {
        "id": "s8",
        "label": "轮到你判断",
        "narration": "现在轮到你了。如果换回到，丢掉的到底是什么？想清楚再答，我要看的是你的判断，不是你猜得快不快。",
        "build": lambda: [
            text_el("ask", POEM_X, 752, "换回「到」，丢了什么？", 42, CHALK_AMBER),
            underline_el("ask-line", POEM_X - 4, 811, 42 * 10 + 6, CHALK_AMBER),
        ],
        "keys": [("轮到你", 0.16)],
    },
]


def _keyed_at(narration: str, keyword: str, audio_ms: int, fallback: float, marks: list[dict]) -> int:
    """从同一声线的词界定位落笔时间，关键词可以跨过多个词。"""
    if not keyword:
        return int(audio_ms * fallback)
    if marks:
        spoken = "".join(mark["text"] for mark in marks)
        offset = spoken.find(keyword)
        if offset >= 0:
            for mark in marks:
                length = len(mark["text"])
                if offset < length:
                    duration = mark["endMs"] - mark["startMs"]
                    return mark["startMs"] + round(duration * offset / length)
                offset -= length
    pos = narration.find(keyword)
    if pos < 0:
        return int(audio_ms * fallback)
    # 旧录音缺少词界时沿用原来的字位估计。
    frac = min(0.92, max(0.06, pos / max(1, len(narration)) + 0.04))
    return int(audio_ms * frac)


def _keyed_board(seg: dict, ms: int, marks: list[dict]) -> tuple[list[dict], list[dict]]:
    els = seg["build"]()
    keys = seg["keys"]

    # 每个元素认领一个关键词时间点；没认领的按剩余空间均匀铺开
    at_map: dict[str, int] = {}
    used: set[int] = set()
    for i, (kw, fallback) in enumerate(keys):
        if i < len(els):
            t = _keyed_at(seg["narration"], kw, ms, fallback, marks)
            # 同一段落笔要有先后，避免堆在一起
            while t in used:
                t += 120
            used.add(t)
            at_map[els[i]["id"]] = min(t, max(240, ms - 220))

    ops = []
    for i, el in enumerate(els):
        t = at_map.get(el["id"])
        if t is None:
            base = int(ms * (0.32 + 0.5 * (i / max(1, len(els)))))
            t = min(base, max(240, ms - 200))
        ops.append(add(el, t))
        if el["id"] in {"cmp-lv", "conclusion-1"} or (seg.get("scriptKey") and el["id"] == "cmp-guo"):
            if t + 500 >= ms:
                continue
            ops.append({
                "kind": "pointer", "target_element_id": el["id"], "bbox": el["bbox"],
                "at": t + 500, "ms": min(2600, ms - t - 500),
            })
    ops.sort(key=lambda o: o["at"])
    return els, ops


def build_lesson(
    audio: dict[str, tuple[str, int]],
    speech_marks: dict[str, list[dict]] | None = None,
    script: list[dict] | None = None,
) -> dict:
    """按讲稿与实际语音编排每一笔。"""
    script = script or SEGMENTS
    segments = []
    for seg in script:
        url, ms = audio[seg["id"]]
        marks = (speech_marks or {}).get(seg["id"], [])
        if "storyboard" in seg:
            els, ops = seg["storyboard"](ms, marks)
        else:
            els, ops = _keyed_board(seg, ms, marks)

        segments.append(
            {
                "id": seg["id"],
                "label": seg["label"],
                "narration": seg["narration"],
                "scriptKey": seg.get("scriptKey", ""),
                "audioMs": ms,
                "audioUrl": url,
                "speechMarks": marks,
                "ops": ops,
                "boardAfter": els,
            }
        )

    return {
        "id": "bocaing-zhou",
        "title": "泊船瓜洲",
        "author": "王安石",
        "dynasty": "北宋",
        "goal": script[0].get("goal", "读懂四句之间的位置移动，说清「绿」字为什么比「到」「过」更好。"),
        "boardSize": BOARD,
        "segments": segments,
        "practice": PRACTICE,
        "materials": [
            {"id": "r-jiangyi", "title": "泊船瓜洲·课堂讲义", "kind": "讲义", "meta": "本课 8 节 · 随课查看"},
            {"id": "r-hongmai", "title": "容斋续笔·诗词改字", "kind": "阅读材料", "meta": "宋·洪迈 · 改字过程原始记载"},
            {"id": "r-lianxi", "title": "炼字判断·随堂练习", "kind": "练习", "meta": "1 题 · 形成性反馈"},
        ],
    }


PRACTICE = {
    "id": "p-dao-vs-lv",
    "prompt": "洪迈记下的初稿是「春风又到江南岸」。把定稿的「绿」换回「到」，丢掉的主要是什么？",
    "hint": "想一想：一个说的是事情到了没有，另一个说的是江南变成了什么样。",
    "options": [
        {"id": "a", "text": "丢掉的是江南变绿这个过程和颜色，只剩下「到了」这个结果。"},
        {"id": "b", "text": "丢掉的是押韵，绿和还、山不押。"},
        {"id": "c", "text": "什么都没丢，到和绿意思一样，只是王安石个人偏好。"},
    ],
    "correct": "a",
    "explain": {
        "a": "对。「到」只交代抵达，是结果；「绿」是使……变绿，既有过程又有颜色，还带出春意。这就是诗眼的分量。",
        "b": "押韵不是这里的关键——「到」和「绿」都不押韵，换字不影响韵脚。再看它们各自说出了什么。",
        "c": "差别恰恰在意思上：到是抵达，绿是使江南变绿。洪迈记他圈掉十来个字，说明这不是偏好，是取舍。",
    },
}


TRANSFER = {
    "id": "p-you-vs-zheng",
    "prompt": "联系「明月何时照我还」，「春风又绿江南岸」中的「又」为什么比「正」更贴切？",
    "hint": "把「又」和「何时」连起来读。春天的归来，和人的归期，有什么不同？",
    "options": [
        {"id": "a", "text": "「又」说明诗人已再次回到故乡，末句回忆的是上一次归来。"},
        {"id": "b", "text": "「又」让人想到春天年年归来，衬出诗人还不知道何时能归。"},
        {"id": "c", "text": "「又」和「正」只写眼前的春色，两字与末句的归期无关。"},
    ],
    "correct": "b",
    "explain": {
        "a": "留意「何时」这一问。又一次来的是春风，诗人仍在盼归，诗里还没有写他到家。",
        "b": "你把两句连起来了。春天又回来了，人却还要问「何时」能还。「正」只点出眼前的时刻，这层对照便淡了。",
        "c": "「正」写此刻，「又」还带出往年的春天。春去春回，人的归期却未定，再读末句就能听见这层惦念。",
    },
}

REINFORCE = {
    "id": "p-guo-vs-lv",
    "prompt": "把「春风又绿江南岸」读作「春风又过江南岸」。两句都写春风，哪一项说清了画面的差别？",
    "hint": "先看春风做了什么，再看风吹过之后，江岸发生了什么变化。",
    "options": [
        {"id": "a", "text": "「过」写江岸变绿的过程，「绿」只写春风吹过的方向。"},
        {"id": "b", "text": "「过」写春风吹过，「绿」写春风本身染上了绿色。"},
        {"id": "c", "text": "「过」写春风吹过江岸，「绿」还让人看见江岸被春风染绿。"},
    ],
    "correct": "c",
    "explain": {
        "a": "试着只读「春风又过江南岸」。能读出风吹过了，却看不出岸上是什么颜色。原句的「绿」补上了这层变化。",
        "b": "你读出了风在吹。再想一想，眼睛能看见变绿的是风，还是岸上的草木？是春风使江岸变绿。",
        "c": "正是这样。春风吹过，岸上草木变绿。一个「绿」字把风的动作和江岸的变化连在了一起。",
    },
}


def follow_up_kind(submission: dict) -> str:
    return "transfer" if submission["correct"] and not submission["usedHint"] else "reinforce"


# ---------- 插问：把对比直接写到板上 ----------


def _wrap(text: str, width: int, max_lines: int) -> list[str]:
    """长答只在黑板显示节选，标点尽量跟随前一个字。"""
    rest = re.sub(r"\s+", " ", text).strip()
    lines = []
    while rest and len(lines) < max_lines:
        cut = width
        if len(rest) > cut and rest[cut] in "，。！？、；：」”）":
            cut += 1
        if len(lines) + 1 == max_lines and len(rest) > cut:
            lines.append(rest[:width - 1] + "…")
            break
        lines.append(rest[:cut])
        rest = rest[cut:].lstrip()
    return lines


def build_ask_ops(question: str, answer: str, segment_id: str = "") -> tuple[list[dict], list[dict]]:
    title = _wrap("追问 · " + question, 18, 1)[0]
    elements = [text_el("ask-q", CMP_X, 444, title, 35, CHALK_AMBER)]
    for index, line in enumerate(_wrap(answer, 18, 6)):
        elements.append(text_el(f"ask-a{index}", CMP_X, 510 + index * 52, line, 35))

    # 只有第六段讲完，右上方才一定有三条完整的比较笔记。
    if segment_id in {"s7", "s8"}:
        match = re.search(r"(?:[「“‘]|改成|换成|不用|换回)([过到绿])", question)
        if match:
            row_y = {"到": 102, "过": 180, "绿": 258}[match.group(1)]
            elements.append(underline_el("ask-mark", CMP_X, CMP_Y + row_y + 56, 44, CHALK_RED))
    return elements, [add(el, 60 + index * 220) for index, el in enumerate(elements)]
