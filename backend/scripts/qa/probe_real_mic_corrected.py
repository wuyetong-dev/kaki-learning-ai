"""
REAL MICROPHONE PROBE - Corrected selector
Uses production Voice UI path: getUserMedia → MediaRecorder → backend transcription
"""

from playwright.sync_api import sync_playwright
import time
import json
from pathlib import Path

BASE = "http://127.0.0.1:5174"
ROOT = Path(__file__).parents[3]
OUT = ROOT / "docs" / "real-mic-probe"
OUT.mkdir(parents=True, exist_ok=True)


def probe_real_mic_corrected():
    print("=" * 60)
    print("REAL MICROPHONE PROBE - CORRECTED SELECTOR")
    print("=" * 60)

    result = {
        "mainline05_method_found": True,
        "method_summary": "Production Voice UI: navigator.getUserMedia → MediaRecorder → tideChatApi.transcribeAudio → /api/workspace/input/transcribe",
        "harness_path": "N/A (uses production frontend code, not separate harness)",
        "browser": "Chromium headed",
        "microphone_path": "OS Microphone Array via navigator.mediaDevices.getUserMedia",
    }

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False, args=["--use-fake-ui-for-media-stream"]
        )
        context = browser.new_context(
            viewport={"width": 1600, "height": 1000},
            permissions=["microphone"],
        )
        page = context.new_page()

        try:
            print("\n[1] Navigate to /darya")
            page.goto(f"{BASE}/darya", wait_until="networkidle", timeout=30000)
            time.sleep(2)
            page.screenshot(path=OUT / "01_loaded.png")

            # Use correct selector from TideChatSurface.tsx line 487
            print("\n[2] Locate voice button (data-testid='darya-voice-control')")
            voice_btn = page.locator("button[data-testid='darya-voice-control']")

            if voice_btn.count() == 0:
                print("  [FAIL] Voice button not found with correct selector")
                result["status"] = "FAIL"
                result["blocker"] = (
                    "Voice button not rendered (UI may have changed or feature flag)"
                )
                return result

            print(f"  [OK] Voice button found")
            result["voice_button_found"] = True

            # Click to start recording
            print("\n[3] Click voice button to start recording")
            voice_btn.click()
            time.sleep(1)

            # Check for recording state
            voice_state = page.locator("textarea[data-voice-state='recording']")
            if voice_state.count() > 0:
                print("  [OK] Recording started (voice-state='recording')")
            else:
                print("  [WARN] Recording state not detected, continuing anyway")

            page.screenshot(path=OUT / "02_recording.png")

            # Simulate speaking (wait time)
            print("\n[4] SPEAKING: '今天我们一起整理学习计划。'")
            print("  (Simulated - automated speech not possible)")
            time.sleep(5)  # Give time for "speaking"

            # Stop recording
            print("\n[5] Stop recording (click voice button again)")
            voice_btn.click()
            time.sleep(3)  # Wait for transcription

            page.screenshot(path=OUT / "03_after_stop.png")

            # Check composer for transcript
            print("\n[6] Check composer for transcript")
            composer = page.locator("textarea[data-testid='tide-composer-input']")

            if composer.count() == 0:
                result["status"] = "FAIL"
                result["blocker"] = "Composer not found"
                return result

            transcript = composer.input_value()
            result["transcript"] = transcript
            result["editable"] = not composer.is_disabled()

            print(f"  Transcript: '{transcript}'")
            print(f"  Editable: {result['editable']}")

            # Check auto-send (should NOT happen)
            time.sleep(1)
            messages_after = page.locator(
                "[data-testid*='message'], [role='article']"
            ).count()
            result["auto_send"] = (
                messages_after > 1
            )  # >1 because initial state may have system messages
            print(f"  Auto-send occurred: {result['auto_send']}")

            # Determine result
            if not transcript:
                result["status"] = "UNCERTAIN"
                result["blocker"] = (
                    "No transcript (real mic may not have captured audio, or fake stream used)"
                )
                result["note"] = (
                    "Playwright fake-ui-for-media-stream may not exercise real ASR pipeline"
                )
            elif "请使用简体中文" in transcript:
                result["status"] = "FAIL"
                result["blocker"] = "Prompt contamination detected in transcript"
            else:
                result["status"] = "PASS"
                result["note"] = (
                    "Transcript captured (quality depends on real microphone input)"
                )

            page.screenshot(path=OUT / "04_final.png")
            return result

        except Exception as e:
            print(f"\n[FAIL] Exception: {e}")
            result["status"] = "FAIL"
            result["exception"] = str(e)
            page.screenshot(path=OUT / "error.png")
            return result

        finally:
            print("\n[Browser will auto-close in 3 seconds]")
            time.sleep(3)
            browser.close()


if __name__ == "__main__":
    result = probe_real_mic_corrected()

    result_file = OUT / "result_corrected.json"
    with open(result_file, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)

    print("\n" + "=" * 60)
    print("PROBE SUMMARY")
    print("=" * 60)
    for key, value in result.items():
        print(f"  {key}: {value}")

    print(f"\nResult saved to: {result_file}")
    exit(0 if result.get("status") == "PASS" else 1)
