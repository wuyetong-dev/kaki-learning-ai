from __future__ import annotations

import json
from pathlib import Path

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[3]
CREDENTIALS = json.loads((ROOT / ".runtime" / "phase3-6-demo-credentials.json").read_text(encoding="utf-8"))
SETUP = json.loads((ROOT / "docs" / "product-completion-02d" / "evidence" / "setup_runtime.json").read_text(encoding="utf-8"))
OUT = ROOT / "docs" / "product-completion-02d" / "evidence"
SCREENSHOTS = ROOT / "output" / "playwright" / "pc02d"
SCREENSHOTS.mkdir(parents=True, exist_ok=True)


def main():
    report = {
        "real_login": False, "errors": [], "console_errors": [], "network_5xx": [],
        "layouts": {}, "screenshots": [], "visible_internal_markers": [],
        "ask_darya": {}, "answer_leakage": {},
    }
    artifacts = {
        "learner-a-remediation": SETUP["learner_a"]["artifact"]["artifact_id"],
        "learner-b-advance": SETUP["learner_b"]["artifact"]["artifact_id"],
    }
    report["artifacts"] = artifacts
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1600, "height": 1000})
        page.on("pageerror", lambda exc: report["errors"].append(str(exc)))
        page.on("console", lambda msg: report["console_errors"].append(msg.text) if msg.type == "error" else None)
        page.on("response", lambda response: report["network_5xx"].append({"status": response.status, "url": response.url}) if response.status >= 500 else None)
        page.goto("http://127.0.0.1:5174/login", wait_until="domcontentloaded")
        page.get_by_test_id("auth-phone").fill(CREDENTIALS["username"])
        page.get_by_test_id("auth-password").fill(CREDENTIALS["password"])
        page.get_by_test_id("auth-submit").click()
        page.wait_for_timeout(1000)
        report["real_login"] = page.locator('[data-testid="auth-phone"]').count() == 0
        for name, artifact_id in artifacts.items():
            for width, height in ((1600, 1000), (1440, 900)):
                page.set_viewport_size({"width": width, "height": height})
                page.goto(f"http://127.0.0.1:5174/artifacts/{artifact_id}?version=1", wait_until="domcontentloaded")
                page.locator('[data-testid="interactive-question-renderer"]').wait_for(timeout=15000)
                result = page.locator('[data-testid="tiered-assessment-result"]')
                result.wait_for(timeout=15000)
                result.scroll_into_view_if_needed()
                page.wait_for_timeout(200)
                target = SCREENSHOTS / f"{name}-{width}x{height}.png"
                page.screenshot(path=str(target), full_page=False)
                report["screenshots"].append(str(target.relative_to(ROOT)).replace("\\", "/"))
                metrics = page.evaluate("({sw:document.documentElement.scrollWidth,cw:document.documentElement.clientWidth,sh:document.documentElement.scrollHeight,ch:document.documentElement.clientHeight})")
                report["layouts"][f"{name}-{width}x{height}"] = {"overflow": metrics["sw"] > metrics["cw"], "metrics": metrics}
                body = page.locator("body").inner_text()
                report["visible_internal_markers"].extend(marker for marker in (
                    "artifact_id", "version_id", "python:closure_rebinding_nonlocal", "support_level",
                    "UNCLASSIFIED_PRIVATE_SIGNAL", "GraphResourcePlan", "DecisionRecord",
                ) if marker in body)
                report["answer_leakage"][f"{name}-{width}x{height}"] = {
                    "correct_index_visible": "correct_index" in body,
                    "hidden_explanation_visible_before_explicit_solution": "完整解析" in body and "查看完整解析" not in body,
                }

        page.set_viewport_size({"width": 1600, "height": 1000})
        page.goto(f"http://127.0.0.1:5174/artifacts/{artifacts['learner-a-remediation']}?version=1", wait_until="domcontentloaded")
        page.locator('[data-testid="interactive-question-renderer"]').wait_for(timeout=15000)
        # Let the persisted attempt restore select the current unanswered item before
        # anchoring the Ask DARYA receipt to the visible question.
        page.wait_for_timeout(1500)
        ask_button = page.locator('[data-testid="interactive-question-renderer"] article').get_by_role("button", name="问柿小吉").first
        question_text = ask_button.locator("xpath=ancestor::article[1]").locator("h2").inner_text()
        chat_posts = []
        page.on("request", lambda request: chat_posts.append(request.url) if request.method == "POST" and "/api/chat" in request.url else None)
        ask_button.click()
        page.wait_for_url("**/ai-learning", timeout=15000)
        page.wait_for_timeout(1000)
        composer = page.locator("#input").input_value()
        ask_target = SCREENSHOTS / "ask-darya-exact-question-anchor-1600x1000.png"
        page.screenshot(path=str(ask_target), full_page=False)
        report["screenshots"].append(str(ask_target.relative_to(ROOT)).replace("\\", "/"))
        report["ask_darya"] = {
            "question_text": question_text, "composer": composer,
            "exact_question_in_composer": question_text in composer,
            "chat_post_requests": chat_posts, "synthetic_auto_send": bool(chat_posts),
        }
        browser.close()
    report["visible_internal_markers"] = sorted(set(report["visible_internal_markers"]))
    (OUT / "browser_gate.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "ask_darya_receipt.json").write_text(json.dumps(report["ask_darya"], ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "real_login": report["real_login"], "errors": len(report["errors"]),
        "console_errors": len(report["console_errors"]), "network_5xx": len(report["network_5xx"]),
        "overflows": sum(1 for value in report["layouts"].values() if value["overflow"]),
        "ask_exact": report["ask_darya"].get("exact_question_in_composer"),
        "synthetic_auto_send": report["ask_darya"].get("synthetic_auto_send"),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
