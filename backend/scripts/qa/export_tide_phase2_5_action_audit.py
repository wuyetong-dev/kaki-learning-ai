"""Export one Phase 2.5 QA action's private audit into an explicit evidence file."""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import sys

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from config import settings
from database.models import GeneratedItemVersion, TideArtifactAction
from services.tide_artifact_action import public_artifact_action


async def export(thread_id: str, user_id: int, output: Path) -> None:
    engine = create_async_engine(settings.DATABASE_URL, pool_pre_ping=True)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as db:
            action = (await db.execute(
                select(TideArtifactAction)
                .where(
                    TideArtifactAction.thread_id == thread_id,
                    TideArtifactAction.user_id == user_id,
                )
                .order_by(desc(TideArtifactAction.created_at), desc(TideArtifactAction.id))
                .limit(1)
            )).scalar_one_or_none()
            if action is None:
                raise RuntimeError("No artifact action found for the requested QA thread.")
            source = await db.get(GeneratedItemVersion, action.source_version_id)
            private = dict(action.candidate_payload or {})
            audit = dict(private.get("quality_gate_audit") or {})
            payload = {
                "contract": "DARYA_ARTIFACT_QUALITY_GATE_V1",
                "thread_id": thread_id,
                "action": public_artifact_action(action),
                "source_version": {
                    "id": source.id if source else None,
                    "version_number": source.version_number if source else None,
                    "content": source.content_snapshot if source else None,
                },
                "original_candidate": audit.get("original_candidate"),
                "reviewer_judgments": audit.get("reviews") or [],
                "revised_candidate": audit.get("final_candidate"),
                "revision_rounds": audit.get("revision_rounds", 0),
                "max_review_rounds": audit.get("max_review_rounds", 2),
                "materially_changed": bool(audit.get("materially_changed")),
                "private_chain_of_thought_persisted": False,
            }
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--thread-id", required=True)
    parser.add_argument("--user-id", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    asyncio.run(export(args.thread_id, args.user_id, args.output.resolve()))


if __name__ == "__main__":
    main()
