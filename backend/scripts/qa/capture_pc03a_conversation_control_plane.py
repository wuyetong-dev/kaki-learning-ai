from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from playwright.sync_api import Page, expect, sync_playwright


ROOT = Path(__file__).resolve().parents[3]
CREDS = json.loads((ROOT / ".runtime" / "phase3-6-demo-credentials.json").read_text(encoding="utf-8"))
EVIDENCE = ROOT / "docs" / "product-completion-03a" / "evidence"
SHOTS = ROOT / "output" / "playwright" / "pc03a"
EVIDENCE.mkdir(parents=True, exist_ok=True)
SHOTS.mkdir(parents=True, exist_ok=True)
BASE = "http://127.0.0.1:5174"
WEAK_THREAD = "pc02d-a-runtime"
STRONG_THREAD = "pc02d-b-runtime"


def history(page: Page, thread_id: str) -> list[dict[str, Any]]:
    return page.evaluate(
        """async threadId => {
          const token = sessionStorage.getItem('ai_workspace_test_token')
            || localStorage.getItem('auth_token') || localStorage.getItem('ml_auth_token');
          const userId = sessionStorage.getItem('ai_workspace_test_user_id')
            || localStorage.getItem('user_id');
          const response = await fetch(`/api/chat/history/${encodeURIComponent(userId)}?thread_id=${encodeURIComponent(threadId)}`, {
            headers: { Authorization: `Bearer ${token}` }
          });
          const body = await response.json();
          return body.data?.[0]?.messages || [];
        }""",
        thread_id,
    )


def current_action(page: Page, thread_id: str) -> dict[str, Any]:
    rows = history(page, thread_id)
    for row in reversed(rows):
        if row.get("role") == "assistant" and isinstance(row.get("conversation_action"), dict):
            return row["conversation_action"]
    return {}


def switch_thread(page: Page, thread_id: str) -> None:
    page.evaluate("threadId => sessionStorage.setItem('ai_workspace_test_thread_id', threadId)", thread_id)
    page.goto(f"{BASE}/ai-learning", wait_until="domcontentloaded", timeout=30_000)
    page.locator("#input").wait_for(state="visible", timeout=20_000)
    page.wait_for_timeout(700)


def send_action(page: Page, text: str, expected_kind: str, thread_id: str) -> dict[str, Any]:
    before = page.locator(".conversation-action-wrap").count()
    page.locator("#input").fill(text)
    page.locator("#send").click()
    page.wait_for_function(
        "before => document.querySelectorAll('.conversation-action-wrap').length > before",
        arg=before,
        timeout=45_000,
    )
    card = page.locator(".inline-artifact-entry").last
    expect(card).to_have_attribute("data-status", "ready", timeout=45_000)
    expect(card.locator(".inline-artifact-primary")).to_be_enabled(timeout=10_000)
    action = current_action(page, thread_id)
    assert action.get("kind") == expected_kind, (text, action)
    assert action.get("status") == "ready", action
    assert action.get("artifact", {}).get("status") == "ready", action
    return action


def send_chat(page: Page, text: str) -> str:
    before_assistant = page.locator(".msg.assistant").count()
    before_actions = page.locator(".conversation-action-wrap").count()
    page.locator("#input").fill(text)
    page.locator("#send").click()
    page.wait_for_function(
        "before => document.querySelectorAll('.msg.assistant').length > before",
        arg=before_assistant,
        timeout=120_000,
    )
    expect(page.locator("#send")).to_be_enabled(timeout=120_000)
    assert page.locator(".conversation-action-wrap").count() == before_actions
    return page.locator(".msg.assistant .message-bubble").last.inner_text().strip()


def viewport_metrics(page: Page) -> dict[str, Any]:
    return page.evaluate(
        """() => {
          const root = document.documentElement;
          const workspace = document.getElementById('workspaceApp');
          const primary = [...document.querySelectorAll('.inline-artifact-primary:not(:disabled)')].at(-1);
          const rect = primary?.getBoundingClientRect();
          return {
            document: { scrollWidth: root.scrollWidth, clientWidth: root.clientWidth, scrollHeight: root.scrollHeight, clientHeight: root.clientHeight },
            workspace: workspace ? { scrollWidth: workspace.scrollWidth, clientWidth: workspace.clientWidth, scrollHeight: workspace.scrollHeight, clientHeight: workspace.clientHeight } : null,
            primary_in_view: !rect || (rect.left >= 0 && rect.right <= innerWidth && rect.top >= 0 && rect.bottom <= innerHeight),
          };
        }"""
    )


def screenshot(page: Page, name: str, report: dict[str, Any]) -> None:
    target = SHOTS / f"{name}.jpg"
    page.screenshot(path=str(target), type="jpeg", quality=82, full_page=False)
    report["screenshots"].append(str(target.relative_to(ROOT)).replace("\\", "/"))
    report["layouts"][name] = viewport_metrics(page)
    body = page.locator("body").inner_text()
    markers = (
        "artifact_id", "version_id", "python:closure_rebinding_nonlocal", "support_level",
        "GraphResourcePlan", "DecisionRecord", "judge_contract_private", "correct_index",
        "[GENERATE_", "debugInfo",
    )
    report["visible_internal_markers"].extend(marker for marker in markers if marker in body)


