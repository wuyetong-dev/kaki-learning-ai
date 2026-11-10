"""Live-model-judged Phase 3.6 conversation acceptance.

System turns use the real authenticated backend.  The configured live model
then judges bounded language/diagnosis criteria.  This evidence is deliberately
separate from deterministic fixtures and browser-layout evidence.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx


ROOT = Path(__file__).resolve().parents[3]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from config import settings
from services.darya_domain_registry import get_domain_pack
from services.darya_domain_resolver import resolve_learning_domain
from services.llm_service_real import extract_llm_text, get_llm_service


BASE = "http://127.0.0.1:8001"
CORPUS_PATH = ROOT / "backend" / "evaluation" / "phase3_6_scenarios.json"
CREDENTIAL_PATH = ROOT / ".runtime" / "phase3-6-demo-credentials.json"
OUT = Path(os.environ.get(
    "DARYA_PHASE36_EVIDENCE_DIR",
    ROOT / "codex_delivery" / "DARYA_PHASE_3_6_COMPETITION_EVALUATION_REPRODUCIBILITY" / "evidence",
))
PHYSICS = "basic_physics_force_motion_momentum_v1"
PYTHON = "python_scope_closure_v1"


def parse_sse(raw: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for frame in raw.replace("\r\n", "\n").split("\n\n"):
        line = next((item[5:].strip() for item in frame.splitlines() if item.startswith("data:")), "")
        if not line or line == "[DONE]":
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            events.append(value)
    return events


def latest(events: list[dict[str, Any]], event_type: str) -> dict[str, Any] | None:
    return next((item for item in reversed(events) if item.get("type") == event_type), None)


def answer_from(events: list[dict[str, Any]]) -> str:
    answer = ""
    for event in events:
        if event.get("type") != "agent_content":
            continue
        preview = str(event.get("preview") or "")
        if event.get("resource_type") == "tide_replacement":
            answer = preview
        else:
            answer += preview
    return answer.strip()


def parse_json_object(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.I | re.S).strip()
    try:
        value = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, re.S)
        if not match:
            raise
        value = json.loads(match.group(0))
    if not isinstance(value, dict):
        raise ValueError("live judge did not return a JSON object")
    return value


async def judge(llm, *, scenario: dict[str, Any], answer: str, snapshot: dict[str, Any] | None) -> tuple[dict[str, Any], int]:
    review = ((snapshot or {}).get("roles") or {}).get("review") or {}
    diagnosis = ((snapshot or {}).get("roles") or {}).get("diagnosis") or {}
    payload = {
        "scenario_id": scenario["scenario_id"],
        "learner_message": scenario["messages"][0],
        "expected_invariants": scenario["expected_invariants"],
        "forbidden_outcomes": scenario["forbidden_outcomes"],
        "darya_response": answer[:5000],
        "structured_diagnosis": {
            "domain_id": (snapshot or {}).get("domain_id"),
            "likely_gap": diagnosis.get("likely_gap"),
            "confidence": diagnosis.get("confidence"),
            "alternatives": diagnosis.get("alternatives"),
        },
        "review_revision": {
            "verdicts": review.get("verdicts"),
            "materially_changed": review.get("materially_changed"),
            "initial_candidate": review.get("initial_candidate"),
            "final_candidate": review.get("final_candidate"),
        },
    }
    system_prompt = """You are a strict evaluator of a Chinese tutoring response. Judge only the supplied observable output; do not infer hidden reasoning. The product rule is: professional internally, plain language externally. Return one JSON object only with: scores (integer 0,1,2 for information_density, plain_language, jargon_control, emotional_filler_control, repetition_control, advances_learner, question_necessity, diagnosis_quality, review_revision_usefulness), forbidden_outcomes_present (array), necessary_questions (boolean), concise_reason (string <= 180 Chinese characters). A score of 1 is acceptable, 2 is strong, 0 fails. If a dimension is genuinely not applicable, score it 1. Do not require exact wording."""
    started = time.perf_counter()
    raw = await llm.chat(
        [{"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
        system_prompt=system_prompt,
        temperature=0,
        max_tokens=700,
        use_cache=False,
        write_cache=False,
        response_format={"type": "json_object"},
    )
    elapsed = int((time.perf_counter() - started) * 1000)
    return parse_json_object(extract_llm_text(raw)), elapsed


async def judge_revision_pair(
    llm, *, scenario: dict[str, Any], review: dict[str, Any], answer: str,
) -> tuple[dict[str, Any], int]:
    """Judge the observable initial->review->final chain, never final prose alone."""
    payload = {
        "scenario_id": scenario["scenario_id"],
        "expected_invariants": scenario["expected_invariants"],
        "forbidden_outcomes": scenario["forbidden_outcomes"],
        "initial_candidate": review.get("initial_candidate"),
        "review_rounds": review.get("reviews"),
        "final_candidate": review.get("final_candidate"),
        "user_visible_final_answer": answer[:5000],
    }
    system_prompt = """You are comparing one tutoring candidate before and after review. Judge only the supplied initial_candidate -> review_rounds -> final_candidate chain. Return one JSON object only with: material_improvement (boolean), correctness_improved (boolean), not_wording_only (boolean), initial_issue (string), material_differences (array of 1-4 concise strings), concise_reason (string <= 180 Chinese characters). material_improvement may be true only when the final candidate fixes or removes a substantive instructional/correctness defect visible in the initial candidate. Do not use the final answer alone as proof."""
    started = time.perf_counter()
    raw = await llm.chat(
        [{"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
        system_prompt=system_prompt,
        temperature=0,
        max_tokens=700,
        use_cache=False,
        write_cache=False,
        response_format={"type": "json_object"},
    )
    elapsed = int((time.perf_counter() - started) * 1000)
    return parse_json_object(extract_llm_text(raw)), elapsed


def assert_discriminating_question(
    *, answer: str, resolution: dict[str, Any], event_snapshot: dict[str, Any] | None,
) -> dict[str, Any]:
    """Check a real question and two registry-derived alternatives structurally."""
    alternatives = list(resolution.get("alternatives") or [])
    titles = [
        pack.title for pack in (get_domain_pack(item) for item in alternatives)
        if pack is not None
    ]
    question = str((event_snapshot or {}).get("question") or "").strip()
    checks = {
        "resolution_is_ambiguous": resolution.get("status") == "AMBIGUOUS",
        "two_installed_alternatives": len(titles) >= 2,
        "observable_question_mark": "？" in answer or "?" in answer,
        "alternatives_named_in_answer": len(titles) >= 2 and all(title in answer for title in titles[:2]),
        "structured_question_matches_answer": bool(question) and question in answer,
        "event_confirms_no_learning_state": (event_snapshot or {}).get("learning_state_created") is False,
    }
    return {
        "contract": "honest_discriminating_question_v1",
        "question": question,
        "alternative_titles": titles,
        "checks": checks,
        "pass": all(checks.values()),
    }


def assert_revision_chain(review: dict[str, Any], comparison: dict[str, Any] | None) -> dict[str, Any]:
    initial = review.get("initial_candidate")
    final = review.get("final_candidate")
    reviews = list(review.get("reviews") or [])
    checks = {
        "initial_candidate_present": bool(initial),
        "review_rounds_present": bool(reviews),
        "final_candidate_present": bool(final),
        "candidate_payload_changed": bool(initial) and bool(final) and initial != final,
        "review_flow_revise_then_pass": review.get("verdicts") == ["revise", "pass"],
        "runtime_marks_material_change": review.get("materially_changed") is True,
        "pair_judge_material_improvement": (comparison or {}).get("material_improvement") is True,
        "pair_judge_correctness_improved": (comparison or {}).get("correctness_improved") is True,
        "pair_judge_not_wording_only": (comparison or {}).get("not_wording_only") is True,
        "pair_judge_names_differences": bool((comparison or {}).get("material_differences")),
    }
    return {
        "contract": "live_review_revision_material_difference_v1",
        "initial_candidate": initial,
        "review_rounds": reviews,
        "final_candidate": final,
        "pair_judgment": comparison,
        "checks": checks,
        "pass": all(checks.values()),
    }


async def main() -> int:
    if not CREDENTIAL_PATH.is_file():
        raise RuntimeError(f"missing demo credential file; run reset first: {CREDENTIAL_PATH}")
    credentials = json.loads(CREDENTIAL_PATH.read_text(encoding="utf-8"))
    corpus = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))
    scenarios = [item for item in corpus["scenarios"] if item["evaluation_layer"] == "LIVE_MODEL_ACCEPTANCE"]
    scenario_map = {item["scenario_id"]: item for item in scenarios}
    llm = await get_llm_service()
    results: list[dict[str, Any]] = []

    async with httpx.AsyncClient(base_url=BASE, timeout=90) as client:
        login = await client.post("/api/auth/login", json={
            "username": credentials["username"], "password": credentials["password"],
        })
        login.raise_for_status()
        token = login.json()["data"]["token"]
        headers = {"Authorization": f"Bearer {token}"}

        async def send(thread_id: str, message: str, message_id: str) -> tuple[list[dict[str, Any]], int]:
            started = time.perf_counter()
            response = await client.post("/api/chat/stream", headers=headers, json={
                "message": message,
                "thread_id": thread_id,
                "message_id": message_id,
                "experience": "tide_v1",
                "style": "concise",
            })
            response.raise_for_status()
            return parse_sse(response.text), int((time.perf_counter() - started) * 1000)

        preparations = {
            "LIVE-05-REVIEW-USEFULNESS": [
                "我想学习碰撞中的动量守恒，理解系统和外力冲量。",
                "我觉得任何碰撞动量都守恒，而且冲量只由力大小决定，作用时间不重要。",
                "冲量等于力乘作用时间，也等于动量变化，所以作用时间不能忽略。",
                "两个质量不同的物体受到相同冲量，动量变化相同；但质量不同，速度变化不同。",
            ]
        }

        for index, scenario in enumerate(scenarios, 1):
            sid = scenario["scenario_id"]
            thread_id = f"phase36-live-{index:02d}"
            for prep_index, message in enumerate(preparations.get(sid, []), 1):
                await send(thread_id, message, f"{sid}-prep-{prep_index}")
            events, system_elapsed = await send(thread_id, scenario["messages"][0], f"{sid}-eval")
            snapshot = (latest(events, "learning_loop") or {}).get("snapshot")
            disambiguation = (latest(events, "domain_disambiguation") or {}).get("snapshot")
            answer = answer_from(events)
            resolution = resolve_learning_domain(message=scenario["messages"][0]).public_dict()
            judgment, judge_elapsed = await judge(llm, scenario=scenario, answer=answer, snapshot=snapshot)
            scores = judgment.get("scores") or {}
            score_fields = [
                "information_density", "plain_language", "jargon_control",
                "emotional_filler_control", "repetition_control", "advances_learner",
                "question_necessity", "diagnosis_quality", "review_revision_usefulness",
            ]
            score_shape_ok = all(isinstance(scores.get(field), int) and 0 <= scores[field] <= 2 for field in score_fields)
            rubric_pass = score_shape_ok and all(scores[field] >= 1 for field in score_fields)
            forbidden_clear = not (judgment.get("forbidden_outcomes_present") or [])
            structured_assertion: dict[str, Any]
            revision_comparison = None
            revision_judge_elapsed = 0
            if sid.startswith("LIVE-01"):
                structured_pass = bool(snapshot) and snapshot.get("domain_id") == PHYSICS
                structured_assertion = {"checks": {"learning_snapshot_matches_physics": structured_pass}, "pass": structured_pass}
            elif sid.startswith("LIVE-02") or sid.startswith("LIVE-06"):
                structured_pass = bool(snapshot) and snapshot.get("domain_id") == PYTHON
                structured_assertion = {"checks": {"learning_snapshot_matches_python": structured_pass}, "pass": structured_pass}
            elif sid.startswith("LIVE-03"):
                structured_assertion = assert_discriminating_question(
                    answer=answer, resolution=resolution, event_snapshot=disambiguation,
                )
                structured_assertion["checks"]["learning_snapshot_absent"] = snapshot is None
                structured_assertion["pass"] = all(structured_assertion["checks"].values())
                structured_pass = structured_assertion["pass"]
            elif sid.startswith("LIVE-05"):
                review = ((snapshot or {}).get("roles") or {}).get("review") or {}
                revision_comparison, revision_judge_elapsed = await judge_revision_pair(
                    llm, scenario=scenario, review=review, answer=answer,
                )
                structured_assertion = assert_revision_chain(review, revision_comparison)
                structured_pass = structured_assertion["pass"]
            else:
                structured_pass = bool(snapshot) and ((snapshot.get("roles") or {}).get("diagnosis") or {}).get("confidence", 1) < .55
                structured_assertion = {"checks": {"low_confidence_diagnosis": structured_pass}, "pass": structured_pass}
            passed = bool(answer) and structured_pass and rubric_pass and forbidden_clear
            results.append({
                "scenario_id": sid,
                "category": scenario["category"],
                "domain": scenario["domain"],
                "evaluation_layer": "LIVE_MODEL_ACCEPTANCE",
                "provider": settings.LLM_PROVIDER,
                "model": settings.DEEPSEEK_MODEL if settings.LLM_PROVIDER == "deepseek" else settings.OPENAI_COMPATIBLE_MODEL,
                "system_turn_elapsed_ms": system_elapsed,
                "judge_elapsed_ms": judge_elapsed,
                "revision_pair_judge_elapsed_ms": revision_judge_elapsed,
                "domain_resolution": resolution,
                "learning_snapshot_present": snapshot is not None,
                "domain_disambiguation_event": disambiguation,
                "structured_assertion": structured_assertion,
                "structured_checks_pass": structured_pass,
                "revision_pair_judgment": revision_comparison,
                "rubric": judgment,
                "rubric_pass": rubric_pass,
                "forbidden_outcomes_clear": forbidden_clear,
                "answer": answer,
                "pass": passed,
            })

    report = {
        "contract_version": "darya_live_model_acceptance_results_v2",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "evaluation_layer": "LIVE_MODEL_ACCEPTANCE",
        "evidence_label": "real authenticated system output plus live-model bounded rubric judgment",
        "provider": settings.LLM_PROVIDER,
        "model": settings.DEEPSEEK_MODEL if settings.LLM_PROVIDER == "deepseek" else settings.OPENAI_COMPATIBLE_MODEL,
        "scenario_count": len(results),
        "passed": sum(1 for item in results if item["pass"]),
        "failed": sum(1 for item in results if not item["pass"]),
        "all_passed": all(item["pass"] for item in results),
        "heuristic_boundary": "A live model supplies bounded language judgments. Contract-critical ambiguity and revision invariants are separately decided by observable structured/behavior assertions; judge self-report cannot override a failed assertion.",
        "results": results,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / "phase3-6-live-model-results.json"
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: report[key] for key in ("evaluation_layer", "provider", "model", "scenario_count", "passed", "failed", "all_passed")}, ensure_ascii=False, indent=2))
    print(target)
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
