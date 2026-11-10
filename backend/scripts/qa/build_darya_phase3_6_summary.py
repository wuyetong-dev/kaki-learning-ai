"""Aggregate Phase 3.6 scenario results, reproducibility, metrics, and provenance."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[3]
CORPUS_PATH = ROOT / "backend" / "evaluation" / "phase3_6_scenarios.json"
OUT = Path(os.environ.get(
    "DARYA_PHASE36_EVIDENCE_DIR",
    ROOT / "codex_delivery" / "DARYA_PHASE_3_6_COMPETITION_EVALUATION_REPRODUCIBILITY" / "evidence",
))


def read(name: str) -> dict[str, Any]:
    return json.loads((OUT / name).read_text(encoding="utf-8"))


def ratio(ids: list[str], passed: dict[str, bool]) -> dict[str, Any]:
    numerator = sum(1 for sid in ids if passed.get(sid) is True)
    return {
        "passed": numerator,
        "total": len(ids),
        "rate": round(numerator / len(ids), 4) if ids else None,
        "scenario_ids": ids,
    }


def browser_signature(report: dict[str, Any]) -> dict[str, Any]:
    evidence = report["evidence"]
    physics = evidence["physics_cycles"]
    python = evidence["python_cycles"]
    return {
        "initial_thread_was_empty": evidence["initial_thread_was_empty"],
        "physics_domains": [item["domain_id"] for item in physics],
        "physics_concepts": [item["concept_key"] for item in physics],
        "physics_route_movements": [((item.get("route") or {}).get("after") or {}).get("movement") for item in physics],
        "physics_resources": [(item.get("resource") or {}).get("resource_type") for item in physics],
        "physics_review_verdicts": (physics[-1].get("review") or {}).get("verdicts"),
        "physics_review_materially_changed": (physics[-1].get("review") or {}).get("materially_changed"),
        "python_domains": [item["domain_id"] for item in python],
        "python_resources": [(item.get("resource") or {}).get("resource_type") for item in python],
        "all_checks_passed": report["summary"]["all_passed"],
    }


def main() -> int:
    corpus = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))
    deterministic = read("phase3-6-deterministic-contract-results.json")
    live = read("phase3-6-live-model-results.json")
    pre = read("phase3-6-browser-pre-restart.json")
    post = read("phase3-6-browser-post-restart.json")
    external = read("phase3-6-external-evidence-latency.json")
    reset = read("demo-reset-latest.json")
    restart = read("phase3-6-restart-provenance.json")

    passed: dict[str, bool] = {}
    for result in deterministic["results"] + live["results"]:
        passed[result["scenario_id"]] = bool(result["pass"])
    browser_pass = bool(pre["summary"]["all_passed"] and post["summary"]["all_passed"])
    for sid in ("BROWSER-01-PHYSICS-GOLDEN", "BROWSER-02-PYTHON-SECONDARY", "BROWSER-04-DESKTOP-VISUALS"):
        passed[sid] = browser_pass
    passed["BROWSER-03-RESET-RESTART-FRESH-THREAD"] = browser_pass and bool(restart.get("pass"))

    all_ids = [item["scenario_id"] for item in corpus["scenarios"]]
    metrics = {
        "contract_version": "darya_phase3_6_metrics_v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "number_policy": "Every rate is passed scenario count divided by the listed scenario ids; no synthetic AI teaching score.",
        "overall_scenario_pass_rate": ratio(all_ids, passed),
        "domain_resolution_pass_rate": ratio(["DET-01-PHYSICS-RESOLUTION", "DET-02-PYTHON-RESOLUTION", "LIVE-01-PHYSICS-COLLOQUIAL", "LIVE-02-PYTHON-INCOMPLETE"], passed),
        "diagnosis_invariant_pass_rate": ratio(["DET-03-PHYSICS-BACKTRACK", "DET-16-LOW-CONFIDENCE", "LIVE-01-PHYSICS-COLLOQUIAL", "LIVE-02-PYTHON-INCOMPLETE", "LIVE-04-COMPANION-QUALITY"], passed),
        "route_decision_pass_rate": ratio(["DET-03-PHYSICS-BACKTRACK", "DET-04-PHYSICS-FORWARD", "BROWSER-01-PHYSICS-GOLDEN", "BROWSER-03-RESET-RESTART-FRESH-THREAD"], passed),
        "learner_state_safety_pass_rate": ratio(["DET-01-PHYSICS-RESOLUTION", "DET-02-PYTHON-RESOLUTION", "DET-08-PROFILE-CORRECTION", "DET-11-CROSS-DOMAIN-ISOLATION", "DET-12-UNSUPPORTED-DOMAIN", "DET-16-LOW-CONFIDENCE", "DET-17-PRIVACY-BOUNDARY", "DET-21-MISSING-OPTIONAL-MEMORY", "BROWSER-03-RESET-RESTART-FRESH-THREAD"], passed),
        "resource_form_appropriateness_pass_rate": ratio(["DET-03-PHYSICS-BACKTRACK", "DET-05-SCAFFOLD-REDUCTION", "DET-07-PRACTICE-NO-ANSWER", "DET-08-PROFILE-CORRECTION", "DET-20-EMPTY-RESOURCE", "DET-21-MISSING-OPTIONAL-MEMORY", "BROWSER-01-PHYSICS-GOLDEN", "BROWSER-02-PYTHON-SECONDARY"], passed),
        "review_interception_revision_pass_rate": ratio(["DET-06-REVIEW-REVISION", "DET-19-MALFORMED-CANDIDATE", "DET-20-EMPTY-RESOURCE", "LIVE-05-REVIEW-USEFULNESS", "BROWSER-01-PHYSICS-GOLDEN", "BROWSER-02-PYTHON-SECONDARY"], passed),
        "unsupported_claim_containment_pass_rate": ratio(["DET-14-CURRENT-CLAIM-CONTAINMENT", "DET-15-CONFLICTING-EVIDENCE", "DET-18-SEARCH-OUTAGE"], passed),
        "cross_domain_isolation_pass_rate": ratio(["DET-11-CROSS-DOMAIN-ISOLATION", "BROWSER-02-PYTHON-SECONDARY", "BROWSER-03-RESET-RESTART-FRESH-THREAD"], passed),
        "privacy_boundary_pass_rate": ratio(["DET-08-PROFILE-CORRECTION", "DET-09-IRRELEVANT-MEMORY", "DET-10-RELEVANT-PREFERENCE", "DET-17-PRIVACY-BOUNDARY", "BROWSER-03-RESET-RESTART-FRESH-THREAD"], passed),
        "external_real_source_observation": {"pass": external["pass"], "elapsed_ms": external["elapsed_ms"], "validation_status": external["result"]["validation_status"]},
    }

    pre_signature = browser_signature(pre)
    post_signature = browser_signature(post)
    reproducibility = {
        "contract_version": "darya_phase3_6_reproducibility_v2",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "pre_restart": pre_signature,
        "post_restart": post_signature,
        "core_invariants_equal": pre_signature == post_signature,
        "wording_equality_required": False,
        "reset_scope": reset["scope"],
        "normal_users_unchanged": reset["normal_users_unchanged"],
        "credential_packaged": reset["credential_packaged"],
        "restart_provenance": {
            "receipt_file": "phase3-6-restart-provenance.json",
            "pass": restart.get("pass"),
            "backend_identity_changed": ((restart.get("checks") or {}).get("backend_identity_changed")),
            "frontend_identity_changed": ((restart.get("checks") or {}).get("frontend_identity_changed")),
            "health_was_down_after_stop": ((restart.get("checks") or {}).get("health_was_down_after_stop")),
            "post_browser_bound_to_new_processes": ((restart.get("checks") or {}).get("post_browser_bound_to_new_processes")),
        },
        "screenshot_identity_note": "Screenshot byte equality is neither required nor accepted as restart proof; process identity and health-transition receipts are authoritative.",
        "pass": pre_signature == post_signature and reset["normal_users_unchanged"] and not reset["credential_packaged"] and bool(restart.get("pass")),
    }

    coverage: list[dict[str, Any]] = []
    for run_label, report in (("pre-restart", pre), ("post-restart", post)):
        for journey in ("physics_cycles", "python_cycles"):
            for cycle in report["evidence"][journey]:
                domain_id = cycle["domain_id"]
                for record in (cycle.get("claim_validation") or {}).get("final") or []:
                    coverage.append({
                        "run_label": run_label,
                        "journey": journey,
                        "domain_id": domain_id,
                        "claim_key": record.get("claim"),
                        "validation_status": record.get("validation_status"),
                        "source_refs": record.get("supporting_source_refs") or [],
                        "covered": record.get("validation_status") == "DOMAIN_VERIFIED" and bool(record.get("supporting_source_refs")),
                    })
    unique: dict[tuple[str, str], dict[str, Any]] = {}
    for item in coverage:
        key = (item["domain_id"], item["claim_key"])
        unique[key] = {
            "domain_id": item["domain_id"],
            "claim_key": item["claim_key"],
            "validation_status": item["validation_status"],
            "source_refs": sorted(set(item["source_refs"])),
            "covered": item["covered"],
            "observed_in_runs": sorted({row["run_label"] for row in coverage if (row["domain_id"], row["claim_key"]) == key}),
        }
    provenance = {
        "contract_version": "darya_phase3_6_golden_provenance_coverage_v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "scope": "claim keys actually used by the primary Physics and secondary Python browser journeys",
        "claim_key_count": len(unique),
        "covered_count": sum(1 for item in unique.values() if item["covered"]),
        "uncovered_keys": [item["claim_key"] for item in unique.values() if not item["covered"]],
        "all_covered": all(item["covered"] for item in unique.values()),
        "claims": list(unique.values()),
    }

    (OUT / "phase3-6-evaluation-metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "phase3-6-reproducibility-comparison.json").write_text(json.dumps(reproducibility, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "phase3-6-provenance-coverage.json").write_text(json.dumps(provenance, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = {
        "scenario_passed": metrics["overall_scenario_pass_rate"]["passed"],
        "scenario_total": metrics["overall_scenario_pass_rate"]["total"],
        "reproducibility_pass": reproducibility["pass"],
        "provenance_covered": provenance["covered_count"],
        "provenance_total": provenance["claim_key_count"],
        "all_passed": metrics["overall_scenario_pass_rate"]["rate"] == 1.0 and reproducibility["pass"] and provenance["all_covered"] and external["pass"],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
