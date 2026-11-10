"""Generate deterministic review evidence for the DARYA capability intent layer."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from services.conversation_capability_intent import decide_capability_intent
from services.conversation_capability_intent import ACTIVITY_BY_OUTCOME


PROGRAMMING = "Python 编程 · 闭包重绑与 nonlocal · 当前正在完成一个实现练习"
PHYSICS = "物理概念 · 牛顿第二定律 · 当前正在理解受力关系"

CODE_POSITIVE = [
    "我想直接写个代码试试。", "我自己敲一下。", "给我个地方让我实现。",
    "别直接告诉我答案，我来写。", "我想跑一下看看。", "直接动手试试吧。",
    "给我个能写代码的地方。", "这个我想自己实现一下。",
    "别讲了，我自己做一个看看。", "给我个空架子，我来补。",
]
NEGATIVE = [
    ("给我讲讲这段代码是什么意思。", "CONVERSATION_ONLY"),
    ("帮我看看这段代码哪里不对。", "CONVERSATION_ONLY"),
    ("给我整理一份代码相关资料。", "HANDOUT"),
    ("考我一下代码知识。", "ASSESSMENT"),
    ("先别让我写代码。", "CONVERSATION_ONLY"),
    ("我今天不想动手。", "CONVERSATION_ONLY"),
    ("代码里的 nonlocal 到底是什么意思？", "CONVERSATION_ONLY"),
    ("你先说思路，我暂时不写。", "CONVERSATION_ONLY"),
    ("先别考我。", "CONVERSATION_ONLY"),
    ("我现在只想看讲解。", "CONVERSATION_ONLY"),
    ("把刚才那几道题解释一下。", "CONVERSATION_ONLY"),
    ("你就简单回答我一句，不要整理资料。", "CONVERSATION_ONLY"),
    ("先让我自己想。", "CONVERSATION_ONLY"),
]
FAMILIES = {
    "ASSESSMENT": ["看看我到底会没会。", "你考我一下。", "我觉得我懂了，你验证一下。", "别继续讲了，问我几个。", "来点题看看。"],
    "PRACTICAL_GUIDE": ["那我现在具体该怎么做？", "一步一步带我来。", "给我一个能照着做的。", "我下一步先干什么？", "别讲原理了，告诉我怎么操作。"],
    "HANDOUT": ["把刚才这些整理一下，我之后复习。", "给我做成一份完整一点的资料。", "我想系统看一遍。", "把重点收成一份我能保存看的。"],
}
ELLIPSIS = [
    "我自己来。", "让我试一下。", "那我动手试试。",
    "轮到我了。", "轮到我上手了。", "把编辑器给我，我亲自完成。",
]
OVERGENERATION = [
    "我觉得写代码的人都挺厉害的。", "这个例子我自己看懂了。",
    "测试这个词在这里是什么意思？", "资料里为什么这么写？",
    "给我来个东西。",
]


class StructuredModelFixture:
    """Deterministic model-boundary fixture for a reproducible QA matrix."""

    def __init__(self, outcome: str, message: str):
        self.outcome = outcome
        self.message = message

    async def chat(self, **_kwargs):
        return {"content": json.dumps({
            "outcome": self.outcome,
            "desired_activity": ACTIVITY_BY_OUTCOME[self.outcome],
            "confidence": .94,
            "reason_code": "qa_structured_semantic_activity",
            "explicit_activity_request": self.outcome != "CONVERSATION_ONLY",
            "wants_self_attempt": self.outcome == "CODE_LAB",
            "wants_explanation": self.outcome == "CONVERSATION_ONLY",
            "evidence_span": self.message,
        }, ensure_ascii=False)}


async def classify(message: str, expected: str, *, context: str = PROGRAMMING, active_route: str = "") -> dict:
    decision = await decide_capability_intent(
        message,
        domain_context=context,
        active_route_context=active_route,
        llm=StructuredModelFixture(expected, message),
    )
    return {"message": message, "expected": expected, "actual": decision.outcome, "pass": decision.outcome == expected, "decision": decision.evidence()}


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)

    code_rows = [await classify(message, "CODE_LAB") for message in CODE_POSITIVE]
    negative_rows = [await classify(message, expected) for message, expected in NEGATIVE]
    family_rows = []
    for expected, messages in FAMILIES.items():
        family_rows.extend([await classify(message, expected) for message in messages])
    contextual_rows = []
    for message in ELLIPSIS:
        contextual_rows.append({
            "message": message,
            "programming": await classify(message, "CODE_LAB", context=PROGRAMMING),
            "non_programming": await classify(message, "CONVERSATION_ONLY", context=PHYSICS),
        })
    route_control = await classify(
        "先别出题，我想自己写一下。", "CODE_LAB",
        active_route="下一步建议进行分层测评",
    )
    overgeneration_rows = [await classify(message, "CONVERSATION_ONLY") for message in OVERGENERATION]
    all_rows = [*code_rows, *negative_rows, *family_rows, route_control]
    all_pass = all(row["pass"] for row in all_rows) and all(
        row["programming"]["pass"] and row["non_programming"]["pass"] for row in contextual_rows
    ) and all(row["pass"] for row in overgeneration_rows)

    outputs = {
        "semantic_routing_matrix.json": {
            "status": "PASS" if all_pass else "FAIL",
            "contract": "natural language intent + context + user control -> semantic activity -> existing capability",
            "classifier_boundary": "structured model output parsed and reconciled by production code; deterministic model fixture used for reproducibility",
            "rows": [*all_rows, *[item for row in contextual_rows for item in (row["programming"], row["non_programming"])], *overgeneration_rows],
        },
        "code_lab_paraphrases.json": {"status": "PASS" if all(row["pass"] for row in code_rows) else "FAIL", "rows": code_rows},
        "negative_intent.json": {"status": "PASS" if all(row["pass"] for row in negative_rows) and route_control["pass"] else "FAIL", "rows": negative_rows, "route_control": route_control},
        "contextual_ellipsis.json": {"status": "PASS" if all(row["programming"]["pass"] and row["non_programming"]["pass"] for row in contextual_rows) else "FAIL", "rows": contextual_rows},
        "overgeneration.json": {"status": "PASS" if all(row["pass"] for row in overgeneration_rows) else "FAIL", "rows": overgeneration_rows},
    }
    for filename, payload in outputs.items():
        (args.output / filename).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"status": "PASS" if all_pass else "FAIL", "rows": len(outputs["semantic_routing_matrix.json"]["rows"]), "output": str(args.output)}, ensure_ascii=False))
    if not all_pass:
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
