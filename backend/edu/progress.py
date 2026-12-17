"""按当前学生的已交答案汇总学习记录。保留开始下一轮前的最近一次评价。"""
from collections import Counter, defaultdict

from fastapi import APIRouter

from . import curriculum, practice, semester, store

router = APIRouter()


def study_guide(lesson_id: str, lesson: dict) -> dict | None:
    """只回顾同一课程已交过的题，当前轮练习留在本课。"""
    uid = store.user_id()
    current_ids = {lesson["practice"]["id"]}
    if lesson.get("followUp"):
        current_ids.add(lesson["followUp"]["practice"]["id"])
    with store.db() as c:
        c.execute("BEGIN")
        agenda = semester._read(c, uid)
        sessions = agenda["sessions"] if agenda["plan"] and not agenda["paused"] else []
        related = [s for s in sessions if s.get("lessonId") == lesson_id]
        session = next((s for s in related if s.get("round") == lesson["round"] and s.get("opened")), None)
        if not session:
            session = next((s for s in related if s["state"] in ("started", "planned")), None)
        minutes = session["minutes"] if session else None
        criteria = session.get("successCriteria") if session else None
        if not agenda["plan"]:
            from . import schedule
            weekly = schedule.current_plan(c, uid)
            if weekly and not weekly["paused"] and weekly.get("lessonId") == lesson_id:
                minutes = weekly["minutes"]
        prior_lessons = {lesson_id}
        if session:
            prior_lessons.update(s["lessonId"] for s in sessions if s.get("lessonId")
                                 and s["course"] == session["course"] and s["state"] == "done")
        # 优先复习同一篇的旧题，第一次学本篇时才回看这门课最近的一题。
        in_scope = ",".join("?" for _ in prior_lessons)
        excluded = ",".join("?" for _ in current_ids)
        prior = c.execute(
            f"""SELECT * FROM submission WHERE user_id=? AND lesson_id IN ({in_scope})
                AND (lesson_id<>? OR practice_id NOT IN ({excluded}))
                ORDER BY (lesson_id=?) DESC, rowid DESC LIMIT 1""",
            (uid, *prior_lessons, lesson_id, *current_ids, lesson_id),
        ).fetchone()
        recap = None
        if prior:
            answer = store._submission(prior)
            recap = {key: answer.get(key) for key in ("title", "prompt", "answer", "explain", "at")}
    if not recap and (not minutes or minutes < 10):
        return None
    return {"minutes": minutes, "check": criteria, "recap": recap}


def _upcoming(c, uid: str) -> dict:
    agenda = semester._read(c, uid)
    plan = agenda["plan"]
    if not plan or agenda["paused"]:
        return {}
    topics = semester._topics(plan)
    known = semester._known(c, uid, topics, semester._section_keys(plan))
    result = {}
    for item in agenda["sessions"]:
        if item["state"] != "planned":
            continue
        lesson = item.get("lessonId") or known.get(semester._topic(item))
        if lesson and lesson not in result:
            result[lesson] = {key: item[key] for key in ("at", "reason", "kind")}
    return result


def _latest(rounds: list[practice.Round], answers: dict) -> dict:
    for turn in rounds:
        if not turn.exercise and turn.lesson_id != curriculum.BASE:
            continue
        first = answers.get(turn.question("first")["id"])
        if not first:
            continue
        step = practice.follow_up_kind(first)
        second = answers.get(turn.question(step)["id"])
        level, feedback = practice.assessment(turn.topic, first, second)
        current = turn.number == rounds[0].number
        return {"level": level, "feedback": feedback, "focus": turn.title,
                "at": (second or first)["at"], "newRound": not current,
                "next": step if current and not second else None,
                "reviewId": first["practiceId"] if current and second else None}
    return {}


@router.get("/progress")
def progress() -> dict:
    uid = store.user_id()
    answers = defaultdict(dict)
    turns = defaultdict(list)
    with store.db() as c:
        c.execute("BEGIN")
        upcoming = _upcoming(c, uid)
        positions = {row["lesson_id"]: row for row in c.execute(
            "SELECT lesson_id, updated_at, done FROM lesson_position WHERE user_id=?", (uid,))}
        for row in c.execute("SELECT * FROM submission WHERE user_id=? ORDER BY rowid", (uid,)):
            answers[row["lesson_id"]][row["practice_id"]] = store._submission(row)
        # 只读题号与重点，跨课回顾无需加载每节课的整份讲稿。
        for row in c.execute(
            """SELECT lesson_id,number,topic,variant,json_extract(exercise,'$.title') AS title,
                      json_extract(exercise,'$.first.id') AS first_id,
                      json_extract(exercise,'$.transfer.id') AS transfer_id,
                      json_extract(exercise,'$.reinforce.id') AS reinforce_id
               FROM practice_round WHERE user_id=? ORDER BY number DESC""", (uid,)
        ):
            item = None
            if row["first_id"]:
                item = {"title": row["title"] or "", **{step: {"id": row[step + "_id"]}
                        for step in ("first", "transfer", "reinforce")}}
            turns[row["lesson_id"]].append(practice.Round(row["number"], row["topic"], row["variant"], item, row["lesson_id"]))
        if not turns[curriculum.BASE]:
            turns[curriculum.BASE].append(practice._current(c, curriculum.BASE, uid=uid))
    items = []
    for lesson_id in positions.keys() | answers.keys():
        history = answers[lesson_id]
        pos = positions.get(lesson_id)
        result = _latest(turns[lesson_id], history)
        missing = Counter()
        for answer in history.values():
            if not answer["correct"]:
                labels = [crit["label"] for crit in answer.get("criteria", []) if not crit["met"]]
                missing.update(list(dict.fromkeys(labels)) or [answer["title"].split(" · ")[0]])
        items.append({
            "lessonId": lesson_id, "assessment": result or None, "upcoming": upcoming.get(lesson_id),
            "updatedAt": max([answer["at"] for answer in history.values()] + [pos["updated_at"] if pos else ""]),
            "finished": bool(pos and pos["done"]), "attempts": len(history),
            "independent": sum(a["correct"] and not a["usedHint"] for a in history.values()),
            "hints": sum(a["usedHint"] for a in history.values()),
            "misses": [{"label": label, "count": count} for label, count in missing.most_common(3)],
        })
    items.sort(key=lambda item: (item["updatedAt"], item["lessonId"]), reverse=True)
    return {"items": items}
