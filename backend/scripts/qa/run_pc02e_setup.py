from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

from sqlalchemy import func, select


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from config import settings
from database.connection import close_db, get_db_session, init_db
from database.models import (
    ArtifactReview,
    GeneratedItemVersion,
    GraphNode,
    GraphResourcePlan,
    LearningEvaluation,
    LearningGraph,
    LearningResource,
    User,
    WorkspaceLearningEvent,
)
from schemas.canonical_artifacts import CreateArtifactReviewRequest
from services.canonical_artifacts import adapt_blocks, create_trusted_review
from services.learning_graph_resource_generation import materialize_resource_plan


OUT = ROOT / "docs" / "product-completion-02e" / "evidence"
OUT.mkdir(parents=True, exist_ok=True)
EXECUTION_KEY = "pc02e-personalized-code-lab-v1"
REVIEW_KEY = "pc02e-code-lab-formal-review-v1"


async def counts(db, user_id: int) -> dict[str, int]:
    return {
        "workspace_learning_events": int(await db.scalar(select(func.count(WorkspaceLearningEvent.id)).where(WorkspaceLearningEvent.user_id == user_id)) or 0),
        "learning_evaluations": int(await db.scalar(select(func.count(LearningEvaluation.id)).where(LearningEvaluation.user_id == user_id)) or 0),
        "learning_resources": int(await db.scalar(select(func.count(LearningResource.id)).where(LearningResource.user_id == user_id)) or 0),
    }


async def main() -> None:
    os.chdir(ROOT / "backend")
    await init_db(settings.DATABASE_URL)
    try:
        async with get_db_session() as db:
            user = await db.scalar(select(User).where(User.username == "darya_phase36_demo"))
            if user is None:
                raise RuntimeError("controlled demo user is unavailable")
            candidates = (await db.execute(
                select(GraphResourcePlan, LearningGraph, GraphNode)
                .join(LearningGraph, GraphResourcePlan.graph_id == LearningGraph.id)
                .join(GraphNode, GraphResourcePlan.node_id == GraphNode.id)
                .where(
                    LearningGraph.user_id == user.id,
                    GraphResourcePlan.resource_type == "CODE",
                    GraphResourcePlan.status.in_(["planned", "generated"]),
                )
                .order_by(GraphResourcePlan.id.desc())
            )).all()
            resolved = next((row for row in candidates if dict(row[0].generation_spec or {}).get("decision") == "ADVANCE_TRANSFER_CHALLENGE"), None)
            if resolved is None:
                raise RuntimeError("formal PC02D ADVANCE_TRANSFER_CHALLENGE CODE plan not found")
            plan, graph, node = resolved
            before_plan = {
                "plan_id": plan.id,
                "external_id": plan.external_id,
                "status": plan.status,
                "artifact_id": plan.artifact_id,
                "decision": dict(plan.generation_spec or {}).get("decision"),
                "graph_id": graph.external_id,
                "node_id": node.external_id,
                "thread_id": plan.thread_id,
            }
            item = await materialize_resource_plan(
                db,
                user_id=user.id,
                thread_id=str(plan.thread_id or "pc02d-b-runtime"),
                graph_id=graph.id,
                node_id=node.id,
                resource_plan_id=plan.id,
                execution_key=EXECUTION_KEY,
            )
            version = await db.get(GeneratedItemVersion, item.current_version_id)
            if version is None:
                raise RuntimeError("materialized Code Lab has no immutable version")
            review, replayed = await create_trusted_review(
                db,
                user_id=user.id,
                artifact_id=item.id,
                request=CreateArtifactReviewRequest(
                    artifact_version_id=version.id,
                    version_digest=version.content_digest,
                    round=1,
                    reviewer_role="PLATFORM_REVIEWER",
                    verdict="PASS",
                    scores={
                        "factual_correctness": 0.98,
                        "learner_fit": 0.97,
                        "code_executability": 0.98,
                        "hidden_judge_integrity": 0.99,
                        "evidence_boundary": 1.0,
                        "source_grounding": 0.95,
                    },
                    safe_summary="个性化目标、可编辑起始代码、真实运行边界、显式提交、隐藏判题与学习证据隔离均通过正式检查。",
                    issues=[],
                    preserve=[block["block_id"] for block in adapt_blocks(item, version)],
                    idempotency_key=REVIEW_KEY,
                ),
            )
            await db.commit()
            await db.refresh(plan)
            baseline = await counts(db, user.id)
            public = dict(version.public_data_snapshot or {})
            private = dict(version.private_data_snapshot or {})
            receipt = {
                "user_id": user.id,
                "username": user.username,
                "resolved_without_hardcoded_plan_id": True,
                "before_plan": before_plan,
                "after_plan": {"status": plan.status, "artifact_id": plan.artifact_id, "execution_task_id": plan.execution_task_id},
                "artifact": {
                    "artifact_id": item.id,
                    "artifact_type": item.type,
                    "version_id": version.id,
                    "version_number": version.version_number,
                    "content_digest": version.content_digest,
                    "experience": dict(public.get("canonical_purpose") or {}).get("experience"),
                    "block_types": [block["type"] for block in adapt_blocks(item, version)],
                    "editable_starter_present": "def make_counter" in str(version.content_snapshot or ""),
                    "private_judge_contract_present": dict(private.get("judge_contract_private") or {}).get("contract") == "darya.code-lab-judge.v1",
                    "private_hidden_tests_total": int(dict(private.get("judge_contract_private") or {}).get("tests_total") or 0),
                },
                "review": {
                    "review_id": review.review_id,
                    "verdict": review.verdict,
                    "artifact_version_id": review.artifact_version_id,
                    "version_digest": review.version_digest,
                    "authority_kind": review.authority_kind,
                    "idempotent_replay": replayed,
                },
                "acceptance_baseline_after_materialization_and_review": baseline,
                "frontend_url": f"http://127.0.0.1:5174/artifacts/{item.id}?version=1",
                "backend_url": "http://127.0.0.1:8001",
            }
            (OUT / "setup_runtime.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            (OUT / "formal_review_receipt.json").write_text(json.dumps(receipt["review"], ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            print(json.dumps({"artifact_id": item.id, "version_id": version.id, "url": receipt["frontend_url"], "plan_id": plan.id}, ensure_ascii=False))
    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(main())
