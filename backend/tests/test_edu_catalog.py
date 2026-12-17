"""公共目录版本、审核可见性和学生隔离。"""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from app_edu import app
from edu import courses, curriculum, goal_draft, product, store

BASE = "/api/product/catalog"
EDU = "/api/edu"
ADMIN = {"X-Kaki-Admin": "1", "Origin": "https://testserver"}
COURSE = {
    "course": "诗歌表达方法", "track": "大学语文通识", "chapters": ["白描手法", "衬托手法"],
    "prerequisites": ["现代汉语"], "status": "published", "revision": 0,
}


class CatalogTest(TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.multiple(store, DATA_DIR=directory, DB_PATH=directory / "learning.db"))
        self.client = self.enterContext(TestClient(app, base_url="https://testserver"))
        self.uid = self.client.get(EDU + "/me").json()["id"]
        self.assertEqual(self.client.get(BASE, headers=ADMIN).status_code, 401)
        ticket = product.issue_ticket()
        self.assertEqual(self.client.post("/api/product/session", headers=ADMIN,
                                         json={"ticket": ticket}).status_code, 200)
        self.assertEqual(self.client.get(BASE).status_code, 403)
        self.course = self.save("/courses/new", COURSE)["id"]
        self.material = {
            "courseId": self.course, "chapter": "白描手法", "title": "课堂白描例句", "source": "自编",
            "license": "课内使用", "kind": "阅读材料", "revision": 0, "body": "木窗下的石阶有一片青色苔痕。",
            "original": True,
        }

    def save(self, path, data, status=200):
        method = self.client.post if path.endswith("/review") else self.client.put
        response = method(BASE + path, json=data, headers=ADMIN)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def get(self, path, status=200):
        response = self.client.get(EDU + path)
        self.assertEqual(response.status_code, status)
        return response.json()

    def test_course_registration_revision_and_history(self):
        self.save("/courses/new", COURSE, 409)
        self.assertIn("白描手法", self.get("/courses")["catalog"][-1]["chapters"])
        token = store.active_user.set(self.uid)
        self.addCleanup(store.active_user.reset, token)
        self.assertIn("诗歌表达方法", goal_draft.course_names("复习诗歌表达方法"))
        self.assertEqual(goal_draft.course_list("读懂白描手法", [], {})[0]["course"], "诗歌表达方法")
        choice = curriculum.request_from("我想学习白描手法", {"title": "师说"})
        target = self.client.post(EDU + "/courses/select", json=choice).json()
        self.assertEqual(target["course"], COURSE["course"])
        self.save("/courses/" + self.course, {**COURSE, "status": "offline", "revision": 1})
        self.save("/courses/" + self.course, {**COURSE, "revision": 1}, 409)
        self.assertNotIn("白描手法", curriculum.chapter_map())
        self.assertNotIn("白描手法", goal_draft.candidates("修辞"))
        store.init_db()
        self.assertEqual(self.get("/courses")["items"][0]["id"], target["id"])
        self.assertNotIn(COURSE["course"], [item["course"] for item in self.get("/courses")["catalog"]])

    def test_pending_private_revision_search_original_and_withdrawal(self):
        key = self.save("/resources/new", self.material)["id"]
        path = "/resources/" + key
        self.get(path, 404)
        self.assertFalse(self.get("/search?q=苔痕")["hits"])
        self.save(path + "/review", {"status": "published", "revision": 1, "note": "仅审核员可见"})
        self.assertNotIn("note", self.get(path))
        self.assertEqual(self.get("/search?q=苔痕")["hits"][0]["resourceId"], key)
        lesson = self.client.post(EDU + "/courses/select", json={"title": "白描手法"}).json()
        self.assertEqual(self.get(path)["lessonId"], lesson["id"])
        self.assertEqual(self.get("/resources?lessonId=" + lesson["id"])["items"][0]["id"], key)
        token = store.active_user.set(self.uid)
        self.addCleanup(store.active_user.reset, token)
        with patch("edu.course_sources.find_sources", side_effect=AssertionError):
            self.assertEqual(courses._sources(lesson)[0]["text"], self.material["body"])
        old = self.get(path)["chunks"][0]
        self.save(path, {**self.material, "body": "审核中的修订", "revision": 2})
        self.assertEqual(self.get(path)["chunks"][0], old)
        self.save(path + "/review", {"status": "returned", "revision": 3}, 400)
        self.save(path + "/review", {"status": "returned", "revision": 3, "note": "校对"})
        self.assertEqual(self.get(path)["chunks"][0], old)
        self.save(path, {**self.material, "body": "更新后的正文", "revision": 4})
        self.save(path + "/review", {"status": "published", "revision": 5})
        self.assertNotEqual(self.get(path)["chunks"][0]["id"], old["id"])
        self.save(path + "/review", {"status": "offline", "revision": 6})
        self.get(path, 404)
        self.assertFalse(self.get("/search?q=更新后的正文")["hits"])
        self.assertFalse(self.get("/resources?lessonId=" + lesson["id"])["items"])

    def test_material_scope_and_link_validation(self):
        for url in ["http://site.example", "javascript:alert(1)", "https://a@b.example", "https://[", "https:///"]:
            self.save("/resources/new", {**self.material, "url": url}, 400)
        self.save("/resources/new", {**self.material, "chapter": "不存在"}, 400)
        key = self.save("/resources/new", self.material)["id"]
        path = "/resources/" + key
        self.save(path + "/review", {"status": "published", "revision": 1})
        self.assertNotIn(key, [row["id"] for row in self.get("/resources?lessonId=bocaing-zhou")["items"]])
        self.save("/courses/" + self.course, {**COURSE, "chapters": ["衬托手法"], "revision": 1})
        self.get(path, 404)
        self.assertFalse(self.client.get(BASE, headers=ADMIN).json()["resources"][-1]["visible"])

    def test_builtin_reading_keeps_grading_gate_and_admin_never_sees_personal_files(self):
        detail = "/resources/r-lianxi"
        self.assertEqual(len(self.get(detail)["chunks"]), 1)
        self.save(detail, self.material, 400)
        self.save(detail + "/review", {"status": "offline", "revision": 0})
        self.get(detail, 404)
        self.save(detail + "/review", {"status": "published", "revision": 1})
        self.assertEqual(len(self.get(detail)["chunks"]), 1)
        marker = "仅本人的课堂材料"
        response = self.client.post(EDU + "/courses/upload",
                                    files={"file": ("notes.txt", (marker * 8).encode(), "text/plain")})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(marker, self.client.get(BASE, headers=ADMIN).text)
        rows = self.get("/resources?lessonId=" + response.json()["id"])["items"]
        self.assertEqual(len(rows), 1)
        self.assertIn(marker, self.get("/resources/" + rows[0]["id"])["chunks"][0]["text"])
