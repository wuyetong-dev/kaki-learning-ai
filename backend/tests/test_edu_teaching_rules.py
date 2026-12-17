"""隔离学生库，核对伴学规则的版本、归属与两种对话入口。"""

import secrets
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from app_edu import app
from edu import dialogue, llm, store, tts

RULES = "/api/edu/teaching-rules"


class TestTeachingRules(TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.multiple(store, DATA_DIR=directory, DB_PATH=directory / "learning.db"))
        store.init_db()
        # 在本次应用启动建表之前，学生已经有访客记录。
        self.client = TestClient(app)
        self.student = self.client.get("/api/edu/me").json()["id"]
        self.enterContext(self.client)

    def test_register_and_switch_student(self):
        self.assertEqual(self.client.get(RULES).json(), {"text": "", "revision": 0})
        saved = {"text": "先举例再解释", "revision": 1}
        self.client.put(RULES, json={"text": saved["text"], "revision": 0})
        account = {"name": "伴学测试", "password": secrets.token_urlsafe(16)}
        self.assertEqual(self.client.post("/api/edu/register", json=account).json()["id"], self.student)
        self.assertEqual(self.client.get(RULES).json(), saved)
        self.client.post("/api/edu/logout")
        self.assertEqual(self.client.get(RULES).json(), {"text": "", "revision": 0})
        self.client.put(RULES, json={"text": "先讲大意", "revision": 0})
        self.assertEqual(self.client.post("/api/edu/login", json=account).status_code, 200)
        self.assertEqual(self.client.get(RULES).json(), saved)

    def test_retry_conflict_and_clear(self):
        draft = {"text": "  语气温和  ", "revision": 0}
        for _ in range(2):
            self.assertEqual(self.client.put(RULES, json=draft).json(), {"text": "语气温和", "revision": 1})
        self.assertEqual(self.client.put(RULES, json={"text": "字" * 301, "revision": 1}).status_code, 422)
        self.assertEqual(self.client.put(RULES, json={"text": " ", "revision": 1}).status_code, 200)
        self.assertEqual(self.client.put(RULES, json=draft).status_code, 409)
        self.assertEqual(self.client.get(RULES).json(), {"text": "", "revision": 2})

    def test_preference_reaches_both_model_calls(self):
        text = "举例时先引用诗句"
        self.client.put(RULES, json={"text": text, "revision": 0})
        complete = self.enterContext(patch.object(llm, "complete", return_value=llm.Answer(reply="好。")))
        self.enterContext(patch.object(tts, "audio_info", return_value={}))
        message = {"text": "如何读诗？", "requestId": "first"}
        question = {
            "lessonId": dialogue.LESSON, "segmentId": dialogue.SEGMENTS[0]["id"],
            "question": "绿有什么好处？", "voice": "female",
        }
        self.assertEqual(self.client.post("/api/edu/dialogue", json=message).status_code, 200)
        self.assertEqual(self.client.post("/api/edu/ask", json=question).status_code, 200)
        self.assertEqual([call.args[1]["伴学规则"] for call in complete.call_args_list], [text, text])
        self.client.put(RULES, json={"text": "", "revision": 1})
        message["requestId"] = "later"
        self.assertEqual(self.client.post("/api/edu/dialogue", json=message).status_code, 200)
        self.assertNotIn("伴学规则", complete.call_args.args[1])
