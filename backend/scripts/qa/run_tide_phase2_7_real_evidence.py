"""Run bounded REAL_SOURCE_ACCEPTANCE for Phase 2.7 trust semantics."""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))

from services.tide_search_evidence import (
    DuckDuckGoHtmlProvider,
    SearchContext,
    build_evidence_bundle,
)


class LivePairProvider:
    """QA-only: merge two live searches to exercise an exact source relation."""

    name = "qa-live-duckduckgo-pair"

    def __init__(self, official_query: str, community_query: str, community_title: str):
        self.official_query = official_query
        self.community_query = community_query
        self.community_title = community_title.lower()

    async def search(self, query: str, limit: int = 8):
        provider = DuckDuckGoHtmlProvider()
        # Both are genuine provider calls. Run them together so the acceptance
        # scenario does not create an artificial decision/execution mismatch.
        if self.official_query == self.community_query:
            official_hits = community_hits = await provider.search(self.official_query, limit)
        else:
            official_hits, community_hits = await asyncio.gather(
                provider.search(self.official_query, limit),
                provider.search(self.community_query, limit),
            )
        official = next((hit for hit in official_hits if "openai.com" in hit.source and "community." not in hit.source), None)
        community = next((hit for hit in community_hits if self.community_title in hit.title.lower()), None)
        return [hit for hit in (official, community) if hit is not None]


SCENARIOS = [
    {
        "context": SearchContext(
        message="Python 3.14 latest official release",
        shared_perspective={"goal": "为课程选择当前受支持的 Python 版本"},
        workspace_object={"purpose": "核对发布状态后再更新学习材料"},
        ),
        "provider": None,
        "force_search": False,
        "expected_relationship": "NOT_COMPARABLE",
        "label": "production_search_decision",
    },
    {
        "context": SearchContext(message="Compare an official retention policy with a Reddit question"),
        "provider": LivePairProvider(
            "site:developers.openai.com API data retention",
            "Privacy of OpenAI API Retention requests Reddit",
            "Privacy of OpenAI API",
        ),
        "force_search": True,
        "expected_relationship": "NOT_COMPARABLE",
        "label": "question_only_not_comparable",
    },
    {
        "context": SearchContext(message="Compare official retention policy with Reddit developer experience"),
        "provider": LivePairProvider(
            "OpenAI API data controls stronger privacy guarantees Reddit",
            "OpenAI API data controls stronger privacy guarantees Reddit",
            "I'd use the API more",
        ),
        "force_search": True,
        "expected_relationship": "DIFFERENT_LAYER",
        "label": "official_and_experience_different_layer",
    },
    {
        "context": SearchContext(message="current OpenAI official response retention versus community contradiction"),
        "provider": LivePairProvider(
            "OpenAI Responses API 30 day retention platform logs not deleted",
            "OpenAI Responses API 30 day retention platform logs not deleted",
            "not being deleted after 30 days",
        ),
        "force_search": False,
        "expected_relationship": "DIFFERENT_LAYER",
        "label": "compatible_at_least_and_present_after",
    },
]


async def main() -> int:
    results = []
    for scenario in SCENARIOS:
        context = scenario["context"]
        bundle = await build_evidence_bundle(
            context,
            scenario["provider"],
            force_search=scenario["force_search"],
        )
        expected_decision = "QA_FORCED_SEARCH" if scenario["force_search"] else "SEARCH"
        results.append({
            "label": scenario["label"],
            "question": context.message,
            "context": {
                "shared_perspective": context.shared_perspective,
                "workspace_object": context.workspace_object,
            },
            "bundle": bundle.public_dict(),
            "contract_review": {
                "expected_relationship": scenario["expected_relationship"],
                "relationship_matches": bundle.source_relationship == scenario["expected_relationship"],
                "decision_matches_execution": bundle.search_decision == expected_decision and bundle.search_executed,
                "forced_search_is_explicit": not scenario["force_search"] or "QA_FORCED_SEARCH" in bundle.intent_reason,
            },
            "human_review": {
                "useful_new_information": bool(bundle.sources),
                "conclusion_understandable": bool(bundle.conclusion_hint),
                "trust_reason_visible": all(bool(source.trust_reason) for source in bundle.sources),
                "uncertainty_handled": bundle.status in {"SUPPORTED", "PARTIALLY_SUPPORTED", "CONFLICTING", "UNVERIFIED"},
                "research_for_user_not_result_dump": len(bundle.sources) <= 3,
            },
        })
    payload = {
        "phase": "2.7",
        "acceptance_type": "REAL_SOURCE_ACCEPTANCE",
        "network_mode": "real",
        "scenario_count": len(results),
        "results": results,
        "pass": all(
            item["bundle"]["search_executed"]
            and item["bundle"]["sources"]
            and all(item["contract_review"].values())
            and all(item["human_review"].values())
            for item in results
        ),
    }
    output = BACKEND.parent / "codex_delivery" / "DARYA_TRUST_SEMANTICS_FINAL_PATCH" / "evidence" / "real-source-acceptance.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(output)
    print(json.dumps({
        "pass": payload["pass"],
        "relationships": [item["bundle"]["source_relationship"] for item in results],
        "decisions": [item["bundle"]["search_decision"] for item in results],
    }, ensure_ascii=False))
    return 0 if payload["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
