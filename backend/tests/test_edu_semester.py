"""学期计划跨主页、约课、课堂、作答和画像的集成回归。"""
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

import app_edu
from edu import course_sources, course_teaching, curriculum, llm, semester, store, tts

API = "/api/edu/"
PASSAGE = "师者，所以传道受业解惑也。"
CORRECT = "这里的所以相当于用来，说明老师的作用。"


def question(*_):
    return {"id": "course-" + uuid4().hex, "format": "open", "source": "model",
            "prompt": "请解释句中所以的意思并指出依据。", "hint": "把词换成现代汉语试试。",
            "options": [], "guide": "用来", "rubric": {"词义": "用来", "句法": "判断句", "作用": "定义"}}


def prepare(target, sources, saved, rules, previous=None):
    return {"goal": target["goal"], "practice": question(), "segments": [
        {"label": "读原文", "narration": sources[0]["text"], "lines": [PASSAGE, "判断句"]},
        {"label": "随堂练习", "narration": "请解释所以的含义。", "lines": ["所以", "古今义"]},
    ]}


def grade(item, answer):
    return {"answer": answer, "explain": "回到句子里判断。",
            "criteria": [{"label": label, "met": answer == CORRECT, "comment": "关注句子的作用。"}
                         for label in item["rubric"]]}