def main() -> None:
    report: dict[str, Any] = {
        "real_login": False,
        "console_errors": [],
        "page_errors": [],
        "network_5xx": [],
        "chat_requests": [],
        "screenshots": [],
        "layouts": {},
        "visible_internal_markers": [],
        "journeys": {},
        "materials": {},
    }
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1600, "height": 1000}, locale="zh-CN")
        page = context.new_page()
        page.on("pageerror", lambda error: report["page_errors"].append(str(error)))
        page.on("console", lambda message: report["console_errors"].append(message.text) if message.type == "error" else None)

        def observe_response(response):
            if response.status >= 500:
                report["network_5xx"].append({"status": response.status, "url": response.url})
            if "/api/chat/" in response.url and response.request.method == "POST":
                report["chat_requests"].append({"status": response.status, "url": response.url.split("?")[0]})

        page.on("response", observe_response)
        page.goto(f"{BASE}/login", wait_until="domcontentloaded", timeout=30_000)
        page.get_by_test_id("auth-phone").fill(CREDS["username"])
        page.get_by_test_id("auth-password").fill(CREDS["password"])
        page.get_by_test_id("auth-submit").click()
        page.wait_for_url("**/ai-learning", timeout=20_000)
        page.locator("#input").wait_for(state="visible", timeout=20_000)
        report["real_login"] = True

        # Ordinary chat and explicit user-space stay on the normal turn path.
        old_thread = page.evaluate("sessionStorage.getItem('ai_workspace_test_thread_id')")
        page.locator("#newChat").click()
        page.wait_for_function(
            "oldThread => sessionStorage.getItem('ai_workspace_test_thread_id') && sessionStorage.getItem('ai_workspace_test_thread_id') !== oldThread",
            arg=old_thread,
            timeout=15_000,
        )
        normal_thread = page.evaluate("sessionStorage.getItem('ai_workspace_test_thread_id')")
        ordinary = send_chat(page, "nonlocal 到底是什么意思？")
        user_space = send_chat(page, "先别继续提示，让我自己想一想。")
        report["journeys"]["ordinary_chat"] = {"thread": normal_thread, "response_present": bool(ordinary), "inline_action": False}
        report["journeys"]["user_space"] = {"response_present": bool(user_space), "inline_action": False}

        # Learner A: same node, higher support need.
        switch_thread(page, WEAK_THREAD)
        assessment = send_action(page, "练一下", "ASSESSMENT", WEAK_THREAD)
        page.locator(".turn-collaboration-trace summary").last.click()
        screenshot(page, "learner-a-assessment-trace-1600x1000", report)
        page.locator("#input").fill("这段草稿应在返回后保留")
        page.locator(".inline-artifact-primary").last.click()
        page.get_by_test_id("artifact-shell").wait_for(timeout=20_000)
        screenshot(page, "learner-a-assessment-open-1600x1000", report)
        page.get_by_role("button", name="返回聊天").click()
        page.get_by_test_id("artifact-shell").wait_for(state="detached", timeout=10_000)
        assert page.locator("#input").input_value() == "这段草稿应在返回后保留"

        handout = send_action(page, "给我整理一下这个，别从头讲。", "HANDOUT", WEAK_THREAD)
        guide = send_action(page, "我想动手试一下", "PRACTICAL_GUIDE", WEAK_THREAD)
        report["journeys"]["learner_a"] = {
            "support_case": "higher_support_need",
            "generic_practice_kind": assessment["kind"],
            "handout_ready": handout["status"] == "ready",
            "guide_ready": guide["status"] == "ready",
            "trace_labels": [step["label"] for step in guide.get("trace", [])],
        }

        # Refresh must restore the exact persisted action without synthetic turns.
        before_refresh = len(history(page, WEAK_THREAD))
        page.reload(wait_until="domcontentloaded", timeout=30_000)
        page.locator("#input").wait_for(state="visible", timeout=20_000)
        expect(page.locator(".inline-artifact-entry").last).to_have_attribute("data-status", "ready", timeout=20_000)
        after_refresh = len(history(page, WEAK_THREAD))
        report["journeys"]["refresh_recovery"] = {
            "message_count_before": before_refresh,
            "message_count_after": after_refresh,
            "no_duplicate_turn": before_refresh == after_refresh,
            "ready_restored": True,
        }

        # Learner B: same node, stronger evidence, generic practice selects reviewed Code Lab.
        page.set_viewport_size({"width": 1440, "height": 900})
        switch_thread(page, STRONG_THREAD)
        code = send_action(page, "练一下", "CODE_LAB", STRONG_THREAD)
        page.locator(".turn-collaboration-trace summary").last.click()
        screenshot(page, "learner-b-code-lab-trace-1440x900", report)
        report["journeys"]["learner_b"] = {
            "support_case": "stronger_evidence",
            "generic_practice_kind": code["kind"],
            "ready": code["status"] == "ready",
            "trace_labels": [step["label"] for step in code.get("trace", [])],
        }
        report["journeys"]["ab_difference"] = assessment["kind"] != code["kind"]

        # Quiet My Materials surface: real canonical read model, category/search/open/return.
        switch_thread(page, WEAK_THREAD)
        page.locator("#input").fill("资料返回后也要保留草稿")
        page.locator("#myMaterialsOpen").click()
        expect(page.locator("#myMaterialsSurface")).to_be_visible(timeout=10_000)
        for category in ("handout", "guide", "assessment", "code"):
            page.locator(f'#myMaterialsFilters [data-category="{category}"]').click()
            page.wait_for_function(
                "() => document.getElementById('myMaterialsStatus').textContent.includes('共') || document.getElementById('myMaterialsStatus').textContent.includes('没有')",
                timeout=15_000,
            )
            report["materials"][category] = page.locator(".my-material-row").count()
        page.locator('#myMaterialsFilters [data-category="handout"]').click()
        page.wait_for_timeout(500)
        page.locator("#myMaterialsSearch").fill("nonlocal")
        page.wait_for_timeout(250)
        report["materials"]["search_results"] = page.locator(".my-material-row").count()
        page.locator("#myMaterialsSearch").fill("")
        screenshot(page, "my-materials-handouts-1440x900", report)
        page.locator(".my-material-row").first.click()
        page.get_by_test_id("artifact-shell").wait_for(timeout=20_000)
        screenshot(page, "my-materials-artifact-open-1440x900", report)
        page.get_by_role("button", name="返回聊天").click()
        page.get_by_test_id("artifact-shell").wait_for(state="detached", timeout=10_000)
        assert page.locator("#myMaterialsSurface").is_visible()
        page.locator("#myMaterialsClose").click()
        expect(page.locator("#myMaterialsSurface")).to_be_hidden(timeout=5_000)
        assert page.locator("#input").input_value() == "资料返回后也要保留草稿"
        screenshot(page, "conversation-restored-1440x900", report)

        browser.close()

    report["visible_internal_markers"] = sorted(set(report["visible_internal_markers"]))
    report["no_horizontal_overflow"] = all(
        entry["document"]["scrollWidth"] <= entry["document"]["clientWidth"]
        and (not entry["workspace"] or entry["workspace"]["scrollWidth"] <= entry["workspace"]["clientWidth"])
        for entry in report["layouts"].values()
    )
    (EVIDENCE / "browser_gate.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8",
    )
    print(json.dumps({
        "real_login": report["real_login"],
        "console_errors": len(report["console_errors"]),
        "page_errors": len(report["page_errors"]),
        "network_5xx": len(report["network_5xx"]),
        "screenshots": len(report["screenshots"]),
        "ab_difference": report["journeys"].get("ab_difference"),
        "refresh_recovery": report["journeys"].get("refresh_recovery", {}).get("no_duplicate_turn"),
        "materials": report["materials"],
        "no_horizontal_overflow": report["no_horizontal_overflow"],
        "visible_internal_markers": report["visible_internal_markers"],
    }, ensure_ascii=False))


