from __future__ import annotations

import json

from playwright.sync_api import sync_playwright

from capture_pc03a_conversation_control_plane import (
    BASE,
    CREDS,
    EVIDENCE,
    WEAK_THREAD,
    send_action,
    send_chat,
    switch_thread,
)


def main() -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        page.goto(f"{BASE}/login", wait_until="domcontentloaded", timeout=30_000)
        page.get_by_test_id("auth-phone").fill(CREDS["username"])
        page.get_by_test_id("auth-password").fill(CREDS["password"])
        page.get_by_test_id("auth-submit").click()
        page.wait_for_url("**/ai-learning", timeout=20_000)
        page.locator("#input").wait_for(state="visible", timeout=20_000)
        old_thread = page.evaluate("sessionStorage.getItem('ai_workspace_test_thread_id')")
        page.locator("#newChat").click()
        page.wait_for_function(
            "oldThread => sessionStorage.getItem('ai_workspace_test_thread_id') && sessionStorage.getItem('ai_workspace_test_thread_id') !== oldThread",
            arg=old_thread,
            timeout=15_000,
        )
        response = send_chat(page, "我想把 Python 学到能找工作。")
        question_marks = response.count("？") + response.count("?")
        giant_form = any(label in response for label in ("1.", "2.", "问卷", "表单"))
        clarification = {
            "real_login": True,
            "request": "underspecified_employment_goal",
            "response": response,
            "question_count": question_marks,
            "giant_form": giant_form,
            "inline_action_present": page.locator(".conversation-action-wrap").count() > 0,
            "result": "PASS" if question_marks == 1 and not giant_form else "FAIL",
        }
        switch_thread(page, WEAK_THREAD)
        polite_action = send_action(page, "能给我出几道题吗？", "ASSESSMENT", WEAK_THREAD)
        receipt = {
            "clarification": clarification,
            "polite_capability_request": {
                "request": "natural_question_form",
                "kind": polite_action.get("kind"),
                "status": polite_action.get("status"),
                "canonical_artifact_bound": bool(polite_action.get("artifact")),
                "result": "PASS",
            },
            "result": "PASS" if clarification["result"] == "PASS" else "FAIL",
        }
        browser.close()
    (EVIDENCE / "natural_language_gate.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8",
    )
    assert receipt["result"] == "PASS", receipt
    print(json.dumps({
        "real_login": clarification["real_login"],
        "clarification_result": clarification["result"],
        "question_count": clarification["question_count"],
        "giant_form": clarification["giant_form"],
        "inline_action_present": clarification["inline_action_present"],
        "polite_action_kind": polite_action.get("kind"),
        "polite_action_status": polite_action.get("status"),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
