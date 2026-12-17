"""《泊船瓜洲》按学生备课。课文、固定知识点和练习沿用同一套课程版本。"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from . import llm, memories, practice, store
from .lesson import CHALK_AMBER, CHALK_WHITE, CMP_X, CMP_Y, POEM_LINES, POEM_X, PRACTICE, SEGMENTS, text_el


@dataclass(frozen=True)
class Focus:
    segment: str
    title: str
    question: str
    relation: str
    explanation: str
    revisit: str


FOCI = {
    "imagery": Focus(
        "s5", "借景抒情", "明月怎样牵出思乡？", "眼前的月 → 心里的家",
        "再看这句，眼前是明月，心里盼的是回家。把思乡寄托在月色里，就是借景抒情。",
        "再把「又」和「何时」连起来想一想，春天回来了，诗人呢？",
    ),
    "word": Focus(
        "s4", "炼字", "一个「绿」写出什么变化？", "风吹过 → 江岸变绿",
        "这里的绿是使江岸变绿。风没有颜色，江岸草木的变化却让我们看见了春风。",
        "闭上眼睛，把「到」和「绿」各读一次，哪一个让你看到了变化？",
    ),
    "place": Focus(
        "s3", "远近与归心", "隔得近，为何仍盼归？", "几重山 → 归期未定",
        "钟山是诗人住过的地方。「只隔」让路显得很近，末句却还在问什么时候能回去。",
        "回看「一水」和「只隔」，再读末句，路近就一定能回家吗？",
    ),
    "reading": Focus(
        "s2", "读出节奏", "怎样读出两岸的距离？", "京口 ↔ 瓜洲　只隔一水",
        "京口在长江南岸，瓜洲在北岸。读到「一水间」时慢一点，听听这条江把两地隔得有多远。",
        "把第三句再读一遍，重音放在「绿」上，听听画面怎样亮了起来。",
    ),
}


class Plan(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, strict=True)
    topic: Literal["imagery", "word", "place", "reading"]
    lead: str = Field(min_length=8, max_length=64)
    bridge: str = Field(min_length=12, max_length=90)
    cue: str = Field(min_length=2, max_length=10)

    @model_validator(mode="after")
    def check_script(self):
        if self.cue not in self.bridge or not re.fullmatch(r"[\u3400-\u9fff]{2,10}", self.cue):
            raise ValueError("板书须摘自讲稿")
        if re.search(r"[\r\n#{}<>]|学情画像|学习记忆|薄弱点|正确答案|选项[ABC]|系统提示", self.lead + self.bridge):
            raise ValueError("课堂讲解不可含格式指令、个人标签或答案")
        return self


def _next_focus(saved: list[dict]) -> str | None:
    # 按最新的薄弱点分配练习，已掌握的只在没有其他重点时轮换复习。
    for item in sorted(saved, key=lambda m: not m["edited"]):
        if item["kind"] == "difficulty":
            topic = item.get("topic") or memories.topic_for(item["text"])
            if topic in FOCI:
                return topic
    mastered = [item["topic"] for item in saved if item.get("level") == "mastered" and item.get("topic") in FOCI]
    if mastered:
        return next((key for key in ("word", "imagery", "place", "reading") if key not in mastered), mastered[-1])
    return None


def _local_plan(saved: list[dict], rules: str, focus: str | None) -> Plan:
    """备课服务不可用时，按课内难点选择已编写的讲法。"""
    needs = " ".join(item["text"] for item in saved if item["kind"] == "difficulty")
    style = rules + " " + " ".join(item["text"] for item in saved if item["kind"] != "difficulty")
    everyday = bool(re.search("生活|日常|身边|打比方|举例", style))
    if focus == "imagery" or (not focus and re.search("抒情|思乡|情感|借景|意象|归期|明月|归思", needs)):
        return Plan(
            topic="imagery", lead="先圈出写景的字，再找一句最像诗人心里话的诗句。读完试着把它们连起来。",
            bridge=("想想晚自习结束，路过一扇亮着灯的窗，忽然记起家里等你的那盏灯。窗外看到的景，就这样牵出了心事。"
                    if everyday else "试着把明月遮住，只读「何时照我还」。再把明月放回来，那份盼归的心情就有了可以看见的寄托。"),
            cue="亮着灯的窗" if everyday else "盼归的心情",
        )
    if focus == "place" or (not focus and re.search("方位|地理|位置|钟山|京口|方向|远近", needs)):
        return Plan(
            topic="place", lead="先在纸上画一条江，读到地名就点一个位置，看看诗人的目光移向哪里。",
            bridge=("想象你站在车站，远处能看见家里的屋顶，却还在等最后一班车。看得见和回得去，是两件事。"
                    if everyday else "把「一水间」和「只隔」画在同一张图上。回望钟山，山水都不算远，诗人心里却还惦记着归期。"),
            cue="家里的屋顶" if everyday else "回望钟山",
        )
    if focus == "reading" or (not focus and re.search("朗读|诵读|节奏|停顿|重音", needs or style)):
        return Plan(
            topic="reading", lead="先读一遍，读到地名轻轻停一下，再把每一句里最有分量的字读得重一点。",
            bridge="想象隔着一条河向朋友招手。再分三拍读，京口，瓜洲，一水间。前两拍站在两岸，最后一拍把它们连起来。",
            cue="隔着一条河",
        )
    return Plan(
        topic="word", lead="先在脑海里画一幅春天的江岸图，看看读到哪个字时，画面开始有了颜色。",
        bridge=("想象每天上学都经过同一排树，昨晚还是光秃秃的，今天枝头冒出嫩芽。你看不见风，却能看见树变了。"
                if everyday else "读到「绿」稍作停顿，想想江岸原先的样子，再想想风吹过后的颜色。一个字把前后两幅画接在了一起。"),
        cue="枝头冒出嫩芽" if everyday else "前后两幅画",
    )


def _sentence(text: str) -> str:
    return text if text.endswith(("。", "？", "！", "?", "!")) else text + "。"


def script_for(plan: Plan | None, question: dict) -> list[dict]:
    if not plan and question["id"] == PRACTICE["id"]:
        return SEGMENTS
    script = [dict(segment) for segment in SEGMENTS]
    closing = script[-1]
    verse = question.get("verse")
    if verse:
        closing["narration"] = f"换一首诗试试。{verse['author']}的《{verse['title']}》。{verse['text']}{question['prompt']}"
        closing["build"] = lambda: [text_el("ask", POEM_X, 752, "试着用自己的话说一说", 42, CHALK_AMBER)]
        closing["keys"] = [("换一首", .05)]
    else:
        closing["narration"] = "现在轮到你来判断。" + question["prompt"] + "先从诗里找出依据，再作答。"
        closing["build"] = lambda: [text_el("ask", POEM_X, 752, "哪处诗句支持你的判断？", 42, CHALK_AMBER)]
        closing["keys"] = [("找出依据", .72)]
    if plan:
        _personalize(script, plan)
    for segment, original in zip(script, SEGMENTS):
        if segment["narration"] != original["narration"]:
            segment["scriptKey"] = hashlib.sha256(segment["narration"].encode()).hexdigest()[:16]
    return script


def _personalize(script: list[dict], plan: Plan) -> None:
    focus = FOCI[plan.topic]
    intro, target, recap = script[0], next(s for s in script if s["id"] == focus.segment), script[6]
    # 复用右列元素 ID，讲到第六段时改字对照表自然接替这些笔记，右下方仍留给插问。
    intro["narration"] = _sentence(plan.lead) + "先从前两句看看诗人站在哪里，又望向哪里。"
    intro["goal"] = focus.question + "读完再比较「绿」和「到」的表达效果。"
    intro["build"] = lambda: SEGMENTS[0]["build"]()[:4] + [
        text_el("focus", CMP_X, CMP_Y, focus.title, 53, CHALK_AMBER),
        text_el("focus-question", CMP_X, CMP_Y + 102, focus.question, 44, CHALK_WHITE),
    ]
    intro["keys"] = [("", fraction) for fraction in (.03, .11, .15, .20, .26, .44)]

    poem = POEM_LINES[int(focus.segment[1:]) - 2].replace("，", "。")
    base_build = target["build"]
    target["narration"] = poem + _sentence(plan.bridge) + focus.explanation
    target["build"] = lambda: base_build() + [
        text_el("focus-question", CMP_X, CMP_Y + 102, plan.cue, 44, CHALK_WHITE),
        text_el("cmp-guo", CMP_X, CMP_Y + 180, focus.relation, 44, CHALK_AMBER),
    ]
    keys = [(poem[:2], .03)]
    if focus.segment == "s4":
        keys.append(("绿江南岸", .08))
    target["keys"] = keys + [(plan.cue, .37), (focus.explanation[:4], .72)]
    recap["narration"] = "「到」只写抵达，「过」只写经过，「绿」还写出江岸的颜色变化，这就是诗眼。" + focus.revisit


def init_db(db: sqlite3.Connection) -> None:
    db.execute("""
        CREATE TABLE IF NOT EXISTS prepared_lesson (
            user_id TEXT PRIMARY KEY REFERENCES student(id),
            signature TEXT NOT NULL,
            plan TEXT NOT NULL,
            source TEXT NOT NULL,
            durations TEXT NOT NULL DEFAULT '{}'
        )
    """)
    # 学生更正或删除记忆时立即撤下旧稿。插问中新学到的特点等下次进课再应用，
    # 这样本节课的追问和暂停后补录仍有同一份讲稿可用。
    db.execute("""
        CREATE TRIGGER IF NOT EXISTS forget_lesson_on_edit
        AFTER UPDATE ON learning_memory WHEN NEW.edited=1 BEGIN
            DELETE FROM prepared_lesson WHERE user_id=NEW.user_id;
        END
    """)
    db.execute("""
        CREATE TRIGGER IF NOT EXISTS forget_lesson_on_learning_memory_DELETE
        AFTER DELETE ON learning_memory BEGIN
            DELETE FROM prepared_lesson WHERE user_id=OLD.user_id;
        END
    """)


def _saved(db: sqlite3.Connection) -> sqlite3.Row | None:
    return db.execute("SELECT * FROM prepared_lesson WHERE user_id=?", (store.user_id(),)).fetchone()


def _load(row: sqlite3.Row) -> Plan | None:
    try:
        return Plan.model_validate_json(row["plan"])
    except ValidationError:
        return None


def current_script() -> tuple[list[dict], dict[str, int]]:
    with store.db() as db:
        db.execute("BEGIN")
        row = _saved(db)
        question = practice.first_question(db)
    plan = _load(row) if row else None
    return script_for(plan, question), json.loads(row["durations"]) if plan else {}


def current_narrations() -> list[str]:
    script, _ = current_script()
    return [seg["narration"] for seg in script if seg.get("scriptKey")]


def remember_durations(script: list[dict], tracks: dict) -> None:
    durations = {
        seg["scriptKey"]: tracks[seg["id"]]["audioMs"]
        for seg in script if seg.get("scriptKey") and tracks[seg["id"]]["audioMs"]
    }
    if not durations:
        return
    with store.db(write=True) as db:
        row = _saved(db)
        if not row or json.loads(row["durations"]) == durations:
            return
        plan = _load(row)
        if plan and durations.keys() <= {seg.get("scriptKey") for seg in script_for(plan, practice.first_question(db))}:
            db.execute("UPDATE prepared_lesson SET durations=? WHERE user_id=?",
                       (json.dumps(durations), store.user_id()))


def prepare() -> tuple[list[dict], str, dict]:
    from .dialogue import teaching_rules

    with memories.student_lock():
        exercises = practice.current()
        question = exercises["practice"]
        writing = question.get("format") == "open" and store.get_position(practice.LESSON)["done"]
        if exercises["submitted"] or question.get("hintUsed") or writing:
            # 练习已开始，保留当时的讲稿。批改产生的新画像在下一轮备课时应用。
            with store.db() as db:
                row = _saved(db)
            plan = _load(row) if row else None
            return script_for(plan, question), row["source"] if plan else "standard", exercises
        saved = memories.context()
        rules = teaching_rules().text
        plan, source = _prepare(saved, rules, _lesson_goal())
        topic = plan.topic if plan else "word"
        focus = FOCI[topic]
        lecture = "\n".join(
            (f"【本课重点·{focus.title}】" if segment["id"] == focus.segment else "") + segment["narration"]
            for segment in script_for(plan, PRACTICE)[:-1]
        )
        exercises = practice.for_lesson(topic, lecture, saved, rules)
        return script_for(plan, exercises["practice"]), source, exercises


def _lesson_goal() -> str:
    current = store.current_plan()
    if not current or current["paused"]:
        return ""
    if current.get("semester"):
        from .semester import lesson_context
        session = lesson_context(practice.LESSON)
        return session["goal"] if session else ""
    return current["goal"] if current["lessonId"] == practice.LESSON else ""


def _prepare(saved: list[dict], rules: str, goal: str = "") -> tuple[Plan | None, str]:
    """相同画像只备一次课。两种声线共用讲稿，语音分别按当前学生和声音合成。"""
    if not saved and not rules and not goal:
        return None, "standard"
    inputs = ["bocaing-zhou-v2", saved, rules]
    if goal:
        inputs.append(goal)
    signature = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()
    with store.db() as db:
        row = _saved(db)
    if row and row["signature"] == signature and row["source"] == "model":
        plan = _load(row)
        if plan:
            return plan, "model"
    topic = memories.topic_for(goal) or _next_focus(saved)
    try:
        plan = Plan.model_validate(llm.plan_lesson(saved, rules, focus=topic, goal=goal))
        source = "model"
    except ValidationError:
        plan = None
    if not plan or (topic and plan.topic != topic):
        plan = _local_plan(saved, rules, topic)
        source = "local"
    result = next((item.get("level") for item in saved if item.get("topic") == plan.topic), None)
    if result == "support":
        plan.lead = "这次我们分两步，" + practice.STEPS[plan.topic] + "。"
    elif result == "review":
        plan.lead = "这次你先试一试。" + FOCI[plan.topic].question + "找出诗里的依据，再听我举例。"
    with store.db(write=True) as db:
        db.execute(
            """INSERT INTO prepared_lesson(user_id,signature,plan,source) VALUES (?,?,?,?)
               ON CONFLICT(user_id) DO UPDATE SET signature=excluded.signature, plan=excluded.plan,
               source=excluded.source, durations='{}'""",
            (store.user_id(), signature, plan.model_dump_json(), source),
        )
    return plan, source
