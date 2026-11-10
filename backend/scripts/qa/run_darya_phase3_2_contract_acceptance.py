"""Deterministic contract evidence for the Phase 3.2 generic kernel and route."""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from database.models import Base, ChatSession, User
from services.darya_adaptive_route import decide_route
from services.darya_learning_loop import run_learning_turn
from services.darya_python_learning_domain import K2, K4, K5, K7, NODES, graph_contract


OUT = ROOT / "codex_delivery" / "PHASE_3_2_GENERALIZED_LEARNING_ADAPTIVE_ROUTE" / "evidence"
OUT.mkdir(parents=True, exist_ok=True)
PERSPECTIVE = {
    "contract_version": "darya_current_perspective_v1",
    "action": "ANSWER",
    "current_goal": {"value": "掌握 Python 闭包和 nonlocal"},
    "recommended_next_move": "找到最影响理解的一个判断。",
    "selected_context_counts": {"long_term_memory": 1, "user_context": 0},
}


async def main() -> int:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    checks: list[dict] = []

    def check(name: str, passed: bool, detail: str = "") -> None:
        checks.append({"name": name, "pass": bool(passed), "detail": detail})

    async with factory() as db:
        user = User(username="phase32-contract", password_hash="test")
        db.add(user)
        await db.flush()
        threads = ["k2", "k4", "k5", "adaptive"]
        db.add_all([ChatSession(user_id=user.id, thread_id=thread, messages=[]) for thread in threads])
        await db.commit()
        messages = {
            "k2": "我在学习 Python 局部作用域。我觉得函数里赋值会直接改全局变量。",
            "k4": "我在学习闭包读取。我觉得外层调用结束后调用栈还在，所以闭包能读取。",
            "k5": "我在学习 Python 闭包。我觉得能看到外层 counter，所以不用 nonlocal。",
        }
        expected = {"k2": K2, "k4": K4, "k5": K5}
        generic: dict[str, dict] = {}
        for index, (thread, message) in enumerate(messages.items()):
            result = await run_learning_turn(
                db, user_id=user.id, thread_id=thread, message=message,
                message_id=f"generic-{index}", perspective=PERSPECTIVE,
            )
            review = result["roles"]["review"]
            generic[thread] = {
                "node_id": result["concept_key"],
                "role_contracts": {key: value.get("contract_version") for key, value in result["roles"].items()},
                "review_first_round_categories": [item["category"] for item in review["reviews"][0]["issues"]],
                "review_verdicts": review["verdicts"],
                "review_materially_changed": review["materially_changed"],
            }
            check(f"generic kernel completed {expected[thread]}", result["concept_key"] == expected[thread] and review["status"] == "passed")

        journey_messages = [
            "我想系统掌握 Python 闭包，重点理解 nonlocal，明天面试会问。",
            "我觉得函数里面赋值会直接改外层的同名变量；既然能看到 counter，就不用 nonlocal。",
            "因为函数体里给 total 赋值而没有 global 时，total 会被当作当前函数的局部名字，不会去改外层同名变量。",
            "换成 value = value + 1 也一样：左边赋值让 value 属于当前函数；右边读取时局部值还没建立，所以会报错。",
        ]
        journey = []
        for index, message in enumerate(journey_messages):
            result = await run_learning_turn(
                db, user_id=user.id, thread_id="adaptive", message=message,
                message_id=f"route-{index}", perspective=PERSPECTIVE,
                relevant_memories=[{"id": 32, "topic": "technical:experience", "content": "我熟悉 Python 和 FastAPI 后端开发"}],
            )
            journey.append({
                "message_id": f"route-{index}", "evidence_node": result["concept_key"],
                "route_before": result["route"]["before"], "route_after": result["route"]["after"],
                "state_update": result["learner_state"]["update"],
                "scaffold_level": result["roles"]["decision"]["scaffold_level"],
            })
        check("route backtracked after prerequisite evidence", journey[1]["route_after"]["movement"] == "backward" and journey[1]["route_after"]["next_node"] == K2)
        check("scaffold changed while route stayed", journey[2]["route_after"]["movement"] == "stay" and journey[2]["scaffold_level"] == "L1")
        check("route moved forward after transfer evidence", journey[3]["route_after"]["movement"] == "forward" and journey[3]["route_after"]["next_node"] == K4)
        check("mastery remained conservative", journey[3]["state_update"]["mastery_complete"] is False)

        states = {node_id: {"mastery_status": "unknown"} for node_id in NODES}
        states[K4] = {"mastery_status": "demonstrated"}
        branch_nonlocal = decide_route(
            learner_goal="准备 nonlocal 面试题", target_node_id=K4, current_node_id=K4,
            node_states=states, diagnosis={"confidence": .9}, evidence={}, perspective={},
        )
        branch_factory = decide_route(
            learner_goal="想写实用函数工厂和装饰器", target_node_id=K4, current_node_id=K4,
            node_states=states, diagnosis={"confidence": .9}, evidence={}, perspective={},
        )
        check("controlled evidence selects competing branches", branch_nonlocal["next_node"] == K5 and branch_factory["next_node"] == K7)

    await engine.dispose()
    graph = graph_contract()
    check("graph has seven inspectable nodes", len(graph["nodes"]) == 7)
    check("graph has a real branch", sum(1 for edge in graph["edges"] if edge["source"] == K4) == 2)
    report = {
        "phase": "3.2-generalized-learning-adaptive-route",
        "evidence_kind": "deterministic_controlled_fixture",
        "browser_evidence_is_separate": True,
        "checks": checks,
        "graph": graph,
        "three_node_generic_kernel": generic,
        "route_replanning": journey,
        "controlled_branch_case": {"nonlocal_goal": branch_nonlocal, "function_factory_goal": branch_factory},
        "summary": {"passed": sum(1 for item in checks if item["pass"]), "total": len(checks), "all_passed": all(item["pass"] for item in checks)},
    }
    output = OUT / "phase3-2-kernel-route-contract-acceptance.json"
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False))
    print(output)
    return 0 if report["summary"]["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
