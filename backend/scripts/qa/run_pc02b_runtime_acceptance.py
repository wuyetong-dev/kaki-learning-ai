"""Bounded real-runtime acceptance for PC02B. Emits safe JSON only."""
from __future__ import annotations

import asyncio
import json
import sqlite3
import sys
from pathlib import Path

import httpx
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from utils.auth import create_token
from schemas.canonical_artifacts import CreateArtifactReviewRequest
from services.canonical_artifacts import create_trusted_review


BASE = "http://127.0.0.1:8001"
DB = BACKEND_ROOT / "ml_learning.db"
OLD_HANDOUT_ID = 66


def counts() -> dict[str, int]:
    connection = sqlite3.connect(DB)
    try:
        names = [
            "generated_items", "generated_item_versions", "learning_resources",
            "workspace_learning_events", "artifact_reviews", "artifact_lineage_edges",
        ]
        return {name: connection.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] for name in names}
    finally:
        connection.close()


def owner_identity(user_id: int) -> tuple[str, str]:
    connection = sqlite3.connect(DB)
    try:
        row = connection.execute("SELECT username FROM users WHERE id=?", (user_id,)).fetchone()
        if row is None:
            raise RuntimeError(f"fixture user {user_id} is unavailable")
        return row[0], create_token(user_id, row[0])
    finally:
        connection.close()


def request(client: httpx.Client, method: str, path: str, token: str, **kwargs):
    response = client.request(method, BASE + path, headers={"Authorization": f"Bearer {token}"}, **kwargs)
    if response.status_code >= 400:
        raise RuntimeError(f"{method} {path} failed status={response.status_code} body={response.text[:500]}")
    return response.json()


def trusted_review(user_id: int, artifact_id: int, payload: dict) -> dict:
    """Exercise the server-internal review authority, never a learner-controlled API field."""
    async def write() -> dict:
        engine = create_async_engine("sqlite+aiosqlite:///" + DB.as_posix())
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as db:
            row, replayed = await create_trusted_review(
                db, user_id=user_id, artifact_id=artifact_id,
                request=CreateArtifactReviewRequest(**payload),
                reviewer_role="PLATFORM_REVIEWER",
                provider="pc02b-runtime-trusted-reviewer",
                model="pc02b-rubric-v1",
            )
            await db.commit()
            result = {
                "data": {
                    "review_id": row.review_id,
                    "verdict": row.verdict,
                    "authority": "FORMAL" if row.authority_kind == "TRUSTED_REVIEWER" else "OWNER_REQUEST",
                },
                "idempotent_replay": replayed,
            }
        await engine.dispose()
        return result
    return asyncio.run(write())


