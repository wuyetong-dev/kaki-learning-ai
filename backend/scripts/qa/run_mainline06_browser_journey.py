# DARYA OCEAN MAINLINE 06 - Browser Competition Journey Script
# Simplified headless browser test for core journey validation

from playwright.sync_api import sync_playwright, Page
import time
import json
from pathlib import Path

BASE_URL = "http://127.0.0.1:5174"
SHOTS_DIR = Path(__file__).parents[3] / "docs" / "mainline06-browser"
SHOTS_DIR.mkdir(parents=True, exist_ok=True)

# Test credentials (use existing demo account or create new)
USERNAME = "darya_demo_ml06"
PASSWORD = "Mainline06Test!"


def take_screenshot(page: Page, name: str):
    """Take screenshot with timestamp."""
    timestamp = int(time.time())
    path = SHOTS_DIR / f"{timestamp}_{name}.png"
    page.screenshot(path=path)
    print(f"  📸 Screenshot: {path.name}")
    return path


def check_console_errors(page: Page) -> list:
    """Collect console errors."""
    errors = []
    page.on(
        "console",
        lambda msg: errors.append(msg.text()) if msg.type == "error" else None,
    )
    return errors


def run_competition_journey():
    """Execute simplified competition journey in headless browser."""

    print("=" * 60)
    print("DARYA MAINLINE 06 - COMPETITION JOURNEY")
    print("=" * 60)

    with sync_playwright() as p:
        # Launch headless Chromium
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1600, "height": 1000})
        page = context.new_page()

        console_errors = []

        def handle_console(msg):
            if msg.type == "error":
                console_errors.append(msg.text())

        page.on("console", handle_console)

        try:
            # Step 1: Navigate to DARYA
            print("\n[Step 1] Navigate to /darya")
            page.goto(f"{BASE_URL}/darya", wait_until="networkidle")
            take_screenshot(page, "01_initial_load")

            # Check if login required
            if (
                "login" in page.url.lower()
                or page.locator("input[type='password']").count() > 0
            ):
                print("  ℹ️  Login required, attempting authentication...")
                page.fill(
                    "input[name='username'], input[placeholder*='用户名']", USERNAME
                )
                page.fill("input[type='password']", PASSWORD)
                page.click("button[type='submit']")
                page.wait_for_load_state("networkidle")
                take_screenshot(page, "01_after_login")

            # Step 2: Verify page loaded
            print("\n[Step 2] Verify DARYA interface")
            page.wait_for_selector(
                "[data-testid='darya-composer'], textarea, input[placeholder*='消息']",
                timeout=10000,
            )
            composer = page.locator("textarea, input[type='text']").first
            take_screenshot(page, "02_darya_loaded")
            print("  ✓ DARYA composer found")

            # Step 3: Plain conversation (no search)
            print("\n[Step 3] Plain conversation test")
            composer.fill("Python 是什么？")
            page.click("button[type='submit'], button[aria-label*='发送']")
            page.wait_for_timeout(3000)  # Wait for response
            take_screenshot(page, "03_plain_conversation")

            # Check if search UI appeared (should NOT)
            search_ui = page.locator(
                "[data-testid*='search'], [class*='search']"
            ).count()
            print(
                f"  {'✓' if search_ui == 0 else '⚠️'} Search UI count: {search_ui} (expected 0)"
            )

            # Step 4: Current-fact search trigger
            print("\n[Step 4] Current-fact search test")
            composer.fill("2026 年 Python 最新版本是什么？")
            page.click("button[type='submit'], button[aria-label*='发送']")
            page.wait_for_timeout(5000)  # Wait for search + response
            take_screenshot(page, "04_search_triggered")

            # Check if sources appeared
            sources = page.locator("a[href^='http'], [data-testid*='source']").count()
            print(f"  {'✓' if sources > 0 else '⚠️'} Source links count: {sources}")

            # Step 5: Console error check
            print("\n[Step 5] Console error check")
            print(f"  Console errors: {len(console_errors)}")
            if console_errors:
                for err in console_errors[:5]:  # Show first 5
                    print(f"    ❌ {err[:100]}")
            else:
                print("  ✓ No console errors")

            # Step 6: Responsive check (1440x900)
            print("\n[Step 6] Responsive layout test (1440x900)")
            page.set_viewport_size({"width": 1440, "height": 900})
            page.wait_for_timeout(1000)
            take_screenshot(page, "06_responsive_1440x900")

            # Check for horizontal overflow
            has_overflow = page.evaluate(
                "document.documentElement.scrollWidth > document.documentElement.clientWidth"
            )
            print(
                f"  {'⚠️' if has_overflow else '✓'} Horizontal overflow: {has_overflow}"
            )

            # Summary
            print("\n" + "=" * 60)
            print("JOURNEY SUMMARY")
            print("=" * 60)
            print(f"✓ Page loaded successfully")
            print(
                f"{'✓' if search_ui == 0 else '⚠️'} Plain conversation (no search): {'PASS' if search_ui == 0 else 'UNCERTAIN'}"
            )
            print(
                f"{'✓' if sources > 0 else '⚠️'} Current-fact search: {'PASS' if sources > 0 else 'FAIL'}"
            )
            print(
                f"{'✓' if len(console_errors) == 0 else '⚠️'} Console errors: {len(console_errors)}"
            )
            print(
                f"{'✓' if not has_overflow else '⚠️'} Responsive layout: {'PASS' if not has_overflow else 'FAIL'}"
            )

            result = {
                "status": "PARTIAL_VERIFICATION_COMPLETE",
                "console_errors": len(console_errors),
                "search_ui_on_plain_question": search_ui,
                "sources_on_current_fact": sources,
                "horizontal_overflow_1440": has_overflow,
                "screenshots": len(list(SHOTS_DIR.glob("*.png"))),
            }

            return result

        except Exception as e:
            print(f"\n❌ Journey failed: {e}")
            take_screenshot(page, "error_state")
            return {"status": "FAIL", "error": str(e)}

        finally:
            browser.close()


if __name__ == "__main__":
    result = run_competition_journey()
    print(f"\nResult: {json.dumps(result, indent=2)}")
