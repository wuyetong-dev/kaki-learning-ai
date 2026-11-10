"""Deterministic acceptance for the bounded DARYA evidence policy.

All sources in this file are fixtures. They prove policy transitions only and
must never be presented as real web evidence or citations.
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
ROOT = BACKEND.parent
sys.path.insert(0, str(BACKEND))

from services.tide_search_evidence import (
    EvidenceSource,
    SearchContext,
    SearchHit,
    build_evidence_bundle,
    detect_source_relationship,
    enforce_evidence_response,
)


class SequencedFixtureProvider:
    name = "fixture-sequenced-provider"

    def __init__(self, rounds: list[list[SearchHit]]):
        self.rounds = rounds
        self.queries: list[str] = []

    async def search(self, query: str, limit: int = 8) -> list[SearchHit]:
        self.queries.append(query)
        return self.rounds[min(len(self.queries) - 1, len(self.rounds) - 1)]


def source(title: str, url: str, excerpt: str, host: str, published_at: str | None = None) -> SearchHit:
    return SearchHit(title, url, excerpt, host, published_at)


async def main() -> int:
    primary_provider = SequencedFixtureProvider([
        [source(
            "Launch permit requirements overview",
            "fixture://weak/overview",
            "An overview of launch permit requirements.",
            "weak.invalid",
        )],
        [source(
            "Official launch permit requirements",
            "https://fixture.agency.gov/launch-permit",
            "The launch permit requirements apply to current applicants.",
            "fixture.agency.gov",
        )],
    ])
    primary = await build_evidence_bundle(
        SearchContext(message="latest official launch permit requirements"),
        primary_provider,
    )

    corroboration_provider = SequencedFixtureProvider([
        [source(
            "Satellite launch schedule verified",
            "https://fixture.reuters.com/space/schedule",
            "The satellite launch schedule is planned for this year.",
            "reuters.com",
            "2026-08-20",
        )],
        [source(
            "Satellite launch schedule confirmation",
            "https://fixture.bbc.com/news/space-schedule",
            "An independent report confirms the satellite launch schedule.",
            "bbc.com",
            "2026-08-21",
        )],
    ])
    corroboration = await build_evidence_bundle(
        SearchContext(message="verify current satellite launch schedule evidence"),
        corroboration_provider,
    )

    conflict_provider = SequencedFixtureProvider([[
        source(
            "Official applicant requirement",
            "https://fixture.agency.gov/apply",
            "The portfolio is required for current applicants.",
            "fixture.agency.gov",
        ),
        source(
            "Community applicant experience",
            "https://fixture.community.invalid/apply/1",
            "In my experience, applicants are not required to submit the portfolio.",
            "reddit.com",
        ),
    ]])
    conflict = await build_evidence_bundle(
        SearchContext(message="current official applicant requirement reddit experience"),
        conflict_provider,
    )

    empty_provider = SequencedFixtureProvider([[]])
    empty = await build_evidence_bundle(
        SearchContext(message="latest launch policy"),
        empty_provider,
    )
    useful_raw = "[tide_center]\n一般来说，可以先确认主管机构、适用地区和生效日期。\n[/tide_center]"
    useful_checked = enforce_evidence_response(useful_raw, empty)

    internal_provider = SequencedFixtureProvider([[]])
    internal = await build_evidence_bundle(
        SearchContext(
            message="我们当前的项目目标是什么？",
            shared_perspective={"goal": "完成 DARYA 证据检索闭环"},
            workspace_object={"purpose": "保留已接受产品边界"},
        ),
        internal_provider,
    )

    fake_checked = enforce_evidence_response(
        "[tide_center]\n见 https://fake.invalid/doc 和 https://fixture.agency.gov/launch-permit\n[/tide_center]",
        primary,
    )

    now = "2026-08-26T00:00:00+00:00"
    compatible = detect_source_relationship([
        EvidenceSource(
            "Official retention rule", "fixture://official/compatible", "fixture", "Data is retained for at least 30 days.",
            "primary", "fixture", now,
        ),
        EvidenceSource(
            "Community retention experience", "fixture://community/compatible", "reddit.com", "Data was still present after 30 days.",
            "community", "fixture", now, claim_type="EXPERIENCE",
        ),
    ])[0]
    incompatible = detect_source_relationship([
        EvidenceSource(
            "Official retention limit", "fixture://official/conflict", "fixture", "Data is deleted no later than 30 days.",
            "primary", "fixture", now,
        ),
        EvidenceSource(
            "Community retention conflict", "fixture://community/conflict", "reddit.com", "Data remained stored after 45 days.",
            "community", "fixture", now, claim_type="EXPERIENCE",
        ),
    ])[0]

    checks = {
        "A_first_insufficient_triggers_second": len(primary.retrieval_rounds) == 2 and not primary.retrieval_rounds[0].sufficient,
        "B_second_strategy_is_distinct": len(set(primary_provider.queries)) == 2 and primary.retrieval_rounds[1].strategy == "FIND_PRIMARY_SOURCE",
        "C_primary_reaches_threshold": primary.sufficient and primary.review_disposition == "ANSWER" and primary.status == "SUPPORTED",
        "D_independent_corroboration": corroboration.sufficient and corroboration.retrieval_rounds[1].strategy == "INDEPENDENT_CORROBORATION",
        "E_conflict_targets_clarification": conflict.source_relationship == "CONFLICTING" and conflict.retrieval_rounds[1].strategy == "TARGET_CONFLICT_CLARIFICATION",
        "F_loop_is_bounded": len(empty.retrieval_rounds) == 3 and empty.bounded_exhausted,
        "G_failure_keeps_useful_answer": "不要据此做不可逆动作" in useful_checked and "仍未取得可核对来源" in useful_checked and "一般来说，可以先确认" not in useful_checked,
        "H_internal_context_skips_search": internal.search_decision == "SKIP" and not internal_provider.queries,
        "I_fake_url_guard": "fake.invalid" not in fake_checked and "fixture.agency.gov/launch-permit" in fake_checked,
        "J_trust_semantics": compatible == "DIFFERENT_LAYER" and incompatible == "CONFLICTING",
    }
    payload = {
        "acceptance_type": "DETERMINISTIC_POLICY_TEST",
        "fixture": True,
        "web_evidence": False,
        "checks": checks,
        "pass": all(checks.values()),
        "decisive_evidence": {
            "primary_threshold_flow": primary.public_dict(),
            "primary_queries": primary_provider.queries,
            "corroboration_flow": corroboration.public_dict(),
            "corroboration_queries": corroboration_provider.queries,
            "conflict_flow": conflict.public_dict(),
            "bounded_failure_flow": empty.public_dict(),
            "bounded_failure_checked_answer": useful_checked,
            "trusted_internal_context": internal.public_dict(),
            "fake_url_checked_answer": fake_checked,
            "trust_relationships": {"compatible": compatible, "incompatible": incompatible},
        },
    }
    output = ROOT / "codex_delivery" / "DARYA_ACTIVE_EVIDENCE_RETRIEVAL_PATCH" / "evidence" / "deterministic-policy-test.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(output)
    print(json.dumps({"pass": payload["pass"], "checks": checks}, ensure_ascii=False))
    return 0 if payload["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