def main() -> None:
    owner_name, owner_token = owner_identity(1)
    _other_name, other_token = owner_identity(2)
    before = counts()
    with httpx.Client(timeout=30.0) as client:
        old = request(client, "GET", f"/api/items/{OLD_HANDOUT_ID}", owner_token)["data"]
        if old.get("canonical", {}).get("contract") != "darya.artifact.v1":
            raise RuntimeError("old handout did not adapt to canonical contract")

        create_body = {
            "title": "动量守恒 · 个性化讲义",
            "topic": "封闭系统中的动量守恒",
            "thread_id": "pc02b-runtime-thread",
            "purpose": {
                "learning_goal": "解释碰撞前后总动量为何保持不变",
                "success_criteria": ["先确定系统边界", "比较作用前后的总动量"],
            },
            "personalization": {
                "signals_used": ["confirmed_visual_preference"],
                "adaptations": ["先给概念，再给生活化碰撞例子"],
            },
            "source_refs": [{"label": "OpenStax Physics", "ref": "source:openstax-momentum"}],
            "blocks": [
                {"block_id": "momentum-heading", "type": "HEADING", "data": {"text": "动量守恒", "level": 1}, "knowledge_refs": ["knowledge:momentum"], "source_refs": ["source:openstax-momentum"]},
                {"block_id": "momentum-concept", "type": "TEXT", "data": {"text": "在外力冲量可忽略的封闭系统中，总动量在相互作用前后保持不变。"}, "knowledge_refs": ["knowledge:momentum"], "source_refs": ["source:openstax-momentum"]},
                {"block_id": "momentum-callout", "type": "CALLOUT", "data": {"text": "先明确系统边界，再判断外力冲量是否可以忽略。"}, "knowledge_refs": ["knowledge:system-boundary"], "source_refs": ["source:openstax-momentum"]},
                {"block_id": "momentum-example", "type": "EXAMPLE", "data": {"text": "两辆小车在水平轨道上碰撞时，可先把两车作为一个系统。"}, "knowledge_refs": ["knowledge:momentum"], "source_refs": ["source:openstax-momentum"]},
                {"block_id": "momentum-source", "type": "SOURCE", "data": {"text": "来源：OpenStax Physics，线性动量与碰撞章节。"}, "knowledge_refs": ["knowledge:momentum"], "source_refs": ["source:openstax-momentum"]},
            ],
            "idempotency_key": "pc02b-runtime-trusted-v2-handout-v1",
        }
        created = request(client, "POST", "/api/items/canonical/handouts", owner_token, json=create_body)
        replay = request(client, "POST", "/api/items/canonical/handouts", owner_token, json=create_body)
        canonical_v1 = created["data"]
        artifact_id = canonical_v1["artifact_id"]
        v1 = canonical_v1["version"]
        if not replay.get("idempotent_replay") or replay["data"]["artifact_id"] != artifact_id:
            raise RuntimeError("canonical create idempotency failed")

        revise = trusted_review(1, artifact_id, {
            "artifact_version_id": v1["version_id"],
            "version_digest": v1["content_digest"],
            "round": 1,
            "reviewer_role": "INDEPENDENT_REVIEWER",
            "provider": "deterministic-acceptance-fixture",
            "model": "pc02b-rubric-v1",
            "verdict": "REVISE",
            "scores": {"accuracy": 0.8, "pedagogy": 0.7},
            "safe_summary": "概念与来源正确；例子需明确外力冲量边界。",
            "issues": [{"block_id": "momentum-example", "severity": "HIGH", "code": "BOUNDARY_MISSING", "message": "补充水平轨道近似与外力冲量边界。"}],
            "preserve": ["momentum-heading", "momentum-concept", "momentum-source"],
            "idempotency_key": "pc02b-runtime-trusted-v2-review-v1-revise",
        })
        blocks_v2 = list(canonical_v1["blocks"])
        for value in blocks_v2:
            if value["block_id"] == "momentum-example":
                value["data"]["text"] = "两辆小车在水平低摩擦轨道上碰撞时，把两车作为系统；碰撞时间很短，因此水平方向外力冲量可近似忽略。"
        revised = request(client, "POST", f"/api/items/{artifact_id}/reviewed-revisions", owner_token, json={
            "source_version_id": v1["version_id"],
            "source_version_digest": v1["content_digest"],
            "expected_version": 1,
            "blocks": blocks_v2,
            "idempotency_key": "pc02b-runtime-trusted-v2-revision-v1-v2",
        })
        v2 = revised["data"]["version"]
        passed = trusted_review(1, artifact_id, {
            "artifact_version_id": v2["version_id"],
            "version_digest": v2["content_digest"],
            "round": 1,
            "reviewer_role": "INDEPENDENT_REVIEWER",
            "provider": "deterministic-acceptance-fixture",
            "model": "pc02b-rubric-v1",
            "verdict": "PASS",
            "scores": {"accuracy": 1.0, "pedagogy": 1.0},
            "safe_summary": "修订满足系统边界、来源与保留要求。",
            "issues": [],
            "preserve": ["momentum-heading", "momentum-concept", "momentum-source"],
            "idempotency_key": "pc02b-runtime-trusted-v2-review-v2-pass",
        })
        current = request(client, "GET", f"/api/items/{artifact_id}", owner_token)["data"]
        quick_projection = request(client, "GET", f"/api/items/{artifact_id}?version_id={v2['version_id']}", owner_token)["data"]

        transformed = request(client, "POST", f"/api/items/{artifact_id}/transforms/practice", owner_token, json={
            "source_version_id": v2["version_id"],
            "source_version_digest": v2["content_digest"],
            "source_block_refs": ["momentum-concept", "momentum-example"],
            "title": "动量守恒 · 一题练习",
            "blocks": [{"block_id": "momentum-practice-question", "type": "QUESTION", "data": {"text": "为什么分析小车碰撞前要先确定系统边界？"}, "knowledge_refs": ["knowledge:momentum"], "source_refs": ["source:openstax-momentum"]}],
            "knowledge_refs": ["knowledge:momentum"],
            "source_refs": ["source:openstax-momentum"],
            "learner_context_ref": "learner-state-snapshot:pc02b-runtime",
            "safe_operation_summary": "把已通过审阅的讲义概念转换为一道解释题。",
            "generator_provenance": {"provider": "deterministic-acceptance-fixture", "model": "pc02b-transform-v1"},
            "idempotency_key": "pc02b-runtime-trusted-v2-transform-practice",
        })
        transform_replay = request(client, "POST", f"/api/items/{artifact_id}/transforms/practice", owner_token, json={
            "source_version_id": v2["version_id"],
            "source_version_digest": v2["content_digest"],
            "source_block_refs": ["momentum-concept", "momentum-example"],
            "title": "动量守恒 · 一题练习",
            "blocks": [{"block_id": "momentum-practice-question", "type": "QUESTION", "data": {"text": "为什么分析小车碰撞前要先确定系统边界？"}, "knowledge_refs": ["knowledge:momentum"], "source_refs": ["source:openstax-momentum"]}],
            "knowledge_refs": ["knowledge:momentum"],
            "source_refs": ["source:openstax-momentum"],
            "learner_context_ref": "learner-state-snapshot:pc02b-runtime",
            "safe_operation_summary": "把已通过审阅的讲义概念转换为一道解释题。",
            "generator_provenance": {"provider": "deterministic-acceptance-fixture", "model": "pc02b-transform-v1"},
            "idempotency_key": "pc02b-runtime-trusted-v2-transform-practice",
        })
        target_id = transformed["data"]["artifact_id"]
        lineage = request(client, "GET", f"/api/items/{target_id}/lineage", owner_token)["data"]

        denied = {
            "artifact_read": client.get(BASE + f"/api/items/{artifact_id}", headers={"Authorization": f"Bearer {other_token}"}).status_code,
            "review_read": client.get(BASE + f"/api/items/{artifact_id}/reviews", headers={"Authorization": f"Bearer {other_token}"}).status_code,
            "lineage_read": client.get(BASE + f"/api/items/{target_id}/lineage", headers={"Authorization": f"Bearer {other_token}"}).status_code,
        }
        stale_status = client.post(BASE + f"/api/items/{artifact_id}/reviewed-revisions", headers={"Authorization": f"Bearer {owner_token}"}, json={
            "source_version_id": v1["version_id"],
            "source_version_digest": v1["content_digest"],
            "expected_version": 1,
            "blocks": blocks_v2,
            "idempotency_key": "pc02b-runtime-stale-revision",
        }).status_code

    after = counts()
    receipt = {
        "result": "PASS",
        "old_handout": {
            "artifact_id": OLD_HANDOUT_ID,
            "canonical_contract": old["canonical"]["contract"],
            "version_number": old["canonical"]["version"]["number"],
        },
        "new_handout": {
            "artifact_id": artifact_id,
            "v1_id": v1["version_id"],
            "v2_id": v2["version_id"],
            "v1_digest": v1["content_digest"],
            "v2_digest": v2["content_digest"],
            "v2_parent": v2["parent_version_id"],
            "review_v1": revise["data"]["verdict"],
            "review_v2": passed["data"]["verdict"],
            "review_authority": revise["data"]["authority"],
            "canonical_status": current["canonical"]["status"]["canonical_status"],
            "quick_review_same_artifact": quick_projection["artifact_id"] == artifact_id,
        },
        "transform": {
            "target_artifact_id": target_id,
            "target_version": transformed["data"]["version"]["number"],
            "lineage_edge_id": transformed["lineage_edge_id"],
            "source_digest": lineage[0]["source"]["version_digest"],
            "idempotent_replay": transform_replay["idempotent_replay"],
        },
        "owner_isolation_statuses": denied,
        "stale_revision_status": stale_status,
        "learningresource_delta": after["learning_resources"] - before["learning_resources"],
        "learning_event_delta": after["workspace_learning_events"] - before["workspace_learning_events"],
        "before": before,
        "after": after,
    }
    checks = [
        receipt["new_handout"]["v1_digest"] != receipt["new_handout"]["v2_digest"],
        receipt["new_handout"]["v2_parent"] == receipt["new_handout"]["v1_id"],
        receipt["new_handout"]["canonical_status"] == "PASSED",
        all(status == 404 for status in denied.values()),
        stale_status == 409,
        receipt["learningresource_delta"] == 0,
        receipt["learning_event_delta"] == 0,
        receipt["transform"]["idempotent_replay"] is True,
    ]
    if not all(checks):
        raise RuntimeError("PC02B runtime assertions failed: " + json.dumps(receipt, ensure_ascii=False))
    print(json.dumps(receipt, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
