"""Emit deterministic qualifier-contract evidence; these are not web claims."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))

from services.tide_search_evidence import EvidenceSource, detect_source_relationship


CASES = [
    {
        "label": "compatible_minimum_and_later_presence",
        "official": "Response data is retained for at least 30 days.",
        "community": "Response data was still present after 30 days under the same conditions.",
        "expected": "DIFFERENT_LAYER",
    },
    {
        "label": "conflicting_maximum_and_later_presence",
        "official": "Response data is deleted no later than 30 days under the standard policy.",
        "community": "Response data remained stored after 45 days under the same standard policy.",
        "expected": "CONFLICTING",
    },
    {
        "label": "compatible_permission_and_some_office_work",
        "official": "Employees may work remotely.",
        "community": "Some employees work in the office.",
        "expected": "DIFFERENT_LAYER",
    },
    {
        "label": "conflicting_remote_attendance_requirement",
        "official": "This same current role is fully remote with no office attendance required.",
        "community": "The same current role requires three office days every week.",
        "expected": "CONFLICTING",
    },
]


def main() -> int:
    retrieved_at = datetime.now(timezone.utc).isoformat()
    results = []
    for case in CASES:
        sources = [
            EvidenceSource(
                title="Official controlled claim", url="fixture://official", source="fixture.official",
                excerpt=case["official"], source_type="primary", trust_reason="controlled fixture",
                retrieved_at=retrieved_at, claim_type="FACT",
            ),
            EvidenceSource(
                title="Community controlled claim", url="fixture://community", source="fixture.community",
                excerpt=case["community"], source_type="community", trust_reason="controlled fixture",
                retrieved_at=retrieved_at, claim_type="EXPERIENCE",
            ),
        ]
        relationship, notes, conflicts = detect_source_relationship(sources)
        results.append({
            "label": case["label"],
            "fixture": True,
            "not_web_evidence": True,
            "claims": {"official": case["official"], "community": case["community"]},
            "expected_relationship": case["expected"],
            "actual_relationship": relationship,
            "relationship_notes": notes,
            "conflicts": conflicts,
            "pass": relationship == case["expected"],
        })
    payload = {
        "phase": "2.7",
        "acceptance_type": "DETERMINISTIC_CONFLICT_CONTRACT_TEST",
        "fixture_data": True,
        "web_evidence": False,
        "results": results,
        "pass": all(item["pass"] for item in results),
    }
    output = BACKEND.parent / "codex_delivery" / "DARYA_TRUST_SEMANTICS_FINAL_PATCH" / "evidence" / "deterministic-conflict-contract.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(output)
    print(json.dumps({
        "pass": payload["pass"],
        "relationships": [item["actual_relationship"] for item in results],
    }, ensure_ascii=False))
    return 0 if payload["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
