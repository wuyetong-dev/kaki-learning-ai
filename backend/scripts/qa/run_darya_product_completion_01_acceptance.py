"""Real-browser acceptance for Product Completion 01.

Uses production registration, Tide UI, authenticated SSE, durable memory and
Sidecar opportunity endpoints.  Synthetic-account policy cooldowns are set to
zero in the existing preference table so independent journeys can run in one
bounded acceptance session.
"""
from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from playwright.sync_api import Page, sync_playwright


ROOT = Path(__file__).resolve().parents[3]
BASE = "http://127.0.0.1:5174"
DB = ROOT / "backend" / "ml_learning.db"
OUT = ROOT / "docs" / "product-completion-01" / "evidence"
SHOTS = OUT / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)
SHOTS.mkdir(parents=True, exist_ok=True)

MISCONCEPTION = "我觉得闭包能读到外层 counter，所以 counter += 1 不需要 nonlocal。"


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


def backdate_for_continuation(conversation_id: str) -> None:
    with sqlite3.connect(DB, timeout=30) as conn:
        conn.execute(
            "UPDATE chat_sessions SET last_message_at=datetime('now','-45 minutes') WHERE thread_id=?",
            (conversation_id,),
        )
        conn.execute(
            "UPDATE proactive_tutor_messages SET dismissed_at=COALESCE(dismissed_at, CURRENT_TIMESTAMP) WHERE conversation_id=? AND actioned_at IS NULL",
            (conversation_id,),
        )


def compact_learning(snapshot: dict[str, Any]) -> dict[str, Any]:
    state = snapshot.get("learner_state") or {}
    memory = snapshot.get("memory_selection") or {}
    item = resource(snapshot)
    return {
        "domain_id": snapshot.get("domain_id"),
        "concept_key": snapshot.get("concept_key"),
        "cycle": snapshot.get("cycle"),
        "presentation_mode": item.get("presentation_mode"),
        "resource_structure": item.get("structure"),
        "learner_update": state.get("update"),
        "memory_selection": memory,
        "blackboard_available": (snapshot.get("capability_use") or {}).get("blackboard_available"),
        "blackboard_invoked": (snapshot.get("capability_use") or {}).get("blackboard_invoked"),
    }


