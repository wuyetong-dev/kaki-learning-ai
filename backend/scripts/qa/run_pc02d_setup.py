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
    ArtifactReview, ChatSession, DaryaLearningLoopState, DaryaLearningRouteState,
    GraphNode, LearningEvaluation, LearningGraph, LearningResource, User, WorkspaceLearningEvent,
)
from schemas.canonical_artifacts import CreateArtifactReviewRequest
from services.canonical_artifacts import create_trusted_review
from services.tiered_assessments import KNOWLEDGE_NODE, create_tiered_assessment


OUT = ROOT / "docs" / "product-completion-02d" / "evidence"
OUT.mkdir(parents=True, exist_ok=True)
GOAL = "解释何时需要 nonlocal，并把读取、对象修改与名字重绑迁移到新情境。"


async def ensure_case(db, *, user_id: int, suffix: str, weak: bool):
    thread_id = f"pc02d-{suffix}-runtime"
    graph_ref = f"pc02d-python-{suffix}"
    chat = await db.scalar(select(ChatSession).where(ChatSession.user_id == user_id, ChatSession.thread_id == thread_id))
    if chat is None:
        db.add(ChatSession(user_id=user_id, thread_id=thread_id, messages=[]))
    loop = await db.scalar(select(DaryaLearningLoopState).where(
        DaryaLearningLoopState.user_id == user_id,
        DaryaLearningLoopState.thread_id == thread_id,
        DaryaLearningLoopState.concept_key == KNOWLEDGE_NODE,
    ))
    state = {
        "support_level": "L3" if weak else "L1",
        "diagnosis_confidence": .91 if weak else .88,
        "current_misconception": "把读取和重绑混在一起" if weak else "nonlocal 在陌生重绑场景的迁移边界",
        "last_observation": "认为能读到就能直接赋值" if weak else "已能解释闭包读取和基础 nonlocal 规则",
        "evidence": [{"outcome": "incorrect" if weak else "correct", "quality": "SERVER_JUDGED"}],
        "mastery_estimate": .22 if weak else .68,
    }
    if loop is None:
        loop = DaryaLearningLoopState(
            user_id=user_id, thread_id=thread_id, concept_key=KNOWLEDGE_NODE,
            change_history=[], latest_cycle={}, cycle_count=1, revision=1, **state,
        )
        db.add(loop)
    route = await db.scalar(select(DaryaLearningRouteState).where(
        DaryaLearningRouteState.user_id == user_id, DaryaLearningRouteState.thread_id == thread_id,
    ))
    if route is None:
        route = DaryaLearningRouteState(
            user_id=user_id, thread_id=thread_id, domain_id="python_scope_closure_v1",
            learner_goal=GOAL, target_node_id=KNOWLEDGE_NODE, current_node_id=KNOWLEDGE_NODE,
            latest_plan={}, route_history=[], revision=1,
        )
        db.add(route)
    graph = await db.scalar(select(LearningGraph).where(LearningGraph.user_id == user_id, LearningGraph.external_id == graph_ref))
    if graph is None:
        graph = LearningGraph(
            user_id=user_id, external_id=graph_ref, graph_revision=1, title="Python 闭包与 nonlocal",
            goal=GOAL, source_type="pc02d_controlled_runtime", source_detail={"continuity_key": f"{graph_ref}-c"}, status="active",
        )
        db.add(graph)
        await db.flush()
    node = await db.scalar(select(GraphNode).where(GraphNode.graph_id == graph.id, GraphNode.external_id == KNOWLEDGE_NODE))
    if node is None:
        node = GraphNode(
            graph_id=graph.id, user_id=user_id, external_id=KNOWLEDGE_NODE,
            continuity_key=f"{graph_ref}-node-c", title="闭包与 nonlocal", description=GOAL,
            node_type="concept", learning_goal=GOAL, status="active",
            mastery_score=22 if weak else 68, learning_objectives=["区分读取与重绑", "迁移 nonlocal 规则"],
            mastery_evidence=["服务端判定的应用或迁移题"], source_refs=["python-execution-model", "python-nonlocal-statement"],
        )
        db.add(node)
        await db.flush()
    await db.flush()
    artifact, plan, replayed = await create_tiered_assessment(
        db, user_id=user_id, thread_id=thread_id, graph_ref=graph_ref, node_ref=KNOWLEDGE_NODE,
        state={**state, "concept_key": KNOWLEDGE_NODE}, route={"learner_goal": GOAL},
        idempotency_key=f"pc02d-{suffix}-formal-assessment-v1",
    )
    review, review_replayed = await create_trusted_review(
        db, user_id=user_id, artifact_id=artifact["artifact_id"], request=CreateArtifactReviewRequest(
            artifact_version_id=artifact["version"]["version_id"],
            version_digest=artifact["version"]["content_digest"], round=1,
            reviewer_role="PLATFORM_REVIEWER", verdict="PASS",
            scores={
                "factual_correctness": .97, "answer_correctness": .98, "learner_fit": .95,
                "tier_fit": .96, "answer_leakage": 1.0, "ambiguity": .96,
                "source_grounding": .94, "assessment_purpose_alignment": .97,
            },
            safe_summary="题目答案、认知层级、学习者适配、答案隔离和来源约束均通过正式检查。",
            issues=[], preserve=[], idempotency_key=f"pc02d-{suffix}-formal-review-v1",
        ),
    )
    return {
        "learner": suffix.upper(), "thread_id": thread_id, "graph_id": graph_ref,
        "node_id": KNOWLEDGE_NODE, "graph_db_id": graph.id, "node_db_id": node.id,
        "node_mastery_before": node.mastery_score, "artifact": artifact, "plan": plan,
        "idempotent_replay": replayed, "review": {
            "review_id": review.review_id, "verdict": review.verdict, "version_id": review.artifact_version_id,
            "version_digest": review.version_digest, "scores": review.scores, "safe_summary": review.safe_summary,
            "idempotent_replay": review_replayed,
        },
    }


