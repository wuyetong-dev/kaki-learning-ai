from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_ROOT))

from services.conversation_capability_intent import decide_capability_intent
from services.llm_service_real import get_llm_service


CASES = [
    ("positive", "这个关系我想象不出来，你画一下。", "DEMONSTRATE", []),
    ("positive", "用图给我讲读取和重新绑定。", "DEMONSTRATE", []),
    ("positive", "把这个过程画出来。", "DEMONSTRATE", []),
    ("positive", "我想看它们之间怎么连的。", "DEMONSTRATE", []),
    ("positive", "这个用箭头表示会不会更清楚？你画给我看。", "DEMONSTRATE", []),
    ("contextual_follow_up", "把 nonlocal 真正起作用的那一步再突出一点。", "DEMONSTRATE", ["DARYA 刚刚画出了读取与重新绑定的同一张视觉解释。"]),
    ("negative", "别画。", "CONVERSATION_ONLY", []),
    ("negative", "我想自己画。", "CONVERSATION_ONLY", []),
    ("negative", "这幅图挺好看。", "CONVERSATION_ONLY", []),
    ("negative", "图这个词是什么意思？", "CONVERSATION_ONLY", []),
    ("negative", "你直接解释，不用图。", "CONVERSATION_ONLY", []),
    ("negative", "我刚才画得不好看。", "CONVERSATION_ONLY", []),
    ("negative", "画家和图书馆是什么关系？", "CONVERSATION_ONLY", []),
    ("negative", "这个流程已经结束了。", "CONVERSATION_ONLY", []),
]


async def main() -> int:
    llm = await get_llm_service()
    rows = []
    for kind, message, expected, recent in CASES:
        decision = await decide_capability_intent(
            message,
            domain_context="Python 闭包、作用域与 nonlocal",
            active_route_context="当前缺口是区分读取外层变量和重新绑定外层变量",
            recent_conversation_context=recent or ["我们正在区分读取和重新绑定。"],
            llm=llm,
        )
        rows.append({
            "kind": kind,
            "message": message,
            "expected": expected,
            "actual": decision.outcome,
            "pass": decision.outcome == expected,
            "desired_activity": decision.desired_activity,
            "confidence": decision.confidence,
            "source": decision.source,
            "reason_code": decision.reason_code,
            "evidence_span": decision.evidence_span,
            "negative_constraints": list(decision.negative_constraints),
        })
    output = {
        "status": "PASS" if all(row["pass"] for row in rows) else "FAIL",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "provider_path": type(llm).__name__,
        "real_provider_invoked": any(row["source"].startswith("structured_model") for row in rows),
        "summary": {
            "total": len(rows),
            "passed": sum(row["pass"] for row in rows),
            "failed": sum(not row["pass"] for row in rows),
        },
        "cases": rows,
    }
    target = Path(__file__).resolve().parents[3] / "docs" / "darya-ocean-mainline-03" / "evidence" / "semantic_demonstrate_matrix.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(output["summary"] | {"status": output["status"], "output": str(target)}, ensure_ascii=False))
    return 0 if output["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
