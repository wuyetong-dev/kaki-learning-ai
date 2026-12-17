"""产品日常管理的权限、会话、跨账号和历史记录隔离。"""
import json
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from app_edu import app
from edu import curriculum, operations, product, store

ADMIN = {"X-Kaki-Admin": "1", "Origin": "https://testserver"}
ADMIN_PATH = "/api/product/"
MY = "/api/edu/feedback"


class TestOperations(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.multiple(store, DATA_DIR=root, DB_PATH=root / "study.db"))
        self.client = self.enterContext(TestClient(app, base_url="https://testserver"))
        self.uid = self.client.get("/api/edu/me").json()["id"]
        self.headers = {"X-Kaki-Student": self.uid}

    def authorize(self):
        res = self.client.post(ADMIN_PATH + "session", headers=ADMIN, json={"ticket": product.issue_ticket()})
        self.assertEqual(res.status_code, 200)

    def fetch(self, route):
        res = self.client.get(ADMIN_PATH + route, headers=ADMIN)
        self.assertEqual(res.status_code, 200)
        self.assertIn("no-store", res.headers["cache-control"])
        return res.json()

    def update(self, route, data, expected=200):
        res = self.client.put(ADMIN_PATH + route, json=data, headers=ADMIN)
        self.assertEqual(res.status_code, expected)

    def test_student_or_cross_site_cannot_access_management(self):
        for path in ("feedback", "reviews?kind=lesson", "reviews/grade/invalid"):
            self.assertEqual(self.client.get(ADMIN_PATH + path, headers=ADMIN).status_code, 401)
        self.assertEqual(self.client.post(ADMIN_PATH + "accounts/search", json={}, headers=ADMIN).status_code, 401)
        for path in ("feedback/abc", "accounts/abc", "reviews/grade/invalid"):
            self.update(path, {}, 401)
        self.authorize()
        self.assertEqual(self.client.get(ADMIN_PATH + "feedback", headers={
            **ADMIN, "Origin":"https://elsewhere.invalid",
        }).status_code, 403)
        self.assertEqual(self.client.get(MY).status_code, 409)

    def test_disable_revokes_sessions_and_restore_requires_login(self):
        creds = {"name":"演练用户É", "password":secrets.token_urlsafe(20)}
        self.assertEqual(self.client.post("/api/edu/register", json=creds).status_code, 200)
        other = TestClient(app, base_url="https://testserver")
        self.addCleanup(other.close)
        self.assertEqual(other.post("/api/edu/login", json=creds).json()["id"], self.uid)
        self.authorize()
        with store.db(write=True) as c:
            c.execute("INSERT INTO activity VALUES (?, '2026-01-01', 61000)", (self.uid,))
        result = self.client.post(ADMIN_PATH + "accounts/search", headers=ADMIN, json={"keyword":creds["name"].casefold()})
        row, = result.json()["items"]
        for value in (self.uid, creds["name"], creds["password"]):
            self.assertNotIn(value, str(row))
        self.assertEqual(row["duration"], 61000)
        path = "accounts/" + row["id"]
        payload = {"disabled": True, "revision": 0, "note": "核对异常访问"}
        self.update(path, payload)
        self.update(path, payload, 409)
        for browser in (self.client, other):
            self.assertEqual(browser.get("/api/edu/me", headers=self.headers).status_code, 409)
        self.assertEqual(other.post("/api/edu/login", json=creds).status_code, 403)
        self.update(path, {"disabled":False, "revision":1, "note":"已核对"})
        self.assertEqual(self.client.get("/api/edu/me", headers=self.headers).status_code, 409)
        self.assertEqual(other.post("/api/edu/login", json=creds).json()["id"], self.uid)
        with store.db() as c:
            self.assertEqual(c.execute("SELECT elapsed_ms FROM activity WHERE user_id=?", (self.uid,)).fetchone()[0], 61000)

    def seed(self):
        question = {"prompt":"如何理解这句诗", "guide":"由景入情", "rubric":{"意象":"举出景物"},
                    "verse":{"author":"王维","title":"竹里馆","text":"深林人不知，明月来相照。"},
                    "hidden":"private-field", "id":"test", "format":"open"}
        answer = {"answer":"水中月，联系 student@example.invalid", "criteria":[
            {"label":"意象","met":True,"comment":"抓住月色"}], "explain":"再说感情"}
        generated = {"plan":{"reading":"private-field","segments":[
            {"label":"讲解","narration":"从月色看心情","lines":["月光","思乡"]}]}, "first":question}
        with store.db(write=True) as c:
            for lesson, key in (("public", ""), ("private", "private-key")):
                c.execute("""INSERT INTO study_course(id,user_id,title,course,goal,upload_key,created_at)
                             VALUES (?,?,?,'语文','阅读',?,?)""", (lesson,self.uid,lesson,key,store.now()))
                c.execute("""INSERT INTO practice_round(user_id,lesson_id,number,topic,variant,exercise)
                             VALUES (?,?,1,'word',1,?)""", (self.uid,lesson,json.dumps(generated)))
                c.execute("""INSERT INTO submission(id,user_id,lesson_id,practice_id,option_id,correct,used_hint,
                             question,created_at,response) VALUES (?,?,?,'test','',1,0,?,?,?)""",
                          (lesson,self.uid,lesson,json.dumps(question),store.now(),json.dumps(answer)))
            c.execute("""INSERT INTO practice_round(user_id,lesson_id,number,topic,variant,exercise)
                         VALUES (?,?,1,'word',0,'invalid')""", (self.uid,curriculum.BASE))

    def test_review_only_whitelisted_content_and_version(self):
        self.seed()
        self.authorize()
        for kind, evidence in (("lesson", "从月色看心情"), ("question", "由景入情"), ("grade", "抓住月色")):
            listing = "reviews?kind=" + kind
            item, = self.fetch(listing)["items"]
            path = "reviews/" + kind + "/" + item["id"]
            sample = self.fetch(path)
            self.assertIn(evidence, str(sample))
            if kind in ("question", "grade"):
                self.assertIn("王维《竹里馆》", str(sample))
            for private in ("private", "student@", self.uid):
                self.assertNotIn(private, str(sample))
            edit = {"revision":0, "verdict":"需修订", "note":"例子需核对", "action":"补充原句"}
            self.update(path, {**edit, "action":""}, 400)
            self.update(path, edit)
            self.update(path, edit, 409)
            operations.init_db()
            self.assertEqual(self.fetch(path)["action"], "补充原句")
            self.assertEqual(self.fetch(listing + "&status=待复核")["total"], 0)
        with store.db(write=True) as c:
            c.execute("UPDATE practice_round SET exercise='{}' WHERE lesson_id='public'")
        self.assertEqual(self.fetch("reviews?kind=lesson")["total"], 0)
        self.assertEqual(self.fetch("reviews?kind=grade")["total"], 1)

    def test_feedback_receipt_is_idempotent_and_internal_notes_are_private(self):
        self.seed()
        sample, = self.client.get(MY, headers=self.headers).json()["samples"]
        payload = {"requestId":str(uuid4()), "category":"练习批改", "sample":sample["id"],
                   "message":"请复核此题。联系 student@example.invalid"}
        first = self.client.post(MY, headers=self.headers, json=payload)
        self.assertEqual(first.status_code, 200)
        self.assertNotIn("student@", first.text)
        self.assertEqual(self.client.post(MY, headers=self.headers, json=payload).json(), first.json())
        self.assertEqual(self.client.post(MY, headers=self.headers, json={
            **payload, "message":"不同反馈",
        }).status_code, 409)
        self.authorize()
        item, = self.fetch("feedback")["items"]
        self.assertEqual(item["sample"], sample["id"])
        path = "feedback/" + item["id"]
        edit = {"revision":0, "state":"已解决", "reply":"已复核", "note":"internal-only"}
        self.update(path, {**edit,"reply":""}, 400)
        self.update(path, edit)
        self.update(path, edit, 409)
        personal = self.client.get(MY, headers=self.headers)
        self.assertNotIn("internal-only", personal.text)
        self.assertEqual(personal.json()["items"][0]["reply"], edit["reply"])
        self.assertEqual(self.fetch("feedback?state=已解决")["items"][0]["note"], edit["note"])
        uid = self.client.post("/api/edu/logout", headers=self.headers).json()["id"]
        self.assertEqual(self.client.get(MY, headers=self.headers).status_code, 409)
        headers = {"X-Kaki-Student":uid}
        self.assertEqual(self.client.get(MY, headers=headers).json()["items"], [])
        self.assertEqual(self.client.post(MY, headers=headers, json=payload).status_code, 400)
