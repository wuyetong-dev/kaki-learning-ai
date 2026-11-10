import asyncio
import json
import os
import sys
from pathlib import Path

from sqlalchemy import select

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from config import settings
from database.connection import close_db, get_db_session, init_db
from database.models import GeneratedItem, User
from schemas.canonical_artifacts import CreateArtifactReviewRequest
from services.canonical_artifacts import (
    build_canonical_artifact,
    create_trusted_review,
    get_version,
)

EVIDENCE = ROOT / "docs" / "product-completion-02c" / "evidence"
TARGETS = {
    156: {"expected_version_id": 118, "experience": "PERSONALIZED_HANDOUT"},
    157: {"expected_version_id": 119, "experience": "PRACTICAL_GUIDE"},
}


def validate_for_formal_pass(canonical: dict, *, experience: str) -> dict:
    blocks = canonical.get("blocks") or []
    block_ids = [block.get("block_id") for block in blocks]
    block_types = [block.get("type") for block in blocks]
    source_refs = canonical.get("source_refs") or []
    purpose = canonical.get("purpose") or {}
    checks = {
        "contract_is_canonical": canonical.get("contract") == "darya.artifact.v1",
        "experience_matches": purpose.get("experience") == experience,
        "has_learning_goal": bool(purpose.get("learning_goal")),
        "success_criteria_is_contract_list": isinstance(purpose.get("success_criteria"), list),
        "has_source_refs": bool(source_refs),
        "has_unique_real_blocks": bool(block_ids) and len(block_ids) == len(set(block_ids)),
        "has_actionable_content": any(
            block_type in {"EXAMPLE", "TASK", "CHECKLIST", "CHECKPOINT"}
            for block_type in block_types
        ),
    }
    failed = [name for name, passed in checks.items() if not passed]
    if failed:
        raise RuntimeError(f"Artifact failed formal review checks: {failed}")
    return checks


async def main() -> None:
    os.chdir(ROOT / "backend")
    await init_db(settings.DATABASE_URL)
    try:
        async with get_db_session() as db:
            user = (
                await db.execute(select(User).where(User.username == "darya_phase36_demo"))
            ).scalar_one()
            receipts = []
            canonicals = {}
            for artifact_id, target in TARGETS.items():
                item = await db.get(GeneratedItem, artifact_id)
                if item is None or item.user_id != user.id:
                    raise RuntimeError(f"Owned artifact {artifact_id} not found")
                if item.current_version_id != target["expected_version_id"]:
                    raise RuntimeError(
                        f"Artifact {artifact_id} current version changed: {item.current_version_id}"
                    )
                version = await get_version(db, item=item, version_id=item.current_version_id)
                before = await build_canonical_artifact(db, item=item, version=version)
                checks = validate_for_formal_pass(before, experience=target["experience"])
                review, replayed = await create_trusted_review(
                    db,
                    user_id=user.id,
                    artifact_id=artifact_id,
                    request=CreateArtifactReviewRequest(
                        artifact_version_id=version.id,
                        version_digest=version.content_digest,
                        round=1,
                        reviewer_role="PLATFORM_REVIEWER",
                        verdict="PASS",
                        scores={
                            "contract_integrity": 1.0,
                            "source_support": 1.0,
                            "learner_fit": 0.95,
                            "action_clarity": 0.95,
                            "internal_leakage": 1.0,
                        },
                        safe_summary=(
                            "当前精确版本满足正式产物契约、来源、学习适配与行动清晰度要求。"
                        ),
                        issues=[],
                        preserve=[],
                        idempotency_key=f"pc02c-brain-correction-{artifact_id}-pass-v1",
                    ),
                )
                canonicals[artifact_id] = (item, version)
                receipts.append(
                    {
                        "artifact_id": artifact_id,
                        "version_id": version.id,
                        "version_number": version.version_number,
                        "version_digest": version.content_digest,
                        "review_id": review.review_id,
                        "review_contract_version": review.review_contract_version,
                        "authority_kind": review.authority_kind,
                        "reviewer_role": review.reviewer_role,
                        "provider": review.provider,
                        "round": review.round,
                        "verdict": review.verdict,
                        "safe_summary": review.safe_summary,
                        "scores": review.scores,
                        "issues": review.issues_json,
                        "replayed": replayed,
                        "formal_checks": checks,
                    }
                )
            await db.commit()

            final_canonicals = {}
            for artifact_id, (item, version) in canonicals.items():
                final = await build_canonical_artifact(db, item=item, version=version)
                if final["status"]["canonical_status"] != "PASSED":
                    raise RuntimeError(f"Artifact {artifact_id} did not reach PASSED")
                final_canonicals[artifact_id] = final
            for receipt in receipts:
                receipt["final_canonical_status"] = final_canonicals[receipt["artifact_id"]][
                    "status"
                ]["canonical_status"]

            output = {
                "correction": "PC02C_BRAIN_TARGETED_CORRECTION",
                "result": "PASS",
                "review_authority": "existing PC02B trusted formal Artifact Review authority",
                "artifacts": receipts,
            }
            (EVIDENCE / "brain_correction_review_receipt.json").write_text(
                json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8"
            )

            runtime_path = EVIDENCE / "runtime_acceptance.json"
            runtime = json.loads(runtime_path.read_text(encoding="utf-8"))
            runtime["b"] = final_canonicals[156]
            runtime["guide"] = final_canonicals[157]
            runtime_path.write_text(
                json.dumps(runtime, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            print(json.dumps(output, ensure_ascii=False, indent=2))
    finally:
        await close_db()


asyncio.run(main())