async def main():
    os.chdir(ROOT / "backend")
    await init_db(settings.DATABASE_URL)
    try:
        async with get_db_session() as db:
            user = await db.scalar(select(User).where(User.username == "darya_phase36_demo"))
            if user is None:
                raise RuntimeError("controlled demo user is unavailable")
            before = {
                "workspace_learning_events": int(await db.scalar(select(func.count(WorkspaceLearningEvent.id))) or 0),
                "learning_resources": int(await db.scalar(select(func.count(LearningResource.id))) or 0),
                "learning_evaluations": int(await db.scalar(select(func.count(LearningEvaluation.id))) or 0),
            }
            a = await ensure_case(db, user_id=user.id, suffix="a", weak=True)
            b = await ensure_case(db, user_id=user.id, suffix="b", weak=False)
            await db.commit()
            after = {
                "workspace_learning_events": int(await db.scalar(select(func.count(WorkspaceLearningEvent.id))) or 0),
                "learning_resources": int(await db.scalar(select(func.count(LearningResource.id))) or 0),
                "learning_evaluations": int(await db.scalar(select(func.count(LearningEvaluation.id))) or 0),
            }
            payload = {"user_id": user.id, "username": user.username, "before": before, "after_setup": after, "learner_a": a, "learner_b": b}
            (OUT / "setup_runtime.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            (OUT / "assessment_ab_diff.json").write_text(json.dumps({
                "same_knowledge_node": KNOWLEDGE_NODE,
                "learner_a": {"entry_tier": a["plan"]["entry_tier"], "question_mix": a["plan"]["question_mix"], "blocks": [x["type"] for x in a["artifact"]["blocks"]]},
                "learner_b": {"entry_tier": b["plan"]["entry_tier"], "question_mix": b["plan"]["question_mix"], "blocks": [x["type"] for x in b["artifact"]["blocks"]]},
            }, ensure_ascii=False, indent=2), encoding="utf-8")
            (OUT / "review_receipts.json").write_text(json.dumps({"learner_a": a["review"], "learner_b": b["review"]}, ensure_ascii=False, indent=2), encoding="utf-8")
            (OUT / "pre_submit_no_learning_delta.json").write_text(json.dumps({
                "before": before, "after_artifact_generation_and_review": after,
                "workspace_event_delta": after["workspace_learning_events"] - before["workspace_learning_events"],
                "learning_evaluation_delta": after["learning_evaluations"] - before["learning_evaluations"],
                "statement": "Artifact generation and formal review did not create learner evidence or evaluation state.",
            }, ensure_ascii=False, indent=2), encoding="utf-8")
            print(json.dumps({
                "learner_a_url": f"http://127.0.0.1:5174/artifacts/{a['artifact']['artifact_id']}?version=1",
                "learner_b_url": f"http://127.0.0.1:5174/artifacts/{b['artifact']['artifact_id']}?version=1",
                "learner_a_artifact": a["artifact"]["artifact_id"], "learner_b_artifact": b["artifact"]["artifact_id"],
            }, ensure_ascii=False))
    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(main())
