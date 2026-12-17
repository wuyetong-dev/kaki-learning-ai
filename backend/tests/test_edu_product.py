"""用隔离的学生数据库验证采集、管理授权和复盘。"""

import secrets
from datetime import date, datetime, time, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from app_edu import app
from edu import product, store


ADMIN = {"X-Kaki-Admin": "1", "Origin": "https://testserver"}
SESSION = "/api/product/session"
DASHBOARD = "/api/product/dashboard"
ISSUE = "/api/product/issues/failRate"
EVENTS = "/api/edu/events"


def attempt(*kinds):
    visit, action = str(uuid4()), str(uuid4())
    return [
        {"id": str(uuid4()), "visitId": visit, "kind": kind, "device": "phone", "source": "campus",
         **({} if kind == "visit" else {"actionId": action})}
        for kind in kinds
    ]


class TestProduct(TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.multiple(store, DATA_DIR=directory, DB_PATH=directory / "learning.db"))
        self.client = self.enterContext(TestClient(app, base_url="https://testserver"))
        self.student = self.client.get("/api/edu/me").json()["id"]
        self.headers = {"X-Kaki-Student": self.student}

    def authorize(self):
        ticket = product.issue_ticket()
        response = self.client.post(SESSION, headers=ADMIN, json={"ticket": ticket})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"ok": True})

    def dashboard(self, **filters):
        response = self.client.get(DASHBOARD, headers=ADMIN, params=filters)
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["cache-control"])
        return response.json()

    def collect(self, events):
        response = self.client.post(EVENTS, headers=self.headers, json={"events": events})
        self.assertEqual(response.status_code, 204)

    def test_only_a_same_site_admin_can_redeem_a_ticket_once(self):
        self.assertEqual(self.client.get(DASHBOARD, headers=ADMIN).status_code, 401)
        self.assertEqual(self.client.put(ISSUE, headers=ADMIN, json={}).status_code, 401)
        body = {"ticket": product.issue_ticket()}
        for headers in ({}, {**ADMIN, "Origin": "https://elsewhere.invalid"},
                        {**ADMIN, "Sec-Fetch-Site": "cross-site"}):
            self.assertEqual(self.client.post(SESSION, headers=headers, json=body).status_code, 403)
        response = self.client.post(SESSION, headers=ADMIN, json=body)
        self.assertEqual(response.status_code, 200)
        flags = response.headers["set-cookie"].partition(";")[2].lower()
        for flag in ("httponly", "samesite=strict", "secure", "path=/api/product"):
            self.assertIn(flag, flags)
        self.assertEqual(self.client.post(SESSION, headers=ADMIN, json=body).status_code, 401)
        self.assertEqual(self.client.get(DASHBOARD).status_code, 403)
        self.assertEqual(self.dashboard()["now"]["people"], 0)
        old = self.client.cookies[product.COOKIE]
        self.assertEqual(self.client.delete(SESSION, headers=ADMIN).status_code, 200)
        self.assertFalse(product.COOKIE in self.client.cookies)
        replay = {**ADMIN, "Cookie": f"{product.COOKIE}={old}"}
        self.assertEqual(self.client.get(DASHBOARD, headers=replay).status_code, 401)
        self.assertEqual(self.client.get("/api/edu/me").json()["id"], self.student)

    def test_server_expires_both_tickets_and_sessions(self):
        ticket = product.issue_ticket()
        with store.db(write=True) as conn:
            conn.execute("UPDATE product_access SET expires=0 WHERE purpose='ticket'")
        response = self.client.post(SESSION, headers=ADMIN, json={"ticket": ticket})
        self.assertEqual(response.status_code, 401)
        self.authorize()
        with store.db(write=True) as conn:
            conn.execute("UPDATE product_access SET expires=0 WHERE purpose='session'")
        self.assertEqual(self.client.get(DASHBOARD, headers=ADMIN).status_code, 401)

    def test_events_follow_the_signed_in_account_and_reject_stale_tabs(self):
        account = {"name": "隔离测试账号", "password": secrets.token_urlsafe(16)}
        response = self.client.post("/api/edu/register", headers=self.headers, json=account)
        self.assertEqual(response.json()["id"], self.student)
        body = {"events": attempt("visit")}
        self.assertEqual(self.client.post(EVENTS, json=body).status_code, 409)
        foreign = {**self.headers, "Origin": "https://elsewhere.invalid"}
        self.assertEqual(self.client.post(EVENTS, headers=foreign, json=body).status_code, 403)
        guest = self.client.post("/api/edu/logout", headers=self.headers).json()["id"]
        self.assertNotEqual(guest, self.student)
        self.assertEqual(self.client.post(EVENTS, headers=self.headers, json=body).status_code, 409)
        login = self.client.post("/api/edu/login", headers={"X-Kaki-Student": guest}, json=account)
        self.assertEqual(login.json()["id"], self.student)
        self.collect(body["events"])
        self.assertEqual(self.client.get(DASHBOARD, headers=ADMIN).status_code, 401)
        with store.db() as conn:
            users = [row[0] for row in conn.execute("SELECT user_id FROM product_event")]
        self.assertEqual(users, [self.student])

    def test_retries_are_idempotent_and_the_dashboard_only_exposes_totals(self):
        batch = attempt("visit", "enter", "click", "play", "finish", "submit")
        batch[3]["elapsedMs"] = 1250
        self.collect(batch)
        self.collect(batch)
        with store.db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM product_event").fetchone()[0], len(batch))
        self.authorize()
        data = self.dashboard(size=7, device=0, source=3)
        now = data["now"]
        self.assertEqual(now["funnel"], [1] * 6)
        self.assertEqual((now["visits"], now["clicks"], now["p95"]), (1, 1, 1.25))
        for value in (self.student, batch[0]["visitId"], batch[1]["actionId"], batch[1]["id"]):
            self.assertNotIn(value, str(data))
        self.assertEqual(self.dashboard(device=1)["now"]["people"], 0)
        for params in ({"size": 8}, {"device": 3}, {"source": -2}):
            self.assertEqual(self.client.get(DASHBOARD, params=params, headers=ADMIN).status_code, 400)

    def test_rejects_the_entire_batch_on_sensitive_fields_or_invalid_values(self):
        visit, event = attempt("visit", "play")
        marker = "private-question"
        for invalid in ({"text": marker}, {"url": marker}, {"source": marker}, {"kind": marker},
                        {"actionId": None}, {"elapsedMs": -1}, {"elapsedMs": "10"}):
            body = {"events": [visit, {**event, **invalid}]}
            response = self.client.post(EVENTS, headers=self.headers, json=body)
            self.assertEqual(response.status_code, 422)
            self.assertNotIn(marker, response.text)
        with store.db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM product_event").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM product_visitor").fetchone()[0], 0)

    def test_older_learning_records_cannot_create_visits_or_funnel_steps(self):
        day = (date.today() - timedelta(days=1)).isoformat()
        with store.db(write=True) as conn:
            conn.execute("INSERT INTO activity VALUES (?,?,?)", (self.student, day, 56000))
            conn.execute(
                """INSERT INTO submission
                   (id,user_id,lesson_id,practice_id,option_id,correct,used_hint,question,created_at,response)
                   VALUES ('old',?,'lesson','practice','a',1,0,'private-question',?,'private-answer')""",
                (self.student, day + "T12:00:00"),
            )
        self.authorize()
        data = self.dashboard(size=7)
        daily = data["history"].pop("daily")
        self.assertEqual(len(daily), 7)
        self.assertEqual(daily[-2], {"date": day, "learners": 1, "answers": 1})
        self.assertEqual(data["history"], {"learners": 1, "durationMs": 56000, "students": 1, "answers": 1})
        self.assertIsNone(self.dashboard(device=0)["history"])
        self.assertEqual(data["now"]["funnel"], [0] * 6)
        self.assertEqual(data["now"]["visits"], 0)
        self.assertNotIn("private-", str(data))

    def test_review_uses_saved_filters_and_full_days_and_rejects_stale_edits(self):
        today = date.today()
        changed = today - timedelta(days=2)
        with store.db(write=True) as conn:
            conn.execute("UPDATE product_collection SET started=?", ((today - timedelta(days=7)).isoformat(),))
        # 调整前失败，调整后成功。当日尚未结束的一次失败不应进入复盘。
        for ago, outcome in ((3, "audio_error"), (2, "play"), (0, "audio_error")):
            with patch.object(product, "datetime") as clock:
                clock.now.return_value = datetime.combine(today - timedelta(days=ago), time(12))
                self.collect(attempt("enter", "click", outcome))
        self.authorize()
        draft = {"status": 1, "revision": 0, "date": changed.isoformat(),
                 "device": 0, "source": 3, "note": "  调整开播流程  "}
        saved = self.client.put(ISSUE, headers=ADMIN, json=draft)
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()["revision"], 1)
        self.assertEqual(self.client.put(ISSUE, headers=ADMIN, json=draft).status_code, 409)
        record = self.dashboard(device=1)["records"]["failRate"]
        self.assertEqual(record["note"], "调整开播流程")
        self.assertEqual(record["filter"], {"device": 0, "source": 3})
        review = record["review"]
        self.assertEqual(review["days"], 2)
        self.assertEqual((review["prev"]["failRate"], review["now"]["failRate"]), (100, 0))
        closing = {**draft, "status": 2, "revision": 1}
        for invalid in ({"note": " "}, {"date": None}, {"date": (today + timedelta(days=1)).isoformat()}):
            response = self.client.put(ISSUE, headers=ADMIN, json={**closing, **invalid})
            self.assertEqual(response.status_code, 400)
        closing["note"] = "开播成功率已回升"
        self.assertEqual(self.client.put(ISSUE, headers=ADMIN, json=closing).status_code, 200)
        self.assertEqual(self.client.put(ISSUE, headers=ADMIN, json=closing).status_code, 409)
        self.authorize()
        record = self.dashboard()["records"]["failRate"]
        self.assertEqual((record["status"], record["revision"], record["note"]), (2, 2, closing["note"]))
