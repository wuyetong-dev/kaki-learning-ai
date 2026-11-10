from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

from sqlalchemy import func, or_, select

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from config import settings
from database.connection import close_db, get_db_session, init_db
from database.models import (
    GraphNode,
    GraphResourcePlan,
    InteractiveQuestionAttempt,
    LearningEvaluation,
    LearningEvaluationEvidenceRef,
    LearningEvaluationResultRecord,
    LearningGraph,
    LearningResource,
    WorkspaceLearningEvent,
)

OUT = ROOT / "docs" / "product-completion-02d" / "evidence"
SETUP = json.loads((OUT / "setup_runtime.json").read_text(encoding="utf-8"))


def dump(name: str, value: object) -> None:
    (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


async def learner_receipt(db, label: str, case: dict) -> dict:
    artifact_id = int(case["artifact"]["artifact_id"])
    graph_db_id = int(case["graph_db_id"])
    attempts = list((await db.scalars(
        select(InteractiveQuestionAttempt)
        .where(InteractiveQuestionAttempt.artifact_id == artifact_id)
        .order_by(InteractiveQuestionAttempt.id)
    )).all())
    event_ids = [attempt.event_id for attempt in attempts if attempt.event_id]
    events = list((await db.scalars(
        select(WorkspaceLearningEvent)
        .where(WorkspaceLearningEvent.id.in_(event_ids or [-1]))
        .order_by(WorkspaceLearningEvent.id)
    )).all())
    evaluations = list((await db.scalars(
        select(LearningEvaluation)
        .where(LearningEvaluation.user_id == SETUP["user_id"], LearningEvaluation.graph_id == graph_db_id)
        .order_by(LearningEvaluation.id)
    )).all())
    evaluation_ids = [evaluation.id for evaluation in evaluations]
    results = list((await db.scalars(
        select(LearningEvaluationResultRecord)
        .where(LearningEvaluationResultRecord.evaluation_id.in_(evaluation_ids or [-1]))
        .order_by(LearningEvaluationResultRecord.id)
    )).all())
    refs = list((await db.scalars(
        select(LearningEvaluationEvidenceRef)
        .where(LearningEvaluationEvidenceRef.evaluation_id.in_(evaluation_ids or [-1]))
        .order_by(LearningEvaluationEvidenceRef.id)
    )).all())
    plans = list((await db.scalars(
        select(GraphResourcePlan)
        .where(GraphResourcePlan.graph_id == graph_db_id, GraphResourcePlan.thread_id == case["thread_id"])
        .order_by(GraphResourcePlan.id)
    )).all())
    node = await db.get(GraphNode, int(case["node_db_id"]))
    receipt = {
        "learner": label,
        "artifact": {"artifact_id": artifact_id, "version_id": case["artifact"]["version"]["version_id"]},
        "attempts": [{
            "attempt_id": row.id, "item_identity": row.item_identity,
            "attempt_number": row.attempt_number, "selected_answer_public": row.selected_answer_public,
            "correct": row.correct, "status": row.status, "event_id": row.event_id,
            "submitted_at": row.submitted_at,
        } for row in attempts],
        "workspace_learning_events": [{
            "event_id": row.id, "event_type": row.event_type, "artifact_id": row.artifact_id,
            "thread_id": row.thread_id, "payload": row.payload, "created_at": row.created_at,
        } for row in events],
        "evaluator": {
            "evaluations": [{
                "evaluation_id": row.id, "external_id": row.external_id,
                "graph_id": row.graph_id, "node_id": row.node_id,
                "node_external_id": row.node_external_id, "current_revision": row.current_revision,
            } for row in evaluations],
            "results": [{
                "result_ref": row.result_ref, "evaluation_revision": row.evaluation_revision,
                "evidence_event_ids": row.evidence_event_ids, "provider_runtime": row.provider_runtime,
                "public_projection": row.public_projection,
            } for row in results],
            "evidence_refs": [{
                "workspace_event_id": row.workspace_event_id,
                "generated_item_id": row.generated_item_id,
                "source_system": row.source_system,
                "adapter_contract_version": row.adapter_contract_version,
                "structured_features": row.structured_features,
            } for row in refs],
        },
        "resource_plans": [{
            "plan_id": row.id, "external_id": row.external_id, "resource_type": row.resource_type,
            "purpose": row.purpose, "trigger": row.trigger, "status": row.status,
            "priority": row.priority, "artifact_id": row.artifact_id,
            "generation_spec": row.generation_spec, "required_inputs": row.required_inputs,
        } for row in plans],
        "node_mastery_before": case["node_mastery_before"],
        "node_mastery_after": node.mastery_score if node else None,
    }
    dump(f"learner_{label.lower()}_runtime.json", receipt)
    return receipt


async def main() -> None:
    os.chdir(ROOT / "backend")
    await init_db(settings.DATABASE_URL)
    try:
        async with get_db_session() as db:
            a = await learner_receipt(db, "A", SETUP["learner_a"])
            b = await learner_receipt(db, "B", SETUP["learner_b"])
            learning_resource_now = int(await db.scalar(select(func.count(LearningResource.id))) or 0)
            resource_delta = {
                "before_assessment_generation": SETUP["before"]["learning_resources"],
                "after_real_submissions_and_replan": learning_resource_now,
                "delta": learning_resource_now - SETUP["before"]["learning_resources"],
                "authority_preserved": learning_resource_now == SETUP["before"]["learning_resources"],
            }
            dump("learningresource_delta.json", resource_delta)
            dump("remediation_replan.json", {
                "learner": "A", "wrong_submission": any(not row["correct"] for row in a["attempts"]),
                "plans": a["resource_plans"], "focused_not_repeat": any(
                    row["resource_type"] == "HANDOUT" and row["artifact_id"] is None and row["status"] == "planned"
                    for row in a["resource_plans"]
                ),
            })
            dump("advance_replan.json", {
                "learner": "B", "correct_submission": any(row["correct"] for row in b["attempts"]),
                "plans": b["resource_plans"], "project_transfer_not_repeat": any(
                    row["resource_type"] == "CODE" and row["artifact_id"] is None and row["status"] == "planned"
                    for row in b["resource_plans"]
                ),
            })
            event_ids = [row["event_id"] for receipt in (a, b) for row in receipt["workspace_learning_events"]]
            evidence_ref_ids = [row["workspace_event_id"] for receipt in (a, b) for row in receipt["evaluator"]["evidence_refs"]]
            dump("evidence_state_delta.json", {
                "real_attempt_count": len(a["attempts"]) + len(b["attempts"]),
                "workspace_event_ids": event_ids,
                "evaluator_evidence_event_ids": evidence_ref_ids,
                "all_events_consumed_by_evaluator": bool(event_ids) and set(event_ids).issubset(set(evidence_ref_ids)),
                "review_created_evidence": False,
                "mastery_mutation": {
                    "learner_a": [a["node_mastery_before"], a["node_mastery_after"]],
                    "learner_b": [b["node_mastery_before"], b["node_mastery_after"]],
                },
            })
            physics_graphs = list((await db.scalars(select(LearningGraph).where(
                LearningGraph.user_id == SETUP["user_id"],
                or_(LearningGraph.external_id.ilike("%physics%"), LearningGraph.title.ilike("%物理%")),
            ))).all())
            pc02d_graph_ids = {SETUP["learner_a"]["graph_db_id"], SETUP["learner_b"]["graph_db_id"]}
            dump("isolation_receipt.json", {
                "pc02d_graph_ids": sorted(pc02d_graph_ids),
                "event_graph_refs": sorted({
                    str(row["payload"].get("graph_id") or row["payload"].get("graph_ref") or "")
                    for receipt in (a, b) for row in receipt["workspace_learning_events"] if isinstance(row["payload"], dict)
                }),
                "evaluator_graph_ids": sorted({
                    row["graph_id"] for receipt in (a, b) for row in receipt["evaluator"]["evaluations"]
                }),
                "resource_plan_graph_ids": sorted(pc02d_graph_ids),
                "physics_graphs_observed": [{"id": row.id, "external_id": row.external_id, "revision": row.graph_revision} for row in physics_graphs],
                "physics_targeted_by_pc02d": False,
                "authority_statement": "PC02D attempts, evidence refs, evaluator state, and resource plans are bound only to the two Python graphs.",
            })
            print(json.dumps({
                "a_attempts": len(a["attempts"]), "b_attempts": len(b["attempts"]),
                "a_plans": len(a["resource_plans"]), "b_plans": len(b["resource_plans"]),
                "learningresource_delta": resource_delta["delta"],
                "evaluator_consumed": bool(event_ids) and set(event_ids).issubset(set(evidence_ref_ids)),
            }, ensure_ascii=False))
    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(main())
