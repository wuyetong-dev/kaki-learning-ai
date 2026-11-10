"""Real-browser Phase 3.2 multi-node adaptive learning journey.

Uses production registration, Tide UI, chat SSE, Perspective, Long-Term Memory,
database persistence, and the authenticated learning inspection endpoint.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "codex_delivery" / "PHASE_3_2_GENERALIZED_LEARNING_ADAPTIVE_ROUTE" / "evidence"
BASE = "http://127.0.0.1:5174"
OUT.mkdir(parents=True, exist_ok=True)

K2 = "python:local_global_scope"
K4 = "python:closure_reading"
K5 = "python:closure_rebinding_nonlocal"


def parse_sse(raw: str) -> list[dict]:
    events = []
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


def latest(events: list[dict], event_type: str) -> dict | None:
    return next((item for item in reversed(events) if item.get("type") == event_type), None)


def public_cycle(snapshot: dict) -> dict:
    roles = snapshot.get("roles") or {}
    return {
        "concept_key": snapshot.get("concept_key"),
        "cycle": snapshot.get("cycle"),
        "route": snapshot.get("route"),
        "diagnosis": roles.get("diagnosis"),
        "expert": roles.get("expert"),
        "review": roles.get("review"),
        "decision": roles.get("decision"),
        "companion": roles.get("companion"),
        "learner_state": snapshot.get("learner_state"),
        "perspective_input": snapshot.get("perspective_input"),
        "memory_selection": snapshot.get("memory_selection"),
        "capability_use": snapshot.get("capability_use"),
    }


def main() -> int:
    report = {
        "phase": "3.2-generalized-learning-adaptive-route",
        "base": BASE,
        "viewport_authority": "1600x1000 primary; 1440x900 secondary",
        "checks": [],
        "browser_errors": [],
        "network_5xx": [],
        "evidence": {},
        "screenshots": [],
    }
    username = f"phase32_accept_{int(time.time())}"
    password = f"Darya32!{int(time.time())}Aa"

    def check(name: str, passed: bool, detail: str = "") -> None:
        report["checks"].append({"name": name, "pass": bool(passed), "detail": detail})

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, args=["--no-sandbox"])
        context = browser.new_context(viewport={"width": 1600, "height": 1000}, locale="zh-CN", timezone_id="Asia/Shanghai")
        page = context.new_page()
        page.on("pageerror", lambda error: report["browser_errors"].append(str(error)))
        page.on("response", lambda response: report["network_5xx"].append({"status": response.status, "url": response.url}) if response.status >= 500 else None)
        page.add_init_script("""
            window.__phase32Streams = [];
            const originalFetch = window.fetch.bind(window);
            window.fetch = async (...args) => {
              const response = await originalFetch(...args);
              const target = String(typeof args[0] === 'string' ? args[0] : args[0]?.url || '');
              if (target.includes('/api/chat/stream')) {
                response.clone().text().then((body) => window.__phase32Streams.push(body)).catch(() => {});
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

        def send(message: str, timeout: int = 60_000):
            before = page.evaluate("window.__phase32Streams.length")
            page.get_by_test_id("tide-composer-input").fill(message)
            page.get_by_test_id("tide-send").click()
            page.wait_for_function(
                """([expected, previous]) => {
                  const user = document.querySelector('[data-testid="tide-message-user"]');
                  const assistant = document.querySelector('[data-testid="tide-message-assistant"]');
                  return user?.textContent?.includes(expected)
                    && assistant?.getAttribute('data-message-status') === 'complete'
                    && window.__phase32Streams.length > previous;
                }""",
                arg=[message[:24], before], timeout=timeout,
            )
            raw = page.evaluate("window.__phase32Streams[window.__phase32Streams.length - 1]")
            return parse_sse(raw), page.get_by_test_id("tide-message-assistant").inner_text()

        memory_events, memory_answer = send("请记住：我熟悉 Python、FastAPI 和 PostgreSQL，做过后端开发。")
        memory_saved = latest(memory_events, "long_term_memory_saved") or {}
        check("Long-Term Memory was saved on the production path", bool(((memory_saved.get("snapshot") or {}).get("memories") or [])))

        stage_a_message = "我想系统掌握 Python 闭包，重点理解 nonlocal，明天面试会问。"
        stage_a_events, stage_a_answer = send(stage_a_message)
        stage_a = (latest(stage_a_events, "learning_loop") or {}).get("snapshot") or {}
        route_a = (stage_a.get("route") or {}).get("after") or {}
        check("Stage A chose the nonlocal target from the learner goal", route_a.get("next_node") == K5 and route_a.get("movement") == "stay")
        check("Stage A unknown state was not treated as mastery", (stage_a.get("learner_state") or {}).get("after", {}).get("mastery_status") == "unknown")
        check("Stage A used a discriminating question", "return counter" in stage_a_answer and "不能确定" in stage_a_answer)
        check("Relevant memory personalized but did not determine mastery", (stage_a.get("memory_selection") or {}).get("selected") and (stage_a.get("memory_selection") or {}).get("used_for_mastery") is False and "FastAPI" in stage_a_answer)
        shot_a = OUT / "01-stage-a-goal-start-1600x1000.png"
        page.screenshot(path=str(shot_a), full_page=True)
        report["screenshots"].append(shot_a.name)

        stage_b_message = "我觉得函数里面赋值会直接改外层的同名变量；既然能看到 counter，就不用 nonlocal。"
        stage_b_events, stage_b_answer = send(stage_b_message)
        stage_b = (latest(stage_b_events, "learning_loop") or {}).get("snapshot") or {}
        route_b = (stage_b.get("route") or {}).get("after") or {}
        diagnosis_b = (stage_b.get("roles") or {}).get("diagnosis") or {}
        check("Stage B discovered an unexpected prerequisite gap", stage_b.get("concept_key") == K2 and (diagnosis_b.get("prerequisite_discovery") or {}).get("assessed_node") == K5)
        check("Stage B materially backtracked the route", route_b.get("next_node") == K2 and route_b.get("movement") == "backward" and "卡的不是" in stage_b_answer)
        check("Evidence overrode deadline pressure", route_b.get("evidence_overrode_perspective") is True and (stage_b.get("perspective_input") or {}).get("evidence_remained_authoritative") is True)
        shot_b = OUT / "02-stage-b-prerequisite-backtrack-1600x1000.png"
        page.screenshot(path=str(shot_b), full_page=True)
        report["screenshots"].append(shot_b.name)

        stage_c_message = "因为函数体里给 total 赋值而没有 global 时，total 会被当作当前函数的局部名字，不会去改外层同名变量。"
        stage_c_events, stage_c_answer = send(stage_c_message)
        stage_c = (latest(stage_c_events, "learning_loop") or {}).get("snapshot") or {}
        route_c = (stage_c.get("route") or {}).get("after") or {}
        state_c = stage_c.get("learner_state") or {}
        check("Stage C ran the generic five-role kernel on the prerequisite", stage_c.get("concept_key") == K2 and list((stage_c.get("roles") or {}).keys()) == ["diagnosis", "expert", "review", "decision", "companion"])
        check("Stage C observable explanation updated state conservatively", (state_c.get("update") or {}).get("evidence_quality") == "EXPLAINED_RULE" and (state_c.get("after") or {}).get("mastery_status") == "developing" and (state_c.get("update") or {}).get("mastery_complete") is False)
        check("Stage C changed scaffold while staying on the same node", route_c.get("next_node") == K2 and route_c.get("movement") == "stay" and ((stage_c.get("roles") or {}).get("decision") or {}).get("scaffold_level") == "L1" and "提示撤掉一点" in stage_c_answer)
        shot_c = OUT / "03-stage-c-same-route-lower-scaffold-1600x1000.png"
        page.screenshot(path=str(shot_c), full_page=True)
        report["screenshots"].append(shot_c.name)

        stage_d_message = "换成 value = value + 1 也一样：左边赋值让 value 属于当前函数；右边读取时局部值还没建立，所以会报错。"
        stage_d_events, stage_d_answer = send(stage_d_message)
        stage_d = (latest(stage_d_events, "learning_loop") or {}).get("snapshot") or {}
        route_d = (stage_d.get("route") or {}).get("after") or {}
        state_d = stage_d.get("learner_state") or {}
        check("Stage D transfer evidence made the prerequisite usable but not mastered", (state_d.get("after") or {}).get("mastery_status") == "demonstrated" and (state_d.get("update") or {}).get("mastery_complete") is False)
        check("Stage D replanned forward", route_d.get("next_node") == K4 and route_d.get("movement") == "forward" and "向目标推进" in stage_d_answer)
        shot_d = OUT / "04-stage-d-forward-replan-1600x1000.png"
        page.screenshot(path=str(shot_d), full_page=True)
        report["screenshots"].append(shot_d.name)

        stage_e_message = "因为外层函数返回后，闭包仍保存定义时可访问的词法环境，所以内层函数还能读取当时的参数。"
        stage_e_events, stage_e_answer = send(stage_e_message)
        stage_e = (latest(stage_e_events, "learning_loop") or {}).get("snapshot") or {}
        route_e = (stage_e.get("route") or {}).get("after") or {}
        roles_e = stage_e.get("roles") or {}
        check("Stage E used the same kernel on a later distinct node", stage_e.get("concept_key") == K4 and (roles_e.get("diagnosis") or {}).get("contract_version") == "darya_learning_diagnosis_v2")
        check("Stage E competence reduced support without forcing a route change", route_e.get("next_node") == K4 and route_e.get("movement") == "stay" and (roles_e.get("decision") or {}).get("scaffold_level") == "L1")
        check("Stable domain used no Search and no Blackboard", (stage_e.get("capability_use") or {}).get("search_invoked") is False and (stage_e.get("capability_use") or {}).get("blackboard_invoked") is False)
        shot_e = OUT / "05-stage-e-later-node-lower-support-1600x1000.png"
        page.screenshot(path=str(shot_e), full_page=True)
        report["screenshots"].append(shot_e.name)
        page.set_viewport_size({"width": 1440, "height": 900})
        shot_secondary = OUT / "06-stage-e-secondary-1440x900.png"
        page.screenshot(path=str(shot_secondary), full_page=True)
        report["screenshots"].append(shot_secondary.name)

        perspective_event = latest(stage_e_events, "current_perspective") or {}
        thread_id = ((perspective_event.get("snapshot") or {}).get("thread_id"))
        persisted = page.evaluate(
            """async (threadId) => {
              const token = localStorage.getItem('token') || localStorage.getItem('auth_token');
              const response = await fetch(`/api/tide/learning-loop/${encodeURIComponent(threadId)}`, {headers: {Authorization: `Bearer ${token}`}});
              return {status: response.status, body: await response.json()};
            }""", thread_id,
        )
        persisted_data = (persisted.get("body") or {}).get("data") or {}
        graph = persisted_data.get("graph") or {}
        node_states = persisted_data.get("node_states") or {}
        check("Persisted graph exposes seven meaningful nodes and real prerequisites", persisted.get("status") == 200 and len(graph.get("nodes") or []) == 7 and len(graph.get("edges") or []) >= 6)
        check("Persisted node states keep untouched nodes unknown", node_states.get(K2, {}).get("mastery_status") == "demonstrated" and node_states.get("python:mutable_closure_state", {}).get("mastery_status") == "unknown")
        check("Persisted route history proves Plan A to materially different Plan B", len((persisted_data.get("route") or {}).get("history") or []) == 5 and ((persisted_data.get("route") or {}).get("history") or [])[1]["before"]["next_node"] == K5 and ((persisted_data.get("route") or {}).get("history") or [])[1]["after"]["next_node"] == K2)

        visible = page.locator("body").inner_text()
        check("No internal Agent or graph dashboard is exposed", not any(term in visible for term in ("Diagnosis Agent", "Expert Agent", "Node K", "mastery score", "knowledge graph")))
        check("User-facing route explanation remains plain language", "卡的不是" in stage_b_answer and "mastery" not in stage_b_answer.lower())
        report["evidence"] = {
            "memory_save": {"assistant": memory_answer, "saved": memory_saved.get("snapshot")},
            "stage_a": {"assistant": stage_a_answer, **public_cycle(stage_a)},
            "stage_b": {"assistant": stage_b_answer, **public_cycle(stage_b)},
            "stage_c": {"assistant": stage_c_answer, **public_cycle(stage_c)},
            "stage_d": {"assistant": stage_d_answer, **public_cycle(stage_d)},
            "stage_e": {"assistant": stage_e_answer, **public_cycle(stage_e)},
            "persisted_state": persisted_data,
        }
        browser.close()

    check("No browser page errors", not report["browser_errors"], str(report["browser_errors"]))
    check("No HTTP 5xx responses", not report["network_5xx"], str(report["network_5xx"]))
    report["summary"] = {
        "passed": sum(1 for item in report["checks"] if item["pass"]),
        "total": len(report["checks"]),
        "all_passed": all(item["pass"] for item in report["checks"]),
    }
    output = OUT / "phase3-2-adaptive-learning-browser-acceptance.json"
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False))
    print(output)
    return 0 if report["summary"]["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
