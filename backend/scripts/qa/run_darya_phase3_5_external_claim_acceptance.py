"""Real-source acceptance for the Phase 3.5 bounded current-claim case."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from services.darya_competition_learning import validate_external_learning_claim


OUT = ROOT / "codex_delivery" / "DARYA_PHASE_3_5_COMPETITION_LEARNING_INTELLIGENCE" / "evidence"
SOURCE = "https://www.python.org/downloads/release/python-3147/"
CLAIM = "Python 3.14.7 was released on August 5, 2026 and is the seventh maintenance release of Python 3.14."


async def main() -> int:
    result = await validate_external_learning_claim(CLAIM, source_url=SOURCE)
    retrieval = result.get("evidence_retrieval") or {}
    checks = [
        {"name": "verification was required", "pass": result.get("verification_required") is True},
        {"name": "existing Evidence Retrieval executed", "pass": retrieval.get("search_executed") is True},
        {"name": "real official URL returned", "pass": SOURCE in (result.get("supporting_source_refs") or [])},
        {"name": "Trust evaluation was recorded", "pass": bool(result.get("trust_evaluation"))},
        {"name": "claim was either externally verified or safely calibrated", "pass": result.get("validation_status") in {"EXTERNAL_VERIFIED", "CONFLICTING", "UNVERIFIED"}},
        {"name": "unsupported claim cannot pass as established", "pass": result.get("validation_status") == "EXTERNAL_VERIFIED" or "不足" in str(result.get("final_wording_policy")) or "冲突" in str(result.get("final_wording_policy"))},
        {"name": "bounded retrieval advanced instead of freezing", "pass": bool(retrieval.get("retrieval_rounds")) and retrieval.get("review_disposition") in {"ANSWER", "CALIBRATED_FALLBACK"}},
    ]
    report = {
        "phase": "3.5-external-current-claim",
        "case": {"claim": CLAIM, "source_url": SOURCE},
        "checks": checks,
        "result": result,
        "pass": all(item["pass"] for item in checks),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / "external-claim-real-source-acceptance.json"
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"pass": report["pass"], "validation_status": result.get("validation_status"), "output": str(target), "checks": checks}, ensure_ascii=False, indent=2))
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
