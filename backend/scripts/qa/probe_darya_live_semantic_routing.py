"""Probe the configured runtime model through the production intent boundary."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from config import settings
from services.conversation_capability_intent import decide_capability_intent
from services.llm_service_real import get_llm_service


PROGRAMMING = "Python 编程 · 闭包重绑与 nonlocal · 当前正在完成一个实现练习"
CASES = [
    *[(message, "CODE_LAB", PROGRAMMING) for message in [
        "我想直接写个代码试试。", "我自己敲一下。", "给我个地方让我实现。",
        "别直接告诉我答案，我来写。", "我想跑一下看看。", "直接动手试试吧。",
        "给我个能写代码的地方。", "这个我想自己实现一下。",
        "别讲了，我自己做一个看看。", "给我个空架子，我来补。",
        "轮到我了。", "轮到我上手了。", "把编辑器给我，我亲自完成。",
    ]],
    ("看看我到底会没会。", "ASSESSMENT", PROGRAMMING),
    ("一步一步带我来。", "PRACTICAL_GUIDE", PROGRAMMING),
    ("可以帮我整理一下这个吗？", "HANDOUT", PROGRAMMING),
    ("把重点收成一份我能保存看的。", "HANDOUT", PROGRAMMING),
    *[(message, "CONVERSATION_ONLY", PROGRAMMING) for message in [
        "我觉得写代码的人都挺厉害的。", "这个例子我自己看懂了。",
        "测试这个词在这里是什么意思？", "资料里为什么这么写？",
        "给我来个东西。", "给我讲讲这段代码是什么意思。",
    ]],
]


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    llm = await get_llm_service()
    gate = asyncio.Semaphore(3)

    async def probe(message: str, expected: str, context: str) -> dict:
        async with gate:
            decision = await decide_capability_intent(
                message, domain_context=context, llm=llm,
            )
        return {
            "message": message,
            "expected": expected,
            "actual": decision.outcome,
            "pass": decision.outcome == expected,
            "source": decision.source,
            "confidence": decision.confidence,
            "reason_code": decision.reason_code,
            "evidence_span": decision.evidence_span,
        }

    rows = await asyncio.gather(*(probe(*case) for case in CASES))
    provider = settings.LLM_PROVIDER.lower()
    model = (
        settings.OPENAI_COMPATIBLE_MODEL if provider == "openai_compatible" else
        settings.DEEPSEEK_MODEL if provider == "deepseek" else settings.LLM_MODEL
    )
    payload = {
        "status": "PASS" if all(row["pass"] for row in rows) else "FAIL",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "provider": provider,
        "model": model,
        "credential_recorded": False,
        "contract": "configured runtime model -> strict JSON -> production reconciliation",
        "rows": rows,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "status": payload["status"],
        "rows": len(rows),
        "failed": [row["message"] for row in rows if not row["pass"]],
        "output": str(args.output),
    }, ensure_ascii=False))
    if payload["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
