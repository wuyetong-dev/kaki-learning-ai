"""Real-browser acceptance for DARYA Phase 3.1 learning closed loop.

The script uses the production registration, Tide UI, authenticated chat SSE,
Long-Term Memory, Current Perspective, and persisted learning-loop endpoint.
It does not stub providers or route browser traffic.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "codex_delivery" / "PHASE_3_1_LEARNING_MULTI_AGENT_CLOSED_LOOP" / "evidence"
BASE = "http://127.0.0.1:5174"
OUT.mkdir(parents=True, exist_ok=True)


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
        "cycle": snapshot.get("cycle"),
        "kind": snapshot.get("kind"),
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
        "phase": "3.1-learning-multi-agent-closed-loop",
        "base": BASE,
        "viewport_authority": "1600x1000 primary; 1440x900 secondary",
        "checks": [],
        "browser_errors": [],
        "network_5xx": [],
        "evidence": {},
        "screenshots": [],
    }
    username = f"phase31_accept_{int(time.time())}"
    password = f"Darya31!{int(time.time())}Aa"

    def check(name: str, passed: bool, detail: str = "") -> None:
        report["checks"].append({"name": name, "pass": bool(passed), "detail": detail})

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, args=["--no-sandbox"])
        context = browser.new_context(
            viewport={"width": 1600, "height": 1000},
            locale="zh-CN",
            timezone_id="Asia/Shanghai",
        )
        page = context.new_page()
        page.on("pageerror", lambda error: report["browser_errors"].append(str(error)))
        page.on(
            "response",
            lambda response: report["network_5xx"].append({"status": response.status, "url": response.url})
            if response.status >= 500 else None,
        )
        page.add_init_script("""
            window.__phase31Streams = [];
            const originalFetch = window.fetch.bind(window);
            window.fetch = async (...args) => {
              const response = await originalFetch(...args);
              const target = String(typeof args[0] === 'string' ? args[0] : args[0]?.url || '');
              if (target.includes('/api/chat/stream')) {
                response.clone().text().then((body) => window.__phase31Streams.push(body)).catch(() => {});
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
            before = page.evaluate("window.__phase31Streams.length")
            page.get_by_test_id("tide-composer-input").fill(message)
            page.get_by_test_id("tide-send").click()
            page.wait_for_function(
                """([expected, previous]) => {
                  const user = document.querySelector('[data-testid="tide-message-user"]');
                  const assistant = document.querySelector('[data-testid="tide-message-assistant"]');
                  return user?.textContent?.includes(expected)
                    && assistant?.getAttribute('data-message-status') === 'complete'
                    && window.__phase31Streams.length > previous;
                }""",
                arg=[message[:24], before],
                timeout=timeout,
            )
            raw = page.evaluate("window.__phase31Streams[window.__phase31Streams.length - 1]")
            return parse_sse(raw), page.get_by_test_id("tide-message-assistant").inner_text()

        memory_message = "请记住：我熟悉 Python、FastAPI 和 PostgreSQL，做过后端开发。"
        memory_events, memory_answer = send(memory_message)
        memory_saved = latest(memory_events, "long_term_memory_saved") or {}
        check(
            "real browser saved explicit technical Long-Term Memory",
            bool(((memory_saved.get("snapshot") or {}).get("memories") or [])),
        )

        cycle1_message = (
            "我在学习 Python 闭包。我觉得内部函数能看到外层 counter，"
            "所以 counter += 1 会直接改外层，不用 nonlocal。"
        )
        cycle1_events, cycle1_answer = send(cycle1_message)
        cycle1_event = latest(cycle1_events, "learning_loop") or {}
        cycle1 = cycle1_event.get("snapshot") or {}
        roles1 = cycle1.get("roles") or {}
        diagnosis1 = roles1.get("diagnosis") or {}
        expert1 = roles1.get("expert") or {}
        review1 = roles1.get("review") or {}
        decision1 = roles1.get("decision") or {}
        companion1 = roles1.get("companion") or {}
        memory1 = cycle1.get("memory_selection") or {}
        capability1 = cycle1.get("capability_use") or {}
        check("Cycle 1 produced a specific evidence-backed Diagnosis", cycle1.get("cycle") == 1 and diagnosis1.get("confidence", 0) > 0.8 and "可见性" in str(diagnosis1.get("likely_gap")))
        check("Diagnosis materially changed Expert target", expert1.get("consumed_diagnosed_gap") == diagnosis1.get("likely_gap"))
        check("Review forced a real Expert revision", review1.get("verdicts") == ["revise", "pass"] and review1.get("materially_changed") is True and review1.get("initial_candidate") != review1.get("final_candidate"))
        check("Reviewer removed secondary concept and answer giveaway", (review1.get("final_candidate") or {}).get("secondary_concepts") == [] and (review1.get("final_candidate") or {}).get("answer_revealed") is False)
        check("Learning Decision consumed Diagnosis, Review, Perspective and state", decision1.get("consumed", {}).get("diagnosed_gap") == diagnosis1.get("likely_gap") and decision1.get("consumed", {}).get("review_final_verdict") == "pass" and decision1.get("consumed", {}).get("perspective_action") == "ANSWER" and decision1.get("consumed", {}).get("learner_history_cycles") == 0)
        check("Cycle 1 selected L2 and Companion followed it", decision1.get("scaffold_level") == "L2" and companion1.get("follows_scaffold_level") == "L2")
        check("Relevant memory personalized the intervention", bool(memory1.get("selected")) and "FastAPI" in cycle1_answer)
        check("Stable concept caused no unnecessary search", capability1.get("search_invoked") is False and latest(cycle1_events, "tide_evidence") is None)
        check("Unavailable Blackboard was not hallucinated", capability1.get("blackboard_available") is False and capability1.get("blackboard_invoked") is False)
        cycle1_shot = OUT / "01-cycle-1-l2-personalized-1600x1000.png"
        page.screenshot(path=str(cycle1_shot), full_page=True)
        report["screenshots"].append(cycle1_shot.name)

        cycle2_message = (
            "需要 nonlocal。因为在内部函数里给 counter 赋值时，Python 会把它判作局部名字；"
            "右边读取旧值时局部 counter 还没有初始化，所以会报 UnboundLocalError。"
        )
        cycle2_events, cycle2_answer = send(cycle2_message)
        cycle2_event = latest(cycle2_events, "learning_loop") or {}
        cycle2 = cycle2_event.get("snapshot") or {}
        roles2 = cycle2.get("roles") or {}
        decision2 = roles2.get("decision") or {}
        companion2 = roles2.get("companion") or {}
        state2 = cycle2.get("learner_state") or {}
        before2, update2, after2 = state2.get("before") or {}, state2.get("update") or {}, state2.get("after") or {}
        check("Cycle 2 consumed the updated learner history", cycle2.get("cycle") == 2 and decision2.get("consumed", {}).get("learner_history_cycles") == 1 and before2.get("cycle_count") == 1)
        check("Learner state updated only from observable explanation evidence", update2.get("evidence_quality") == "EXPLAINED_RULE" and update2.get("applied") is True and after2.get("mastery_estimate", 0) > before2.get("mastery_estimate", 0))
        check("One explained answer did not mark mastery complete", update2.get("mastery_complete") is False and after2.get("mastery_estimate", 1) < 0.75)
        check("Support decreased after demonstrated improvement", before2.get("support_level") == "L2" and decision2.get("scaffold_level") == "L1" and after2.get("support_level") == "L1")
        check("Second intervention changed appropriately", cycle2_answer != cycle1_answer and "return counter" in cycle2_answer and "把提示撤掉一点" in cycle2_answer)
        check("Cycle 2 Companion followed L1", companion2.get("follows_scaffold_level") == "L1")
        cycle2_shot = OUT / "02-cycle-2-l1-reduced-support-1600x1000.png"
        page.screenshot(path=str(cycle2_shot), full_page=True)
        report["screenshots"].append(cycle2_shot.name)
        page.set_viewport_size({"width": 1440, "height": 900})
        secondary_shot = OUT / "03-cycle-2-l1-secondary-1440x900.png"
        page.screenshot(path=str(secondary_shot), full_page=True)
        report["screenshots"].append(secondary_shot.name)
        page.set_viewport_size({"width": 1600, "height": 1000})

        perspective_event = latest(cycle2_events, "current_perspective") or {}
        thread_id = ((perspective_event.get("snapshot") or {}).get("thread_id"))
        persisted = page.evaluate(
            """async (threadId) => {
              const token = localStorage.getItem('token') || localStorage.getItem('auth_token');
              const response = await fetch(`/api/tide/learning-loop/${encodeURIComponent(threadId)}`, {
                headers: { Authorization: `Bearer ${token}` },
              });
              return { status: response.status, body: await response.json() };
            }""",
            thread_id,
        )
        persisted_data = (persisted.get("body") or {}).get("data") or {}
        check("Persisted learner state is inspectable and thread-scoped", persisted.get("status") == 200 and (persisted_data.get("state") or {}).get("cycle_count") == 2 and len(persisted_data.get("change_history") or []) == 2)

        why_events, why_answer = send("为什么你现在不给我答案？")
        why = (latest(why_events, "learning_loop") or {}).get("snapshot") or {}
        why_state = why.get("learner_state") or {}
        check("Decision explainability is plain and does not expose chain-of-thought", why.get("kind") == "decision_explanation" and "反而会把最后一步替你做掉" in why_answer)
        check("Decision explanation did not mutate learner state", (why_state.get("before") or {}).get("revision") == (why_state.get("after") or {}).get("revision") and (why_state.get("before") or {}).get("cycle_count") == (why_state.get("after") or {}).get("cycle_count"))
        check("Decision explanation caused no search", latest(why_events, "tide_evidence") is None and why.get("search_invoked") is False)

        page.get_by_role("button", name="历史").click()
        page.get_by_role("button", name="新的对话").click()
        page.get_by_test_id("tide-empty-state").wait_for(timeout=30_000)
        low_events, low_answer = send("我在看 Python 闭包，感觉这里有问题但说不清，也没写运行结果。")
        low = (latest(low_events, "learning_loop") or {}).get("snapshot") or {}
        low_roles = low.get("roles") or {}
        low_diagnosis = low_roles.get("diagnosis") or {}
        low_decision = low_roles.get("decision") or {}
        low_update = (low.get("learner_state") or {}).get("update") or {}
        check("Low-confidence Diagnosis did not pretend certainty", low_diagnosis.get("confidence", 1) < 0.55 and "未确定" in str(low_diagnosis.get("likely_gap")) and "不能确定" in low_answer)
        check("Low-confidence case chose a discriminating question", low_decision.get("action") == "ASK" and low_decision.get("scaffold_level") == "L2" and "return counter" in low_answer)
        check("Insufficient evidence did not update mastery", low_update.get("applied") is False and low_update.get("delta") == 0.0)
        low_shot = OUT / "04-low-confidence-discriminating-question-1600x1000.png"
        page.screenshot(path=str(low_shot), full_page=True)
        report["screenshots"].append(low_shot.name)

        visible = page.locator("body").inner_text()
        forbidden_dashboard = ["Diagnosis Agent", "Expert Agent", "Judge Agent", "Decision Agent", "mastery score"]
        check("No internal Agent dashboard is exposed", not any(item in visible for item in forbidden_dashboard))
        check("User-facing language remains one calm DARYA", "DARYA" in visible and "先不装作已经诊断出来" in visible)

        report["evidence"] = {
            "memory_save": {"assistant": memory_answer, "saved": memory_saved.get("snapshot")},
            "cycle_1": {"assistant": cycle1_answer, **public_cycle(cycle1)},
            "cycle_2": {"assistant": cycle2_answer, **public_cycle(cycle2)},
            "decision_explanation": {"assistant": why_answer, **public_cycle(why)},
            "low_confidence": {"assistant": low_answer, **public_cycle(low)},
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
    output = OUT / "phase3-1-learning-browser-acceptance.json"
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False))
    print(output)
    return 0 if report["summary"]["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
