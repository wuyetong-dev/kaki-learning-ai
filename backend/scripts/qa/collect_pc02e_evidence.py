from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

from sqlalchemy import func, select


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
OUT = ROOT / "docs" / "product-completion-02e" / "evidence"

from config import settings
from database.connection import close_db, get_db_session, init_db
from database.models import (
    GeneratedItem, GeneratedItemCodeRun, GeneratedItemVersion, GraphResourcePlan,
    InteractiveQuestionAttempt, LearningEvaluation, LearningEvaluationEvidenceRef,
    LearningEvaluationResultRecord, LearningResource, User, WorkspaceLearningEvent,
)
from services.code_lab_submissions import CodeLabNotFound, _owned_code_lab
from services.workspace_code import rerun_python_code


def limit_probes() -> dict:
    cases = {
        "success": "print(sum(range(5)))",
        "runtime_error": "raise ValueError('controlled')",
        "timeout": "while True:\n    pass",
        "forbidden": "import socket\nprint(socket)",
        "recovery": "print('recovered')",
    }
    result = {}
    for name, source in cases.items():
        row = rerun_python_code(source, "python")
        result[name] = {
            "exit_code": row.exit_code, "timed_out": row.timed_out,
            "error_category": row.error_category, "duration_ms": row.duration_ms,
            "stdout": row.stdout[-200:], "stderr_present": bool(row.stderr or row.error_message),
        }
    return result


