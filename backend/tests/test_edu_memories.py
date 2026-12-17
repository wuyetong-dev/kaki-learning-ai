"""通过学生会话验证画像的来源、更正、删除及隔离。"""

import json
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from app_edu import app
from edu import dialogue, llm, store, tts

MEMORIES = "/api/edu/memories"
DIALOGUE = "/api/edu/dialogue"
HABIT = {"kind": "habit", "text": "习惯睡前朗读古诗", "evidence": "睡前朗读古诗"}
MESSAGE = {"text": "我习惯睡前朗读古诗。", "requestId": "home-1"}


class TestMemories(TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.multiple(store, DATA_DIR=directory, DB_PATH=directory / "learning.db"))
        store.init_db()
        self.client = TestClient(app)
        self.student = self.client.get("/api/edu/me").json()["id"]
        self.enterContext(self.client)
        self.complete = self.enterContext(patch.object(llm, "complete"))
        self.enterContext(patch.object(tts, "audio_info", return_value={}))

    def items(self, response=None):
        if response is None:
            response = self.client.get(MEMORIES)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertIsInstance(body["pending"], bool)
        return body["items"]

    def record_habit(self):
        self.complete.return_value = llm.Answer(reply="好。", memories=[HABIT])
        self.assertEqual(self.client.post(DIALOGUE, json=MESSAGE).status_code, 200)
        item, = self.items()
        self.assertEqual((item["kind"], item["source"], item["text"]), ("habit", "home", HABIT["text"]))
        self.assertFalse(item["edited"])
        self.assertTrue(item["updatedAt"])
        return item

    def test_only_student_words_are_evidence_and_clearing_dialogue_keeps_memory(self):
        self.complete.return_value = llm.Answer(reply="可以试试睡前朗读古诗。", memories=[HABIT])
        first = self.client.post(DIALOGUE, json={"text": "如何读诗？", "requestId": "first"})
        self.assertEqual(first.status_code, 200)
        self.assertEqual(self.items(), [])
        item = self.record_habit()
        self.assertEqual(self.client.delete(DIALOGUE).json()["history"], [])
        self.assertEqual(self.items(), [item])

    def test_edited_memory_reaches_classroom_and_retry_cannot_restore_deleted_item(self):
        item = self.record_habit()
        url = f"{MEMORIES}/{item['id']}"
        revision = item["revision"]
        text = "习惯晨起朗读古诗"
        edited, = self.items(self.client.put(url, json={"text": text, "revision": revision}))
        self.assertTrue(edited["edited"])
        self.assertEqual(edited["text"], text)
        self.assertGreater(edited["revision"], revision)
        stale = self.client.put(url, json={"text": "旧窗口的修改", "revision": revision})
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(self.client.delete(url, params={"revision": revision}).status_code, 409)

        difficulty = {"kind": "difficulty", "text": "难以理解绿字的用法", "evidence": "读不懂绿字的用法"}
        self.complete.return_value = llm.Answer(reply="把它换成到字读一读。", memories=[difficulty])
        question = {
            "lessonId": dialogue.LESSON, "segmentId": dialogue.SEGMENTS[0]["id"],
            "question": "我读不懂绿字的用法，怎么理解？", "voice": "female", "requestId": "class-1",
        }
        self.assertEqual(self.client.post("/api/edu/ask", json=question).status_code, 200)
        context = self.complete.call_args.args[1]
        self.assertIn(text, json.dumps(context["学习记忆"], ensure_ascii=False))
        remaining, = self.items(self.client.delete(url, params={"revision": edited["revision"]}))
        self.assertEqual((remaining["source"], remaining["text"]), ("classroom", difficulty["text"]))
        self.assertEqual(self.client.post(DIALOGUE, json=MESSAGE).status_code, 200)
        self.assertEqual(self.items(), [remaining])
        self.assertEqual(len(self.client.get(DIALOGUE).json()["history"]), 4)

        self.complete.return_value = llm.Answer(reply="我们接着读。")
        later = self.client.post(DIALOGUE, json={"text": "再讲讲吧。", "requestId": "home-2"})
        self.assertEqual(later.status_code, 200)
        notes = json.dumps(self.complete.call_args.args[1]["学习记忆"], ensure_ascii=False)
        self.assertNotIn(text, notes)
        self.assertIn(difficulty["text"], notes)

    def test_other_student_cannot_read_or_change_memory(self):
        item = self.record_habit()
        account = {"name": "画像测试", "password": secrets.token_urlsafe(16)}
        self.assertEqual(self.client.post("/api/edu/register", json=account).json()["id"], self.student)
        self.assertNotEqual(self.client.post("/api/edu/logout").json()["id"], self.student)
        self.assertEqual(self.items(), [])
        url = f"{MEMORIES}/{item['id']}"
        update = self.client.put(url, json={"text": "另一位同学", "revision": item["revision"]})
        self.assertIn(update.status_code, (403, 404))
        self.assertIn(self.client.delete(url, params={"revision": item["revision"]}).status_code, (403, 404))
        self.assertEqual(self.client.post("/api/edu/login", json=account).status_code, 200)
        self.assertEqual(self.items(), [item])

    def test_wrong_answer_records_one_specific_difficulty(self):
        answer = {"lessonId": dialogue.LESSON, "practiceId": dialogue.PRACTICE["id"], "optionId": "c"}
        for _ in range(2):
            result = self.client.post("/api/edu/practice/submit", json=answer)
            self.assertFalse(result.json()["correct"])
        item, = self.items()
        self.assertEqual((item["source"], item["kind"]), ("practice", "difficulty"))
        self.assertIn("绿", item["text"])
        self.assertEqual(self.client.get("/api/edu/learn").json()["evidence"]["submissions"], 1)
        follow = result.json()["followUp"]["practice"]
        next_answer = {**answer, "practiceId": follow["id"], "optionId": "c"}
        self.assertTrue(self.client.post("/api/edu/practice/submit", json=next_answer).json()["correct"])
        # 巩固题纠正了首题错误，仍需独立迁移才能判断掌握。
        revised, = self.items()
        self.assertEqual(revised["id"], item["id"])
        self.assertIn("巩固题已独立答对", revised["text"])
        self.assertEqual(revised["level"], "review")
        dialogue.init_db()
        self.assertEqual(self.items(), [revised])

    def test_live_update_merges_a_changed_habit_and_respects_a_student_edit(self):
        item = self.record_habit()
        change = {"kind": "habit", "text": "晨读时先标注意象", "evidence": "先标注意象", "id": item["id"]}
        self.complete.return_value = llm.Answer(reply="明白了。", memories=[change])
        message = {"text": "现在我习惯晨读时先标注意象。", "requestId": "change"}
        self.client.post(DIALOGUE, json=message)
        revised, = self.items()
        self.assertEqual((revised["id"], revised["text"]), (item["id"], change["text"]))
        manual = {"text": "晨读时听范读", "revision": revised["revision"]}
        edited, = self.items(self.client.put(f"{MEMORIES}/{item['id']}", json=manual))
        self.client.post(DIALOGUE, json={**message, "requestId": "later"})
        self.assertEqual(self.items(), [edited])
        self.assertEqual(self.complete.call_args.args[1]["最近交流"], [])
        self.assertEqual(len(self.client.get(DIALOGUE).json()["history"]), 6)

    def test_review_older_turns_once_even_after_deletion_and_restart(self):
        self.complete.return_value = None
        self.client.post(DIALOGUE, json=MESSAGE)
        self.assertTrue(self.client.get(MEMORIES).json()["pending"])
        review = self.enterContext(patch.object(llm, "review_memories", return_value=None))
        self.assertEqual(self.client.post(MEMORIES + "/review").status_code, 503)
        self.assertTrue(self.client.get(MEMORIES).json()["pending"])
        review.return_value = [llm.MemoryNote(**HABIT)]
        item, = self.items(self.client.post(MEMORIES + "/review"))
        self.assertEqual(review.call_args.args[0], [MESSAGE["text"]])
        url = f"{MEMORIES}/{item['id']}"
        self.assertEqual(self.items(self.client.delete(url, params={"revision": item["revision"]})), [])
        dialogue.init_db()
        self.assertEqual(self.items(self.client.post(MEMORIES + "/review")), [])
        self.assertEqual(review.call_count, 2)
        self.assertFalse(self.client.get(MEMORIES).json()["pending"])

    def test_forgetting_a_memory_also_removes_teacher_echo_from_short_context(self):
        item = self.record_habit()
        self.complete.return_value = llm.Answer(reply="你习惯睡前朗读古诗。", memories=[])
        recall = {"text": "你还记得我什么时候朗读吗？", "requestId": "recall"}
        self.client.post(DIALOGUE, json=recall)
        self.client.delete(f"{MEMORIES}/{item['id']}", params={"revision": item["revision"]})
        self.assertNotIn("睡前", self.client.get(DIALOGUE).json()["reply"])
        self.complete.return_value = llm.Answer(reply="暂时没有相关记录。", memories=[])
        self.client.post(DIALOGUE, json={**recall, "requestId": "again"})
        context = self.complete.call_args.args[1]
        self.assertEqual(context["学习记忆"], [])
        self.assertEqual(context["最近交流"], [{"role": "user", "text": recall["text"]}])
        self.assertEqual(len(self.client.get(DIALOGUE).json()["history"]), 6)