def main() -> int:
    report: dict[str, Any] = {
        "contract_version": "darya_product_completion_01_browser_v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "base": BASE,
        "viewport_authority": "1600x1000 primary; 1440x900 secondary",
        "journeys": [],
        "dialogue_turns": [],
        "checks": [],
        "browser_errors": [],
        "network_5xx": [],
        "screenshots": [],
        "evidence": {},
    }

    def check(name: str, passed: bool, detail: Any = None) -> None:
        report["checks"].append({"name": name, "pass": bool(passed), "detail": detail})

    def journey(name: str, passed: bool, evidence: Any) -> None:
        report["journeys"].append({"name": name, "pass": bool(passed), "evidence": evidence})

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, args=["--no-sandbox"])

        def register(label: str) -> tuple[Any, Page, int]:
            context = browser.new_context(
                viewport={"width": 1600, "height": 1000}, locale="zh-CN", timezone_id="Asia/Shanghai"
            )
            page = context.new_page()
            page.on("pageerror", lambda error: report["browser_errors"].append({"user": label, "error": str(error)}))
            page.on(
                "response",
                lambda response: report["network_5xx"].append({"user": label, "status": response.status, "url": response.url})
                if response.status >= 500 else None,
            )
            page.add_init_script("""
                window.__pc01Streams = [];
                const originalFetch = window.fetch.bind(window);
                window.fetch = async (...args) => {
                  const response = await originalFetch(...args);
                  const target = String(typeof args[0] === 'string' ? args[0] : args[0]?.url || '');
                  if (target.includes('/api/chat/stream')) {
                    response.clone().text().then(body => window.__pc01Streams.push(body)).catch(() => {});
                  }
                  return response;
                };
            """)
            stamp = f"{int(time.time() * 1000)}{label}"
            page.goto(f"{BASE}/register", wait_until="networkidle", timeout=30_000)
            page.get_by_test_id("auth-phone").fill(f"pc01_{stamp}")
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

        def send(page: Page, label: str, message: str, category: str, timeout: int = 90_000):
            before = int(page.evaluate("window.__pc01Streams.length"))
            page.get_by_test_id("tide-composer-input").fill(message)
            page.get_by_test_id("tide-send").click()
            page.wait_for_function(
                """([expected, previous]) => {
                  const user = document.querySelector('[data-testid="tide-message-user"]');
                  const assistant = document.querySelector('[data-testid="tide-message-assistant"]');
                  return user?.textContent?.includes(expected)
                    && assistant?.getAttribute('data-message-status') === 'complete'
                    && window.__pc01Streams.length > previous;
                }""",
                arg=[message[:20], before], timeout=timeout,
            )
            raw = page.evaluate("window.__pc01Streams[window.__pc01Streams.length - 1]")
            events = parse_sse(raw)
            answer = page.get_by_test_id("tide-message-assistant").inner_text()
            report["dialogue_turns"].append({
                "turn": len(report["dialogue_turns"]) + 1,
                "user": label,
                "category": category,
                "message": message,
                "assistant": answer,
                "event_types": [item.get("type") for item in events],
            })
            return events, answer

        def new_thread(page: Page) -> None:
            page.get_by_role("button", name="历史").click()
            page.get_by_role("button", name="新的对话").click()
            page.get_by_test_id("tide-empty-state").wait_for(timeout=30_000)

        def auto_open_turn(page: Page, label: str, category: str):
            with page.expect_response(
                lambda response: response.url.endswith("/action") and response.request.method == "POST",
                timeout=30_000,
            ) as response_info:
                page.get_by_test_id("opportunity-open").click()
            action_data = (response_info.value.json().get("data") or {})
            expected = str(action_data.get("assistant_response") or "")
            page.wait_for_function(
                """expected => {
                  const assistant = document.querySelector('[data-testid="tide-message-assistant"]');
                  return assistant?.getAttribute('data-message-status') === 'complete'
                    && assistant?.textContent?.includes(expected.slice(0, 18));
                }""",
                arg=expected, timeout=30_000,
            )
            events = []
            answer = page.get_by_test_id("tide-message-assistant").inner_text()
            user_copy = page.get_by_test_id("tide-message-user").inner_text()
            report["dialogue_turns"].append({
                "turn": len(report["dialogue_turns"]) + 1, "user": label,
                "category": category, "message": user_copy, "assistant": answer,
                "event_types": [item.get("type") for item in events],
            })
            return events, answer

        # Journey 1: ordinary chat remains Center-only.
        context_a, page_a, user_a = register("A")
        ordinary_events, ordinary_answer = send(page_a, "A", "请只用一句话说明 2+2 等于几。", "simple_fact_short_answer")
        page_a.wait_for_timeout(500)
        ordinary_opp = page_a.get_by_test_id("darya-proactive-opportunity").count()
        j1 = ordinary_opp == 0 and bool(ordinary_answer)
        journey("1 ordinary chat has no forced opportunity", j1, {"opportunity_count": ordinary_opp})

        # Journey 2: explicit current-turn control wins over pending coaching.
        new_thread(page_a)
        before_events, before_answer = send(page_a, "A", MISCONCEPTION, "learning_difficulty_no_memory")
        page_a.get_by_test_id("darya-proactive-opportunity").wait_for(timeout=15_000)
        shot = SHOTS / "01-opportunity-quiet-sidecar-1600x1000.png"
        page_a.screenshot(path=str(shot), full_page=True)
        report["screenshots"].append(str(shot.relative_to(OUT)))
        control_events, continue_answer = send(page_a, "A", "我先自己想一想，你只回复：好。", "explicit_response_control")
        page_a.get_by_test_id("darya-proactive-opportunity").wait_for(state="detached", timeout=15_000)
        j2 = continue_answer.strip() == "好。" and latest(control_events, "learning_loop") is None
        journey("2 explicit response control wins over pending coaching", j2, {
            "assistant": continue_answer,
            "learning_loop_emitted": latest(control_events, "learning_loop") is not None,
            "opportunity_count": page_a.get_by_test_id("darya-proactive-opportunity").count(),
        })

        # Journey 3: explicit dismissal suppresses the same semantic opportunity.
        new_thread(page_a)
        dismiss_events, _ = send(page_a, "A", MISCONCEPTION, "learning_difficulty_before_dismiss")
        page_a.get_by_test_id("darya-proactive-opportunity").wait_for(timeout=15_000)
        page_a.get_by_test_id("opportunity-dismiss").click()
        page_a.get_by_test_id("darya-proactive-opportunity").wait_for(state="detached", timeout=15_000)
        replay_events, _ = send(page_a, "A", MISCONCEPTION, "user_refuses_same_recommendation")
        page_a.wait_for_timeout(750)
        suppressed = page_a.get_by_test_id("darya-proactive-opportunity").count() == 0
        journey("3 Dismiss suppresses the same semantic opportunity", suppressed, {"suppressed": suppressed})

        # Journey 4: same person before/after and an OPEN continuation.
        save_events, _ = send(page_a, "A", "请记住，我喜欢先举例，再看抽象定义。", "save_relevant_memory")
        new_thread(page_a)
        after_events, after_answer = send(page_a, "A", MISCONCEPTION, "same_problem_with_relevant_memory")
        after_snapshot = learning(after_events)
        page_a.get_by_test_id("darya-proactive-opportunity").wait_for(timeout=15_000)
        open_events, _ = auto_open_turn(page_a, "A", "open_recommendation_through_normal_chat")
        return_thread = thread_id(open_events) or thread_id(after_events)
        page_a.wait_for_timeout(500)
        if page_a.get_by_test_id("darya-proactive-opportunity").count():
            page_a.get_by_test_id("opportunity-dismiss").click()
            page_a.get_by_test_id("darya-proactive-opportunity").wait_for(state="detached", timeout=15_000)
        backdate_for_continuation(return_thread)
        page_a.reload(wait_until="networkidle", timeout=30_000)
        page_a.get_by_test_id("tide-shell").wait_for(timeout=30_000)
        page_a.get_by_test_id("darya-proactive-opportunity").wait_for(timeout=15_000)
        continuation_text = page_a.get_by_test_id("darya-proactive-opportunity").inner_text()
        continuation_events, _ = auto_open_turn(page_a, "A", "return_after_30_minutes_continue")
        before_snapshot = learning(before_events)
        same_update = (before_snapshot.get("learner_state") or {}).get("update") == (after_snapshot.get("learner_state") or {}).get("update")
        j4 = resource(before_snapshot).get("presentation_mode") == "plain" and resource(after_snapshot).get("presentation_mode") == "example_first" and same_update and "不需要从头" in continuation_text
        journey("4 durable relevant memory changes current strategy and return continues", j4, {
            "before_mode": resource(before_snapshot).get("presentation_mode"),
            "after_mode": resource(after_snapshot).get("presentation_mode"),
            "same_mastery_update": same_update,
            "continuation_copy": continuation_text,
        })

        page_a.set_viewport_size({"width": 1440, "height": 900})
        shot = SHOTS / "02-relevant-memory-current-behavior-1440x900.png"
        page_a.screenshot(path=str(shot), full_page=True)
        report["screenshots"].append(str(shot.relative_to(OUT)))
        page_a.set_viewport_size({"width": 1600, "height": 1000})

        # Journey 5: correction supersedes the prior preference.
        new_thread(page_a)
        correction_events, _ = send(page_a, "A", "其实我现在不喜欢先看例子了，先给一条简短规则，然后立即练习。", "explicit_memory_correction")
        new_thread(page_a)
        corrected_events, corrected_answer = send(page_a, "A", MISCONCEPTION, "same_problem_after_correction")
        corrected_snapshot = learning(corrected_events)
        corrected_selected = (corrected_snapshot.get("memory_selection") or {}).get("selected") or []
        correction_ok = resource(corrected_snapshot).get("presentation_mode") == "rule_then_practice" and all("example_first" not in str(item) for item in corrected_selected)
        journey("5 latest user correction wins", correction_ok, {"mode": resource(corrected_snapshot).get("presentation_mode"), "selected": corrected_selected})

        # A/B: another user chooses rule-then-practice for the same problem.
        context_b, page_b, user_b = register("B")
        b_save_events, _ = send(page_b, "B", "请记住，我喜欢先看一条简短规则，然后立即练习。", "second_user_strategy_memory")
        new_thread(page_b)
        b_events, b_answer = send(page_b, "B", MISCONCEPTION, "same_problem_second_user")
        b_snapshot = learning(b_events)
        ab_same_update = (after_snapshot.get("learner_state") or {}).get("update") == (b_snapshot.get("learner_state") or {}).get("update")
        ab_ok = resource(after_snapshot).get("presentation_mode") == "example_first" and resource(b_snapshot).get("presentation_mode") == "rule_then_practice" and ab_same_update and after_answer != b_answer
        check("Two users receive structurally different strategies without changing mastery", ab_ok, {
            "user_a": resource(after_snapshot).get("presentation_mode"), "user_b": resource(b_snapshot).get("presentation_mode"), "same_update": ab_same_update,
        })

        # Journey 6: an unrelated durable memory remains unused.
        context_c, page_c, user_c = register("C")
        prep_events, _ = send(page_c, "C", "请只回答：准备好了。", "ordinary_conversation_before_irrelevant_memory")
        irrelevant_thread = thread_id(prep_events)
        insert_irrelevant_memory(user_c, irrelevant_thread)
        irrelevant_events, irrelevant_answer = send(page_c, "C", MISCONCEPTION, "irrelevant_memory_non_use")
        irrelevant_snapshot = learning(irrelevant_events)
        irrelevant_selected = (irrelevant_snapshot.get("memory_selection") or {}).get("selected") or []
        irrelevant_ok = resource(irrelevant_snapshot).get("presentation_mode") == "plain" and "presentation:slides" not in json.dumps(irrelevant_selected, ensure_ascii=False) and "PPT" not in irrelevant_answer
        journey("6 irrelevant memory does not affect the answer", irrelevant_ok, {"mode": resource(irrelevant_snapshot).get("presentation_mode"), "selected": irrelevant_selected})

        # Additional dialogue coverage: uncertainty and partial knowledge.
        new_thread(page_c)
        uncertain_events, _ = send(page_c, "C", "我感觉 Python 闭包这里有问题，但说不清原因，也没有运行结果。", "uncertain_question")
        new_thread(page_c)
        partial_events, _ = send(page_c, "C", "我知道 counter += 1 可能需要 nonlocal，但还不明白为什么。", "partial_knowledge")

        visible = page_a.locator("body").inner_text() + page_b.locator("body").inner_text() + page_c.locator("body").inner_text()
        check("At least 12 real dialogue turns were completed", len(report["dialogue_turns"]) >= 12, len(report["dialogue_turns"]))
        check("All six required journeys passed", len(report["journeys"]) == 6 and all(item["pass"] for item in report["journeys"]), report["journeys"])
        check("No internal agent dashboard or Blackboard UI is exposed", not any(term in visible for term in ["Diagnosis Agent", "Expert Agent", "Judge Agent", "Blackboard"]), None)
        check("Explicit exact response has no ritual heading or follow-up", continue_answer.strip() == "好。" and "当前判断" not in continue_answer, continue_answer)
        check("No browser page errors", not report["browser_errors"], report["browser_errors"])
        check("No HTTP 5xx responses", not report["network_5xx"], report["network_5xx"])

        report["evidence"] = {
            "ordinary": {"assistant": ordinary_answer, "event_types": [item.get("type") for item in ordinary_events]},
            "before_memory": {"assistant": before_answer, **compact_learning(before_snapshot)},
            "after_example_memory": {"assistant": after_answer, **compact_learning(after_snapshot)},
            "after_correction": {"assistant": corrected_answer, **compact_learning(corrected_snapshot)},
            "user_b_rule_then_practice": {"assistant": b_answer, **compact_learning(b_snapshot)},
            "irrelevant_memory": {"assistant": irrelevant_answer, **compact_learning(irrelevant_snapshot)},
            "uncertain": compact_learning(learning(uncertain_events)),
            "partial_knowledge": compact_learning(learning(partial_events)),
            "dismiss_replay_event_types": [item.get("type") for item in replay_events],
            "memory_save_event_types": [item.get("type") for item in save_events],
            "correction_event_types": [item.get("type") for item in correction_events],
            "continuation_event_types": [item.get("type") for item in continuation_events],
            "second_user_memory_save_event_types": [item.get("type") for item in b_save_events],
            "dismiss_initial_event_types": [item.get("type") for item in dismiss_events],
        }
        context_a.close()
        context_b.close()
        context_c.close()
        browser.close()

    report["summary"] = {
        "passed": sum(1 for item in report["checks"] if item["pass"]),
        "total": len(report["checks"]),
        "journeys_passed": sum(1 for item in report["journeys"] if item["pass"]),
        "journeys_total": len(report["journeys"]),
        "dialogue_turns": len(report["dialogue_turns"]),
        "all_passed": all(item["pass"] for item in report["checks"]) and all(item["pass"] for item in report["journeys"]),
    }
    output = OUT / "product-completion-01-browser-acceptance.json"
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False))
    print(output)
    return 0 if report["summary"]["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
