"""REAL_SOURCE_ACCEPTANCE for the active evidence retrieval patch."""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
ROOT = BACKEND.parent
sys.path.insert(0, str(BACKEND))

from services.tide_search_evidence import (
    DuckDuckGoHtmlProvider,
    SearchContext,
    build_evidence_bundle,
)


class RecordingLiveProvider:
    name = "duckduckgo-html-lite-recorded"

    def __init__(self) -> None:
        self.delegate = DuckDuckGoHtmlProvider()
        self.queries: list[str] = []

    async def search(self, query: str, limit: int = 8):
        self.queries.append(query)
        return await self.delegate.search(query, limit)


async def run(label: str, message: str) -> dict:
    provider = RecordingLiveProvider()
    bundle = await build_evidence_bundle(SearchContext(message=message), provider)
    return {
        "label": label,
        "message": message,
        "queries_sent_to_real_provider": provider.queries,
        "bundle": bundle.public_dict(),
        "real_urls": [source.url for source in bundle.sources],
        "query_trace_matches_provider": provider.queries == [round_.query for round_ in bundle.retrieval_rounds],
    }


async def main() -> int:
    results = [
        await run("official_threshold", "Python 3.14 latest official release"),
        await run("active_corroboration_or_bounded_fallback", "verify current Anthropic employee count evidence"),
    ]
    checks = {
        "real_provider_returned_sources": all(item["real_urls"] for item in results),
        "real_queries_are_auditable": all(item["query_trace_matches_provider"] for item in results),
        "at_least_one_real_threshold_answer": any(item["bundle"]["review_disposition"] == "ANSWER" for item in results),
        "active_loop_or_direct_stop_observed": all(1 <= len(item["queries_sent_to_real_provider"]) <= 3 for item in results),
        "no_fixture_scheme_in_real_sources": all(
            not url.startswith("fixture://")
            for item in results
            for url in item["real_urls"]
        ),
    }
    payload = {
        "acceptance_type": "REAL_SOURCE_ACCEPTANCE",
        "fixture": False,
        "web_evidence": True,
        "provider": "DuckDuckGoHtmlProvider",
        "checks": checks,
        "pass": all(checks.values()),
        "results": results,
    }
    output = ROOT / "codex_delivery" / "DARYA_ACTIVE_EVIDENCE_RETRIEVAL_PATCH" / "evidence" / "real-source-acceptance.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(output)
    print(json.dumps({
        "pass": payload["pass"],
        "rounds": [len(item["queries_sent_to_real_provider"]) for item in results],
        "dispositions": [item["bundle"]["review_disposition"] for item in results],
    }, ensure_ascii=False))
    return 0 if payload["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
