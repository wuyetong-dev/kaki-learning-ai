"""一轮两题。老师选取本课重点，服务端按正式作答分支，历史题保留当时的讲评。"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from dataclasses import dataclass

from fastapi import HTTPException

from . import curriculum, open_practice, store
from .lesson import follow_up_kind
from .practice_bank import BANK

LESSON = curriculum.BASE
TITLES = {"imagery": "借景抒情", "place": "远近与归心", "reading": "读出节奏", "word": "炼字"}
SKILLS = {
    "imagery": "从眼前的景物读出诗人的思乡之情",
    "place": "分清京口、瓜洲与钟山的远近和视角",
    "reading": "结合语意辨别朗读的停顿和重音",
    "word": "辨别「绿」写出的颜色与变化",
}
STEPS = {
    "imagery": "先找景物，再找把景物和心情连起来的字",
    "place": "先标出诗人站的位置，再辨认他望向哪里",
    "reading": "先按意思划分停顿，再听哪一个字需要重读",
    "word": "把两个字放回诗里，比一比眼前的画面",
}


@dataclass(frozen=True)
class Round:
    number: int
    topic: str
    variant: int
    exercise: dict | None = None
    lesson_id: str = LESSON

    @property
    def title(self) -> str:
        if self.lesson_id == LESSON:
            return TITLES[self.topic]
        return (self.exercise or {}).get("title", "")

    def question(self, step: str) -> dict:
        label = {"first": "随堂练习", "transfer": "迁移练习", "reinforce": "巩固练习"}[step]
        title = f"{self.title} · {label}"
        if self.exercise and step in self.exercise:
            return {**self.exercise[step], "title": title}
        if self.lesson_id != LESSON:
            raise HTTPException(409, "这节课还没有备好，请重新进入课堂。")
        template = BANK[self.topic][self.variant][step]
        # 复习可以再次遇到同一知识点。每轮单独记账，重复发送同一题只认第一次提交。
        qid = template["id"] if self.number == 1 else f"{template['id']}-r{self.number}"
        return {**template, "id": qid, "title": title}


def _current(c: sqlite3.Connection, lesson_id: str = LESSON, *, uid: str | None = None) -> Round:
    row = c.execute(
        """SELECT number,topic,variant,exercise FROM practice_round WHERE user_id=? AND lesson_id=?
           ORDER BY number DESC LIMIT 1""", (uid or store.user_id(), lesson_id)
    ).fetchone()
    # 旧版仅有一组固定炼字题，无须改写已有提交。
    if not row:
        return Round(1, "word" if lesson_id == LESSON else lesson_id, 0, None, lesson_id)
    return Round(row["number"], row["topic"], row["variant"], json.loads(row["exercise"]) if row["exercise"] else None, lesson_id)


def first_question(c: sqlite3.Connection) -> dict:
    return _current(c).question("first")


def _assign(c: sqlite3.Connection, number: int, topic: str, exercise: dict | None = None,
            lesson_id: str = LESSON) -> Round:
    uid = store.user_id()
    previous = c.execute(
        "SELECT COUNT(*) FROM practice_round WHERE user_id=? AND lesson_id=? AND topic=? AND number<?",
        (uid, lesson_id, topic, number),
    ).fetchone()[0]
    variant = previous % len(BANK[topic]) if lesson_id == LESSON else 0
    c.execute(
        """INSERT INTO practice_round(user_id,lesson_id,number,topic,variant,exercise) VALUES(?,?,?,?,?,?)
           ON CONFLICT(user_id,lesson_id,number) DO UPDATE SET topic=excluded.topic,variant=excluded.variant,
           exercise=excluded.exercise""",
        (uid, lesson_id, number, topic, variant, json.dumps(exercise, ensure_ascii=False) if exercise else None),
    )
    return Round(number, topic, variant, exercise, lesson_id)


def _hinted(c: sqlite3.Connection, qid: str, lesson_id: str) -> bool:
    return c.execute(
        "SELECT 1 FROM practice_hint WHERE user_id=? AND lesson_id=? AND practice_id=?",
        (store.user_id(), lesson_id, qid),
    ).fetchone() is not None


def _public(c: sqlite3.Connection, question: dict, lesson_id: str) -> dict:
    data = {key: question[key] for key in ("id", "prompt", "hint", "options")}
    if question.get("format") == "open":
        data.update({key: question[key] for key in ("format", "source", "verse") if question.get(key)})
        if question.get("originalPrompt"):
            data["revise"] = True
    if _hinted(c, question["id"], lesson_id):
        data["hintUsed"] = True
    return data


def assessment(topic: str, first: dict, second: dict | None) -> tuple[str, str]:
    """只有两次无提示的独立判断、且包含迁移题，才能确认本课的初步掌握。"""
    transfer = follow_up_kind(first) == "transfer"
    if topic not in TITLES:
        if not second and transfer:
            return "pending", "这次你独立说清楚了。再换一个情境试试。"
        if second and second["correct"] and not second["usedHint"]:
            if transfer:
                return "mastered", "两道题都能独立完成，这个重点已初步掌握。下次可以继续深入。"
            return "review", "这次已经能独立完成。下次换个情境再试一次。"
        missing = "、".join(i["label"] for i in (second or first)["criteria"] if not i["met"])
        return "support", (f"我们再练一练{missing}。" if missing else "下一步，试着不看提示自己完成。")
    title = TITLES[topic]
    if first.get("criteria"):
        return open_practice.feedback(title, first, second)
    if not second:
        if transfer:
            return "pending", f"你独立答对了第一题。换个情境，再试试能否{SKILLS[topic]}。"
        detail = "借助提示答对了" if first["correct"] else "还有一处没想通"
        return "support", f"第一题{detail}。再试一道巩固题吧。{STEPS[topic]}。"
    if second["correct"] and not second["usedHint"]:
        if transfer:
            return "mastered", f"首题和迁移题都独立答对了。本课的{title}已初步掌握，下次换个重点读这首诗。"
        return "review", f"你独立答对了巩固题。下次再换个情境，看看能不能自己{SKILLS[topic]}。"
    detail = "借助提示答对了" if second["correct"] else "这次没答对"
    label = "迁移题" if transfer else "巩固题"
    return "support", f"{label}{detail}。下次讲{title}时，我们一起{STEPS[topic]}。"


def _snapshot(c: sqlite3.Connection, current: Round) -> dict:
    if current.lesson_id != LESSON and not current.exercise:
        return {"round": current.number, "topicTitle": curriculum.target(c, store.user_id(), current.lesson_id)["title"],
                "feedback": "", "practice": {"id": ""}, "submitted": None, "followUp": None}
    question = current.question("first")
    first = store.answer(c, current.lesson_id, question["id"])
    follow = None
    feedback = ""
    if first:
        kind = follow_up_kind(first)
        next_question = current.question(kind)
        second = store.answer(c, current.lesson_id, next_question["id"])
        follow = {"kind": kind, "practice": _public(c, next_question, current.lesson_id), "submitted": second}
        _, feedback = assessment(current.topic, first, second)
    return {
        "round": current.number, "topicTitle": current.title, "feedback": feedback,
        "practice": _public(c, question, current.lesson_id), "submitted": first, "followUp": follow,
    }


def current(lesson_id: str = LESSON) -> dict:
    with store.db() as c:
        c.execute("BEGIN")
        return _snapshot(c, _current(c, lesson_id))


def for_lesson(topic: str, lecture: str, saved: list[dict], rules: str) -> dict:
    """在同一学生的备课锁内调用。刷新、切换声线时复用同一题。"""
    signature = hashlib.sha256(json.dumps([topic, lecture, saved, rules], sort_keys=True).encode()).hexdigest()
    with store.db() as c:
        current = _current(c)
        if current.exercise and current.exercise["signature"] == signature:
            return _snapshot(c, current)

    first = open_practice.draft(topic, lecture, saved, rules)
    exercise = {"signature": signature}
    if first:
        exercise.update(first=first, lecture=lecture)
    with store.db(write=True) as c:
        latest = _current(c)
        if latest != current or store.answer(c, LESSON, latest.question("first")["id"]):
            return _snapshot(c, latest)
        return _snapshot(c, _assign(c, current.number, topic, exercise))


def _question(c: sqlite3.Connection, current: Round, qid: str) -> dict:
    first = current.question("first")
    if qid == first["id"]:
        return first
    answered = store.answer(c, current.lesson_id, first["id"])
    if answered:
        follow = current.question(follow_up_kind(answered))
        if qid == follow["id"]:
            return follow
    raise HTTPException(409, "这道题已切换，请刷新课堂查看当前练习。")


def hint(qid: str, lesson_id: str = LESSON) -> dict:
    from . import memories

    with memories.student_lock(), store.db(write=True) as c:
        question = _question(c, _current(c, lesson_id), qid)
        if not store.answer(c, lesson_id, qid):
            c.execute("INSERT OR IGNORE INTO practice_hint VALUES(?,?,?)", (store.user_id(), lesson_id, qid))
        return {"hint": question["hint"]}


def _receipt(state: dict, record: dict, *, duplicate: bool) -> dict:
    details = {key: record[key] for key in ("answer", "verse", "criteria") if key in record}
    return {
        **details, "ok": True, "correct": record["correct"], "optionId": record["optionId"],
        "assisted": record["usedHint"], "message": "已保留第一次提交的答案。" if duplicate else "已提交。",
        "explain": record["explain"], "followUp": state["followUp"], "feedback": state["feedback"],
        "evidence": {"submissionId": record["id"], "attempts": 1, "firstTry": not record["usedHint"],
                     "at": record["at"]},
    }


def submit(qid: str, option_id: str, used_hint: bool, answer: str = "", lesson_id: str = LESSON) -> dict:
    from . import memories
    from .dialogue import teaching_rules

    with memories.student_lock():
        with store.db() as c:
            current = _current(c, lesson_id)
            question = _question(c, current, qid)
            existing = store.answer(c, lesson_id, qid)
            if existing:
                return _receipt(_snapshot(c, current), existing, duplicate=True)
            assisted = used_hint or _hinted(c, qid, lesson_id)

        # 模型调用期间不占数据库写锁。批阅失败时保留原题，学生可以再次提交。
        response = None
        exercise = current.exercise
        if question.get("format") == "open":
            if option_id or not answer.strip():
                raise HTTPException(400, "请用自己的话写下回答。")
            if lesson_id == LESSON:
                response = open_practice.evaluate(question, answer.strip())
            else:
                from . import course_teaching
                plan = exercise["plan"]
                reading = plan.get("reading") or plan.get("excerpt", "")
                response = course_teaching.evaluate({**question, "reading": reading}, answer.strip())
            if qid == current.question("first")["id"]:
                correct = all(item["met"] for item in response["criteria"])
                step = follow_up_kind({"correct": correct, "usedHint": assisted})
                exercise = current.exercise.copy()
                if lesson_id != LESSON:
                    following = course_teaching.follow_up(exercise["plan"], response, step)
                else:
                    following = open_practice.draft(
                        current.topic, exercise.pop("lecture"), memories.context(), teaching_rules().text,
                        step=step, previous=question, response=response,
                    )
                if following:
                    exercise[step] = following
        elif answer or option_id not in {option["id"] for option in question["options"]}:
            raise HTTPException(400, "请选择本题的一个选项。")

        with store.db(write=True) as c:
            latest = _current(c, lesson_id)
            _question(c, latest, qid)
            if not assisted and _hinted(c, qid, lesson_id):
                raise HTTPException(409, "提示记录已更新，请重新提交。")
            record = store.submit(c, lesson_id, question, option_id, assisted, response)
            if not record["duplicate"] and exercise != current.exercise:
                latest = _assign(c, current.number, current.topic, exercise, lesson_id)
            state = _snapshot(c, latest)
            if not record["duplicate"]:
                follow = state["followUp"]
                level, _ = assessment(latest.topic, state["submitted"], follow["submitted"])
                step = follow["kind"] if follow["submitted"] else "first"
                memories.record_practice(c, latest.topic, level, record, step=step, course_title=latest.title)
                from . import semester
                semester.record(c, store.user_id(), lesson_id, latest.number, done=True, assessment=level)
            return _receipt(state, record, duplicate=record["duplicate"])


def review(previous_id: str, lesson_id: str = LESSON) -> dict:
    from . import memories

    with memories.student_lock(), store.db(write=True) as c:
        current = _current(c, lesson_id)
        if (lesson_id != LESSON and not current.exercise) or current.question("first")["id"] != previous_id:
            # 重试同一次复习请求时返回当前轮次，不能再次重置进度。
            if store.answer(c, lesson_id, previous_id):
                return {"round": current.number}
            raise HTTPException(409, "请刷新课堂后再复习。")
        state = _snapshot(c, current)
        if not state["followUp"] or not state["followUp"]["submitted"]:
            raise HTTPException(409, "还有练习没完成，请继续当前课堂。")
        return {"round": advance(c, current).number}


def advance(c: sqlite3.Connection, current: Round) -> Round:
    """完成两道题后，复习和按课表开课使用相同的轮次及进度。"""
    lesson_id = current.lesson_id
    _assign(c, current.number, current.topic, current.exercise, lesson_id)
    upcoming = _assign(c, current.number + 1, current.topic, lesson_id=lesson_id)
    c.execute(
        """UPDATE lesson_position SET segment_index=0,segment_id='s1',script_key='',elapsed_ms=0,done=0,
           updated_at=?,updated_ms=MAX(updated_ms+1,?) WHERE user_id=? AND lesson_id=?""",
        (store.now(), time.time_ns() // 1_000_000, store.user_id(), lesson_id),
    )
    return upcoming
