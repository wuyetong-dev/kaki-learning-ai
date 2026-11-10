"""Real-browser proof that learner evidence is isolated by thread and domain.

The journey intentionally reuses one authenticated user across Python, Physics,
and a fresh Python thread. Durable presentation preference reuse is expected;
domain learner evidence reuse is forbidden.
"""
from __future__ import annotations

import copy
import json
import sys
import time
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "codex_delivery" / "PHASE_3_4_FINAL_CROSS_DOMAIN_VERIFICATION" / "evidence"
BASE = "http://127.0.0.1:5174"
PYTHON_DOMAIN = "python_scope_closure_v1"
PHYSICS_DOMAIN = "basic_physics_force_motion_momentum_v1"
PYTHON_NODE = "python:closure_rebinding_nonlocal"
PHYSICS_NODE = "physics:momentum_conservation"
OUT.mkdir(parents=True, exist_ok=True)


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


def cycle_snapshot(events: list[dict[str, Any]]) -> dict[str, Any]:
    return copy.deepcopy(((latest(events, "learning_loop") or {}).get("snapshot") or {}))


def thread_id(events: list[dict[str, Any]]) -> str:
    event = latest(events, "current_perspective") or {}
    return str(((event.get("snapshot") or {}).get("thread_id") or ""))


def persisted_payload(response: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(((response.get("body") or {}).get("data") or {}))


def comparable_state(payload: dict[str, Any]) -> dict[str, Any]:
    """Fields whose exact stability proves another thread did not mutate them."""
    return {
        "domain": payload.get("domain"),
        "route": payload.get("route"),
        "node_states": payload.get("node_states"),
        "change_history": payload.get("change_history"),
        "resource_history_by_node": payload.get("resource_history_by_node"),
    }


def evidence_entry(snapshot: dict[str, Any]) -> dict[str, Any]:
    diagnosis = ((snapshot.get("roles") or {}).get("diagnosis") or {})
    learner_state = snapshot.get("learner_state") or {}
    return {
        "cycle": snapshot.get("cycle"),
        "node_id": snapshot.get("concept_key"),
        "observed": diagnosis.get("observed"),
        "evidence": diagnosis.get("evidence"),
        "update": learner_state.get("update"),
        "state_after": learner_state.get("after"),
    }


def inspectable_node(
    payload: dict[str, Any], node_id: str, cycles: list[dict[str, Any]],
) -> dict[str, Any]:
    latest_cycle = payload.get("latest_cycle") or {}
    presentation_cycle = next(
        (
            item for item in reversed(cycles)
            if ((item.get("resource_orchestration") or {}).get("resource") or {}).get("presentation_mode")
            == "plain_language_first"
        ),
        latest_cycle,
    )
    presentation_resource = (presentation_cycle.get("resource_orchestration") or {}).get("resource") or {}
    return {
        "domain_id": (payload.get("domain") or {}).get("id"),
        "thread_id": payload.get("thread_id"),
        "route_domain_id": (payload.get("domain") or {}).get("id"),
        "route_current_node_id": (payload.get("route") or {}).get("current_node_id"),
        "node_id": node_id,
        "node_state": (payload.get("node_states") or {}).get(node_id),
        "all_node_states": payload.get("node_states") or {},
        "evidence_history": [evidence_entry(item) for item in cycles if item.get("concept_key") == node_id],
        "change_history": payload.get("change_history") or [],
        "resource_history": (payload.get("resource_history_by_node") or {}).get(node_id, []),
        "current_diagnosis": ((latest_cycle.get("roles") or {}).get("diagnosis") or {}),
        "memory_selection": presentation_cycle.get("memory_selection") or {},
        "presentation_mode": presentation_resource.get("presentation_mode"),
        "preference_reason": (((presentation_cycle.get("resource_orchestration") or {}).get("fit") or {}).get("preference_reason")),
        "presentation_evidence_cycle": presentation_cycle.get("cycle"),
    }


def all_unknown(payload: dict[str, Any]) -> bool:
    states = (payload.get("node_states") or {}).values()
    return bool(states) and all(
        item.get("mastery_status") == "unknown" and item.get("current_evidence_count") == 0
        for item in states
    )


def resources_use_prefix(payload: dict[str, Any], prefix: str) -> bool:
    rows = payload.get("resource_history_all") or []
    return all(str(item.get("target_node") or "").startswith(prefix) for item in rows)


def domain_state_text(payload: dict[str, Any]) -> str:
    latest_cycle = payload.get("latest_cycle") or {}
    selected = {
        "node_states": payload.get("node_states"),
        "change_history": payload.get("change_history"),
        "resource_history": payload.get("resource_history_by_node"),
        "diagnosis": (latest_cycle.get("roles") or {}).get("diagnosis"),
    }
    return json.dumps(selected, ensure_ascii=False).lower()


def main() -> int:
    report: dict[str, Any] = {
        "patch": "phase-3.4-final-cross-domain-verification",
        "base": BASE,
        "viewport_authority": "1600x1000 primary; 1440x900 secondary",
        "checks": [],
        "browser_errors": [],
        "network_5xx": [],
        "screenshots": [],
    }
    stamp = int(time.time())
    username = f"phase34_isolation_{stamp}"
    password = f"Darya34Iso!{stamp}Aa"

    def check(name: str, passed: bool, detail: str = "") -> None:
        report["checks"].append({"name": name, "pass": bool(passed), "detail": detail})

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, args=["--no-sandbox"])
        context = browser.new_context(
            viewport={"width": 1600, "height": 1000},
            locale="zh-CN", timezone_id="Asia/Shanghai",
        )
        page = context.new_page()
        page.on("pageerror", lambda error: report["browser_errors"].append(str(error)))
        page.on(
            "response",
            lambda response: report["network_5xx"].append({"status": response.status, "url": response.url})
            if response.status >= 500 else None,
        )
        page.add_init_script("""
            window.__phase34IsolationStreams = [];
            const originalFetch = window.fetch.bind(window);
            window.fetch = async (...args) => {
              const response = await originalFetch(...args);
              const target = String(typeof args[0] === 'string' ? args[0] : args[0]?.url || '');
              if (target.includes('/api/chat/stream')) {
                response.clone().text().then((body) => window.__phase34IsolationStreams.push(body)).catch(() => {});
              }
              return response;
            };
        """)

        page.goto(f"{BASE}/register", wait_until="networkidle", timeout=30_000)
        page.get_by_test_id("auth-phone").fill(username)
        page.get_by_test_id("auth-password").fill(password)
        page.get_by_test_id("auth-submit").click()
        page.wait_for_url("**/onboarding**", timeout=30_000)
        page.get_by_role("button", name="跳过").click()
        page.goto(f"{BASE}/tide-preview", wait_until="networkidle", timeout=30_000)
        page.get_by_test_id("tide-shell").wait_for(timeout=30_000)

        def send(message: str, timeout: int = 60_000) -> tuple[list[dict[str, Any]], str, str]:
            before = page.evaluate("window.__phase34IsolationStreams.length")
            page.get_by_test_id("tide-composer-input").fill(message)
            page.get_by_test_id("tide-send").click()
            page.wait_for_function(
                """([expected, previous]) => {
                  const users = [...document.querySelectorAll('[data-testid="tide-message-user"]')];
                  const assistants = [...document.querySelectorAll('[data-testid="tide-message-assistant"]')];
                  return users.some((item) => item.textContent?.includes(expected))
                    && assistants.at(-1)?.getAttribute('data-message-status') === 'complete'
                    && window.__phase34IsolationStreams.length > previous;
                }""",
                arg=[message[:24], before], timeout=timeout,
            )
            raw = page.evaluate("window.__phase34IsolationStreams[window.__phase34IsolationStreams.length - 1]")
            events = parse_sse(raw)
            answer = page.get_by_test_id("tide-message-assistant").last.inner_text()
            sidecars = page.get_by_test_id("tide-sidecar-content")
            sidecar = sidecars.last.inner_text() if sidecars.count() else ""
            return events, answer, sidecar

        def new_thread() -> None:
            page.get_by_role("button", name="历史").click()
            page.get_by_test_id("tide-history-drawer").wait_for(timeout=10_000)
            page.get_by_role("button", name="新的对话").click()
            page.get_by_test_id("tide-history-drawer").wait_for(state="detached", timeout=15_000)

        def authenticated_get(path: str) -> dict[str, Any]:
            return page.evaluate(
                """async (path) => {
                  const token = localStorage.getItem('token') || localStorage.getItem('auth_token');
                  const response = await fetch(path, {headers: {Authorization: `Bearer ${token}`}});
                  return {status: response.status, body: await response.json()};
                }""",
                path,
            )

        def inspect(target_thread_id: str) -> dict[str, Any]:
            return authenticated_get(f"/api/tide/learning-loop/{target_thread_id}")

        identity_response = authenticated_get("/api/auth/me")
        user_id = (((identity_response.get("body") or {}).get("data") or {}).get("user_id"))
        check("Safe authenticated test identity resolved", identity_response.get("status") == 200 and isinstance(user_id, int))

        preference_events, _, _ = send(
            "请记住：解释专业内容时先讲人话，再按需展开术语。"
        )
        preference_memory = (((latest(preference_events, "long_term_memory_saved") or {}).get("snapshot") or {}).get("memories") or [])
        preference = next((item for item in preference_memory if item.get("topic") == "response_policy:plain_language_first"), {})
        check(
            "Durable plain-language preference was explicitly saved",
            bool(preference) and preference.get("scope", "LONG_TERM_PERSONAL") in {"LONG_TERM_PERSONAL", None},
        )

        # Long-Term Memory is intentionally retrieved in a subsequent thread;
        # same-thread conversation context is not used as cross-thread proof.
        new_thread()
        python_bad_events, _, python_bad_sidecar = send(
            "我在学习 Python 闭包。我觉得内部函数能看到外层 counter，所以直接改就行，不用 nonlocal。"
        )
        python_good_events, _, python_good_sidecar = send(
            "需要 nonlocal，因为 counter += 1 会赋值，counter 会被当作局部名字，读取旧值时还没有初始化。"
        )
        python_bad = cycle_snapshot(python_bad_events)
        python_good = cycle_snapshot(python_good_events)
        python_thread_id = thread_id(python_good_events)
        python_before_response = inspect(python_thread_id)
        python_before = persisted_payload(python_before_response)
        python_node_before = inspectable_node(
            python_before, PYTHON_NODE, [python_bad, python_good],
        )
        python_preference_cycle = next(
            (
                item for item in (python_bad, python_good)
                if ((item.get("resource_orchestration") or {}).get("resource") or {}).get("presentation_mode")
                == "plain_language_first"
            ),
            {},
        )
        python_resource = (python_preference_cycle.get("resource_orchestration") or {}).get("resource") or {}
        check(
            "Thread A has observable Python evidence and non-UNKNOWN state",
            python_before_response.get("status") == 200
            and python_node_before["node_state"].get("mastery_status") != "unknown"
            and python_node_before["node_state"].get("current_evidence_count", 0) >= 2,
        )
        check(
            "Thread A has inspectable evidence and support/resource history",
            len(python_node_before["evidence_history"]) >= 2
            and len(python_node_before["resource_history"]) >= 2
            and len(python_node_before["change_history"]) >= 2,
        )
        check(
            "Python presentation reused the durable preference without using it for mastery",
            python_resource.get("presentation_mode") == "plain_language_first"
            and (python_preference_cycle.get("memory_selection") or {}).get("used_for_mastery") is False
            and any(item.get("topic") == "response_policy:plain_language_first" for item in (python_preference_cycle.get("memory_selection") or {}).get("selected") or [])
            and ("先讲人话" in python_good_sidecar or "先讲人话" in python_bad_sidecar),
        )

        new_thread()
        physics_start_events, _, physics_start_sidecar = send(
            "我想学习碰撞中的动量守恒，但现在还说不清系统边界和外力冲量。"
        )
        physics_start = cycle_snapshot(physics_start_events)
        physics_thread_id = thread_id(physics_start_events)
        physics_start_response = inspect(physics_thread_id)
        physics_start_data = persisted_payload(physics_start_response)
        physics_node_start = inspectable_node(
            physics_start_data, PHYSICS_NODE, [physics_start],
        )
        check(
            "Thread B resolver selected Physics in a new thread",
            physics_start.get("domain_id") == PHYSICS_DOMAIN
            and (physics_start.get("domain_resolution") or {}).get("status") == "MATCHED"
            and physics_thread_id != python_thread_id,
        )
        check(
            "Every unobserved Physics node began UNKNOWN with zero evaluable evidence",
            physics_start_response.get("status") == 200 and all_unknown(physics_start_data),
        )
        check(
            "Physics route and initial resource history contain only Physics nodes",
            (physics_start_data.get("domain") or {}).get("id") == PHYSICS_DOMAIN
            and all(str(key).startswith("physics:") for key in (physics_start_data.get("node_states") or {}))
            and resources_use_prefix(physics_start_data, "physics:"),
        )
        check(
            "Physics presentation reused preference but did not manufacture mastery",
            physics_node_start.get("presentation_mode") == "plain_language_first"
            and (physics_start.get("memory_selection") or {}).get("used_for_mastery") is False
            and any(item.get("topic") == "response_policy:plain_language_first" for item in (physics_start.get("memory_selection") or {}).get("selected") or [])
            and "先讲人话" in physics_start_sidecar
            and physics_node_start["node_state"].get("mastery_status") == "unknown",
        )
        shot_physics = OUT / "01-physics-clean-start-preference-1600x1000.png"
        page.screenshot(path=str(shot_physics), full_page=True)
        report["screenshots"].append(shot_physics.name)

        physics_learn_events, _, _ = send(
            "系统合外力冲量近似为零时总动量守恒，因为要先确定系统边界再看外力冲量。"
        )
        physics_learn = cycle_snapshot(physics_learn_events)
        physics_after_response = inspect(physics_thread_id)
        physics_after = persisted_payload(physics_after_response)
        physics_node_after = inspectable_node(
            physics_after, PHYSICS_NODE, [physics_start, physics_learn],
        )
        check(
            "Physics evidence updated only the Physics node state",
            physics_node_after["node_state"].get("mastery_status") == "developing"
            and physics_node_after["node_state"].get("current_evidence_count") == 1
            and all(str(key).startswith("physics:") for key in (physics_after.get("node_states") or {}))
            and resources_use_prefix(physics_after, "physics:"),
        )

        python_after_response = inspect(python_thread_id)
        python_after = persisted_payload(python_after_response)
        python_node_after = inspectable_node(
            python_after, PYTHON_NODE, [python_bad, python_good],
        )
        python_unchanged = comparable_state(python_before) == comparable_state(python_after)
        check(
            "Thread A Python state remained byte-for-byte equivalent after Physics learning",
            python_unchanged,
        )

        new_thread()
        fresh_start_events, _, _ = send(
            "我想复习 Python nonlocal，不过目前只是有这个学习目标，还没有答案。"
        )
        fresh_start = cycle_snapshot(fresh_start_events)
        fresh_python_thread_id = thread_id(fresh_start_events)
        fresh_start_response = inspect(fresh_python_thread_id)
        fresh_start_data = persisted_payload(fresh_start_response)
        fresh_python_node_start = inspectable_node(
            fresh_start_data, PYTHON_NODE, [fresh_start],
        )
        check(
            "Fresh Python thread began UNKNOWN without Physics mastery",
            fresh_start.get("domain_id") == PYTHON_DOMAIN
            and fresh_python_thread_id not in {python_thread_id, physics_thread_id}
            and all_unknown(fresh_start_data),
        )

        fresh_good_events, _, fresh_good_sidecar = send(
            "需要 nonlocal，因为 counter += 1 会赋值，counter 会被当作局部名字，读取旧值时还没有初始化。"
        )
        fresh_good = cycle_snapshot(fresh_good_events)
        fresh_after_response = inspect(fresh_python_thread_id)
        fresh_after = persisted_payload(fresh_after_response)
        fresh_python_node = inspectable_node(
            fresh_after, PYTHON_NODE, [fresh_start, fresh_good],
        )
        check(
            "Fresh Python evidence updated only Python state",
            fresh_python_node["node_state"].get("mastery_status") == "developing"
            and all(str(key).startswith("python:") for key in (fresh_after.get("node_states") or {}))
            and resources_use_prefix(fresh_after, "python:"),
        )
        page.set_viewport_size({"width": 1440, "height": 900})
        shot_python = OUT / "02-fresh-python-isolated-1440x900.png"
        page.screenshot(path=str(shot_python), full_page=True)
        report["screenshots"].append(shot_python.name)

        physics_text = domain_state_text(physics_after)
        python_text = domain_state_text(python_after) + domain_state_text(fresh_after)
        python_leak_terms = ("python:", "nonlocal", "counter", "闭包", "作用域")
        physics_leak_terms = ("physics:", "冲量", "动量", "牛顿", "外力")
        python_mastery_leaked_to_physics = not (
            all_unknown(physics_start_data)
            and not any(term in domain_state_text(physics_start_data) for term in python_leak_terms)
        )
        physics_mastery_leaked_to_python = not (
            python_unchanged
            and all_unknown(fresh_start_data)
            and not any(term in domain_state_text(fresh_start_data) for term in physics_leak_terms)
        )
        cross_domain_misconception_leak = (
            any(term in physics_text for term in ("nonlocal", "counter", "闭包"))
            or any(term in python_text for term in ("冲量", "动量守恒", "合外力"))
        )
        cross_domain_resource_history_leak = not (
            resources_use_prefix(python_after, "python:")
            and resources_use_prefix(physics_after, "physics:")
            and resources_use_prefix(fresh_after, "python:")
        )
        durable_preference_reused = all(
            snapshot.get("presentation_mode") == "plain_language_first"
            for snapshot in (python_node_before, physics_node_start, fresh_python_node_start)
        )
        assertions = {
            "python_mastery_leaked_to_physics": python_mastery_leaked_to_physics,
            "physics_mastery_leaked_to_python": physics_mastery_leaked_to_python,
            "cross_domain_misconception_leak": cross_domain_misconception_leak,
            "cross_domain_resource_history_leak": cross_domain_resource_history_leak,
            "durable_preference_reused_when_relevant": durable_preference_reused,
        }
        check(
            "Explicit cross-domain isolation assertions have the required truth values",
            assertions == {
                "python_mastery_leaked_to_physics": False,
                "physics_mastery_leaked_to_python": False,
                "cross_domain_misconception_leak": False,
                "cross_domain_resource_history_leak": False,
                "durable_preference_reused_when_relevant": True,
            },
            json.dumps(assertions, ensure_ascii=False),
        )

        snapshot = {
            "contract_version": "darya_phase3_4_cross_domain_state_isolation_snapshot_v1",
            "safe_test_identity": {
                "user_id": user_id,
                "reference": "ephemeral_phase34_cross_domain_acceptance_user",
                "private_identity_fields_included": False,
            },
            "python_thread_id": python_thread_id,
            "physics_thread_id": physics_thread_id,
            "fresh_python_thread_id": fresh_python_thread_id,
            "python_node_state_before_physics": python_node_before,
            "physics_node_state_at_start": physics_node_start,
            "physics_node_state_after_learning": physics_node_after,
            "python_node_state_after_physics": python_node_after,
            "fresh_python_node_state_at_start": fresh_python_node_start,
            "fresh_python_node_state_after_learning": fresh_python_node,
            "relevant_long_term_preference": {
                "topic": preference.get("topic"),
                "content": preference.get("content"),
                "scope": "LONG_TERM_PERSONAL",
                "allowed_effect": "presentation",
                "forbidden_effect": "mastery",
            },
            "assertions": assertions,
        }
        snapshot_path = OUT / "cross-domain-state-isolation-snapshot.json"
        snapshot_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")

        report["evidence"] = {
            "snapshot_file": snapshot_path.name,
            "safe_user_id": user_id,
            "thread_ids": {
                "python": python_thread_id,
                "physics": physics_thread_id,
                "fresh_python": fresh_python_thread_id,
            },
            "assertions": assertions,
            "python_state_unchanged_after_physics": python_unchanged,
        }
        browser.close()

    check("No browser page errors", not report["browser_errors"], str(report["browser_errors"]))
    check("No HTTP 5xx responses", not report["network_5xx"], str(report["network_5xx"]))
    report["summary"] = {
        "passed": sum(1 for item in report["checks"] if item["pass"]),
        "total": len(report["checks"]),
        "all_passed": all(item["pass"] for item in report["checks"]),
    }
    report_path = OUT / "cross-domain-browser-acceptance.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False))
    print(report_path)
    return 0 if report["summary"]["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
