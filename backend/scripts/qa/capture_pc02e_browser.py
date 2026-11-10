from __future__ import annotations

import json
from pathlib import Path

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[3]
CREDS = json.loads((ROOT / ".runtime" / "phase3-6-demo-credentials.json").read_text(encoding="utf-8"))
SETUP = json.loads((ROOT / "docs" / "product-completion-02e" / "evidence" / "setup_runtime.json").read_text(encoding="utf-8"))
OUT = ROOT / "docs" / "product-completion-02e" / "evidence"
SHOTS = ROOT / "output" / "playwright" / "pc02e"
SHOTS.mkdir(parents=True, exist_ok=True)
URL = SETUP["frontend_url"]
FIXED = """def make_counter(start=0):
    count = start

    def increment(step=1):
        nonlocal count
        count += step
        return count

    return increment

counter = make_counter(2)
print(counter())
print(counter(2))"""


def main() -> None:
    report = {"real_login": False, "errors": [], "console_errors": [], "network_5xx": [], "layouts": {}, "screenshots": [], "ask_darya": {}, "visible_hidden_markers": []}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1600, "height": 1000})
        page.on("pageerror", lambda exc: report["errors"].append(str(exc)))
        page.on("console", lambda msg: report["console_errors"].append(msg.text) if msg.type == "error" else None)
        page.on("response", lambda response: report["network_5xx"].append({"status": response.status, "url": response.url}) if response.status >= 500 else None)
        page.goto("http://127.0.0.1:5174/login", wait_until="domcontentloaded")
        page.get_by_test_id("auth-phone").fill(CREDS["username"])
        page.get_by_test_id("auth-password").fill(CREDS["password"])
        page.get_by_test_id("auth-submit").click()
        page.wait_for_url("**/ai-learning", timeout=15000)
        report["real_login"] = True
        for width, height in ((1600, 1000), (1440, 900)):
            page.set_viewport_size({"width": width, "height": height})
            page.goto(URL, wait_until="domcontentloaded")
            editor = page.get_by_label("Code Lab 工作代码")
            editor.wait_for(timeout=15000)
            editor.fill(FIXED)
            page.wait_for_timeout(1500)
            target = SHOTS / f"personalized-code-lab-{width}x{height}.png"
            page.screenshot(path=str(target), full_page=False)
            report["screenshots"].append(str(target.relative_to(ROOT)).replace("\\", "/"))
            metrics = page.evaluate("({sw:document.documentElement.scrollWidth,cw:document.documentElement.clientWidth,sh:document.documentElement.scrollHeight,ch:document.documentElement.clientHeight})")
            report["layouts"][f"{width}x{height}"] = {"overflow": metrics["sw"] > metrics["cw"], "metrics": metrics}
            body = page.locator("body").inner_text()
            report["visible_hidden_markers"].extend(marker for marker in ("__DARYA_JUDGE__", "judge_contract_private", "hidden_test", "GraphResourcePlan") if marker in body)
        page.set_viewport_size({"width": 1600, "height": 1000})
        page.goto(URL, wait_until="domcontentloaded")
        editor = page.get_by_label("Code Lab 工作代码")
        editor.fill(FIXED)
        editor.click()
        editor.press("Control+A")
        chat_posts = []
        page.on("request", lambda request: chat_posts.append(request.url) if request.method == "POST" and "/api/chat" in request.url else None)
        page.get_by_role("button", name="问柿小吉").last.click()
        page.wait_for_url("**/ai-learning", timeout=15000)
        page.wait_for_timeout(1000)
        composer = page.locator("#input").input_value()
        target = SHOTS / "ask-darya-exact-code-anchor-1600x1000.png"
        page.screenshot(path=str(target), full_page=False)
        report["screenshots"].append(str(target.relative_to(ROOT)).replace("\\", "/"))
        report["ask_darya"] = {
            "prompt": composer,
            "exact_version": "v1" in composer,
            "exact_range": "代码第 1—13 行" in composer,
            "exact_block": "code-lab-source" in composer,
            "exact_digest": SETUP["artifact"]["content_digest"] in composer,
            "no_run_or_submit_instruction": "不要替我运行或提交" in composer,
            "chat_post_requests": chat_posts,
            "message_post_requests": [url for url in chat_posts if url.rstrip("/").endswith("/api/chat")],
            "synthetic_auto_send": any(url.rstrip("/").endswith("/api/chat") for url in chat_posts),
        }
        browser.close()
    report["visible_hidden_markers"] = sorted(set(report["visible_hidden_markers"]))
    (OUT / "browser_gate.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "ask_darya_code_anchor.json").write_text(json.dumps(report["ask_darya"], ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"login": report["real_login"], "errors": len(report["errors"]), "console_errors": len(report["console_errors"]), "network_5xx": len(report["network_5xx"]), "overflows": sum(1 for x in report["layouts"].values() if x["overflow"]), "ask_exact": all(report["ask_darya"].get(k) for k in ("exact_version", "exact_range", "exact_block", "exact_digest", "no_run_or_submit_instruction")), "auto_send": report["ask_darya"].get("synthetic_auto_send")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
