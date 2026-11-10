"""Real-browser Phase 3.3 personalized resource and learner-fit journey."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "codex_delivery" / "PHASE_3_3_PERSONALIZED_RESOURCE_FIT_REPORT" / "evidence"
BASE = "http://127.0.0.1:5174"
OUT.mkdir(parents=True, exist_ok=True)

K2 = "python:local_global_scope"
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


def compact(snapshot: dict) -> dict:
    roles = snapshot.get("roles") or {}
    resource = snapshot.get("resource_orchestration") or {}
    return {
        "concept_key": snapshot.get("concept_key"),
        "cycle": snapshot.get("cycle"),
        "route": snapshot.get("route"),
        "learner_state": snapshot.get("learner_state"),
        "diagnosis": roles.get("diagnosis"),
        "decision": roles.get("decision"),
        "review": roles.get("review"),
        "resource_orchestration": resource,
        "memory_selection": snapshot.get("memory_selection"),
        "capability_use": snapshot.get("capability_use"),
    }


def main() -> int:
    report = {
        "phase": "3.3-personalized-resource-fit-report",
        "base": BASE,
        "viewport_authority": "1600x1000 primary; 1440x900 secondary",
        "checks": [],
        "browser_errors": [],
        "network_5xx": [],
        "evidence": {},
        "screenshots": [],
    }
    username = f"phase33_accept_{int(time.time())}"
    password = f"Darya33!{int(time.time())}Aa"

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
        page.on("response", lambda response: report["network_5xx"].append({"status": response.status, "url": response.url}) if response.status >= 500 else None)
        page.add_init_script("""
            window.__phase33Streams = [];
            const originalFetch = window.fetch.bind(window);
            window.fetch = async (...args) => {
              const response = await originalFetch(...args);
              const target = String(typeof args[0] === 'string' ? args[0] : args[0]?.url || '');
              if (target.includes('/api/chat/stream')) {
                response.clone().text().then((body) => window.__phase33Streams.push(body)).catch(() => {});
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
            before = page.evaluate("window.__phase33Streams.length")
            page.get_by_test_id("tide-composer-input").fill(message)
            page.get_by_test_id("tide-send").click()
            page.wait_for_function(
                """([expected, previous]) => {
                  const user = document.querySelector('[data-testid="tide-message-user"]');
                  const assistant = document.querySelector('[data-testid="tide-message-assistant"]');
                  return user?.textContent?.includes(expected)
                    && assistant?.getAttribute('data-message-status') === 'complete'
                    && window.__phase33Streams.length > previous;
                }""",
                arg=[message[:24], before], timeout=timeout,
            )
            raw = page.evaluate("window.__phase33Streams[window.__phase33Streams.length - 1]")
            events = parse_sse(raw)
            answer = page.get_by_test_id("tide-message-assistant").inner_text()
            sidecar = page.get_by_test_id("tide-sidecar-content").inner_text() if page.get_by_test_id("tide-sidecar-content").count() else ""
            return events, answer, sidecar

        memory_events, _, _ = send("请记住：我熟悉 Python 和 FastAPI 后端开发。")
        memory_saved = latest(memory_events, "long_term_memory_saved") or {}
        check("Confirmed technical context was saved through Long-Term Memory", bool(((memory_saved.get("snapshot") or {}).get("memories") or [])))

        stage_a_events, stage_a_answer, stage_a_sidecar = send(
            "我在学习 Python 闭包。我觉得内部函数能看到外层 counter，所以直接改就行，不用 nonlocal。"
        )
        stage_a = (latest(stage_a_events, "learning_loop") or {}).get("snapshot") or {}
        orchestration_a = stage_a.get("resource_orchestration") or {}
        resource_a = orchestration_a.get("resource") or {}
        check("Stage A selected a real explanation resource", resource_a.get("resource_type") == "EXPLANATION_CARD" and set((resource_a.get("structure") or {})) == {"plain_language", "key_distinction", "micro_example", "check_question"})
        check("Stage A fit rationale is visible and qualitative", "当前卡点" in stage_a_sidecar and "这次选择" in stage_a_sidecar and "下一步变化" in stage_a_sidecar and "%" not in stage_a_sidecar)
        check("Preference changed presentation but not mastery", resource_a.get("presentation_mode") == "code_centered" and "FastAPI" in stage_a_sidecar and (stage_a.get("memory_selection") or {}).get("used_for_mastery") is False)
        check("Stage A explanation remains a small ephemeral payload", ((orchestration_a.get("intent") or {}).get("artifact_boundary") or {}).get("persistence") == "EPHEMERAL_LEARNING_PAYLOAD")
        shot_a = OUT / "01-form-1-explanation-fit-1600x1000.png"
        page.screenshot(path=str(shot_a), full_page=True)
        report["screenshots"].append(shot_a.name)

        stage_b_events, stage_b_answer, stage_b_sidecar = send(
            "需要 nonlocal，因为 counter += 1 会赋值，counter 会被当作局部名字，读取旧值时还没有初始化。"
        )
        stage_b = (latest(stage_b_events, "learning_loop") or {}).get("snapshot") or {}
        orchestration_b = stage_b.get("resource_orchestration") or {}
        resource_b = orchestration_b.get("resource") or {}
        check("Stage B selected a structurally distinct practice task", resource_b.get("resource_type") == "PRACTICE_TASK" and set((resource_b.get("structure") or {})) == {"stem", "learner_action", "hint", "expected_evidence"})
        check("Practice does not leak the answer", resource_b.get("answer_revealed") is False and ((stage_b.get("roles") or {}).get("review") or {}).get("status") == "passed")
        check("Same node changed form while route stayed and scaffold reduced", stage_a.get("concept_key") == stage_b.get("concept_key") == K5 and ((stage_b.get("route") or {}).get("after") or {}).get("movement") == "stay" and ((stage_b.get("roles") or {}).get("decision") or {}).get("scaffold_level") == "L1")
        check("Previous explanation recorded partial effectiveness", (orchestration_b.get("previous_resource_result") or {}).get("effectiveness") == "PARTIAL_PROGRESS")
        shot_b = OUT / "02-form-2-practice-same-node-1600x1000.png"
        page.screenshot(path=str(shot_b), full_page=True)
        report["screenshots"].append(shot_b.name)

        correction_events, correction_answer, correction_sidecar = send(
            "其实定义我也没懂，你说我现在只需要练习的判断不对。"
        )
        correction = (latest(correction_events, "learning_loop") or {}).get("snapshot") or {}
        correction_orchestration = correction.get("resource_orchestration") or {}
        correction_intent = correction_orchestration.get("intent") or {}
        check("User correction changed the current resource decision", ((correction_orchestration.get("resource") or {}).get("resource_type") == "EXPLANATION_CARD" and (correction_intent.get("fit_correction") or {}).get("detected") is True))
        check("Fit correction did not manufacture mastery or Long-Term Memory", ((correction.get("learner_state") or {}).get("update") or {}).get("applied") is False and (correction_intent.get("fit_correction") or {}).get("saved_to_long_term_memory") is False)
        check("Corrected fit explanation updated visibly", "你修正了" in correction_sidecar and "不继续做题" in correction_sidecar)
        shot_correction = OUT / "03-fit-correction-updates-decision-1600x1000.png"
        page.screenshot(path=str(shot_correction), full_page=True)
        report["screenshots"].append(shot_correction.name)

        stage_c_events, stage_c_answer, stage_c_sidecar = send(
            "换成只读 return counter 就不需要 nonlocal，因为没有重新绑定；赋值版本才需要。"
        )
        stage_c = (latest(stage_c_events, "learning_loop") or {}).get("snapshot") or {}
        orchestration_c = stage_c.get("resource_orchestration") or {}
        resource_c = orchestration_c.get("resource") or {}
        check("Stage C selected a third distinct quick-check form", resource_c.get("resource_type") == "QUICK_CHECK" and set((resource_c.get("structure") or {})) == {"prompt", "response_format"})
        check("Transfer evidence dynamically changed the future resource", ((stage_c.get("learner_state") or {}).get("update") or {}).get("evidence_quality") == "TRANSFER_EXPLANATION" and (orchestration_c.get("previous_resource_result") or {}).get("effectiveness") == "EFFECTIVE_TRANSFER")
        main_types = [item.get("resource_type") for item in orchestration_c.get("history") or []]
        check("Three real forms were used on the same node", {"EXPLANATION_CARD", "PRACTICE_TASK", "QUICK_CHECK"}.issubset(set(main_types)) and all(item.get("target_node") == K5 for item in orchestration_c.get("history") or []))
        check("Route, scaffold, and resource remain separate authorities", orchestration_c.get("route_authority") == "ADAPTIVE_ROUTE" and orchestration_c.get("scaffold_authority") == "L0_L5_SCAFFOLD_POLICY" and orchestration_c.get("resource_authority") == "RESOURCE_DECISION_POLICY")
        check("Stable domain used neither Search nor Blackboard", (stage_c.get("capability_use") or {}).get("search_invoked") is False and (stage_c.get("capability_use") or {}).get("blackboard_invoked") is False)
        shot_c = OUT / "04-form-3-quick-check-dynamic-update-1600x1000.png"
        page.screenshot(path=str(shot_c), full_page=True)
        report["screenshots"].append(shot_c.name)

        main_perspective = latest(stage_c_events, "current_perspective") or {}
        main_thread_id = ((main_perspective.get("snapshot") or {}).get("thread_id"))

        page.get_by_role("button", name="历史").click()
        page.get_by_test_id("tide-history-drawer").wait_for(timeout=10_000)
        page.get_by_role("button", name="新的对话").click()
        page.get_by_test_id("tide-history-drawer").wait_for(state="detached", timeout=15_000)

        failure_message = "我在学习 Python 局部作用域。我觉得函数里面赋值会直接修改外层的同名变量。"
        failure_1_events, _, _ = send(failure_message)
        failure_2_events, _, failure_2_sidecar = send(failure_message)
        failure_3_events, failure_3_answer, failure_3_sidecar = send(failure_message)
        failure_1 = (latest(failure_1_events, "learning_loop") or {}).get("snapshot") or {}
        failure_2 = (latest(failure_2_events, "learning_loop") or {}).get("snapshot") or {}
        failure_3 = (latest(failure_3_events, "learning_loop") or {}).get("snapshot") or {}
        failure_types = [
            ((failure_1.get("resource_orchestration") or {}).get("resource") or {}).get("resource_type"),
            ((failure_2.get("resource_orchestration") or {}).get("resource") or {}).get("resource_type"),
            ((failure_3.get("resource_orchestration") or {}).get("resource") or {}).get("resource_type"),
        ]
        check("Repeated misconception produced a worked example with a complete result", failure_types[1] == "WORKED_EXAMPLE" and ((failure_2.get("resource_orchestration") or {}).get("resource") or {}).get("answer_revealed") is True and "完整结果" in failure_2_sidecar)
        check("Ineffective worked example switched strategy to practice", failure_types == ["EXPLANATION_CARD", "WORKED_EXAMPLE", "PRACTICE_TASK"] and (((failure_3.get("resource_orchestration") or {}).get("previous_resource_result") or {}).get("effectiveness") == "INEFFECTIVE_SAME_GAP") and "不再重复例子" in failure_3_sidecar)
        shot_failure = OUT / "05-ineffective-example-switches-to-practice-1600x1000.png"
        page.screenshot(path=str(shot_failure), full_page=True)
        report["screenshots"].append(shot_failure.name)

        failure_perspective = latest(failure_3_events, "current_perspective") or {}
        failure_thread_id = ((failure_perspective.get("snapshot") or {}).get("thread_id"))

        def inspect(thread_id: str):
            return page.evaluate(
                """async (threadId) => {
                  const token = localStorage.getItem('token') || localStorage.getItem('auth_token');
                  const response = await fetch(`/api/tide/learning-loop/${encodeURIComponent(threadId)}`, {headers: {Authorization: `Bearer ${token}`}});
                  return {status: response.status, body: await response.json()};
                }""", thread_id,
            )

        main_persisted = inspect(main_thread_id)
        failure_persisted = inspect(failure_thread_id)
        main_data = (main_persisted.get("body") or {}).get("data") or {}
        failure_data = (failure_persisted.get("body") or {}).get("data") or {}
        check("Resource history persisted only in learning state", main_persisted.get("status") == 200 and main_data.get("resource_history_scope") == "THREAD_NODE_LEARNING_STATE" and main_data.get("resource_history_saved_to_long_term_memory") is False)
        check("Failure strategy switch is inspectable after persistence", failure_persisted.get("status") == 200 and [item.get("resource_type") for item in failure_data.get("resource_history") or []] == failure_types)

        page.set_viewport_size({"width": 1440, "height": 900})
        shot_secondary = OUT / "06-fit-sidecar-secondary-1440x900.png"
        page.screenshot(path=str(shot_secondary), full_page=True)
        report["screenshots"].append(shot_secondary.name)

        visible = page.locator("body").inner_text()
        check("No Agent scores, fake percentages, graph dashboard, or Blackboard UI are exposed", not any(term in visible for term in ("Diagnosis Agent", "Expert Agent", "93.7%", "knowledge graph", "Blackboard")))
        check("Center remains judgment and Sidecar remains the resource", bool(failure_3_answer.strip()) and page.get_by_test_id("tide-sidecar").count() == 1 and "这次选择" in failure_3_sidecar and "本轮材料" in failure_3_sidecar)

        report["evidence"] = {
            "main_thread_id": main_thread_id,
            "failure_thread_id": failure_thread_id,
            "stage_a_explanation": {"assistant": stage_a_answer, "sidecar": stage_a_sidecar, **compact(stage_a)},
            "stage_b_practice": {"assistant": stage_b_answer, "sidecar": stage_b_sidecar, **compact(stage_b)},
            "fit_correction": {"assistant": correction_answer, "sidecar": correction_sidecar, **compact(correction)},
            "stage_c_quick_check": {"assistant": stage_c_answer, "sidecar": stage_c_sidecar, **compact(stage_c)},
            "failure_worked_example": {"sidecar": failure_2_sidecar, **compact(failure_2)},
            "failure_strategy_switch": {"assistant": failure_3_answer, "sidecar": failure_3_sidecar, **compact(failure_3)},
            "persisted_main": main_data,
            "persisted_failure": failure_data,
        }
        browser.close()

    check("No browser page errors", not report["browser_errors"], str(report["browser_errors"]))
    check("No HTTP 5xx responses", not report["network_5xx"], str(report["network_5xx"]))
    report["summary"] = {
        "passed": sum(1 for item in report["checks"] if item["pass"]),
        "total": len(report["checks"]),
        "all_passed": all(item["pass"] for item in report["checks"]),
    }
    output = OUT / "phase3-3-personalized-resource-fit-browser-acceptance.json"
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False))
    print(output)
    return 0 if report["summary"]["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