def verify_artifact_header_only() -> None:
    receipt: dict[str, Any] = {"real_login": False, "title": "", "title_clipped": True, "screenshot": ""}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        page.goto(f"{BASE}/login", wait_until="domcontentloaded", timeout=30_000)
        page.get_by_test_id("auth-phone").fill(CREDS["username"])
        page.get_by_test_id("auth-password").fill(CREDS["password"])
        page.get_by_test_id("auth-submit").click()
        page.wait_for_url("**/ai-learning", timeout=20_000)
        receipt["real_login"] = True
        switch_thread(page, WEAK_THREAD)
        page.locator("#myMaterialsOpen").click()
        page.locator('#myMaterialsFilters [data-category="handout"]').click()
        page.locator(".my-material-row").first.wait_for(timeout=15_000)
        page.locator(".my-material-row").first.click()
        page.get_by_test_id("artifact-shell").wait_for(timeout=20_000)
        title = page.get_by_test_id("artifact-shell").locator("header").first.locator("h1")
        receipt["title"] = title.inner_text()
        receipt["title_clipped"] = title.evaluate("node => node.scrollWidth > node.clientWidth || node.scrollHeight > node.clientHeight + 1")
        target = SHOTS / "my-materials-artifact-open-1440x900.jpg"
        page.screenshot(path=str(target), type="jpeg", quality=82, full_page=False)
        receipt["screenshot"] = str(target.relative_to(ROOT)).replace("\\", "/")
        browser.close()
    (EVIDENCE / "visual_header_gate.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8",
    )
    assert receipt["real_login"] and receipt["title"] and not receipt["title_clipped"], receipt
    print(json.dumps(receipt, ensure_ascii=False))


if __name__ == "__main__":
    verify_artifact_header_only() if "--header-only" in sys.argv else main()
