"""隔离校验学习证据和产品计量，覆盖旧题、重复提交、复习与缺少用量。"""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from app_edu import app
from edu import curriculum, lesson, llm, practice, product, store, usage

ADMIN = {"X-Kaki-Admin": "1"}


class ProgressAndUsageTest(TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.multiple(store, DATA_DIR=folder, DB_PATH=folder / "learning.db"))
        self.client = self.enterContext(TestClient(app))

    def progress(self):
        response = self.client.get("/api/edu/progress")
        self.assertEqual(response.status_code, 200)
        return response.json()["items"]

    def answer(self, question, hint=False):
        response = self.client.post("/api/edu/practice/submit", json={
            "lessonId": curriculum.BASE, "practiceId": question["id"],
            "optionId": question["correct"], "usedHint": hint,
        })
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_new_round_keeps_previous_evidence_and_account_boundaries(self):
        self.assertEqual(self.progress(), [])
        self.answer(lesson.PRACTICE)
        self.answer(lesson.PRACTICE, hint=True)
        initial = self.progress()[0]
        self.assertEqual((initial["attempts"], initial["assessment"]["next"]), (1, "transfer"))
        self.answer(lesson.TRANSFER)
        item = self.progress()[0]
        self.assertEqual((item["independent"], item["assessment"]["level"]), (2, "mastered"))
        response = self.client.post(f"/api/edu/lesson/{curriculum.BASE}/review",
                                    json={"practiceId": item["assessment"]["reviewId"]})
        self.assertEqual(response.status_code, 200)
        reviewed = self.progress()[0]["assessment"]
        self.assertTrue(reviewed["newRound"])
        self.assertIsNone(reviewed["reviewId"])
        current = f"/api/edu/lesson/{curriculum.BASE}"
        self.enterContext(patch("edu.routers._base_lesson", side_effect=lambda voice: practice.current()))
        recap = self.client.get(current).json()["studyGuide"]["recap"]
        self.assertEqual(recap["prompt"], lesson.TRANSFER["prompt"])
        self.assertEqual(recap["explain"], lesson.TRANSFER["explain"][lesson.TRANSFER["correct"]])
        self.client.cookies.clear()
        self.assertEqual(self.progress(), [])
        self.assertIsNone(self.client.get(current).json()["studyGuide"])
        self.answer(lesson.PRACTICE, hint=True)
        assisted = self.progress()[0]
        self.assertEqual((assisted["hints"], assisted["independent"], assisted["assessment"]["next"]),
                         (1, 0, "reinforce"))

    def test_metering_does_not_invent_usage_or_prices(self):
        endpoint = "/api/product/usage"
        self.assertEqual(self.client.get(endpoint, headers=ADMIN).status_code, 401)
        response = self.client.post("/api/product/session", headers=ADMIN, json={"ticket": product.issue_ticket()})
        self.assertEqual(response.status_code, 200)
        usage.model(llm.MODEL, {"usage": {"prompt_tokens": 1200, "completion_tokens": 250}}, success=True)
        usage.model(llm.MODEL, {"usage": {"completion_tokens": 34}}, success=False)
        usage.speech("Edge TTS", 15, 0)
        usage.speech("Windows", 15, 3000)
        data = self.client.get(endpoint, headers=ADMIN).json()
        entries = {item["provider"]: item for item in data["items"]}
        self.assertEqual(entries["Edge TTS"]["units_in"], 0)
        self.assertEqual(entries["Windows"]["audio_ms"], 3000)
        current = entries[llm.MODEL]
        self.assertEqual((current["unknown"], current["failed"], current["calls"]), (1, 1, 2))
        self.assertIsNone(current["cost"])
        update = {"kind": "model", "provider": llm.MODEL, "input": "2", "output": "4", "revision": 0}
        self.assertEqual(self.client.put(endpoint+"/rate", headers=ADMIN, json=update).status_code, 200)
        self.assertEqual(self.client.put(endpoint+"/rate", headers=ADMIN, json=update).status_code, 409)
        data = self.client.get(endpoint+"?size=7", headers=ADMIN).json()
        self.assertAlmostEqual(float(data["items"][0]["cost"]), 0.0034)
