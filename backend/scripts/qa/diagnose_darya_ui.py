"""
FINAL PROBE - Save page HTML to diagnose why voice button is not rendered
"""

from playwright.sync_api import sync_playwright
import time
from pathlib import Path

BASE = "http://127.0.0.1:5174"
ROOT = Path(__file__).parents[3]
OUT = ROOT / "docs" / "real-mic-probe"
OUT.mkdir(parents=True, exist_ok=True)


def diagnose_ui():
    print("Diagnosing /darya UI state...")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(viewport={"width": 1600, "height": 1000})
        page = context.new_page()

        page.goto(f"{BASE}/darya", wait_until="networkidle", timeout=30000)
        time.sleep(3)

        # Save HTML
        html = page.content()
        html_file = OUT / "page.html"
        html_file.write_text(html, encoding="utf-8")
        print(f"Saved HTML to: {html_file}")

        # Check all buttons
        buttons = page.locator("button").all()
        print(f"\nFound {len(buttons)} buttons:")
        for i, btn in enumerate(buttons[:20]):
            attrs = {
                "test-id": btn.get_attribute("data-testid"),
                "aria-label": btn.get_attribute("aria-label"),
                "class": btn.get_attribute("class"),
                "text": btn.text_content()[:30] if btn.text_content() else None,
            }
            print(f"  {i}: {attrs}")

        # Check if /darya route loaded correctly
        url = page.url
        title = page.title()
        print(f"\nURL: {url}")
        print(f"Title: {title}")

        # Check for composer
        composer = page.locator("textarea").count()
        print(f"Textareas found: {composer}")

        page.screenshot(path=OUT / "diagnose.png", full_page=True)

        time.sleep(2)
        browser.close()


if __name__ == "__main__":
    diagnose_ui()