class TestSemester(TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.multiple(store, DATA_DIR=directory, DB_PATH=directory / "learning.db"))
        self.enterContext(patch.object(llm, "complete", return_value=llm.Answer(reply="一起安排学习。")))
        self.enterContext(patch.object(course_sources, "find_sources", return_value=[
            {"title": "师说", "kind": "阅读材料", "source": "课文", "url": "", "text": PASSAGE},
        ]))
        self.prepare = self.enterContext(patch.object(course_teaching, "prepare", side_effect=prepare))
        self.enterContext(patch.object(course_teaching, "evaluate", side_effect=grade))
        self.enterContext(patch.object(course_teaching, "follow_up", side_effect=question))
        self.enterContext(patch.object(tts, "warm", side_effect=lambda script, voice: {
            s["id"]: {"audioUrl": "/audio", "audioMs": 10000, "speechMarks": []} for s in script
        }))
        self.client = self.enterContext(TestClient(app_edu.app))
        self.student = self.call("me")["id"]
        today = date.today()
        self.start = today + timedelta(days=7 - today.weekday())
        self.plan = {
            "start": self.start.isoformat(), "weeks": 12, "minutes": 30,
            "major": "汉语言文学", "level": "大二",
            "courses": [{"course": "文言文精读", "level": "weak", "chapters": ["师说", "劝学"]}],
            "free": [{"day": day, "start": "19:00", "end": "21:00"} for day in (1, 3, 5)],
            "busy": [{"day": 1, "start": "20:00", "end": "21:00"}],
        }

    def call(self, path, body=None, method=None, status=200):
        response = self.client.request(method or ("GET" if body is None else "POST"), API + path, json=body)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def save(self):
        return self.call("semester", {"plan": self.plan, "revision": 0}, "PUT")

    def change(self, current, action):
        return self.call("semester/state", {"revision": current["revision"], "action": action})

    def tick(self, at):
        # 走生产定时器的入口，时间推进只在本次调度生效。
        with patch.object(app_edu, "datetime") as clock:
            clock.now.return_value = at
            app_edu.run_schedule()

    def position(self, lesson, index, done=False):
        segment = lesson["segments"][index]
        return self.call("lesson/" + lesson["id"] + "/position", {
            "round": lesson["round"], "segmentId": segment["id"], "scriptKey": segment["scriptKey"],
            "segmentIndex": index, "elapsedMs": 10000 if done else 1200, "done": done,
        })

    def submit(self, lesson_id, item, answer=CORRECT):
        return self.call("practice/submit", {"lessonId": lesson_id, "practiceId": item["id"], "answer": answer})

    def test_follow_up_draft_and_topic_difficulty(self):
        self.call("dialogue", {"requestId": "draft-first", "text": "这学期想学古代汉语、现代汉语和中国古代文学。古代汉语基础比较弱。"})
        reply = self.call("dialogue", {"requestId": "draft-after", "text": "我周三晚上七点到九点有空，每次40分钟。"})
        draft = reply["semester"]
        self.assertEqual([row["level"] for row in draft["courses"]], ["weak", "normal", "normal"])
        self.assertEqual(draft["minutes"], 40)
        self.assertEqual(draft["free"], [{"day": 3, "start": "19:00", "end": "21:00"}])
        self.assertIsNone(self.call("plan")["plan"])
        with store.db(write=True) as c:
            c.execute("""INSERT INTO learning_memory(id,user_id,kind,text,source,updated_at)
                         VALUES(?,?,'difficulty','读师说时分不清古今词义','dialogue',?)""",
                      (uuid4().hex, self.student, store.now()))
        self.plan["courses"][0]["level"] = "normal"
        first = self.call("semester/preview", self.plan)["sessions"][0]
        self.assertIn("画像", first["reason"])

    def test_home_draft_preview_confirm_and_stale_write(self):
        text = ("我是汉语言文学专业大二学生，这学期想学文言文精读、古文字学和现代汉语，请安排16周学习计划。"
                "周一19:00-21:00、周三19:00-21:00、周五19:00-21:00有空，每次30分钟。")
        turn = self.call("dialogue", {"requestId": "semester-draft", "text": text})
        draft = turn["semester"]
        self.assertEqual([c["course"] for c in draft["courses"]], ["文言文精读", "古文字学", "现代汉语"])
        self.assertEqual((draft["major"], draft["level"]), ("汉语言文学", "大二"))
        self.assertEqual((draft["weeks"], draft["minutes"]), (16, 30))
        self.assertEqual([s["day"] for s in draft["free"]], [1, 3, 5])
        self.assertEqual(self.call("semester")["suggestion"], draft)
        self.assertIsNone(self.call("plan")["plan"])
        preview = self.call("semester/preview", {**draft, "start": self.start.isoformat()})
        self.assertTrue(all(c["chapters"] for c in preview["plan"]["courses"]))
        self.assertEqual({s["course"] for s in preview["sessions"]}, {"文言文精读", "古文字学", "现代汉语"})
        self.assertIsNone(self.call("semester")["plan"])
        self.assertEqual(self.call("appointment")["state"], "none")
        body = {"revision": preview["revision"], "plan": preview["plan"]}
        saved = self.call("semester", body, "PUT")
        self.assertEqual(saved["revision"], 1)
        self.assertEqual(saved["sessions"][0]["at"], self.call("appointment")["at"])
        self.call("semester", {**body, "plan": self.plan}, "PUT", 409)
        self.assertEqual(self.call("semester"), saved)
        self.prepare.assert_not_called()

    def test_session_and_lesson_are_private_to_the_student(self):
        item = self.save()["sessions"][0]
        self.client.cookies.clear()
        self.assertNotEqual(self.call("me")["id"], self.student)
        self.assertFalse(self.call("semester")["sessions"])
        self.assertEqual(self.call("appointment")["state"], "none")
        self.call("semester/session/" + item["id"] + "/open", {}, status=409)
        self.call("lesson/" + item["lessonId"], status=404)
        self.assertNotEqual(self.save()["sessions"][0]["lessonId"], item["lessonId"])

    def test_deadline_and_chapter_objectives_reach_the_lesson_and_review(self):
        self.plan.pop("weeks")
        goal = "能用朗读的停顿解释句意"
        limit = (self.start + timedelta(days=9)).isoformat()
        self.plan.update(goal=goal, deadline=limit)
        specific = "用师者的职责解释文章第一段怎样展开论证"
        self.plan["courses"][0]["objectives"] = {"《师说》": specific}
        data = self.save()
        self.assertEqual(data["plan"]["weeks"], 2)
        self.assertEqual(data["plan"]["courses"][0]["objectives"], {"师说": specific})
        self.assertTrue(all(s["at"][:10] <= limit for s in data["sessions"]))
        projection = self.call("plan")["plan"]
        self.assertEqual((projection["goal"], projection["deadline"]), (goal, limit))
        first = data["sessions"][0]
        second = next(s for s in data["sessions"] if s["title"] == "劝学")
        self.assertIn(specific, first["objective"])
        self.assertIn("论据", first["successCriteria"])
        self.assertIn("朗读", second["objective"])
        self.assertIn("停顿", second["successCriteria"])
        lesson_id = self.call("semester/session/" + first["id"] + "/open", {})["lessonId"]
        lesson = self.call("lesson/" + lesson_id)
        target = self.prepare.call_args.args[0]
        self.assertIn(goal, target["goal"])
        self.assertEqual(target["deadline"], limit)
        self.assertEqual(target["objective"], first["objective"])
        self.assertEqual(target["successCriteria"], first["successCriteria"])
        self.assertEqual(target["semesterOutline"]["课时日期"], self.start.isoformat())
        graded = self.submit(lesson_id, lesson["practice"], "所以表示原因。")
        catchup = next(s for s in self.call("semester")["sessions"] if s["kind"] == "catchup")
        self.assertIn(specific, catchup["objective"])
        self.assertIn("重试", catchup["successCriteria"])
        self.submit(lesson_id, graded["followUp"]["practice"])
        review = next(s for s in self.call("semester")["sessions"] if s["title"] == "师说" and s["state"] == "planned")
        self.call("semester/session/" + review["id"] + "/open", {})
        self.call("lesson/" + lesson_id)
        target = self.prepare.call_args.args[0]
        self.assertEqual(target["semesterOutline"]["课型"], "review")
        self.assertIn(specific, target["objective"])
        self.assertIn("换一个例子", target["successCriteria"])

    def test_deadline_and_chapter_goal_validation(self):
        for offset in (-1, 210):
            self.call("semester/preview", {**self.plan, "deadline": (self.start + timedelta(days=offset)).isoformat()},
                      status=400)
        self.call("semester/preview", {**self.plan, "daysOff": [(self.start - timedelta(days=1)).isoformat()]},
                  status=400)
        self.plan["courses"][0]["objectives"] = {"不存在的章节": "强调朗读"}
        self.call("semester/preview", self.plan, status=400)
        self.plan["courses"][0]["objectives"] = {"师说": "字" * 81}
        self.call("semester/preview", self.plan, status=422)
        self.assertIsNone(self.call("semester")["plan"])

    def test_day_off_rebuilds_appointments_and_reports_impossible_deadline(self):
        day = self.start.isoformat()
        self.plan.update(deadline=day)
        saved = self.save()
        self.assertTrue(saved["sessions"])
        request = {"revision": saved["revision"], "date": day}
        self.call("semester/day/off", {**request, "date": (self.start + timedelta(days=1)).isoformat()}, status=400)
        adjusted = self.call("semester/day/off", request)
        self.assertFalse(adjusted["sessions"])
        self.assertEqual(adjusted["plan"]["daysOff"], [day])
        self.assertIn(day, adjusted["warnings"][0])
        self.assertIn("师说", adjusted["warnings"][0])
        self.assertEqual(self.call("plan")["plan"]["unplaced"], 2)
        self.assertEqual(self.call("appointment")["state"], "none")
        self.call("semester/day/off", request, status=409)
        self.assertEqual(self.call("semester/day/off", {"revision": adjusted["revision"], "date": day}), adjusted)
        restored = self.call("semester", {"revision": adjusted["revision"], "plan": self.plan}, "PUT")
        self.assertEqual(self.call("appointment")["at"], restored["sessions"][0]["at"])
        self.assertEqual(self.call("plan")["plan"]["unplaced"], 0)

    def test_day_off_keeps_progress_for_optional_study_and_moves_required_work(self):
        self.plan["courses"][0]["chapters"] = ["师说"]
        self.plan.update(deadline=(self.start + timedelta(days=6)).isoformat())
        first = self.save()["sessions"][0]
        path = "semester/session/" + first["id"] + "/open"
        lesson_id = self.call(path, {})["lessonId"]
        lesson = self.call("lesson/" + lesson_id)
        self.position(lesson, 0)
        with patch.object(semester, "date", wraps=date) as calendar:
            calendar.today.return_value = self.start
            self.assertIn(first["id"], [row["id"] for row in self.call("overview")["today"]])
            adjusted = self.call("semester/day/off", {
                "revision": self.call("semester")["revision"], "date": self.start.isoformat(),
            })
            self.assertEqual(self.call("overview")["today"], [])
            self.assertIsNone(self.call("me")["plan"]["days"][0])
            original, catchup, review = adjusted["sessions"]
            self.assertEqual((original["id"], original["state"]), (first["id"], "started"))
            self.assertEqual((catchup["kind"], review["kind"]), ("catchup", "review"))
            self.assertGreater(catchup["at"][:10], self.start.isoformat())
            self.assertEqual(self.call("appointment")["at"], catchup["at"])
            self.assertEqual(self.call(path, {})["lessonId"], lesson_id)
            resumed = self.call("lesson/" + lesson_id)
            self.assertEqual(resumed["position"]["elapsedMs"], 1200)
            self.position(resumed, 1, True)
            self.assertEqual([(s["id"], s["done"]) for s in self.call("overview")["today"]], [(first["id"], True)])
            self.assertEqual([s["kind"] for s in self.call("semester")["sessions"]], ["learn", "review"])

    def test_opening_without_playback_keeps_review_or_warns_if_deadline_is_too_close(self):
        self.plan["courses"][0]["chapters"] = ["师说"]
        self.plan.update(deadline=(self.start + timedelta(days=6)).isoformat())
        saved = self.save()
        first, review = saved["sessions"]
        self.call("semester/session/" + first["id"] + "/open", {})
        adjusted = self.call("semester/day/off", {
            "revision": self.call("semester")["revision"], "date": self.plan["deadline"],
        })
        self.assertEqual([s["id"] for s in adjusted["sessions"]], [first["id"], review["id"]])
        self.assertTrue(adjusted["sessions"][0]["opened"])
        self.assertFalse(adjusted["warnings"])
        self.plan.update(deadline=self.start.isoformat())
        short = self.call("semester", {"plan": self.plan, "revision": adjusted["revision"]}, "PUT")
        self.assertEqual([s["id"] for s in short["sessions"]], [first["id"]])
        self.assertIn("缺少隔日复习时段", short["warnings"][0])

    def test_day_off_and_move_preserve_other_pins_and_reposition_reviews(self):
        self.plan.update(deadline=(self.start + timedelta(days=16)).isoformat())
        saved = self.save()
        first = saved["sessions"][0]
        path = "semester/session/" + first["id"] + "/move"
        later = self.start + timedelta(days=7)
        moved_at = f"{later}T19:30:00"
        moved = self.call(path, {"revision": saved["revision"], "at": moved_at})
        self.assertEqual(moved["sessions"][0]["id"], first["id"])
        self.assertEqual(moved["sessions"][0]["at"], moved_at)
        off = (later + timedelta(days=2)).isoformat()
        adjusted = self.call("semester/day/off", {"revision": moved["revision"], "date": off})
        self.assertEqual(self.call("appointment")["at"], moved_at)
        self.assertFalse(any(s["at"].startswith(off) for s in adjusted["sessions"]))
        reviews = [s for s in adjusted["sessions"] if s["kind"] == "review" and s["title"] == first["title"]]
        self.assertTrue(reviews)
        self.assertTrue(all(s["at"][:10] > later.isoformat() for s in reviews))
        self.call(path, {"revision": adjusted["revision"], "at": off + "T19:00"}, status=400)
        self.call(path, {"revision": adjusted["revision"], "at": f"{later + timedelta(days=14)}T19:00"}, status=400)
        released = self.call("semester/day/off", {"revision": adjusted["revision"], "date": later.isoformat()})
        self.assertFalse(any(s["at"].startswith(later.isoformat()) for s in released["sessions"]))
        self.assertTrue(any("改约" in text for text in released["warnings"]))

    def test_completed_session_survives_change_of_scope_and_suggestion_expires(self):
        saved = self.save()
        first = saved["sessions"][0]
        lesson = self.call("lesson/" + first["lessonId"])
        self.position(lesson, 0)
        self.call("lesson/" + first["lessonId"])
        self.assertEqual(self.prepare.call_count, 1)
        self.position(lesson, 1, True)
        turn = self.call("dialogue", {"requestId": "new-goal", "text": "这学期想学古代汉语和现代汉语。"})
        current = self.call("semester")
        self.assertEqual(current["suggestion"], turn["semester"])
        self.plan["courses"][0]["chapters"] = ["劝学"]
        revised = self.call("semester", {"revision": current["revision"], "plan": self.plan}, "PUT")
        self.assertNotIn("suggestion", self.call("semester"))
        self.assertEqual([(s["id"], s["state"]) for s in revised["sessions"] if s["title"] == "师说"],
                         [(first["id"], "done")])
        self.assertIn("劝学", self.call("appointment")["label"])

    def test_edit_before_next_timer_tick_keeps_missed_receipt_but_pause_is_excused(self):
        self.plan.update(deadline=(self.start + timedelta(days=16)).isoformat())
        saved = self.save()
        first = datetime.fromisoformat(saved["sessions"][0]["at"])
        self.tick(first)
        with patch.object(semester, "datetime", wraps=datetime) as clock:
            clock.now.return_value = first + timedelta(minutes=30)
            after = self.call("semester/day/off", {"revision": saved["revision"],
                                                    "date": (self.start + timedelta(days=4)).isoformat()})
            self.assertEqual(after["sessions"][0]["state"], "missed")
            self.assertEqual(self.call("invites")["items"][0]["state"], "missed")
            self.assertEqual(after["sessions"][1]["kind"], "catchup")
            paused = self.change(after, "pause")
            clock.now.return_value = first + timedelta(days=4)
            resumed = self.change(paused, "resume")
            self.assertEqual([s["state"] for s in resumed["sessions"]].count("missed"), 1)
            self.assertGreater(datetime.fromisoformat(self.call("appointment")["at"]), clock.now.return_value)

    def upload_material(self, text, goal=""):
        response = self.client.post(API + "courses/upload", data={"title": "期末课件", "goal": goal},
                                    files={"file": ("review.txt", text.encode(), "text/plain")})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["id"]

    def test_uploaded_chapters_keep_source_and_progress_across_rescheduling(self):
        text = "\n".join(f"第 {i} 张\n第{n}章 论证\n本章聚焦第{n}种论证方法，结合文中例句学习。"
                         for i, n in enumerate("一二三四五", 1))
        lesson_id = self.upload_material(text, "分五天学习，重点讲第三章和第四章，每天晚上八点二十分钟")
        draft = self.call("semester/material", {"lessonId": lesson_id})
        plan = draft["plan"]
        material = plan["courses"][0]["material"]
        self.assertEqual([s["focus"] for s in material["sections"]], [False, False, True, True, False])
        self.assertEqual((material["days"], plan["minutes"]), (5, 20))
        # 有连续两小时空闲时，也要分成五个学习日，跳过课表冲突与休息日。
        plan.update(start=self.start.isoformat(), deadline=(self.start + timedelta(days=7)).isoformat(),
                    free=[{"day": i, "start": "19:00", "end": "21:00"} for i in range(1, 8)],
                    busy=[{"day": 2, "start": "19:00", "end": "21:00"}],
                    daysOff=[(self.start + timedelta(days=2)).isoformat()])
        material["sections"][2].update(start=0, stop=len(text))
        preview = self.call("semester/preview", plan)
        learns = [s for s in preview["sessions"] if s["kind"] == "learn"]
        self.assertEqual([s["at"][:10] for s in learns],
                         [(self.start + timedelta(days=i)).isoformat() for i in [0, 3, 4, 5, 6]])
        self.assertEqual(len(self.call("courses")["items"]), 2)
        self.assertIsNone(self.call("semester")["plan"])
        data = self.call("semester", draft, "PUT")
        self.assertEqual(data, self.call("semester"))
        item = next(s for s in data["sessions"] if s["kind"] == "learn" and "第三章" in s["title"])
        section = self.call("semester/session/" + item["id"] + "/open", {})["lessonId"]
        lesson = self.call("lesson/" + section)
        target, sources = self.prepare.call_args.args[:2]
        self.assertTrue(target["materialSection"])
        self.assertIn("精读本段", target["objective"])
        self.assertEqual(sources[0]["text"].strip(), "第 3 张\n第三章 论证\n本章聚焦第三种论证方法，结合文中例句学习。")
        self.submit(section, lesson["practice"], "没有想好")
        changed = self.call("semester")
        self.assertTrue(any(s["kind"] == "catchup" and s["section"] == item["section"]
                            for s in changed["sessions"]))
        self.client.cookies.clear()
        self.assertNotEqual(self.call("me")["id"], self.student)
        self.call("semester/material", {"lessonId": lesson_id}, status=404)
        self.call("semester/preview", plan, status=404)
        self.call("lesson/" + section, status=404)

    def test_uploaded_slides_can_be_resplit_in_preview_without_losing_a_page(self):
        from io import BytesIO
        from pptx import Presentation

        source = Presentation()
        for i in range(1, 41):
            slide = source.slides.add_slide(source.slide_layouts[1])
            slide.shapes.title.text = f"例句练习 {i}"
            slide.placeholders[1].text = "结合句子前后的语境，说明例句中这个字的不同含义。"
        slides = BytesIO()
        source.save(slides)
        response = self.client.post(API + "courses/upload", data={"goal": "分五天学习，重点练习词义辨析"},
                                    files={"file": ("例句练习.pptx", slides.getvalue())})
        self.assertEqual(response.status_code, 200, response.text)
        parent = response.json()["id"]
        draft = self.call("semester/material", {"lessonId": parent})
        plan = draft["plan"]
        item = plan["courses"][0]
        self.assertEqual([s.split(" · ")[-1] for s in item["chapters"]],
                         [f"第{i}–{i+7}张" for i in range(1, 41, 8)])
        self.assertEqual(len(self.call("semester/preview", plan)["sessions"]), 5)
        item["material"]["days"] = 4
        changed = self.call("semester/preview", plan)
        self.assertIn("第31–40张", changed["plan"]["courses"][0]["chapters"][-1])
        self.assertEqual(self.call("courses")["currentId"], parent)
        self.assertIsNone(self.call("semester")["plan"])

    def test_uploaded_goal_in_dialogue_and_same_title_materials_stay_distinct(self):
        first = self.upload_material("青山覆白雪，松枝垂向远方。\n暮色沉沉，雪落无声。")
        text = "这份课件分两天学习，重点讲第三章。"
        draft = self.call("dialogue", {"requestId": uuid4().hex, "text": text})["semester"]
        item = draft["courses"][0]
        self.assertEqual((item["material"]["lessonId"], len(item["chapters"])), (first, 2))
        self.assertIn("未识别到第3章", item["material"]["warnings"][0])
        saved = self.call("semester", {"plan": draft, "revision": 0}, "PUT")
        other = self.upload_material("山林间溪水潺潺，泉水清澈。\n春风轻轻，花开满树。", "分两天学习")
        added = self.call("semester/material", {"lessonId": other})
        self.assertEqual(added["revision"], saved["revision"])
        self.assertEqual([c["material"]["lessonId"] for c in added["plan"]["courses"]], [first, other])
        self.assertEqual(self.call("semester")["plan"], saved["plan"])

    def test_self_selected_work_reuses_an_upload_and_marks_a_new_work(self):
        title = "西窗灯影"
        text = "夜色落到窗前，旧灯照着一册摊开的书。" * 4
        response = self.client.post(API + "courses/upload", data={"title": title},
                                    files={"file": ("reading.txt", text.encode(), "text/plain")})
        self.assertEqual(response.status_code, 200, response.text)
        self.plan["courses"] = [{"course": "自选篇目", "chapters": [title, "江桥秋月"]}]
        data = self.save()
        self.assertEqual(data["sessions"][0]["lessonId"], response.json()["id"])
        new = next(s for s in data["sessions"] if s["title"] == "江桥秋月")
        new_id = self.call("semester/session/" + new["id"] + "/open", {})["lessonId"]
        courses = {item["id"]: item for item in self.call("courses")["items"]}
        self.assertTrue(courses[response.json()["id"]]["is_work"])
        self.assertTrue(courses[new_id]["is_work"])

    def test_move_pause_resume_end_restores_weekly_plan(self):
        weekly = {"goal": "练习读诗", "lessonId": curriculum.BASE, "minutes": 20, "days": ["20:30"] * 7}
        original = self.call("plan", weekly, "PUT")["plan"]
        saved = self.save()
        first = saved["sessions"][0]
        path = "semester/session/" + first["id"]
        self.call("plan", weekly, "PUT", 409)
        self.call("appointment", {"minutesFromNow": 1}, status=409)
        self.call(path + "/move", {"revision": saved["revision"], "at": f"{self.start}T20:00"}, status=400)
        new_at = f"{self.start}T19:30:00"
        moved = self.call(path + "/move", {"revision": saved["revision"], "at": new_at})
        self.assertEqual(self.call("appointment")["at"], new_at)
        paused = self.change(moved, "pause")
        self.assertEqual(self.call("appointment")["state"], "none")
        self.call(path + "/open", {}, status=409)
        self.call("semester/state", {"action": "resume", "revision": moved["revision"]}, status=409)
        resumed = self.change(paused, "resume")
        self.assertEqual(self.call("plan")["plan"]["nextAt"], new_at)
        self.assertEqual(resumed["sessions"][0]["id"], first["id"])
        ended = self.change(resumed, "end")
        self.assertIsNone(ended["plan"])
        restored = self.call("plan")["plan"]
        self.assertEqual(restored["revision"], original["revision"])
        self.assertEqual(restored["goal"], original["goal"])
        self.assertEqual(self.call("appointment")["lessonId"], curriculum.BASE)

    def test_invitation_is_unique_and_outage_marks_only_elapsed_sessions(self):
        saved = self.save()
        first = datetime.fromisoformat(saved["sessions"][0]["at"])
        self.tick(first)
        self.tick(first)
        invites = self.call("invites")["items"]
        self.assertEqual(len(invites), 1)
        self.assertTrue(invites[0]["semester"])
        later = first + timedelta(weeks=3, days=1)
        self.tick(later)
        after = self.call("semester")
        expired = {s["id"] for s in saved["sessions"] if datetime.fromisoformat(s["at"]) < later}
        self.assertGreater(len(expired), 1)
        self.assertEqual({s["id"] for s in after["sessions"] if s["state"] == "missed"}, expired)
        future = [s for s in after["sessions"] if s["state"] == "planned"]
        self.assertGreater(datetime.fromisoformat(future[0]["at"]), later)
        self.assertEqual([s["title"] for s in future if s["kind"] == "catchup"], ["师说"])
        self.assertEqual(self.call("appointment")["at"], future[0]["at"])
        self.assertEqual(self.call("invites")["items"][0]["state"], "missed")
        self.call("invites/" + invites[0]["id"] + "/respond", {"action": "accepted"}, status=409)

    def test_defer_then_skip_does_not_keep_inviting_for_the_same_chapter(self):
        self.plan["busy"] = []
        first = self.save()["sessions"][0]
        scheduled = datetime.fromisoformat(first["at"])
        self.tick(scheduled)
        original = self.call("invites")["items"][0]
        with patch.object(semester, "datetime", wraps=datetime) as clock:
            clock.now.return_value = scheduled
            self.call("invites/" + original["id"] + "/respond", {"action": "deferred"})
            later = datetime.fromisoformat(self.call("appointment")["at"])
            self.assertGreater(later, scheduled)
            self.assertEqual(self.call("semester")["sessions"][0]["id"], first["id"])
            clock.now.return_value = later
            self.tick(later)
            deferred = self.call("invites")["items"][0]
            self.assertNotEqual(deferred["id"], original["id"])
            self.call("invites/" + deferred["id"] + "/respond", {"action": "skipped"})
        same = [s for s in self.call("semester")["sessions"] if s["title"] == first["title"]]
        self.assertEqual([s["state"] for s in same], ["skipped"])
        self.assertIn("劝学", self.call("appointment")["label"])

    def test_accept_play_transfer_and_master_removes_repeats(self):
        first = self.save()["sessions"][0]
        self.tick(datetime.fromisoformat(first["at"]))
        invite = self.call("invites")["items"][0]
        self.call("invites/" + invite["id"] + "/respond", {"action": "accepted"})
        lesson_id = first["lessonId"]
        self.assertEqual(self.call("learn")["lessonId"], lesson_id)
        lesson = self.call("lesson/" + lesson_id)
        self.assertEqual(self.prepare.call_args.args[0]["minutes"], self.plan["minutes"])
        outline = self.prepare.call_args.args[0]["semesterOutline"]
        self.assertEqual(outline["相邻目录"], ["师说", "劝学"])
        self.assertEqual(outline["本章序号"], 1)
        self.assertEqual(lesson["title"], first["title"])
        self.position(lesson, 0)
        started = next(s for s in self.call("semester")["sessions"] if s["id"] == first["id"])
        self.assertEqual(started["state"], "started")
        self.assertEqual(self.call("lesson/" + lesson_id)["practice"], lesson["practice"])
        self.assertTrue(self.position(lesson, 1, True)["position"]["done"])
        graded = self.submit(lesson_id, lesson["practice"])
        self.assertEqual(graded["followUp"]["kind"], "transfer")
        pending = self.call("semester")
        self.assertEqual(next(s for s in pending["sessions"] if s["id"] == first["id"])["assessment"], "pending")
        self.assertFalse(self.call("memories")["items"])
        duplicate = self.submit(lesson_id, lesson["practice"])
        self.assertEqual(graded["evidence"], duplicate["evidence"])
        self.assertEqual(self.call("semester")["revision"], pending["revision"])
        self.submit(lesson_id, graded["followUp"]["practice"])
        note = self.call("memories")["items"][0]
        self.assertEqual((note["kind"], note["level"]), ("progress", "mastered"))
        same = [s for s in self.call("semester")["sessions"] if s["title"] == first["title"]]
        self.assertEqual([(s["id"], s["state"]) for s in same], [(first["id"], "done")])
        self.assertIn("劝学", self.call("appointment")["label"])

    def test_partial_learning_reschedules_review_and_opens_new_round(self):
        first = self.save()["sessions"][0]
        lesson_id = self.call("semester/session/" + first["id"] + "/open", {})["lessonId"]
        lesson = self.call("lesson/" + lesson_id)
        graded = self.submit(lesson_id, lesson["practice"], "所以表示原因。")
        self.assertEqual(graded["followUp"]["kind"], "reinforce")
        self.assertEqual(self.call("memories")["items"][0]["level"], "support")
        self.assertTrue(any(s["kind"] == "catchup" and s["title"] == "师说" for s in self.call("semester")["sessions"]))
        self.submit(lesson_id, graded["followUp"]["practice"])
        self.assertEqual(self.call("memories")["items"][0]["level"], "review")
        same = [s for s in self.call("semester")["sessions"] if s["title"] == "师说" and s["state"] == "planned"]
        self.assertEqual([s["kind"] for s in same], ["review"])
        path = "semester/session/" + same[0]["id"] + "/open"
        self.assertEqual(self.call(path, {})["lessonId"], lesson_id)
        self.call(path, {})
        next_lesson = self.call("lesson/" + lesson_id)
        self.assertEqual(next_lesson["round"], lesson["round"] + 1)
        self.assertNotEqual(next_lesson["practice"]["id"], lesson["practice"]["id"])
        self.assertIn("巩固", self.prepare.call_args.args[4]["feedback"])
        self.assertFalse(self.position(lesson, 1, True)["position"]["done"])
        self.assertEqual(len(self.call("learn")["history"]), 2)
