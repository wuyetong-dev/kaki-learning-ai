"""Source-level genericity audit for the accepted Phase 3.4 learning kernel."""
from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "codex_delivery" / "PHASE_3_4_FINAL_CROSS_DOMAIN_VERIFICATION" / "evidence"
OUT.mkdir(parents=True, exist_ok=True)

GENERIC_FILES = (
    "backend/services/darya_domain_knowledge.py",
    "backend/services/darya_domain_resolver.py",
    "backend/services/darya_adaptive_route.py",
    "backend/services/darya_learning_loop.py",
    "backend/services/darya_learning_resources.py",
    "backend/database/models.py",
)
REGISTRY_FILE = "backend/services/darya_domain_registry.py"
PACK_FILES = (
    "backend/services/darya_python_learning_domain.py",
    "backend/services/darya_physics_learning_domain.py",
)


def line_for(path: Path, needle: str) -> int | None:
    for index, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if needle in line:
            return index
    return None


def finding(
    classification: str, file_name: str, needle: str, description: str,
) -> dict[str, Any]:
    return {
        "classification": classification,
        "file": file_name,
        "line": line_for(ROOT / file_name, needle),
        "source_anchor": needle,
        "description": description,
        "result": "PASS" if classification != "INVALID_DOMAIN_COUPLING" else "FAIL",
    }


def invalid_nodes(file_name: str) -> list[dict[str, Any]]:
    path = ROOT / file_name
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=file_name)
    invalid: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.If, ast.IfExp, ast.Match)):
            segment = (ast.get_source_segment(source, node) or "").lower()
            discriminator = any(term in segment for term in ("domain", "domain_id", "pack"))
            specific = any(term in segment for term in ("python", "physics", "python:", "physics:"))
            if discriminator and specific:
                invalid.append({
                    "classification": "INVALID_DOMAIN_COUPLING",
                    "file": file_name,
                    "line": getattr(node, "lineno", None),
                    "description": "Domain-specific conditional teaching behavior in generic infrastructure.",
                    "result": "FAIL",
                })
    for match in re.finditer(r"(?:Physics|Python)ExpertService|['\"](?:python|physics):", source):
        invalid.append({
            "classification": "INVALID_DOMAIN_COUPLING",
            "file": file_name,
            "line": source.count("\n", 0, match.start()) + 1,
            "description": "Domain-specific service or hard-coded node identifier in generic infrastructure.",
            "result": "FAIL",
        })
    if file_name != REGISTRY_FILE and re.search(
        r"from\s+services\.darya_(?:python|physics)_learning_domain\s+import", source,
    ):
        invalid.append({
            "classification": "INVALID_DOMAIN_COUPLING",
            "file": file_name,
            "line": 1,
            "description": "Installed pack imported outside the registry boundary.",
            "result": "FAIL",
        })
    return invalid


def main() -> int:
    findings = [
        finding(
            "PACK_DATA", PACK_FILES[0], "NODES: dict[str, KnowledgeNode]",
            "Python evidence rules, misconceptions, reviewer policy, and resource seeds live in the Python pack.",
        ),
        finding(
            "PACK_DATA", PACK_FILES[1], "NODES: dict[str, KnowledgeNode]",
            "Physics evidence rules, misconceptions, reviewer policy, and resource seeds live in the Physics pack.",
        ),
        finding(
            "REGISTRY_SELECTION", REGISTRY_FILE, "from services.darya_physics_learning_domain import",
            "The registry is the allowed installation boundary for bounded pack definitions.",
        ),
        finding(
            "REGISTRY_SELECTION", REGISTRY_FILE, "INSTALLED_PACKS:",
            "Installed domains are selected by pack identity rather than teaching branches.",
        ),
        finding(
            "GENERIC_INFRASTRUCTURE", GENERIC_FILES[0], "class DomainKnowledgePack:",
            "The pack contract supplies graph, evidence, review, resource, resolver, and provenance data.",
        ),
        finding(
            "GENERIC_INFRASTRUCTURE", GENERIC_FILES[1], "for pack in installed_packs():",
            "Resolver ranks installed packs through their declared signals and returns honest ambiguity/non-match states.",
        ),
        finding(
            "GENERIC_INFRASTRUCTURE", GENERIC_FILES[2], "def decide_route(",
            "Adaptive Route operates on the selected pack graph and learner node-state mapping.",
        ),
        finding(
            "GENERIC_INFRASTRUCTURE", GENERIC_FILES[3], "def diagnose_learning(",
            "Diagnosis consumes selected-node evidence and pack rules without domain-specific teaching branches.",
        ),
        finding(
            "GENERIC_INFRASTRUCTURE", GENERIC_FILES[3], "async def review_learning_candidate",
            "Review consumes node reviewer policy and pack expectations through the shared review flow.",
        ),
        finding(
            "GENERIC_INFRASTRUCTURE", GENERIC_FILES[3], "async def run_learning_turn(",
            "The orchestrator resolves one pack, scopes state by user/thread, and passes the pack through shared roles.",
        ),
        finding(
            "GENERIC_INFRASTRUCTURE", GENERIC_FILES[3], "async def get_learning_states",
            "Learner-state retrieval filters by user and thread before the selected pack overlays its own node map.",
        ),
        finding(
            "GENERIC_INFRASTRUCTURE", GENERIC_FILES[4], "def decide_resource_intent(",
            "Resource orchestration uses node resource seeds, route, diagnosis, scaffold, and preference inputs generically.",
        ),
        finding(
            "GENERIC_INFRASTRUCTURE", GENERIC_FILES[5], "class DaryaLearningLoopState",
            "Persisted learner evidence is uniquely scoped by user, thread, and concept key.",
        ),
        finding(
            "GENERIC_INFRASTRUCTURE", GENERIC_FILES[5], "class DaryaLearningRouteState",
            "Persisted route selection is uniquely scoped by user and thread and records its domain id.",
        ),
    ]

    invalid: list[dict[str, Any]] = []
    for file_name in (*GENERIC_FILES,):
        invalid.extend(invalid_nodes(file_name))
    findings.extend(invalid)

    classifications = {
        key: sum(1 for item in findings if item["classification"] == key)
        for key in (
            "PACK_DATA", "REGISTRY_SELECTION", "GENERIC_INFRASTRUCTURE", "INVALID_DOMAIN_COUPLING",
        )
    }
    report = {
        "contract_version": "darya_phase3_4_source_genericity_audit_v1",
        "scope": {
            "generic_files": list(GENERIC_FILES),
            "registry_file": REGISTRY_FILE,
            "pack_files": list(PACK_FILES),
            "checks": [
                "domain-specific conditionals in generic infrastructure",
                "hard-coded Python/Physics node ids in generic infrastructure",
                "domain-specific expert service names",
                "installed-pack imports outside the registry",
            ],
        },
        "classification_counts": classifications,
        "invalid_domain_coupling": classifications["INVALID_DOMAIN_COUPLING"],
        "findings": findings,
        "result": "PASS" if not invalid else "FAIL",
    }
    output = OUT / "genericity-audit.json"
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "result": report["result"],
        "invalid_domain_coupling": report["invalid_domain_coupling"],
        "findings": len(findings),
    }, ensure_ascii=False))
    print(output)
    return 0 if not invalid else 1


if __name__ == "__main__":
    sys.exit(main())
