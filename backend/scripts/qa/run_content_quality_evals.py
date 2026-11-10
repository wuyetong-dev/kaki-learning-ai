"""Run the content-quality eval corpus. This is the ratchet for prompt changes.

Every prompt or threshold change to a generator is a change to what the product
will accept. Until this script existed, nobody could tell whether a change made
the gate stricter, looser, or silently blind to a defect it used to catch.

    python backend/scripts/qa/run_content_quality_evals.py            # 确定性层，秒级，可进 CI
    python backend/scripts/qa/run_content_quality_evals.py --live     # 再加教学评审（花模型调用）
    python backend/scripts/qa/run_content_quality_evals.py --live --update-baseline

Exit code is 1 when any case misses its expectation, or when a live run scores
below the stored baseline.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))

from services.content_quality_gate import (  # noqa: E402
    normalize_teaching_review, prescan, run_content_quality_gate,
)

CORPUS = BACKEND / "tests" / "evals" / "content_quality_corpus.json"
BASELINE = BACKEND / "tests" / "evals" / "content_quality_baseline.json"
SEVERITY_ORDER = {"none": 0, "low": 1, "medium": 2, "high": 3, "blocking": 4}


def worst_severity(issues: list[dict]) -> str:
    if not issues:
        return "none"
    return max((str(issue.get("severity")) for issue in issues),
               key=lambda value: SEVERITY_ORDER.get(value, 0))


def deterministic_report(cases: list[dict]) -> tuple[list[dict], bool]:
    rows: list[dict] = []
    ok = True
    for case in cases:
        issues = prescan(case["kind"], case["candidate"], case["topic"])
        categories = sorted({str(issue.get("category")) for issue in issues})
        review = normalize_teaching_review({}, round_number=1, prescan_issues=issues)
        actual = worst_severity(issues)
        missing = [category for category in case["must_flag"] if category not in categories]
        too_weak = SEVERITY_ORDER[actual] < SEVERITY_ORDER[case["expect_at_least"]]
        false_positive = case["expect_at_least"] == "none" and bool(issues)
        passed = not missing and not too_weak and not false_positive
        ok = ok and passed
        rows.append({
            "id": case["id"], "kind": case["kind"], "severity": actual,
            "expected": case["expect_at_least"], "verdict": review["verdict"],
            "categories": categories, "missing": missing, "passed": passed,
        })
    return rows, ok


async def live_report(cases: list[dict]) -> dict[str, dict]:
    scores: dict[str, dict] = {}
    for case in cases:
        result = await run_content_quality_gate(
            kind=case["kind"], candidate=case["candidate"], topic=case["topic"],
        )
        scores[case["id"]] = {
            "verdict": result["verdict"],
            "scores": result["scores"],
            "revision_rounds": result["revision_rounds"],
        }
        print(f"  · {case['id']:<38} {result['verdict']:<7} {result['scores']}", flush=True)
    return scores


# 评审是模型，同一份内容两次给分本来就会差一分。容差必须存在：一个每次跑都报警的
# 棘轮会被无视，那比没有棘轮更糟。真正该拦的是"掉档"和"判定翻转"。
SCORE_TOLERANCE = 1
# 判定从通过掉到需要重做，才是真的退化。
_VERDICT_RANK = {"pass": 2, "revise": 1, "block": 0}


def compare_baseline(scores: dict[str, dict], baseline: dict) -> bool:
    """A live score may wobble by a point; it may not fall by more than that."""
    previous = dict(baseline.get("scores") or {})
    if not previous:
        print("  基线为空：这次的结果会被记为第一版基线。")
        return True
    regressions: list[str] = []
    for case_id, current in scores.items():
        before = previous.get(case_id)
        if not before:
            continue
        for key, value in (current.get("scores") or {}).items():
            old = (before.get("scores") or {}).get(key)
            if isinstance(old, int) and value < old - SCORE_TOLERANCE:
                regressions.append(f"{case_id}.{key}: {old} → {value}（超过 {SCORE_TOLERANCE} 分容差）")
        old_verdict = _VERDICT_RANK.get(str(before.get("verdict") or ""), -1)
        new_verdict = _VERDICT_RANK.get(str(current.get("verdict") or ""), -1)
        if new_verdict < old_verdict:
            regressions.append(
                f"{case_id}.verdict: {before.get('verdict')} → {current.get('verdict')}"
            )
    if regressions:
        print("  真的退化了：")
        for row in regressions:
            print(f"    - {row}")
        return False
    print(f"  没有超过 {SCORE_TOLERANCE} 分的回落，也没有判定翻转。")
    return True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", help="同时运行教学评审（会产生模型调用）")
    parser.add_argument("--update-baseline", action="store_true", help="把这次的实测分数写成新基线")
    args = parser.parse_args()

    payload = json.loads(CORPUS.read_text(encoding="utf-8"))
    cases = list(payload["cases"])
    print(f"语料库 {CORPUS.name}：{len(cases)} 条\n")

    rows, ok = deterministic_report(cases)
    print(f"{'case':<38}{'kind':<14}{'worst':<10}{'expected':<10}verdict")
    for row in rows:
        flag = "  " if row["passed"] else "✗ "
        print(f"{flag}{row['id']:<36}{row['kind']:<14}{row['severity']:<10}{row['expected']:<10}{row['verdict']}")
        if not row["passed"]:
            detail = row["missing"] and f"缺少 {row['missing']}" or "严重度不足或出现误报"
            print(f"    {detail}；实际类别 {row['categories']}")

    if args.live:
        print("\n教学评审（live）：")
        scores = asyncio.run(live_report(cases))
        baseline = json.loads(BASELINE.read_text(encoding="utf-8")) if BASELINE.exists() else {}
        if not compare_baseline(scores, baseline):
            ok = False
        if args.update_baseline:
            BASELINE.write_text(json.dumps(
                {"contract": "darya.content-quality-baseline.v1", "scores": scores},
                ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"  已写入基线 {BASELINE.name}")

    print("\n结果：" + ("全部符合预期。" if ok else "有不符合预期的条目。"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
