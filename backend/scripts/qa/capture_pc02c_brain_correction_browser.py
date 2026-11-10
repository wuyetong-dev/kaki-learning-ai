import json
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[3]
CREDENTIALS = json.loads(
    (ROOT / ".runtime" / "phase3-6-demo-credentials.json").read_text(encoding="utf-8")
)
EVIDENCE = ROOT / "docs" / "product-completion-02c" / "evidence"
SHOTS = EVIDENCE / "screenshots"
SHOTS.mkdir(parents=True, exist_ok=True)

report = {
    "correction": "PC02C_BRAIN_TARGETED_CORRECTION",
    "errors": [],
    "network_5xx": [],
    "screenshots": [],
    "artifacts": {},
}

with sync_playwright() as playwright:
    browser = playwright.chromium.launch(headless=True)
    context = browser.new_context(viewport={"width": 1600, "height": 1000}, locale="zh-CN")
    page = context.new_page()
    page.on("pageerror", lambda error: report["errors"].append(str(error)))
    page.on(
        "response",
        lambda response: report["network_5xx"].append(
            {"status": response.status, "url": response.url}
        )
        if response.status >= 500
        else None,
    )
    page.goto("http://127.0.0.1:5174/login", wait_until="domcontentloaded")
    page.get_by_test_id("auth-phone").fill(CREDENTIALS["username"])
    page.get_by_test_id("auth-password").fill(CREDENTIALS["password"])
    page.get_by_test_id("auth-submit").click()
    page.wait_for_timeout(1200)
    if "/onboarding" in page.url:
        skip = page.get_by_role("button", name="跳过")
        if skip.count():
            skip.click()
            page.wait_for_timeout(700)

    for artifact_id, version_number, name in (
        (156, 1, "learner-b-passed"),
        (157, 1, "practical-guide-passed"),
    ):
        artifact_report = {"layouts": {}, "visible_internal_markers": []}
        for width, height in ((1600, 1000), (1440, 900)):
            page.set_viewport_size({"width": width, "height": height})
            page.goto(
                f"http://127.0.0.1:5174/artifacts/{artifact_id}?version={version_number}",
                wait_until="domcontentloaded",
                timeout=15000,
            )
            page.locator('[data-testid="canonical-artifact-renderer"]').wait_for(timeout=15000)
            page.wait_for_timeout(400)
            body_text = page.locator("body").inner_text()
            if "已通过检查" not in body_text:
                raise RuntimeError(f"Artifact {artifact_id} passed state is not visible")
            markers = [
                marker
                for marker in (
                    "artifact_id",
                    "version_id",
                    "python:closure_rebinding_nonlocal",
                    "support_level",
                    "sha256:",
                )
                if marker in body_text
            ]
            artifact_report["visible_internal_markers"].extend(markers)
            metrics = page.evaluate(
                "({sw:document.documentElement.scrollWidth,cw:document.documentElement.clientWidth,"
                "sh:document.documentElement.scrollHeight,ch:document.documentElement.clientHeight})"
            )
            filename = f"{name}-{width}x{height}.png"
            page.screenshot(path=str(SHOTS / filename), full_page=True)
            report["screenshots"].append(filename)
            artifact_report["layouts"][f"{width}x{height}"] = {
                "horizontal_overflow": metrics["sw"] > metrics["cw"],
                "metrics": metrics,
                "passed_state_visible": True,
                "content_rendered": bool(body_text.strip()),
            }
        artifact_report["api"] = page.evaluate(
            """async([id,v])=>{const token=localStorage.getItem('token');
            const response=await fetch(`/api/items/${id}?version=${v}`,{headers:{Authorization:`Bearer ${token}`}});
            const json=await response.json();const data=json.data;return {
            status:response.status,artifact_id:data.artifact_id,version_id:data.version_id,
            version_number:data.version_number,contract:data.canonical?.contract,
            canonical_status:data.canonical?.status?.canonical_status,
            block_count:data.canonical?.blocks?.length};}""",
            [artifact_id, version_number],
        )
        report["artifacts"][str(artifact_id)] = artifact_report
    browser.close()

report["result"] = (
    "PASS"
    if not report["errors"]
    and not report["network_5xx"]
    and all(
        artifact["api"]["status"] == 200
        and artifact["api"]["canonical_status"] == "PASSED"
        and not artifact["visible_internal_markers"]
        and not any(layout["horizontal_overflow"] for layout in artifact["layouts"].values())
        for artifact in report["artifacts"].values()
    )
    else "FAIL"
)
(EVIDENCE / "brain_correction_browser.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
)
print(json.dumps(report, ensure_ascii=False, indent=2))
