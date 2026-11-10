"""Real-browser Phase 3.6 golden and secondary competition journeys."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[3]
BASE = "http://127.0.0.1:5174"
CREDENTIAL_PATH = ROOT / ".runtime" / "phase3-6-demo-credentials.json"
OUT = Path(os.environ.get(
    "DARYA_PHASE36_EVIDENCE_DIR",
    ROOT / "codex_delivery" / "DARYA_PHASE_3_6_COMPETITION_EVALUATION_REPRODUCIBILITY" / "evidence",
))
PHYSICS = "basic_physics_force_motion_momentum_v1"
PYTHON = "python_scope_closure_v1"
P6 = "physics:momentum_impulse"
P7 = "physics:momentum_conservation"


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


def compact(snapshot: dict[str, Any]) -> dict[str, Any]:
    roles = snapshot.get("roles") or {}
    resource = snapshot.get("resource_orchestration") or {}
    review = roles.get("review") or {}
    return {
        "domain_id": snapshot.get("domain_id"),
        "concept_key": snapshot.get("concept_key"),
        "cycle": snapshot.get("cycle"),
        "route": snapshot.get("route"),
        "learner_state": snapshot.get("learner_state"),
        "diagnosis": roles.get("diagnosis"),
        "decision": roles.get("decision"),
        "review": {
            "status": review.get("status"),
            "verdicts": review.get("verdicts"),
            "materially_changed": review.get("materially_changed"),
            "initial_candidate": review.get("initial_candidate"),
            "final_candidate": review.get("final_candidate"),
        },
        "resource": resource.get("resource"),
        "visual_fit_report": snapshot.get("visual_fit_report"),
        "claim_validation": snapshot.get("claim_validation"),
        "competition_trace": snapshot.get("competition_trace"),
        "privacy_state_boundaries": snapshot.get("privacy_state_boundaries"),
        "capability_use": snapshot.get("capability_use"),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", required=True, choices=("pre-restart", "post-restart"))
    args = parser.parse_args()
    if not CREDENTIAL_PATH.is_file():
        raise RuntimeError(f"missing demo credential file; run reset first: {CREDENTIAL_PATH}")
    credentials = json.loads(CREDENTIAL_PATH.read_text(encoding="utf-8"))
    label = args.label
    shots = OUT / "screenshots"
    shots.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {
        "contract_version": "darya_phase3_6_real_browser_journey_v1",
        "evaluation_layer": "REAL_BROWSER_JOURNEY",
        "run_label": label,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "base": BASE,
        "viewport_authority": "1600x1000 primary; 1440x900 secondary",
        "checks": [],
        "browser_errors": [],
        "network_5xx": [],
        "turn_timings_ms": {},
        "screenshots": [],
        "evidence": {},
    }

    def check(name: str, passed: bool, detail: Any = None) -> None:
        report["checks"].append({"name": name, "pass": bool(passed), "detail": detail})

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, args=["--no-sandbox"])
        context = browser.new_context(viewport={"width": 1600, "height": 1000}, locale="zh-CN", timezone_id="Asia/Shanghai")
        page = context.new_page()
        page.on("pageerror", lambda error: report["browser_errors"].append(str(error)))
        page.on("response", lambda response: report["network_5xx"].append({"status": response.status, "url": response.url}) if response.status >= 500 else None)
        page.add_init_script("""
            window.__phase36Streams = [];
            const originalFetch = window.fetch.bind(window);
            window.fetch = async (...args) => {
              const response = await originalFetch(...args);
              const target = String(typeof args[0] === 'string' ? args[0] : args[0]?.url || '');
              if (target.includes('/api/chat/stream')) {
                response.clone().text().then((body) => window.__phase36Streams.push(body)).catch(() => {});
              }
              return response;
            };
        """)

        page.goto(f"{BASE}/login", wait_until="networkidle", timeout=30_000)
        pre_login_thread_keys = page.evaluate("Object.keys(localStorage).filter(k => /tide.*thread|thread.*tide/i.test(k))")
        page.get_by_test_id("auth-phone").fill(credentials["username"])
        page.get_by_test_id("auth-password").fill(credentials["password"])
        page.get_by_test_id("auth-submit").click()
        page.wait_for_timeout(800)
        if "/onboarding" in page.url:
            page.get_by_role("button", name="跳过").click()
            page.wait_for_timeout(800)
        page.goto(f"{BASE}/tide-preview", wait_until="networkidle", timeout=30_000)
        page.get_by_test_id("tide-shell").wait_for(timeout=30_000)

        initial_history = page.evaluate("""async () => {
          const token = localStorage.getItem('token') || localStorage.getItem('auth_token');
          const me = await fetch('/api/auth/me', {headers: {Authorization: `Bearer ${token}`}}).then(r => r.json());
          const userId = me?.data?.user_id;
          const history = await fetch(`/api/chat/history/${userId}`, {headers: {Authorization: `Bearer ${token}`}}).then(r => r.json());
          return {user_id: userId, username: me?.data?.username || null, conversations: history?.data || []};
        }""")
        initial_conversations = initial_history.get("conversations") or []
        first_conversation = initial_conversations[0] if initial_conversations else {}
        check(
            "Fresh authenticated browser hydrates exactly one new empty canonical thread",
            len(initial_conversations) == 1
            and int(first_conversation.get("message_count") or 0) == 0
            and not (first_conversation.get("messages") or []),
            {"count": len(initial_conversations), "message_count": first_conversation.get("message_count")},
        )
        check("Fresh browser context contains no pre-login DARYA thread local state", pre_login_thread_keys == [], pre_login_thread_keys)

        def send(message: str, timing_key: str, timeout: int = 60_000):
            before = page.evaluate("window.__phase36Streams.length")
            started = time.perf_counter()
            page.get_by_test_id("tide-composer-input").fill(message)
            page.get_by_test_id("tide-send").click()
            page.wait_for_function(
                """([expected, previous]) => {
                  const user = document.querySelector('[data-testid="tide-message-user"]');
                  const assistant = document.querySelector('[data-testid="tide-message-assistant"]');
                  return user?.textContent?.includes(expected)
                    && assistant?.getAttribute('data-message-status') === 'complete'
                    && window.__phase36Streams.length > previous;
                }""",
                arg=[message[:20], before], timeout=timeout,
            )
            elapsed = int((time.perf_counter() - started) * 1000)
            report["turn_timings_ms"][timing_key] = elapsed
            raw = page.evaluate("window.__phase36Streams[window.__phase36Streams.length - 1]")
            events = parse_sse(raw)
            answer = page.get_by_test_id("tide-message-assistant").inner_text()
            return events, answer

        physics_messages = [
            ("我想学习碰撞中的动量守恒，理解系统和外力冲量。", "physics_goal_stable"),
            ("我觉得任何碰撞动量都守恒，而且冲量只由力大小决定，作用时间不重要。", "physics_backtrack"),
            ("冲量等于力乘作用时间，也等于动量变化，所以作用时间不能忽略。", "physics_practice"),
            ("两个质量不同的物体受到相同冲量，动量变化相同；但因为质量不同，速度变化不同。", "physics_transfer"),
            ("任何碰撞的动量和机械能都一定守恒。", "physics_review_revision"),
        ]
        physics_cycles: list[dict[str, Any]] = []
        physics_answers: list[str] = []
        physics_thread_id = None
        for message, timing_key in physics_messages:
            events, answer = send(message, timing_key)
            snapshot = (latest(events, "learning_loop") or {}).get("snapshot") or {}
            physics_cycles.append(snapshot)
            physics_answers.append(answer)
            physics_thread_id = ((latest(events, "current_perspective") or {}).get("snapshot") or {}).get("thread_id") or physics_thread_id

        start, back, practice, forward, revision = physics_cycles
        check("Physics golden domain selected", all(item.get("domain_id") == PHYSICS for item in physics_cycles))
        check("Golden route backtracks to impulse prerequisite", back.get("concept_key") == P6 and (back.get("route") or {}).get("after", {}).get("movement") == "backward")
        check("Golden route advances after transfer", (forward.get("route") or {}).get("after", {}).get("movement") == "forward" and (forward.get("route") or {}).get("after", {}).get("next_node") == P7)
        resources = [(item.get("resource_orchestration") or {}).get("resource", {}).get("resource_type") for item in (back, practice, forward)]
        check("Golden journey uses three appropriate resource forms", resources == ["EXPLANATION_CARD", "PRACTICE_TASK", "QUICK_CHECK"], resources)
        check("Practice preserves learner work", (practice.get("resource_orchestration") or {}).get("resource", {}).get("answer_revealed") is False)
        review = (revision.get("roles") or {}).get("review") or {}
        check("Review rejects, revises, then passes", review.get("verdicts") == ["revise", "pass"] and review.get("materially_changed") is True)
        check("Fit report updates with forward evidence", (forward.get("visual_fit_report") or {}).get("change", {}).get("changed") is True and (forward.get("visual_fit_report") or {}).get("route", {}).get("movement") == "forward")
        trace = revision.get("competition_trace") or {}
        check("Reviewer trace is inspectable without private reasoning", {"analysis_result", "generation_candidate", "validation_result", "decision_result", "learner_update"}.issubset(trace) and trace.get("private_chain_of_thought_exposed") is False)
        check("Golden claims pass mapped provenance", (revision.get("claim_validation") or {}).get("all_important_claims_pass") is True)
        check("No inappropriate learning-state LTM write", (revision.get("learner_profile") or {}).get("saved_to_long_term_memory") is False and (revision.get("resource_orchestration") or {}).get("saved_to_long_term_memory") is False)

        def inspect(thread_id: str):
            return page.evaluate("""async (threadId) => {
              const token = localStorage.getItem('token') || localStorage.getItem('auth_token');
              const response = await fetch(`/api/tide/learning-loop/${encodeURIComponent(threadId)}`, {headers: {Authorization: `Bearer ${token}`}});
              return {status: response.status, body: await response.json()};
            }""", thread_id)

        physics_inspection = inspect(physics_thread_id)
        physics_data = (physics_inspection.get("body") or {}).get("data") or {}
        check("Golden state persisted in real backend", physics_inspection.get("status") == 200 and len(physics_data.get("resource_history_all") or []) >= 5)
        check("Reviewer-only evidence remains non-user-visible", (physics_data.get("competition_evidence_view") or {}).get("normal_user_visible") is False)

        def layout_snapshot(width: int, height: int, suffix: str):
            page.set_viewport_size({"width": width, "height": height})
            page.wait_for_timeout(250)
            center = page.get_by_test_id("tide-chat-surface").bounding_box()
            sidecar = page.get_by_test_id("tide-sidecar").bounding_box()
            body_metrics = page.evaluate("({scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth, scrollHeight: document.documentElement.scrollHeight, clientHeight: document.documentElement.clientHeight})")
            target = shots / f"{label}-physics-golden-{suffix}.png"
            page.screenshot(path=str(target), full_page=True)
            report["screenshots"].append(str(target.relative_to(OUT)))
            return {"viewport": [width, height], "center": center, "sidecar": sidecar, "document": body_metrics}

        layout_1600 = layout_snapshot(1600, 1000, "1600x1000")
        layout_1440 = layout_snapshot(1440, 900, "1440x900")
        for name, layout in (("1600x1000", layout_1600), ("1440x900", layout_1440)):
            center, sidecar, document = layout["center"], layout["sidecar"], layout["document"]
            check(f"{name} Center remains readable", bool(center) and center["width"] >= 680, center)
            check(f"{name} Fit Report remains subordinate", bool(center and sidecar) and sidecar["width"] < center["width"] and sidecar["width"] <= 420, sidecar)
            check(f"{name} has no Center/Sidecar overlap", bool(center and sidecar) and center["x"] + center["width"] <= sidecar["x"] + 1, {"center": center, "sidecar": sidecar})
            check(f"{name} has no horizontal clipping", document["scrollWidth"] <= document["clientWidth"], document)

        page.get_by_role("button", name="历史").click()
        page.get_by_test_id("tide-history-drawer").wait_for(timeout=10_000)
        page.get_by_role("button", name="新的对话").click()
        page.get_by_test_id("tide-history-drawer").wait_for(state="detached", timeout=15_000)
        python_messages = [
            ("我在学习 Python 闭包。我觉得内部函数能看到外层 counter，所以直接改就行，不用 nonlocal。", "python_misconception"),
            ("需要 nonlocal，因为 counter += 1 会赋值，counter 会被当作局部名字，读取旧值时还没有初始化。", "python_explanation"),
        ]
        python_cycles: list[dict[str, Any]] = []
        python_thread_id = None
        for message, timing_key in python_messages:
            events, _ = send(message, timing_key)
            python_cycles.append((latest(events, "learning_loop") or {}).get("snapshot") or {})
            python_thread_id = ((latest(events, "current_perspective") or {}).get("snapshot") or {}).get("thread_id") or python_thread_id
        py_a, py_b = python_cycles
        check("Secondary Python journey uses the same generic kernel", py_a.get("domain_id") == PYTHON and py_b.get("domain_id") == PYTHON)
        check("Secondary Python Review remains healthy", ((py_b.get("roles") or {}).get("review") or {}).get("status") == "passed")
        check("Secondary Python resource changes after evidence", (py_a.get("resource_orchestration") or {}).get("resource", {}).get("resource_type") != (py_b.get("resource_orchestration") or {}).get("resource", {}).get("resource_type"))
        python_data = (inspect(python_thread_id).get("body") or {}).get("data") or {}
        check("Physics and Python persisted as separate threads", physics_thread_id != python_thread_id and (physics_data.get("domain") or {}).get("id") == PHYSICS and (python_data.get("domain") or {}).get("id") == PYTHON)
        check("No cross-domain node leakage", all(key.startswith("physics:") for key in (physics_data.get("node_states") or {})) and all(key.startswith("python:") for key in (python_data.get("node_states") or {})))

        visible = page.locator("body").inner_text()
        check("Normal UI remains one DARYA without Agent dashboard or Blackboard claim", not any(term in visible for term in ("Diagnosis Agent", "Expert Agent", "Review Agent", "Blackboard", "93.7%")))
        check("Normal UI does not expose raw learner-state enums", not any(term in visible for term in ("needs_support", "developing", "demonstrated", "mastered")))
        check("No browser page errors", not report["browser_errors"], report["browser_errors"])
        check("No HTTP 5xx responses", not report["network_5xx"], report["network_5xx"])
        report["evidence"] = {
            "authenticated_identity": {
                "user_id": initial_history.get("user_id"),
                "username": initial_history.get("username"),
            },
            "initial_history_count": len(initial_conversations),
            "initial_thread_was_empty": int(first_conversation.get("message_count") or 0) == 0 and not (first_conversation.get("messages") or []),
            "physics_thread_id": physics_thread_id,
            "python_thread_id": python_thread_id,
            "physics_cycles": [compact(item) for item in physics_cycles],
            "python_cycles": [compact(item) for item in python_cycles],
            "persisted_physics": {
                "domain": physics_data.get("domain"),
                "route": physics_data.get("route"),
                "state": physics_data.get("state"),
                "resource_history_all": physics_data.get("resource_history_all"),
                "competition_evidence_view": physics_data.get("competition_evidence_view"),
            },
            "persisted_python": {
                "domain": python_data.get("domain"),
                "route": python_data.get("route"),
                "state": python_data.get("state"),
                "resource_history_all": python_data.get("resource_history_all"),
            },
            "layout": {"1600x1000": layout_1600, "1440x900": layout_1440},
        }
        browser.close()

    report["summary"] = {
        "passed": sum(1 for item in report["checks"] if item["pass"]),
        "total": len(report["checks"]),
        "all_passed": all(item["pass"] for item in report["checks"]),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / f"phase3-6-browser-{label}.json"
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"run_label": label, **report["summary"], "output": str(target)}, ensure_ascii=False, indent=2))
    return 0 if report["summary"]["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