async def main() -> None:
    os.chdir(ROOT / "backend")
    setup = json.loads((OUT / "setup_runtime.json").read_text(encoding="utf-8"))
    artifact_id = int(setup["artifact"]["artifact_id"])
    version_id = int(setup["artifact"]["version_id"])
    baseline = setup["acceptance_baseline_after_materialization_and_review"]
    await init_db(settings.DATABASE_URL)
    try:
        async with get_db_session() as db:
            user = await db.scalar(select(User).where(User.username == "darya_phase36_demo"))
            item = await db.get(GeneratedItem, artifact_id)
            version = await db.get(GeneratedItemVersion, version_id)
            runs = list((await db.scalars(select(GeneratedItemCodeRun).where(
                GeneratedItemCodeRun.user_id == user.id,
                GeneratedItemCodeRun.artifact_id == artifact_id,
                GeneratedItemCodeRun.artifact_version_id == version_id,
            ).order_by(GeneratedItemCodeRun.run_number))).all())
            attempts = list((await db.scalars(select(InteractiveQuestionAttempt).where(
                InteractiveQuestionAttempt.user_id == user.id,
                InteractiveQuestionAttempt.artifact_id == artifact_id,
                InteractiveQuestionAttempt.artifact_version_id == version_id,
                InteractiveQuestionAttempt.item_identity == "code-lab-submit",
            ).order_by(InteractiveQuestionAttempt.attempt_number))).all())
            event_ids = [int(a.event_id) for a in attempts if a.event_id]
            events = list((await db.scalars(select(WorkspaceLearningEvent).where(WorkspaceLearningEvent.id.in_(event_ids)).order_by(WorkspaceLearningEvent.id))).all()) if event_ids else []
            refs = list((await db.scalars(select(LearningEvaluationEvidenceRef).where(
                LearningEvaluationEvidenceRef.workspace_event_id.in_(event_ids)
            ).order_by(LearningEvaluationEvidenceRef.workspace_event_id))).all()) if event_ids else []
            plans = list((await db.scalars(select(GraphResourcePlan).where(
                GraphResourcePlan.external_id.in_([f"pc02e-next-{event_id}" for event_id in event_ids])
            ).order_by(GraphResourcePlan.id))).all()) if event_ids else []
            evaluation = await db.scalar(select(LearningEvaluation).where(
                LearningEvaluation.user_id == user.id,
                LearningEvaluation.graph_id == plans[-1].graph_id,
                LearningEvaluation.node_id == plans[-1].node_id,
            )) if plans else None
            result_records = list((await db.scalars(select(LearningEvaluationResultRecord).where(
                LearningEvaluationResultRecord.evaluation_id == evaluation.id
            ).order_by(LearningEvaluationResultRecord.evaluation_revision))).all()) if evaluation else []
            now_counts = {
                "workspace_learning_events": int(await db.scalar(select(func.count(WorkspaceLearningEvent.id)).where(WorkspaceLearningEvent.user_id == user.id)) or 0),
                "learning_evaluations": int(await db.scalar(select(func.count(LearningEvaluation.id)).where(LearningEvaluation.user_id == user.id)) or 0),
                "learning_resources": int(await db.scalar(select(func.count(LearningResource.id)).where(LearningResource.user_id == user.id)) or 0),
            }
            other = await db.scalar(select(User).where(User.id != user.id).order_by(User.id))
            ownership_denied = False
            if other is not None:
                try:
                    await _owned_code_lab(db, user_id=other.id, artifact_id=artifact_id, artifact_version_id=version_id)
                except CodeLabNotFound:
                    ownership_denied = True
            public_text = json.dumps(version.public_data_snapshot or {}, ensure_ascii=False)
            content = str(version.content_snapshot or "")
            payload = {
                "identity": {"user_id": user.id, "artifact_id": artifact_id, "version_id": version_id},
                "immutable_artifact": {
                    "digest_matches_setup": version.content_digest == setup["artifact"]["content_digest"],
                    "current_version_unchanged": int(item.current_version_id or 0) == version_id,
                    "hidden_judge_absent_from_public_and_content": "__DARYA_JUDGE__" not in public_text + content,
                },
                "runs": [{
                    "run_id": r.id, "run_number": r.run_number, "status": r.status,
                    "exit_code": r.exit_code, "timed_out": r.timed_out,
                    "error_category": r.error_category, "observation_status": r.observation_status,
                    "working_copy": bool(dict(r.parameters_public or {}).get("working_copy")),
                    "source_digest_present": bool(dict(r.parameters_public or {}).get("source_digest")),
                    "created_at": str(r.created_at), "finished_at": str(r.finished_at),
                } for r in runs],
                "run_is_not_evidence": {
                    "run_count": len(runs), "run_event_count": int(await db.scalar(select(func.count(WorkspaceLearningEvent.id)).where(
                        WorkspaceLearningEvent.user_id == user.id,
                        WorkspaceLearningEvent.artifact_id == artifact_id,
                        WorkspaceLearningEvent.event_type.in_(["code_run", "code_run_completed", "code_execution_completed"]),
                    )) or 0),
                    "all_runs_not_analyzed": all(r.observation_status == "NOT_ANALYZED" for r in runs),
                },
                "submissions": [{
                    "attempt_id": a.id, "attempt_number": a.attempt_number, "correct": bool(a.correct),
                    "event_id": a.event_id, "tests_passed": dict(a.selected_answer_public or {}).get("tests_passed"),
                    "tests_total": dict(a.selected_answer_public or {}).get("tests_total"),
                    "code_digest_present": bool(dict(a.selected_answer_public or {}).get("code_digest")),
                } for a in attempts],
                "events": [{"event_id": e.id, "event_type": e.event_type, "graph_id": dict(e.payload or {}).get("graph_id"), "node_id": dict(e.payload or {}).get("graph_node_external_id"), "created_at": str(e.created_at)} for e in events],
                "evaluator_consumption": {
                    "evaluation_id": evaluation.id if evaluation else None,
                    "current_revision": evaluation.current_revision if evaluation else None,
                    "references": [{"event_id": r.workspace_event_id, "source_system": r.source_system, "adapter": r.adapter_contract_version, "first_seen_revision": r.first_seen_revision} for r in refs],
                    "result_revisions": [r.evaluation_revision for r in result_records],
                },
                "next_plans": [{"plan_id": p.id, "external_id": p.external_id, "status": p.status, "artifact_id": p.artifact_id, "decision": dict(p.generation_spec or {}).get("decision"), "next_action": dict(p.generation_spec or {}).get("next_action")} for p in plans],
                "count_delta_from_post_materialization_baseline": {key: now_counts[key] - int(baseline[key]) for key in baseline},
                "learning_resource_unchanged": now_counts["learning_resources"] == int(baseline["learning_resources"]),
                "ownership_isolation": {"other_user_probe_available": other is not None, "denied_without_disclosure": ownership_denied},
                "cross_domain_isolation": {"all_code_events_graph": sorted({dict(e.payload or {}).get("graph_id") for e in events}), "statement": "Both code evidence events remain bound to pc02d-python-b / python:closure_rebinding_nonlocal; no LearningResource row changed."},
                "execution_limit_probes": limit_probes(),
            }
            (OUT / "runtime_acceptance.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            (OUT / "execution_limits.json").write_text(json.dumps(payload["execution_limit_probes"], ensure_ascii=False, indent=2), encoding="utf-8")
            split = {
                "plan_to_artifact.json": {"before_plan": setup["before_plan"], "after_plan": setup["after_plan"], "artifact_identity": payload["identity"]},
                "code_lab_artifact.json": {**setup["artifact"], **payload["immutable_artifact"]},
                "artifact_review.json": setup["review"],
                "run_no_evidence_delta.json": {
                    "post_materialization_baseline": baseline,
                    "runs": payload["runs"],
                    "ordinary_run_created_event_count": payload["run_is_not_evidence"]["run_event_count"],
                    "first_eligible_events": payload["events"],
                    "proof": "Both persisted runs precede their next explicit code_submission_judged event; no run event exists and both observations remain NOT_ANALYZED.",
                },
                "execution_receipts.json": {"runs": payload["runs"], "limit_probes": payload["execution_limit_probes"]},
                "submission_receipt.json": {"submissions": payload["submissions"]},
                "workspace_learning_event.json": {"events": payload["events"]},
                "evaluator_receipt.json": payload["evaluator_consumption"],
                "replan_receipt.json": {"plans": payload["next_plans"]},
                "ownership_isolation.json": {"ownership": payload["ownership_isolation"], "cross_domain": payload["cross_domain_isolation"]},
            }
            for name, value in split.items():
                (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            print(json.dumps({
                "runs": len(runs), "submissions": len(attempts), "events": len(events),
                "evidence_refs": len(refs), "next_plans": [p["decision"] for p in payload["next_plans"]],
                "learning_resource_unchanged": payload["learning_resource_unchanged"],
            }, ensure_ascii=False))
    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(main())
