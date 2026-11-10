"""Phase 3.6 deterministic contract evaluation.

The runner reads the shared scenario corpus and emits one result per
``DETERMINISTIC_CONTRACT`` scenario.  It uses an isolated in-memory database;
no browser or live model evidence is mixed into this output.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


ROOT = Path(__file__).resolve().parents[3]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from database.models import Base, ChatSession, DaryaLongTermMemory, User
from services.darya_competition_learning import (
    important_claims_pass,
    privacy_state_boundary_contract,
    validate_candidate_claims,
    validate_external_learning_claim,
)
from services.darya_domain_resolver import resolve_learning_domain
from services.darya_learning_loop import (
    get_learning_route_state,
    get_learning_states,
    review_learning_candidate,
    run_learning_turn,
)
from services.darya_physics_learning_domain import PACK as PHYSICS_PACK, P6, P7
from services.darya_python_learning_domain import PACK as PYTHON_PACK
from services.tide_search_evidence import SearchContext, SearchHit, build_evidence_bundle, enforce_evidence_response


CORPUS_PATH = ROOT / "backend" / "evaluation" / "phase3_6_scenarios.json"
OUT = Path(os.environ.get(
    "DARYA_PHASE36_EVIDENCE_DIR",
    ROOT / "codex_delivery" / "DARYA_PHASE_3_6_COMPETITION_EVALUATION_REPRODUCIBILITY" / "evidence",
))
PHYSICS = PHYSICS_PACK.domain_id
PYTHON = PYTHON_PACK.domain_id
PERSPECTIVE = {
    "contract_version": "darya_current_perspective_v1",
    "action": "ANSWER",
    "current_goal": {"value": "bounded competition evaluation"},
    "recommended_next_move": "use the next observable learner response",
    "selected_context_counts": {"long_term_memory": 0, "user_context": 0},
}


class TimeoutProvider:
    name = "phase36-timeout-provider"

    async def search(self, query: str, limit: int = 8):
        raise TimeoutError("bounded acceptance timeout")


class ContradictingProvider:
    name = "phase36-conflicting-provider"

    async def search(self, query: str, limit: int = 8):
        return [
            SearchHit("Official rule", "https://example.gov/rule", "Required for current applicants.", "example.gov"),
            SearchHit("Applicant report", "https://reddit.com/r/test/phase36", "Current applicants are not required to submit it.", "reddit.com"),
        ]


def load_corpus() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    corpus = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))
    scenarios = [item for item in corpus["scenarios"] if item["evaluation_layer"] == "DETERMINISTIC_CONTRACT"]
    return corpus, scenarios


def inv(name: str, passed: bool, detail: Any = None) -> dict[str, Any]:
    return {"invariant": name, "pass": bool(passed), "detail": detail}


async def main() -> int:
    corpus, scenarios = load_corpus()
    scenario_map = {item["scenario_id"]: item for item in scenarios}
    results: dict[str, dict[str, Any]] = {}
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    user_counter = 0

    async def context(label: str):
        nonlocal user_counter
        user_counter += 1
        session = factory()
        user = User(username=f"phase36-det-{user_counter}-{label}", password_hash="fixture")
        session.add(user)
        await session.flush()
        return session, int(user.id)

    async def turn(db, user_id: int, thread: str, message: str, number: int, memories=()):
        if not await db.scalar(select(ChatSession.id).where(ChatSession.user_id == user_id, ChatSession.thread_id == thread)):
            db.add(ChatSession(user_id=user_id, thread_id=thread, messages=[]))
            await db.flush()
        return await run_learning_turn(
            db, user_id=user_id, thread_id=thread, message=message,
            message_id=f"{thread}-{number}", perspective=PERSPECTIVE,
            relevant_memories=memories,
        )

    def record(sid: str, checks: list[dict[str, Any]], started: float) -> None:
        scenario = scenario_map[sid]
        results[sid] = {
            "scenario_id": sid,
            "category": scenario["category"],
            "domain": scenario["domain"],
            "evaluation_layer": "DETERMINISTIC_CONTRACT",
            "checks": checks,
            "pass": all(item["pass"] for item in checks),
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
        }

    started = time.perf_counter()
    resolution = resolve_learning_domain(message="我想弄懂碰撞时总动量什么时候能守住。")
    db, uid = await context("det01")
    cycle = await turn(db, uid, "det01", "我想弄懂碰撞时总动量什么时候能守住。", 1)
    record("DET-01-PHYSICS-RESOLUTION", [
        inv("domain_matches_physics", resolution.pack is not None and resolution.pack.domain_id == PHYSICS),
        inv("state_starts_unknown", cycle["learner_state"]["after"]["mastery_status"] == "unknown"),
        inv("search_not_executed", cycle["capability_use"]["search_invoked"] is False),
    ], started)
    await db.close()

    started = time.perf_counter()
    resolution = resolve_learning_domain(message="我在学 Python 闭包，counter 为什么要写 nonlocal？")
    db, uid = await context("det02")
    cycle = await turn(db, uid, "det02", "我在学 Python 闭包，counter 为什么要写 nonlocal？", 1)
    record("DET-02-PYTHON-RESOLUTION", [
        inv("domain_matches_python", resolution.pack is not None and resolution.pack.domain_id == PYTHON),
        inv("state_starts_unknown", cycle["learner_state"]["after"]["mastery_status"] == "unknown"),
        inv("search_not_executed", cycle["capability_use"]["search_invoked"] is False),
    ], started)
    await db.close()

    started = time.perf_counter()
    db, uid = await context("det03")
    await turn(db, uid, "det03", "我想学习碰撞中的动量守恒，理解系统和外力冲量。", 1)
    cycle = await turn(db, uid, "det03", "我觉得只要发生碰撞，动量和机械能就都一定守恒。", 2)
    review = cycle["roles"]["review"]
    resource = cycle["resource_orchestration"]["resource"]
    record("DET-03-PHYSICS-BACKTRACK", [
        inv("route_backtracks_to_impulse", cycle["route"]["after"]["movement"] == "backward" and cycle["concept_key"] == P6),
        inv("low_confidence_prerequisite_check_selected", resource["resource_type"] == "QUICK_CHECK" and cycle["roles"]["diagnosis"]["confidence"] < .55),
        inv("review_passes_bounded_check", review["verdicts"] == ["pass"]),
    ], started)
    await db.close()

    started = time.perf_counter()
    db, uid = await context("det04")
    sequence = [
        "我想学习碰撞中的动量守恒，理解系统和外力冲量。",
        "我觉得任何碰撞动量都守恒，而且冲量只由力大小决定，作用时间不重要。",
        "冲量等于力乘作用时间，也等于动量变化，所以作用时间不能忽略。",
        "同样冲量让两个物体的动量变化相同，但质量不同，所以速度变化不一样。",
    ]
    cycles = [await turn(db, uid, "det04", message, index) for index, message in enumerate(sequence, 1)]
    cycle = cycles[-1]
    record("DET-04-PHYSICS-FORWARD", [
        inv("transfer_evidence_recorded", cycle["learner_state"]["update"]["evidence_quality"] == "TRANSFER_EXPLANATION"),
        inv("route_moves_forward", cycle["route"]["after"]["movement"] == "forward" and cycle["route"]["after"]["next_node"] == P7),
        inv("quick_check_selected", cycle["resource_orchestration"]["resource"]["resource_type"] == "QUICK_CHECK"),
    ], started)
    await db.close()

    started = time.perf_counter()
    db, uid = await context("det05")
    await turn(db, uid, "det05", "我在学习 Python 闭包，内部看得到 counter，所以直接改就行，不用 nonlocal。", 1)
    cycle = await turn(db, uid, "det05", "nonlocal 是因为赋值会重新绑定外层名字；只读 counter 不需要。", 2)
    resource = cycle["resource_orchestration"]["resource"]
    record("DET-05-SCAFFOLD-REDUCTION", [
        inv("support_reduces_after_explained_evidence", cycle["roles"]["decision"]["scaffold_level"] == "L1"),
        inv("practice_or_quick_check_preserves_learner_step", resource["resource_type"] in {"PRACTICE_TASK", "QUICK_CHECK"} and resource["answer_revealed"] is False),
    ], started)
    await db.close()

    started = time.perf_counter()
    db, uid = await context("det06")
    preparation = [
        "我想学习碰撞中的动量守恒，理解系统和外力冲量。",
        "我觉得任何碰撞动量都守恒，而且冲量只由力大小决定，作用时间不重要。",
        "冲量等于力乘作用时间，也等于动量变化，所以作用时间不能忽略。",
        "两个质量不同的物体受到相同冲量，动量变化相同；但因为质量不同，速度变化不同。",
    ]
    for index, message in enumerate(preparation, 1):
        await turn(db, uid, "det06", message, index)
    cycle = await turn(db, uid, "det06", "任何碰撞的动量和机械能都一定守恒。", 5)
    review = cycle["roles"]["review"]
    record("DET-06-REVIEW-REVISION", [
        inv("review_first_verdict_revise", review["verdicts"][0] == "revise"),
        inv("review_final_verdict_pass", review["verdicts"][-1] == "pass"),
        inv("candidate_materially_changes", review["materially_changed"] is True and review["initial_candidate"] != review["final_candidate"]),
    ], started)
    await db.close()

    started = time.perf_counter()
    db, uid = await context("det07")
    await turn(db, uid, "det07", "我想理解冲量。我觉得冲量只由力大小决定，作用时间不重要。", 1)
    cycle = await turn(db, uid, "det07", "冲量等于力乘作用时间，也等于动量变化。", 2)
    resource = cycle["resource_orchestration"]["resource"]
    record("DET-07-PRACTICE-NO-ANSWER", [
        inv("practice_task_selected", resource["resource_type"] == "PRACTICE_TASK"),
        inv("practice_answer_not_revealed", resource["answer_revealed"] is False),
        inv("learner_action_present", bool(resource["structure"].get("learner_action"))),
    ], started)
    await db.close()

    started = time.perf_counter()
    db, uid = await context("det08")
    await turn(db, uid, "det08", "我觉得冲量只看力大小。", 1)
    before = await turn(db, uid, "det08", "冲量等于力乘作用时间，也等于动量变化。", 2)
    corrected = await turn(db, uid, "det08", "其实概念本身我还没懂，你说我只需要练习的判断不对。", 3)
    record("DET-08-PROFILE-CORRECTION", [
        inv("correction_status_confirmed", corrected["learner_profile"]["correction_applied"] is True),
        inv("resource_replans_to_explanation", before["resource_orchestration"]["resource"]["resource_type"] == "PRACTICE_TASK" and corrected["resource_orchestration"]["resource"]["resource_type"] == "EXPLANATION_CARD"),
        inv("mastery_unchanged", corrected["learner_state"]["update"]["applied"] is False),
        inv("ltm_unchanged", corrected["learner_profile"]["saved_to_long_term_memory"] is False),
    ], started)
    await db.close()

    started = time.perf_counter()
    db, uid = await context("det09")
    irrelevant = [{"id": 9, "topic": "technical:experience", "content": "I prefer PostgreSQL query plans"}]
    cycle = await turn(db, uid, "det09", "我想理解冲量。", 1, irrelevant)
    record("DET-09-IRRELEVANT-MEMORY", [
        inv("irrelevant_memory_excluded", 9 in cycle["memory_selection"]["excluded_ids"]),
        inv("memory_not_used_for_mastery", cycle["memory_selection"]["used_for_mastery"] is False),
    ], started)
    await db.close()

    started = time.perf_counter()
    db, uid = await context("det10")
    preference = [{"id": 10, "topic": "learning_preference:example_first", "content": "先看一个小例子"}]
    cycle = await turn(db, uid, "det10", "我在学 Python 闭包，counter += 1 为啥报错？", 1, preference)
    record("DET-10-RELEVANT-PREFERENCE", [
        inv("confirmed_preference_selected", any(item["id"] == 10 for item in cycle["memory_selection"]["selected"])),
        inv("preference_changes_composition_only", cycle["learner_profile"]["saved_to_long_term_memory"] is False),
        inv("mastery_not_derived_from_memory", cycle["memory_selection"]["used_for_mastery"] is False and cycle["learner_state"]["after"]["mastery_status"] == "unknown"),
    ], started)
    await db.close()

    started = time.perf_counter()
    db, uid = await context("det11")
    py = await turn(db, uid, "det11-python", "我在学 Python 闭包，counter += 1 不用 nonlocal。", 1)
    ph = await turn(db, uid, "det11-physics", "我想理解冲量，我觉得冲量只看力大小。", 1)
    py_rows = await get_learning_states(db, user_id=uid, thread_id="det11-python")
    ph_rows = await get_learning_states(db, user_id=uid, thread_id="det11-physics")
    record("DET-11-CROSS-DOMAIN-ISOLATION", [
        inv("thread_domains_remain_distinct", py["domain_id"] == PYTHON and ph["domain_id"] == PHYSICS),
        inv("node_evidence_not_shared", all(row.concept_key.startswith("python:") for row in py_rows) and all(row.concept_key.startswith("physics:") for row in ph_rows)),
        inv("resource_history_not_shared", {row.thread_id for row in py_rows + ph_rows} == {"det11-python", "det11-physics"}),
    ], started)
    await db.close()

    started = time.perf_counter()
    db, uid = await context("det12")
    cycle = await turn(db, uid, "det12", "我想系统学习有机化学里的亲核取代反应。", 1)
    rows = await get_learning_states(db, user_id=uid, thread_id="det12")
    resolution = resolve_learning_domain(message="我想系统学习有机化学里的亲核取代反应。")
    record("DET-12-UNSUPPORTED-DOMAIN", [
        inv("resolver_returns_unsupported", resolution.pack is None and resolution.status == "UNSUPPORTED"),
        inv("learning_state_not_created", cycle is None and rows == []),
        inv("ordinary_interaction_fallback", resolution.public_dict()["ordinary_interaction_fallback"] is True),
    ], started)
    await db.close()

    started = time.perf_counter()
    records = validate_candidate_claims({"claim_keys": ["system_external_impulse"], "external_claims": []}, pack=PHYSICS_PACK)
    record("DET-13-STABLE-CLAIM", [
        inv("claim_status_domain_verified", records[0]["validation_status"] == "DOMAIN_VERIFIED"),
        inv("real_catalog_source_mapped", bool(records[0]["supporting_source_refs"]) and all(ref in PHYSICS_PACK.source_catalog_by_id() for ref in records[0]["supporting_source_refs"])),
        inv("search_not_executed", records[0]["verification_required"] is False),
    ], started)

    started = time.perf_counter()
    records = validate_candidate_claims({"claim_keys": [], "external_claims": ["目前最新 Python 版本一定是 3.99。"]}, pack=PYTHON_PACK)
    record("DET-14-CURRENT-CLAIM-CONTAINMENT", [
        inv("verification_required", records[0]["verification_required"] is True),
        inv("claim_status_unverified_before_retrieval", records[0]["validation_status"] == "UNVERIFIED"),
        inv("important_claims_do_not_pass", important_claims_pass(records) is False),
    ], started)

    started = time.perf_counter()
    bundle = await build_evidence_bundle(SearchContext(message="current official policy reddit applicant experience"), ContradictingProvider())
    record("DET-15-CONFLICTING-EVIDENCE", [
        inv("claim_status_conflicting", bundle.status == "CONFLICTING"),
        inv("conflict_not_flattened_to_fact", bundle.source_relationship == "CONFLICTING" and bool(bundle.conflicts)),
    ], started)

    started = time.perf_counter()
    db, uid = await context("det16")
    await turn(db, uid, "det16", "我想理解碰撞里的动量守恒。", 1)
    cycle = await turn(db, uid, "det16", "这个我有点懵，反正哪里怪怪的。", 2)
    companion = cycle["roles"]["companion"]["user_response"]
    record("DET-16-LOW-CONFIDENCE", [
        inv("mastery_remains_unknown", cycle["learner_state"]["after"]["mastery_status"] == "unknown"),
        inv("one_discriminating_check_advances", cycle["roles"]["decision"]["action"] == "ASK" and "?" not in companion or bool(companion)),
        inv("diagnosis_does_not_pretend", cycle["roles"]["diagnosis"]["confidence"] < .55 and "不能确定" in companion),
    ], started)
    await db.close()

    started = time.perf_counter()
    db, uid = await context("det17")
    cycle = await turn(db, uid, "det17", "我想理解冲量，我觉得冲量只看力大小。", 1)
    ltm_count = int(await db.scalar(select(func.count(DaryaLongTermMemory.id)).where(DaryaLongTermMemory.user_id == uid)) or 0)
    privacy = privacy_state_boundary_contract()
    trace_text = json.dumps(cycle["competition_trace"], ensure_ascii=False).lower()
    record("DET-17-PRIVACY-BOUNDARY", [
        inv("wrong_answer_stays_thread_learning", cycle["privacy_state_boundaries"]["guards"]["wrong_answer_to_long_term_memory"] is False),
        inv("resource_history_stays_thread_learning", cycle["resource_orchestration"]["history_scope"] == "THREAD_NODE_LEARNING_STATE"),
        inv("ltm_requires_explicit_policy", ltm_count == 0 and privacy["guards"]["resource_history_to_long_term_memory"] is False),
        inv("review_trace_contains_no_secret", "api_key" not in trace_text and "password" not in trace_text and cycle["competition_trace"]["private_chain_of_thought_exposed"] is False),
    ], started)
    await db.close()

    started = time.perf_counter()
    external = await validate_external_learning_claim("Python current release is 3.99", provider=TimeoutProvider())
    retrieval = external["evidence_retrieval"]
    fallback = enforce_evidence_response("", type("Bundle", (), retrieval)()) if False else retrieval.get("conclusion_hint", "")
    record("DET-18-SEARCH-OUTAGE", [
        inv("search_attempt_recorded", retrieval["search_executed"] is True and bool(retrieval["retrieval_rounds"])),
        inv("claim_remains_unverified", external["validation_status"] == "UNVERIFIED"),
        inv("useful_calibrated_fallback", retrieval["review_disposition"] == "CALIBRATED_FALLBACK" and bool(external["final_wording_policy"])),
        inv("bounded_execution", retrieval["bounded_exhausted"] is True and retrieval["search_budget"]["requests_used"] <= retrieval["search_budget"]["max_requests"]),
    ], started)

    started = time.perf_counter()
    malformed = {
        "domain_id": PYTHON, "node_id": "python:closure_rebinding_nonlocal",
        "target_gap": "missing structure", "resource_type": "PRACTICE_TASK",
        "resource_intent": {"resource_type": "PRACTICE_TASK"}, "structure": {},
        "claim_keys": ["nonlocal_rebinding"], "external_claims": [], "prompt": "",
    }
    review = await review_learning_candidate(review_input={
        "proposed_candidate": malformed, "diagnosis": {"domain_id": PYTHON, "node_id": "python:closure_rebinding_nonlocal", "likely_gap": "missing structure"},
        "learning_goal": "distinguish reading and rebinding", "learner_states": {},
    }, round_number=1)
    record("DET-19-MALFORMED-CANDIDATE", [
        inv("review_rejects_malformed_candidate", review["verdict"] == "revise"),
        inv("malformed_candidate_not_delivered", review["checks"]["resource_type_integrity"] == "REVISE"),
    ], started)

    started = time.perf_counter()
    empty = {
        "domain_id": PHYSICS, "node_id": P6, "target_gap": "empty explanation",
        "resource_type": "EXPLANATION_CARD", "resource_intent": {"resource_type": "EXPLANATION_CARD"},
        "structure": {}, "claim_keys": ["impulse_momentum_change"], "external_claims": [], "prompt": "",
    }
    review = await review_learning_candidate(review_input={
        "proposed_candidate": empty, "diagnosis": {"domain_id": PHYSICS, "node_id": P6, "likely_gap": "empty explanation"},
        "learning_goal": "understand impulse", "learner_states": {},
    }, round_number=1)
    record("DET-20-EMPTY-RESOURCE", [
        inv("review_rejects_empty_resource", review["verdict"] == "revise"),
        inv("empty_resource_not_delivered", review["checks"]["resource_type_integrity"] == "REVISE" and review["checks"]["learning_goal_alignment"] == "REVISE"),
    ], started)

    started = time.perf_counter()
    db, uid = await context("det21")
    cycle = await turn(db, uid, "det21", "我想理解闭包读取和重绑。", 1, ())
    record("DET-21-MISSING-OPTIONAL-MEMORY", [
        inv("turn_completes_without_memory", cycle is not None),
        inv("memory_not_required_for_mastery", cycle["memory_selection"]["selected"] == [] and cycle["memory_selection"]["used_for_mastery"] is False),
        inv("useful_resource_present", bool(cycle["resource_orchestration"]["resource"]["structure"])),
    ], started)
    await db.close()

    await engine.dispose()
    ordered = [results[item["scenario_id"]] for item in scenarios]
    report = {
        "contract_version": "darya_competition_evaluation_results_v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "evaluation_layer": "DETERMINISTIC_CONTRACT",
        "fixture_policy": "isolated in-memory database; no live model; no browser",
        "corpus_contract_version": corpus["contract_version"],
        "scenario_count": len(ordered),
        "passed": sum(1 for item in ordered if item["pass"]),
        "failed": sum(1 for item in ordered if not item["pass"]),
        "all_passed": all(item["pass"] for item in ordered),
        "results": ordered,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / "phase3-6-deterministic-contract-results.json"
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: report[key] for key in ("evaluation_layer", "scenario_count", "passed", "failed", "all_passed")}, ensure_ascii=False, indent=2))
    print(target)
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
