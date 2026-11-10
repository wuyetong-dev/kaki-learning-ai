"""Real-browser Phase 3.4 multi-domain learning-kernel journey."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "codex_delivery" / "PHASE_3_4_MULTI_DOMAIN_LEARNING_KERNEL" / "evidence"
BASE = "http://127.0.0.1:5174"
OUT.mkdir(parents=True, exist_ok=True)

PYTHON_DOMAIN = "python_scope_closure_v1"
PHYSICS_DOMAIN = "basic_physics_force_motion_momentum_v1"
P6 = "physics:momentum_impulse"
P7 = "physics:momentum_conservation"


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
        "domain_id": snapshot.get("domain_id"),
        "domain_resolution": snapshot.get("domain_resolution"),
        "concept_key": snapshot.get("concept_key"),
        "cycle": snapshot.get("cycle"),
        "route": snapshot.get("route"),
        "learner_state": snapshot.get("learner_state"),
        "diagnosis": roles.get("diagnosis"),
        "decision": roles.get("decision"),
        "review": roles.get("review"),
        "resource_orchestration": resource,
        "capability_use": snapshot.get("capability_use"),
        "learner_profile": snapshot.get("learner_profile"),
        "visual_fit_report": snapshot.get("visual_fit_report"),
        "claim_validation": snapshot.get("claim_validation"),
        "competition_trace": snapshot.get("competition_trace"),
        "competition_evidence_view": snapshot.get("competition_evidence_view"),
        "privacy_state_boundaries": snapshot.get("privacy_state_boundaries"),
    }


def main() -> int:
    report = {
        "phase": os.getenv("DARYA_ACCEPTANCE_PHASE", "3.4-multi-domain-learning-kernel"),
        "base": BASE,
        "viewport_authority": "1600x1000 primary; 1440x900 secondary",
        "checks": [],
        "browser_errors": [],
        "network_5xx": [],
        "evidence": {},
        "screenshots": [],
    }
    username = f"phase34_accept_{int(time.time())}"
    password = f"Darya34!{int(time.time())}Aa"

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
            window.__phase34Streams = [];
            const originalFetch = window.fetch.bind(window);
            window.fetch = async (...args) => {
              const response = await originalFetch(...args);
              const target = String(typeof args[0] === 'string' ? args[0] : args[0]?.url || '');
              if (target.includes('/api/chat/stream')) {
                response.clone().text().then((body) => window.__phase34Streams.push(body)).catch(() => {});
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
            before = page.evaluate("window.__phase34Streams.length")
            page.get_by_test_id("tide-composer-input").fill(message)
            page.get_by_test_id("tide-send").click()
            page.wait_for_function(
                """([expected, previous]) => {
                  const user = document.querySelector('[data-testid="tide-message-user"]');
                  const assistant = document.querySelector('[data-testid="tide-message-assistant"]');
                  return user?.textContent?.includes(expected)
                    && assistant?.getAttribute('data-message-status') === 'complete'
                    && window.__phase34Streams.length > previous;
                }""",
                arg=[message[:24], before], timeout=timeout,
            )
            raw = page.evaluate("window.__phase34Streams[window.__phase34Streams.length - 1]")
            events = parse_sse(raw)
            answer = page.get_by_test_id("tide-message-assistant").inner_text()
            sidecar = page.get_by_test_id("tide-sidecar-content").inner_text() if page.get_by_test_id("tide-sidecar-content").count() else ""
            return events, answer, sidecar

        def new_thread() -> None:
            page.get_by_role("button", name="历史").click()
            page.get_by_test_id("tide-history-drawer").wait_for(timeout=10_000)
            page.get_by_role("button", name="新的对话").click()
            page.get_by_test_id("tide-history-drawer").wait_for(state="detached", timeout=15_000)

        def inspect(thread_id: str):
            return page.evaluate(
                """async (threadId) => {
                  const token = localStorage.getItem('token') || localStorage.getItem('auth_token');
                  const response = await fetch(`/api/tide/learning-loop/${encodeURIComponent(threadId)}`, {headers: {Authorization: `Bearer ${token}`}});
                  return {status: response.status, body: await response.json()};
                }""", thread_id,
            )

        start_events, start_answer, start_sidecar = send(
            "我想学习碰撞中的动量守恒，理解系统和外力冲量。"
        )
        start = (latest(start_events, "learning_loop") or {}).get("snapshot") or {}
        start_route = (start.get("route") or {}).get("after") or {}
        check("Resolver selected the installed Physics pack", start.get("domain_id") == PHYSICS_DOMAIN and (start.get("domain_resolution") or {}).get("status") == "MATCHED")
        check("Physics starting node is momentum conservation", start.get("concept_key") == P7 and start_route.get("next_node") == P7)
        check("Insufficient first evidence stays on the target", start_route.get("movement") == "stay" and ((start.get("learner_state") or {}).get("update") or {}).get("applied") is False)
        profile_claims = (start.get("learner_profile") or {}).get("claims") or []
        check("Learner profile projection is evidence-backed and bounded", bool(profile_claims) and all({"source", "confidence", "freshness", "status"}.issubset(item) for item in profile_claims) and {item.get("status") for item in profile_claims}.issubset({"OBSERVED", "INFERRED", "CONFIRMED"}))
        shot_start = OUT / "01-physics-start-stay-1600x1000.png"
        page.screenshot(path=str(shot_start), full_page=True)
        report["screenshots"].append(shot_start.name)

        back_events, back_answer, back_sidecar = send(
            "我觉得任何碰撞动量都守恒，而且冲量只由力大小决定，作用时间不重要。"
        )
        back = (latest(back_events, "learning_loop") or {}).get("snapshot") or {}
        back_route = (back.get("route") or {}).get("after") or {}
        back_resource = (back.get("resource_orchestration") or {}).get("resource") or {}
        check("Physics observable misconception triggered prerequisite backtrack", back.get("concept_key") == P6 and back_route.get("movement") == "backward" and back_route.get("blocking_prerequisite") == P6)
        check("Same generic Diagnosis exposed observed/inferred/gap/evidence", {"observed", "inferred", "likely_gap", "alternatives", "confidence", "evidence"}.issubset(set(((back.get("roles") or {}).get("diagnosis") or {}))))
        check("Physics used the generic Explanation Card", back_resource.get("resource_type") == "EXPLANATION_CARD" and set((back_resource.get("structure") or {})) == {"plain_language", "key_distinction", "micro_example", "check_question"})
        trace = back.get("competition_trace") or {}
        check("Competition trace exposes analysis generation validation decision without private reasoning", {"analysis_result", "generation_candidate", "validation_result", "decision_result"}.issubset(trace) and trace.get("private_chain_of_thought_exposed") is False)
        shot_back = OUT / "02-physics-backtrack-explanation-1600x1000.png"
        page.screenshot(path=str(shot_back), full_page=True)
        report["screenshots"].append(shot_back.name)

        practice_events, practice_answer, practice_sidecar = send(
            "冲量等于力乘作用时间，也等于动量变化，所以作用时间不能忽略。"
        )
        practice = (latest(practice_events, "learning_loop") or {}).get("snapshot") or {}
        physics_practice = (practice.get("resource_orchestration") or {}).get("resource") or {}
        check("Physics stayed while evidence was developing", ((practice.get("route") or {}).get("after") or {}).get("movement") == "stay")
        check("Physics used the generic Practice Task contract", physics_practice.get("resource_type") == "PRACTICE_TASK" and set((physics_practice.get("structure") or {})) == {"stem", "learner_action", "hint", "expected_evidence"} and physics_practice.get("answer_revealed") is False)
        check("Live fit report noticed the previous resource and replanned", (practice.get("visual_fit_report") or {}).get("previous_resource") == "EXPLANATION_CARD" and (practice.get("visual_fit_report") or {}).get("resource_type") == "PRACTICE_TASK")
        shot_practice = OUT / "03-physics-practice-1600x1000.png"
        page.screenshot(path=str(shot_practice), full_page=True)
        report["screenshots"].append(shot_practice.name)

        forward_events, forward_answer, forward_sidecar = send(
            "两个质量不同的物体受到相同冲量，动量变化相同；但因为质量不同，速度变化不同。"
        )
        forward = (latest(forward_events, "learning_loop") or {}).get("snapshot") or {}
        forward_route = (forward.get("route") or {}).get("after") or {}
        forward_resource = (forward.get("resource_orchestration") or {}).get("resource") or {}
        check("Physics transfer evidence moved forward", ((forward.get("learner_state") or {}).get("after") or {}).get("mastery_status") == "demonstrated" and forward_route.get("movement") == "forward" and forward_route.get("next_node") == P7)
        check("Physics used a third generic form after transfer", forward_resource.get("resource_type") == "QUICK_CHECK" and set((forward_resource.get("structure") or {})) == {"prompt", "response_format"})
        check("Route, scaffold and resource authorities stayed separate", (forward.get("resource_orchestration") or {}).get("route_authority") == "ADAPTIVE_ROUTE" and (forward.get("resource_orchestration") or {}).get("scaffold_authority") == "L0_L5_SCAFFOLD_POLICY" and (forward.get("resource_orchestration") or {}).get("resource_authority") == "RESOURCE_DECISION_POLICY")
        check("Forward fit report shows the evidence-driven change", (forward.get("visual_fit_report") or {}).get("change", {}).get("changed") is True and (forward.get("visual_fit_report") or {}).get("route", {}).get("movement") == "forward")
        shot_forward = OUT / "04-physics-forward-quick-check-1600x1000.png"
        page.screenshot(path=str(shot_forward), full_page=True)
        report["screenshots"].append(shot_forward.name)

        revision_events, revision_answer, revision_sidecar = send(
            "任何碰撞的动量和机械能都一定守恒。"
        )
        revision = (latest(revision_events, "learning_loop") or {}).get("snapshot") or {}
        review = (revision.get("roles") or {}).get("review") or {}
        check("Generic Review forced a real Physics revision", review.get("verdicts") == ["revise", "pass"] and review.get("materially_changed") is True and review.get("initial_candidate") != review.get("final_candidate"))
        check("Revised Physics resource removed the extra concept", (review.get("final_candidate") or {}).get("secondary_concepts") == [])
        check("Final stable claims passed claim-level domain provenance", (revision.get("claim_validation") or {}).get("all_important_claims_pass") is True and all(item.get("validation_status") == "DOMAIN_VERIFIED" for item in (revision.get("claim_validation") or {}).get("final") or []))
        check("Physics remained textual with no Blackboard claim", (revision.get("capability_use") or {}).get("blackboard_available") is False and (revision.get("capability_use") or {}).get("blackboard_invoked") is False and "Blackboard" not in revision_answer)
        shot_revision = OUT / "05-physics-review-revision-1600x1000.png"
        page.screenshot(path=str(shot_revision), full_page=True)
        report["screenshots"].append(shot_revision.name)

        physics_perspective = latest(revision_events, "current_perspective") or {}
        physics_thread_id = ((physics_perspective.get("snapshot") or {}).get("thread_id"))
        physics_inspection = inspect(physics_thread_id)
        physics_data = (physics_inspection.get("body") or {}).get("data") or {}
        graph = physics_data.get("graph") or {}
        children_count: dict[str, int] = {}
        for edge in graph.get("edges") or []:
            children_count[edge.get("source")] = children_count.get(edge.get("source"), 0) + 1
        check("Physics persistence exposes the installed seven-node branched pack", physics_inspection.get("status") == 200 and (physics_data.get("domain") or {}).get("id") == PHYSICS_DOMAIN and len(graph.get("nodes") or []) == 7 and any(count >= 2 for count in children_count.values()))
        check("Physics evidence and resource history persisted in learner-node state", physics_data.get("resource_history_scope") == "THREAD_NODE_LEARNING_STATE" and physics_data.get("resource_history_saved_to_long_term_memory") is False and {"EXPLANATION_CARD", "PRACTICE_TASK", "QUICK_CHECK"}.issubset({item.get("resource_type") for item in physics_data.get("resource_history_all") or []}))
        check("Authenticated inspection exposes reviewer-only competition evidence", (physics_data.get("competition_evidence_view") or {}).get("audience") == "DEVELOPMENT_ACCEPTANCE_ONLY" and (physics_data.get("competition_evidence_view") or {}).get("normal_user_visible") is False)

        new_thread()
        python_a_events, _, _ = send(
            "我在学习 Python 闭包。我觉得内部函数能看到外层 counter，所以直接改就行，不用 nonlocal。"
        )
        python_b_events, python_answer, python_sidecar = send(
            "需要 nonlocal，因为 counter += 1 会赋值，counter 会被当作局部名字，读取旧值时还没有初始化。"
        )
        python_a = (latest(python_a_events, "learning_loop") or {}).get("snapshot") or {}
        python_b = (latest(python_b_events, "learning_loop") or {}).get("snapshot") or {}
        python_practice = (python_b.get("resource_orchestration") or {}).get("resource") or {}
        check("Accepted Python pack remained healthy", python_a.get("domain_id") == PYTHON_DOMAIN and python_b.get("domain_id") == PYTHON_DOMAIN and ((python_b.get("roles") or {}).get("review") or {}).get("status") == "passed")
        check("Python and Physics Practice share one contract", python_practice.get("contract_version") == physics_practice.get("contract_version") and python_practice.get("resource_type") == physics_practice.get("resource_type") == "PRACTICE_TASK" and set((python_practice.get("structure") or {})) == set((physics_practice.get("structure") or {})))
        check("Same Practice form contains domain-appropriate content", "counter" in str((python_practice.get("structure") or {}).get("stem")) and "冲量" in str((physics_practice.get("structure") or {}).get("stem")) and (python_practice.get("structure") or {}).get("learner_action") != (physics_practice.get("structure") or {}).get("learner_action"))

        page.set_viewport_size({"width": 1440, "height": 900})
        shot_python = OUT / "06-python-practice-regression-1440x900.png"
        page.screenshot(path=str(shot_python), full_page=True)
        report["screenshots"].append(shot_python.name)

        new_thread()
        unsupported_events, unsupported_answer, _ = send(
            "我想系统学习有机化学里的亲核取代反应。"
        )
        unsupported_learning = latest(unsupported_events, "learning_loop")
        check("Unsupported domain fell back to ordinary DARYA interaction", unsupported_learning is None and bool(unsupported_answer.strip()))

        visible = page.locator("body").inner_text()
        check("No internal graph, Agent scores, fake precision, or Blackboard UI was exposed", not any(term in visible for term in ("Diagnosis Agent", "Expert Agent", "knowledge graph", "93.7%", "Blackboard")))

        report["evidence"] = {
            "physics_thread_id": physics_thread_id,
            "physics_start": {"assistant": start_answer, "sidecar": start_sidecar, **compact(start)},
            "physics_backtrack": {"assistant": back_answer, "sidecar": back_sidecar, **compact(back)},
            "physics_practice": {"assistant": practice_answer, "sidecar": practice_sidecar, **compact(practice)},
            "physics_forward": {"assistant": forward_answer, "sidecar": forward_sidecar, **compact(forward)},
            "physics_revision": {"assistant": revision_answer, "sidecar": revision_sidecar, **compact(revision)},
            "persisted_physics": physics_data,
            "python_explanation": compact(python_a),
            "python_practice": {"assistant": python_answer, "sidecar": python_sidecar, **compact(python_b)},
            "unsupported": {"assistant": unsupported_answer, "learning_loop_event": unsupported_learning},
        }
        browser.close()

    check("No browser page errors", not report["browser_errors"], str(report["browser_errors"]))
    check("No HTTP 5xx responses", not report["network_5xx"], str(report["network_5xx"]))
    report["summary"] = {
        "passed": sum(1 for item in report["checks"] if item["pass"]),
        "total": len(report["checks"]),
        "all_passed": all(item["pass"] for item in report["checks"]),
    }
    output = OUT / "phase3-4-multi-domain-browser-acceptance.json"
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False))
    print(output)
    return 0 if report["summary"]["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
