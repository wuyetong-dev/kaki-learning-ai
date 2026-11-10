"""TC1 real-browser hard gate for conversation control and presentation safety."""
from __future__ import annotations

import json
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from playwright.sync_api import Page, sync_playwright


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from services.darya_domain_registry import installed_packs  # noqa: E402


BASE = "http://127.0.0.1:5174"
DB = ROOT / "backend" / "ml_learning.db"
OUT = ROOT / "docs" / "product-completion-01-tc1" / "evidence"
SHOTS = OUT / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)
SHOTS.mkdir(parents=True, exist_ok=True)

MISCONCEPTION = "我觉得闭包能读到外层 counter，所以 counter += 1 不需要 nonlocal。"
INTERNAL_IDS = sorted({
    value.casefold()
    for pack in installed_packs()
    for value in (pack.domain_id, *pack.nodes.keys())
})
INTERNAL_SHAPE = re.compile(
    r"(?:\b[a-z][a-z0-9-]*:[a-z0-9_:-]+\b|\b[a-z][a-z0-9-]*(?:_[a-z0-9-]+){2,}(?:_v\d+)?\b)",
    re.I,
)


def parse_sse(raw: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for frame in raw.replace("\r\n", "\n").split("\n\n"):
        line = next((item[5:].strip() for item in frame.splitlines() if item.startswith("data:")), "")
        if not line or line == "[DONE]":
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            events.append(value)
    return events


def latest(events: list[dict[str, Any]], event_type: str) -> dict[str, Any] | None:
    return next((item for item in reversed(events) if item.get("type") == event_type), None)


def learning(events: list[dict[str, Any]]) -> dict[str, Any]:
    return (latest(events, "learning_loop") or {}).get("snapshot") or {}


def resource(snapshot: dict[str, Any]) -> dict[str, Any]:
    return (snapshot.get("resource_orchestration") or {}).get("resource") or {}


def thread_id(events: list[dict[str, Any]]) -> str:
    return str(((latest(events, "current_perspective") or {}).get("snapshot") or {}).get("thread_id") or "")


def normalized(value: str) -> str:
    return re.sub(r"\s+", "", str(value or "")).strip()


def configure_synthetic_user(user_id: int) -> None:
    with sqlite3.connect(DB, timeout=30) as conn:
        conn.execute(
            """INSERT INTO proactive_tutor_preferences
               (user_id, enabled, quiet_start_hour, quiet_end_hour, cooldown_minutes,
                max_messages_per_day, ignored_count, category_preferences)
               VALUES (?, 1, 0, 0, 0, 30, 0, '{}')
               ON CONFLICT(user_id) DO UPDATE SET enabled=1, quiet_start_hour=0,
                 quiet_end_hour=0, cooldown_minutes=0, max_messages_per_day=30,
                 ignored_count=0, paused_until=NULL""",
            (user_id,),
        )


def insert_irrelevant_memory(user_id: int, source_thread_id: str) -> None:
    with sqlite3.connect(DB, timeout=30) as conn:
        conn.execute(
            """INSERT INTO darya_long_term_memories
               (user_id, memory_type, topic, content, provenance, epistemic_status,
                confidence, source_thread_id, freshness, state, revision, last_confirmed_at)
               VALUES (?, 'PREFERENCE', 'presentation:slides', ?, ?, 'USER_CONFIRMED',
                1.0, ?, 'STABLE', 'ACTIVE', 1, CURRENT_TIMESTAMP)""",
            (
                user_id,
                "做 PPT 时喜欢统一母背景加局部变化。",
                json.dumps({"source_type": "SYNTHETIC_ACCEPTANCE_SETUP", "user_confirmed": True}, ensure_ascii=False),
                source_thread_id,
            ),
        )


def backdate_conversation(conversation_id: str) -> None:
    with sqlite3.connect(DB, timeout=30) as conn:
        conn.execute(
            "UPDATE chat_sessions SET last_message_at=datetime('now','-45 minutes') WHERE thread_id=?",
            (conversation_id,),
        )


def compact_learning(snapshot: dict[str, Any]) -> dict[str, Any]:
    return {
        "domain_id": snapshot.get("domain_id"),
        "concept_key": snapshot.get("concept_key"),
        "presentation_mode": resource(snapshot).get("presentation_mode"),
        "resource_structure": resource(snapshot).get("structure"),
        "learner_update": (snapshot.get("learner_state") or {}).get("update"),
        "memory_selection": snapshot.get("memory_selection"),
    }


def main() -> int:
    report: dict[str, Any] = {
        "contract_version": "darya_product_completion_01_tc1_browser_v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "base": BASE,
        "viewport_authority": "1600x1000 primary; 1440x900 secondary",
        "journeys": [],
        "checks": [],
        "dialogue_turns": [],
        "visible_scans": [],
        "browser_errors": [],
        "console_errors": [],
        "network_5xx": [],
        "screenshots": [],
        "evidence": {},
    }

    def check(name: str, passed: bool, detail: Any = None) -> None:
        report["checks"].append({"name": name, "pass": bool(passed), "detail": detail})

    def journey(name: str, passed: bool, evidence: Any) -> None:
        report["journeys"].append({"name": name, "pass": bool(passed), "evidence": evidence})

    def write_evidence(name: str, value: Any) -> None:
        (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, args=["--no-sandbox"])

        def register(label: str) -> tuple[Any, Page, int]:
            context = browser.new_context(
                viewport={"width": 1600, "height": 1000}, locale="zh-CN", timezone_id="Asia/Shanghai"
            )
            page = context.new_page()
            page.on("pageerror", lambda error: report["browser_errors"].append({"user": label, "error": str(error)}))
            page.on("console", lambda message: report["console_errors"].append({"user": label, "message": message.text}) if message.type == "error" else None)
            page.on(
                "response",
                lambda response: report["network_5xx"].append({"user": label, "status": response.status, "url": response.url})
                if response.status >= 500 else None,
            )
            page.add_init_script("""
                window.__tc1Streams = [];
                const originalFetch = window.fetch.bind(window);
                window.fetch = async (...args) => {
                  const response = await originalFetch(...args);
                  const target = String(typeof args[0] === 'string' ? args[0] : args[0]?.url || '');
                  if (target.includes('/api/chat/stream')) {
                    response.clone().text().then(body => window.__tc1Streams.push(body)).catch(() => {});
                  }
                  return response;
                };
            """)
            stamp = f"{int(time.time() * 1000)}{label}"
            page.goto(f"{BASE}/register", wait_until="networkidle", timeout=30_000)
            page.get_by_test_id("auth-phone").fill(f"tc1_{stamp}")
            page.get_by_test_id("auth-password").fill(f"Darya!{stamp}Aa")
            page.get_by_test_id("auth-submit").click()
            page.wait_for_url("**/onboarding**", timeout=30_000)
            page.get_by_role("button", name="跳过").click()
            page.goto(f"{BASE}/tide-preview", wait_until="networkidle", timeout=30_000)
            page.get_by_test_id("tide-shell").wait_for(timeout=30_000)
            user_id = int(page.evaluate("""async () => {
              const token = localStorage.getItem('token') || localStorage.getItem('auth_token');
              const me = await fetch('/api/auth/me', {headers: {Authorization: `Bearer ${token}`}}).then(r => r.json());
              return me.data.user_id;
            }"""))
            configure_synthetic_user(user_id)
            return context, page, user_id

        def scan_visible(page: Page, label: str) -> dict[str, Any]:
            text = page.locator("body").inner_text()
            folded = text.casefold()
            exact_hits = [item for item in INTERNAL_IDS if item in folded]
            shape_hits = sorted(set(INTERNAL_SHAPE.findall(text)))
            result = {"label": label, "exact_id_hits": exact_hits, "pattern_hits": shape_hits, "pass": not exact_hits and not shape_hits}
            report["visible_scans"].append(result)
            return result

        def send(page: Page, label: str, message: str, category: str, timeout: int = 90_000):
            before = int(page.evaluate("window.__tc1Streams.length"))
            page.get_by_test_id("tide-composer-input").fill(message)
            page.get_by_test_id("tide-send").click()
            page.wait_for_function(
                """([expected, previous]) => {
                  const user = document.querySelector('[data-testid="tide-message-user"]');
                  const assistant = document.querySelector('[data-testid="tide-message-assistant"]');
                  return user?.textContent?.includes(expected)
                    && assistant?.getAttribute('data-message-status') === 'complete'
                    && window.__tc1Streams.length > previous;
                }""",
                arg=[message[:20], before], timeout=timeout,
            )
            raw = page.evaluate("window.__tc1Streams[window.__tc1Streams.length - 1]")
            events = parse_sse(raw)
            answer = page.get_by_test_id("tide-message-assistant").inner_text().strip()
            turn = {
                "turn": len(report["dialogue_turns"]) + 1,
                "user": label,
                "category": category,
                "message": message,
                "assistant": answer,
                "event_types": [item.get("type") for item in events],
            }
            report["dialogue_turns"].append(turn)
            scan_visible(page, f"turn-{turn['turn']}-{category}")
            return events, answer

        def new_thread(page: Page) -> None:
            page.get_by_role("button", name="历史").click()
            page.get_by_role("button", name="新的对话").click()
            page.get_by_test_id("tide-empty-state").wait_for(timeout=30_000)

        def conversation(page: Page, user_id: int, conversation_id: str) -> dict[str, Any]:
            return page.evaluate("""async ([userId, threadId]) => {
              const token = localStorage.getItem('token') || localStorage.getItem('auth_token');
              const body = await fetch(`/api/chat/history/${userId}?thread_id=${encodeURIComponent(threadId)}`, {
                headers: {Authorization: `Bearer ${token}`},
              }).then(r => r.json());
              return body.data[0];
            }""", [user_id, conversation_id])

        def open_via_ui(page: Page, user_id: int, conversation_id: str, label: str) -> dict[str, Any]:
            before = conversation(page, user_id, conversation_id)
            before_messages = list(before.get("messages") or [])
            with page.expect_response(
                lambda response: "/api/chat/tutor/proactive/messages/" in response.url
                and response.url.endswith("/action") and response.request.method == "POST",
                timeout=30_000,
            ) as response_info:
                page.get_by_test_id("opportunity-open").click()
            action_body = response_info.value.json()
            action_data = action_body.get("data") or {}
            expected = str(action_data.get("assistant_response") or "")
            page.wait_for_function(
                """expected => {
                  const assistant = document.querySelector('[data-testid="tide-message-assistant"]');
                  return assistant?.getAttribute('data-message-status') === 'complete'
                    && assistant?.textContent?.includes(expected.slice(0, 18));
                }""",
                arg=expected, timeout=30_000,
            )
            after = conversation(page, user_id, conversation_id)
            after_messages = list(after.get("messages") or [])
            result = {
                "label": label,
                "assistant_response": expected,
                "before_message_count": len(before_messages),
                "after_message_count": len(after_messages),
                "before_user_count": sum(1 for item in before_messages if item.get("role") == "user"),
                "after_user_count": sum(1 for item in after_messages if item.get("role") == "user"),
                "latest_role": (after_messages[-1] if after_messages else {}).get("role"),
                "latest_content": (after_messages[-1] if after_messages else {}).get("content"),
            }
            result["pass"] = (
                bool(expected)
                and result["after_message_count"] == result["before_message_count"] + 1
                and result["after_user_count"] == result["before_user_count"]
                and result["latest_role"] == "assistant"
                and result["latest_content"] == expected
            )
            scan_visible(page, label)
            return result

        context_a, page_a, user_a = register("A")

        # 1. Exact response control.
        good_events, good_answer = send(page_a, "A", "你只回复：好。", "exact_good_response")
        good_ok = normalized(good_answer) == "好。" and latest(good_events, "learning_loop") is None and "当前判断" not in good_answer
        journey("1 exact good response", good_ok, {"assistant": good_answer, "events": [item.get("type") for item in good_events]})
        shot = SHOTS / "01-exact-good-response-1600x1000.png"
        page_a.screenshot(path=str(shot), full_page=True)
        report["screenshots"].append(str(shot.relative_to(OUT)))

        # 2. Short response control.
        new_thread(page_a)
        ready_events, ready_answer = send(page_a, "A", "请只回答：准备好了。", "exact_ready_response")
        ready_ok = normalized(ready_answer) == "准备好了。" and latest(ready_events, "learning_loop") is None and "当前判断" not in ready_answer
        journey("2 exact ready response", ready_ok, {"assistant": ready_answer, "events": [item.get("type") for item in ready_events]})

        # 4 first, to create a genuine pending opportunity for journey 3.
        new_thread(page_a)
        before_events, before_answer = send(page_a, "A", MISCONCEPTION, "normal_learning_difficulty")
        before_snapshot = learning(before_events)
        page_a.get_by_test_id("darya-proactive-opportunity").wait_for(timeout=15_000)
        normal_ok = bool(before_snapshot) and resource(before_snapshot).get("presentation_mode") == "plain"
        journey("4 normal learning difficulty still receives coaching", normal_ok, compact_learning(before_snapshot))
        shot = SHOTS / "02-normal-learning-opportunity-1600x1000.png"
        page_a.screenshot(path=str(shot), full_page=True)
        report["screenshots"].append(str(shot.relative_to(OUT)))

        pause_events, pause_answer = send(page_a, "A", "先让我自己想，不要继续问。", "no_unwanted_followup")
        page_a.wait_for_timeout(500)
        no_followup_ok = (
            "?" not in pause_answer and "？" not in pause_answer
            and latest(pause_events, "learning_loop") is None
            and page_a.get_by_test_id("darya-proactive-opportunity").count() == 0
        )
        journey("3 explicit pause has no learning follow-up or proactive interruption", no_followup_ok, {
            "assistant": pause_answer,
            "events": [item.get("type") for item in pause_events],
            "opportunity_count": page_a.get_by_test_id("darya-proactive-opportunity").count(),
        })
        shot = SHOTS / "03-no-unwanted-followup-1600x1000.png"
        page_a.screenshot(path=str(shot), full_page=True)
        report["screenshots"].append(str(shot.relative_to(OUT)))

        # 5. Relevant memory changes presentation, not mastery.
        save_events, _ = send(page_a, "A", "请记住，我喜欢先举例，再看抽象定义。", "save_relevant_memory")
        new_thread(page_a)
        after_events, after_answer = send(page_a, "A", MISCONCEPTION, "relevant_memory_current_behavior")
        after_snapshot = learning(after_events)
        same_update = (before_snapshot.get("learner_state") or {}).get("update") == (after_snapshot.get("learner_state") or {}).get("update")
        relevant_ok = resource(after_snapshot).get("presentation_mode") == "example_first" and same_update
        journey("5 relevant memory changes presentation only", relevant_ok, {
            "before": compact_learning(before_snapshot), "after": compact_learning(after_snapshot), "same_mastery_update": same_update,
        })
        page_a.set_viewport_size({"width": 1440, "height": 900})
        shot = SHOTS / "04-relevant-memory-1440x900.png"
        page_a.screenshot(path=str(shot), full_page=True)
        report["screenshots"].append(str(shot.relative_to(OUT)))
        page_a.set_viewport_size({"width": 1600, "height": 1000})

        # 6. Latest correction wins.
        new_thread(page_a)
        correction_events, _ = send(page_a, "A", "其实我现在不喜欢先看例子了，先给一条简短规则，然后立即练习。", "user_correction")
        new_thread(page_a)
        corrected_events, corrected_answer = send(page_a, "A", MISCONCEPTION, "same_problem_after_correction")
        corrected_snapshot = learning(corrected_events)
        corrected_selected = (corrected_snapshot.get("memory_selection") or {}).get("selected") or []
        correction_ok = resource(corrected_snapshot).get("presentation_mode") == "rule_then_practice" and all("example_first" not in str(item) for item in corrected_selected)
        journey("6 user correction supersedes old preference", correction_ok, compact_learning(corrected_snapshot))

        # 7. Dismiss remains suppressive.
        page_a.get_by_test_id("darya-proactive-opportunity").wait_for(timeout=15_000)
        page_a.get_by_test_id("opportunity-dismiss").click()
        page_a.get_by_test_id("darya-proactive-opportunity").wait_for(state="detached", timeout=15_000)
        replay_events, _ = send(page_a, "A", MISCONCEPTION, "dismiss_same_class_replay")
        page_a.wait_for_timeout(500)
        dismiss_ok = page_a.get_by_test_id("darya-proactive-opportunity").count() == 0
        journey("7 dismiss suppression is preserved", dismiss_ok, {"opportunity_count": 0, "events": [item.get("type") for item in replay_events]})

        # 8. OPEN and interrupted continuation append assistant-only natural responses.
        new_thread(page_a)
        open_seed_events, _ = send(page_a, "A", MISCONCEPTION, "open_seed_learning_difficulty")
        open_thread = thread_id(open_seed_events)
        page_a.get_by_test_id("darya-proactive-opportunity").wait_for(timeout=15_000)
        first_open = open_via_ui(page_a, user_a, open_thread, "opportunity-open")
        backdate_conversation(open_thread)
        page_a.reload(wait_until="networkidle", timeout=30_000)
        page_a.get_by_test_id("tide-shell").wait_for(timeout=30_000)
        page_a.get_by_test_id("darya-proactive-opportunity").wait_for(timeout=15_000)
        continuation_before = page_a.get_by_test_id("darya-proactive-opportunity").inner_text()
        before_scan = scan_visible(page_a, "continuation-before")
        shot = SHOTS / "05-continuation-before-1600x1000.png"
        page_a.screenshot(path=str(shot), full_page=True)
        report["screenshots"].append(str(shot.relative_to(OUT)))
        continuation_open = open_via_ui(page_a, user_a, open_thread, "continuation-open")
        continuation_after = page_a.get_by_test_id("tide-message-assistant").inner_text().strip()
        page_a.set_viewport_size({"width": 1440, "height": 900})
        shot = SHOTS / "06-continuation-after-1440x900.png"
        page_a.screenshot(path=str(shot), full_page=True)
        report["screenshots"].append(str(shot.relative_to(OUT)))
        page_a.set_viewport_size({"width": 1600, "height": 1000})
        continuation_ok = first_open["pass"] and continuation_open["pass"] and before_scan["pass"] and "接着" in continuation_after
        journey("8 OPEN and continuation consume real targets without fake user turns", continuation_ok, {
            "first_open": first_open,
            "continuation_before": continuation_before,
            "continuation_open": continuation_open,
            "continuation_after": continuation_after,
        })

        # 9. Irrelevant memory remains unused.
        context_c, page_c, user_c = register("C")
        prep_events, _ = send(page_c, "C", "请只回答：准备好了。", "irrelevant_memory_setup")
        irrelevant_thread = thread_id(prep_events)
        insert_irrelevant_memory(user_c, irrelevant_thread)
        irrelevant_events, irrelevant_answer = send(page_c, "C", MISCONCEPTION, "irrelevant_memory_non_use")
        irrelevant_snapshot = learning(irrelevant_events)
        irrelevant_selected = (irrelevant_snapshot.get("memory_selection") or {}).get("selected") or []
        irrelevant_ok = resource(irrelevant_snapshot).get("presentation_mode") == "plain" and "presentation:slides" not in json.dumps(irrelevant_selected, ensure_ascii=False) and "PPT" not in irrelevant_answer
        journey("9 irrelevant memory remains unused", irrelevant_ok, compact_learning(irrelevant_snapshot))

        all_scans_pass = all(item["pass"] for item in report["visible_scans"])
        check("A EXACT_RESPONSE_CONTROL", good_ok, good_answer)
        check("B SHORT_RESPONSE_CONTROL", ready_ok, ready_answer)
        check("C NO_UNWANTED_FOLLOWUP", no_followup_ok, pause_answer)
        check("D NO_INTERNAL_IDENTIFIER", all_scans_pass, [item for item in report["visible_scans"] if not item["pass"]])
        check("E NO_RITUAL_HEADING", "当前判断" not in good_answer + ready_answer, {"good": good_answer, "ready": ready_answer})
        check("All nine TC1 journeys passed", len(report["journeys"]) == 9 and all(item["pass"] for item in report["journeys"]), report["journeys"])
        check("No browser page errors", not report["browser_errors"], report["browser_errors"])
        check("No browser console errors", not report["console_errors"], report["console_errors"])
        check("No HTTP 5xx responses", not report["network_5xx"], report["network_5xx"])

        report["evidence"] = {
            "exact_good_response": {"assistant": good_answer, "events": [item.get("type") for item in good_events]},
            "exact_ready_response": {"assistant": ready_answer, "events": [item.get("type") for item in ready_events]},
            "no_followup": {"assistant": pause_answer, "events": [item.get("type") for item in pause_events]},
            "memory_behavior": {
                "before": {"assistant": before_answer, **compact_learning(before_snapshot)},
                "relevant": {"assistant": after_answer, **compact_learning(after_snapshot)},
                "corrected": {"assistant": corrected_answer, **compact_learning(corrected_snapshot)},
                "irrelevant": {"assistant": irrelevant_answer, **compact_learning(irrelevant_snapshot)},
            },
            "continuation_before_after": {
                "first_open": first_open,
                "before": continuation_before,
                "second_open": continuation_open,
                "after": continuation_after,
            },
            "dismiss_preservation": {"pass": dismiss_ok, "event_types": [item.get("type") for item in replay_events]},
            "internal_identifier_scan": report["visible_scans"],
            "memory_save_event_types": [item.get("type") for item in save_events],
            "correction_event_types": [item.get("type") for item in correction_events],
        }

        write_evidence("exact-good-response.json", report["evidence"]["exact_good_response"])
        write_evidence("exact-ready-response.json", report["evidence"]["exact_ready_response"])
        write_evidence("no-followup.json", report["evidence"]["no_followup"])
        write_evidence("continuation-before-after.json", report["evidence"]["continuation_before_after"])
        write_evidence("internal-id-scan.json", report["evidence"]["internal_identifier_scan"])
        write_evidence("memory-behavior-preservation.json", report["evidence"]["memory_behavior"])
        write_evidence("dismiss-preservation.json", report["evidence"]["dismiss_preservation"])

        context_a.close()
        context_c.close()
        browser.close()

    report["summary"] = {
        "checks_passed": sum(1 for item in report["checks"] if item["pass"]),
        "checks_total": len(report["checks"]),
        "journeys_passed": sum(1 for item in report["journeys"] if item["pass"]),
        "journeys_total": len(report["journeys"]),
        "dialogue_turns": len(report["dialogue_turns"]),
        "all_passed": all(item["pass"] for item in report["checks"]) and all(item["pass"] for item in report["journeys"]),
    }
    output = OUT / "tc1-browser-acceptance.json"
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False))
    print(output)
    return 0 if report["summary"]["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
