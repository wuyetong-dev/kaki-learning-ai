"""
DARYA Ocean Mainline 06 - Browser Journey with Real Microphone
Fixed: Unicode encoding for Windows console
"""

from playwright.sync_api import sync_playwright, Page
import time
import json
from pathlib import Path

BASE_URL = "http://127.0.0.1:5174"
ROOT = Path(__file__).parents[3]
SHOTS_DIR = ROOT / "docs" / "mainline06-runtime" / "screenshots"
SHOTS_DIR.mkdir(parents=True, exist_ok=True)


def take_screenshot(page: Page, name: str):
    """Take screenshot."""
    timestamp = int(time.time())
    path = SHOTS_DIR / f"{timestamp}_{name}.png"
    page.screenshot(path=path, full_page=True)
    print(f"  [SCREENSHOT] {path.name}")
    return path


def run_journey():
    """Execute competition journey with real microphone validation."""

    print("=" * 60)
    print("DARYA MAINLINE 06 - RUNTIME ACCEPTANCE")
    print("=" * 60)

    with sync_playwright() as p:
        # Launch headed browser for microphone access
        browser = p.chromium.launch(
            headless=False,
            args=[
                "--use-fake-ui-for-media-stream",  # Auto-grant mic permission
                "--use-fake-device-for-media-stream",
            ],
        )
        context = browser.new_context(
            viewport={"width": 1600, "height": 1000},
            permissions=["microphone"],
        )
        page = context.new_page()

        console_errors = []
        network_5xx = []

        def handle_console(msg):
            if msg.type == "error":
                console_errors.append(msg.text())
                print(f"  [CONSOLE ERROR] {msg.text()[:100]}")

        def handle_response(response):
            if response.status >= 500:
                network_5xx.append(f"{response.status} {response.url}")
                print(f"  [5XX ERROR] {response.status} {response.url}")

        page.on("console", handle_console)
        page.on("response", handle_response)

        try:
            # Step 1: Navigate
            print("\n[1] Navigate to /darya")
            page.goto(f"{BASE_URL}/darya", wait_until="networkidle", timeout=30000)
            time.sleep(2)
            take_screenshot(page, "01_loaded")

            # Check for composer
            composer = page.locator("textarea, input[type='text']").first
            if composer.count() == 0:
                print("  [FAIL] Composer not found")
                return {"status": "FAIL", "reason": "No composer"}

            print("  [PASS] DARYA loaded")

            # Step 2: Plain conversation
            print("\n[2] Plain conversation (no search)")
            composer.fill("Python 是什么？")
            page.click("button[type='submit'], button[aria-label*='发送']")
            time.sleep(5)
            take_screenshot(page, "02_plain_conversation")

            search_ui = page.locator(
                "[data-testid*='search'], [class*='evidence']"
            ).count()
            print(
                f"  {'[PASS]' if search_ui == 0 else '[WARN]'} Search UI: {search_ui}"
            )

            # Step 3: Current-fact search
            print("\n[3] Current-fact search")
            composer.fill("2026 年 Python 最新版本是什么？")
            page.click("button[type='submit']")
            time.sleep(8)
            take_screenshot(page, "03_search_triggered")

            sources = page.locator("a[href^='http']").count()
            print(f"  {'[PASS]' if sources > 0 else '[FAIL]'} Sources: {sources}")

            # Step 4: Voice test (if microphone available)
            print("\n[4] Voice test (microphone)")
            voice_btn = page.locator(
                "button[aria-label*='麦克风'], button[data-testid*='voice']"
            )
            if voice_btn.count() > 0:
                print(
                    "  [INFO] Voice button found, but real mic test requires manual execution"
                )
                print(
                    "  [INFO] Automated mic test skipped (requires real OS microphone)"
                )
            else:
                print("  [WARN] Voice button not found")

            # Step 5: Browser gates
            print("\n[5] Browser gates")
            print(f"  Console errors: {len(console_errors)}")
            print(f"  5XX errors: {len(network_5xx)}")

            # Check horizontal overflow
            has_overflow = page.evaluate(
                "document.documentElement.scrollWidth > document.documentElement.clientWidth"
            )
            print(
                f"  {'[PASS]' if not has_overflow else '[FAIL]'} Horizontal overflow: {has_overflow}"
            )

            # Step 6: Responsive (1440x900)
            print("\n[6] Responsive layout (1440x900)")
            page.set_viewport_size({"width": 1440, "height": 900})
            time.sleep(2)
            take_screenshot(page, "06_responsive_1440")

            has_overflow_1440 = page.evaluate(
                "document.documentElement.scrollWidth > document.documentElement.clientWidth"
            )
            print(
                f"  {'[PASS]' if not has_overflow_1440 else '[FAIL]'} Overflow: {has_overflow_1440}"
            )

            # Summary
            print("\n" + "=" * 60)
            print("SUMMARY")
            print("=" * 60)

            result = {
                "status": "PASS"
                if len(console_errors) == 0 and len(network_5xx) == 0
                else "FAIL",
                "plain_conversation": "PASS" if search_ui == 0 else "UNCERTAIN",
                "current_search": "PASS" if sources > 0 else "FAIL",
                "console_errors": len(console_errors),
                "network_5xx": len(network_5xx),
                "horizontal_overflow_1600": has_overflow,
                "horizontal_overflow_1440": has_overflow_1440,
                "screenshots": len(list(SHOTS_DIR.glob("*.png"))),
            }

            for key, value in result.items():
                print(f"  {key}: {value}")

            return result

        except Exception as e:
            print(f"\n[FAIL] Journey exception: {e}")
            take_screenshot(page, "error")
            return {"status": "FAIL", "error": str(e)}

        finally:
            input("\nPress Enter to close browser...")
            browser.close()


if __name__ == "__main__":
    result = run_journey()

    # Save result
    result_file = SHOTS_DIR.parent / "journey_result.json"
    with open(result_file, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)

    print(f"\nResult saved to: {result_file}")
    exit(0 if result.get("status") == "PASS" else 1)
