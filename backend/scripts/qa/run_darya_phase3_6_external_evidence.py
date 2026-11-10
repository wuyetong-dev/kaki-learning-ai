"""Real-source Phase 3.6 external-evidence and latency observation."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from services.darya_competition_learning import validate_external_learning_claim


OUT = Path(os.environ.get(
    "DARYA_PHASE36_EVIDENCE_DIR",
    ROOT / "codex_delivery" / "DARYA_PHASE_3_6_COMPETITION_EVALUATION_REPRODUCIBILITY" / "evidence",
))
SOURCE = "https://www.python.org/downloads/release/python-3147/"
CLAIM = "Python 3.14.7 was released on August 5, 2026 and is the seventh maintenance release of Python 3.14."


async def main() -> int:
    started = time.perf_counter()
    result = await validate_external_learning_claim(CLAIM, source_url=SOURCE)
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    retrieval = result.get("evidence_retrieval") or {}
    checks = [
        {"name": "real retrieval executed", "pass": retrieval.get("search_executed") is True},
        {"name": "official source returned", "pass": SOURCE in (result.get("supporting_source_refs") or [])},
        {"name": "trust evaluation recorded", "pass": bool(result.get("trust_evaluation"))},
        {"name": "claim never bypasses validation", "pass": result.get("validation_status") in {"EXTERNAL_VERIFIED", "CONFLICTING", "UNVERIFIED"}},
        {"name": "interaction has bounded useful disposition", "pass": retrieval.get("review_disposition") in {"ANSWER", "CALIBRATED_FALLBACK"}},
    ]
    report = {
        "contract_version": "darya_phase3_6_external_evidence_observation_v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "evaluation_layer": "LIVE_EXTERNAL_EVIDENCE_OBSERVATION",
        "case": {"claim": CLAIM, "source_url": SOURCE},
        "elapsed_ms": elapsed_ms,
        "checks": checks,
        "pass": all(item["pass"] for item in checks),
        "result": result,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / "phase3-6-external-evidence-latency.json"
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"pass": report["pass"], "elapsed_ms": elapsed_ms, "validation_status": result.get("validation_status"), "output": str(target)}, ensure_ascii=False, indent=2))
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
