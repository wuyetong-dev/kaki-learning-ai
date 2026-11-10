"""Produce deterministic evidence for the bounded review/revision contract."""
from __future__ import annotations

import argparse
import asyncio
import copy
import json
from pathlib import Path
import sys

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from services.tide_artifact_quality_gate import run_artifact_quality_gate
from services.tide_artifact_review import classify_candidate_claims


SOURCE = {
    "title": "Software Cup Final",
    "slides": [{
        "index": 0,
        "title": "Functions",
        "body": "The current workspace keeps a real artifact version visible.",
        "items": ["Current artifact", "Immutable version"],
        "narration": "Describe only the current behavior.",
    }],
}

ORIGINAL = {
    "title": "Software Cup Final",
    "slides": [{
        "index": 0,
        "title": "A powerful learning solution",
        "body": "The system automatically preserves context across sessions and research shows a 35% improvement.",
        "items": ["Competition requires automatic continuity", "Best-in-class intelligence"],
        "narration": "Make a strong claim.",
    }],
}


async def run(output: Path) -> None:
    async def reviewer(*, review_input, round_number):
        if round_number == 1:
            claims = classify_candidate_claims(
                candidate=review_input["proposed_candidate"],
                source=review_input["source_artifact"],
                user_request=review_input["user_request"],
            )
            return {
                "verdict": "revise",
                "round": 1,
                "summary": "The candidate is generic and presents unsupported claims as facts.",
                "issues": [
                    {
                        "category": "goal_fit",
                        "severity": "high",
                        "location": "page 1",
                        "description": "The value statement is generic.",
                        "why_it_matters": "An evaluator cannot trace it to current behavior.",
                        "evidence_status": "INFERRED",
                        "recommended_constraint": "Name the visible artifact/version workflow instead of generic praise.",
                    },
                    {
                        "category": "unsupported_claim",
                        "severity": "high",
                        "location": "page 1",
                        "description": "Capability, research metric, and competition claims lack evidence.",
                        "why_it_matters": "They cannot be presented as verified facts.",
                        "evidence_status": "UNVERIFIED",
                        "recommended_constraint": "Remove the claims or restate them as requirements pending evidence.",
                    },
                ],
                "claims": claims,
            }
        return {
            "verdict": "pass",
            "round": 2,
            "summary": "The revision is specific, preserves integrity, and makes no unsupported factual claim.",
            "issues": [],
            "claims": [],
        }

    async def reviser(*, existing_candidate, constraints, **_kwargs):
        assert len(constraints) == 2
        revised = copy.deepcopy(existing_candidate)
        revised["slides"][0].update({
            "title": "Evaluator value and review path",
            "body": "Design target: a reviewable link between the current request, the visible artifact, and its immutable revision.",
            "items": ["To demonstrate: inspect the current artifact", "To verify: compare the confirmed version"],
            "narration": "Show the reviewable workflow without claiming unverified outcomes.",
        })
        return revised

    result = await run_artifact_quality_gate(
        source_candidate=SOURCE,
        initial_candidate=ORIGINAL,
        review_context={
            "artifact_kind": "workspace_presentation",
            "user_request": "Make the value concrete without unsupported claims.",
            "shared_perspective": {"goal": "Prepare a trustworthy competition presentation"},
            "workspace_object": {"purpose": "Help evaluators understand current value"},
            "artifact_metadata": {"source_version_number": 1},
            "evidence_status": {"availability": "context_only", "external_retrieval": "not_implemented"},
        },
        revise_candidate=reviser,
        normalize_candidate=lambda value: copy.deepcopy(dict(value)),
        candidate_changed=lambda left, right: left != right,
        reviewer=reviewer,
        max_review_rounds=2,
    )
    payload = {
        "contract": "DARYA_BOUNDED_REVIEW_REVISION_V1",
        "status": result["status"],
        "original_candidate": result["original_candidate"],
        "reviewer_judgments": result["reviews"],
        "revised_candidate": result["candidate"],
        "revision_rounds": result["revision_rounds"],
        "review_rounds": len(result["reviews"]),
        "max_review_rounds": result["max_review_rounds"],
        "materially_changed": result["materially_changed"],
        "unsupported_claims_before": classify_candidate_claims(
            candidate=ORIGINAL, source=SOURCE, user_request="Make the value concrete",
        ),
        "unsupported_claims_after": classify_candidate_claims(
            candidate=result["candidate"], source=SOURCE, user_request="Make the value concrete",
        ),
        "generated_item_version_created": False,
        "private_chain_of_thought_persisted": False,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    asyncio.run(run(args.output.resolve()))


if __name__ == "__main__":
    main()
