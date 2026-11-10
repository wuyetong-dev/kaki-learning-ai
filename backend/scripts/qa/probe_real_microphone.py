"""
REAL MICROPHONE PROBE - Direct execution of production Voice UI path
No synthetic audio, no fake stream. Uses actual browser getUserMedia + backend transcription.
"""

from playwright.sync_api import sync_playwright
import time
from pathlib import Path

BASE = "http://127.0.0.1:5174"
ROOT = Path(__file__).parents[3]
OUT = ROOT / "docs" / "real-mic-probe"
OUT.mkdir(parents=True, exist_ok=True)


def probe_real_microphone():
    print("=" * 60)
    print("REAL MICROPHONE CAPABILITY PROBE")
    print("=" * 60)

    with sync_playwright() as p:
        # Launch HEADED browser (required for real mic)
        browser = p.chromium.launch(
            headless=False,
            args=["--use-fake-ui-for-media-stream"],  # Auto-grant permission
        )
        context = browser.new_context(
            viewport={"width": 1600, "height": 1000},
            permissions=["microphone"],
        )
        page = context.new_page()

        result = {
            "method_found": True,
            "browser": "Chromium headed",
            "microphone_path": "OS Microphone Array via getUserMedia",
        }

        try:
            # Navigate to DARYA
            print("\n[1] Navigate to /darya")
            page.goto(f"{BASE}/darya", wait_until="networkidle", timeout=30000)
            time.sleep(2)

            # Check if voice button exists
            voice_btn = page.locator(
                "button[aria-label*='语音'], button[title*='语音'], button[data-testid*='voice']"
            ).first

            if voice_btn.count() == 0:
                # Try alternate selectors
                voice_btn = page.locator("button").filter(has_text="Mic").first

            if voice_btn.count() == 0:
                # Look for any button with mic-related class
                voice_btn = page.locator(
                    "button[class*='voice'], button[class*='mic']"
                ).first

            if voice_btn.count() == 0:
                print("  [FAIL] Voice button not found")
                print("  Available buttons:")
                buttons = page.locator("button").all()
                for i, btn in enumerate(buttons[:10]):
                    print(
                        f"    {i}: {btn.get_attribute('aria-label') or btn.text_content()[:50]}"
                    )
                result["voice_button_found"] = False
                result["blocker"] = (
                    "Voice button selector mismatch or UI not showing mic button"
                )
                return result

            print(f"  [OK] Voice button found")
            result["voice_button_found"] = True

            # Click voice button to start recording
            print("\n[2] Click voice button to start recording")
            voice_btn.click()
            time.sleep(1)

            # Check if recording started (look for stop button or recording indicator)
            recording_indicator = page.locator(
                "button[aria-label*='停止'], button[title*='停止'], [data-testid*='recording']"
            )

            if recording_indicator.count() == 0:
                print(
                    "  [WARN] Recording indicator not found, attempting to continue anyway"
                )
            else:
                print("  [OK] Recording started")

            # Wait for user to speak
            print("\n[3] MANUAL ACTION REQUIRED:")
            print("  Please speak: '今天我们一起整理学习计划。'")
            print("  Then wait for this script to continue...")
            time.sleep(8)  # Give time to speak

            # Click again to stop recording (if button is still visible)
            if voice_btn.count() > 0:
                print("\n[4] Stopping recording")
                voice_btn.click()
                time.sleep(2)

            # Check composer for transcript
            print("\n[5] Checking composer for transcript")
            composer = page.locator("textarea, input[type='text']").first
            transcript = composer.input_value() if composer.count() > 0 else ""

            print(f"  Transcript: '{transcript}'")
            result["transcript"] = transcript
            result["editable"] = composer.count() > 0 and not composer.is_disabled()

            # Check if auto-send occurred (should NOT)
            time.sleep(1)
            messages = page.locator(
                "[role='article'], [data-testid*='message']"
            ).count()
            result["auto_send"] = messages > 0

            page.screenshot(path=OUT / "real_mic_probe.png")

            print("\n" + "=" * 60)
            print("PROBE RESULT")
            print("=" * 60)
            print(f"  Voice button found: {result.get('voice_button_found', False)}")
            print(f"  Transcript: {result.get('transcript', 'NONE')}")
            print(f"  Editable: {result.get('editable', False)}")
            print(f"  Auto-send: {result.get('auto_send', False)}")

            if not transcript:
                result["status"] = "FAIL"
                result["blocker"] = (
                    "No transcript captured (mic may not be functional or recording didn't work)"
                )
            elif "请使用简体中文" in transcript:
                result["status"] = "FAIL"
                result["blocker"] = "Prompt contamination still present in transcript"
            else:
                result["status"] = "PASS"

            return result

        except Exception as e:
            print(f"\n[FAIL] Exception: {e}")
            result["status"] = "FAIL"
            result["exception"] = str(e)
            return result

        finally:
            input("\nPress Enter to close browser...")
            browser.close()


if __name__ == "__main__":
    import json

    result = probe_real_microphone()

    result_file = ROOT / "docs" / "real-mic-probe" / "result.json"
    with open(result_file, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)

    print(f"\nResult saved to: {result_file}")
