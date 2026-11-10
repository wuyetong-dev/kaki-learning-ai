"""Generate a request-grounded Python function lab on the existing runner/judge."""
from __future__ import annotations

import ast
import json
import re
from typing import Any

from services.code_executor import run_private_closure_counter_judge
from services.llm_service_real import get_llm_service


def validate_lab(candidate: dict[str, Any]) -> dict[str, Any]:
    name = str(candidate.get("function_name") or "")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", name):
        raise ValueError("函数名无效")
    starter = str(candidate.get("starter_source") or "")
    reference = str(candidate.get("reference_source") or "")
    for source in (starter, reference):
        tree = ast.parse(source)
        if len(source) > 6000 or not any(isinstance(n, ast.FunctionDef) and n.name == name for n in tree.body):
            raise ValueError("代码必须定义约定的函数")
    cases = candidate.get("cases")
    if not isinstance(cases, list) or not 3 <= len(cases) <= 8 or any(not isinstance(c, dict) for c in cases):
        raise ValueError("需要3到8组测试")
    if len({json.dumps(c.get("args"), sort_keys=True) for c in cases}) != len(cases):
        raise ValueError("测试输入不能重复")
    if not str(candidate.get("task") or "").strip() or not str(candidate.get("title") or "").strip():
        raise ValueError("缺少题目说明")
    result = run_private_closure_counter_judge(reference, function_name=name, cases=cases)
    if result.tests_passed != len(cases) or result.exit_code or result.timed_out:
        raise ValueError("参考解与测试答案不一致或不符合运行边界")
    initial = run_private_closure_counter_judge(starter, function_name=name, cases=cases)
    if initial.tests_passed == len(cases):
        raise ValueError("起始代码不能预填完整答案")
    return {**candidate, "validation": {"reference_tests_passed": result.tests_passed,
            "tests_total": len(cases), "starter_is_incomplete": True}}


async def generate_goal_code_lab(*, user_id: int, request: str, instruction: str = "", llm=None) -> dict[str, Any]:
    owned = llm is None
    llm = llm or await get_llm_service()
    prompt = (
        "根据学生本轮请求编一道可以编辑、运行、正式提交判定的Python函数练习，不能改成旧课程的题。"
        "必须明确函数名、参数、输入范围、返回值；用pass留出函数体，不预填解答，提供一个print示例调用方便运行。"
        "运行边界：只使用内置函数、循环、条件、索引、切片和运算；不支持导入、属性访问、类、反射、文件、网络或输入input。"
        "题目设计也必须遵守这些边界。测试参数和返回值只能是JSON数据，3至8组不同输入，含边界情况。"
        "reference_source是只存在服务端的正确解，cases每项为args数组和expected返回值。"
        "不要把测试器、内部上下文写入题面或学生代码。\n学生请求：" + request[:1200]
        + "\n生成上下文（只供选题）：" + instruction[:1800]
    )
    schema = {"title":"练习标题", "task":"具体题目与输入输出约定", "function_name":"solve",
              "starter_source":"def solve(n):\n    pass\n\nprint(solve(3))\n",
              "reference_source":"完整正确函数", "cases":[{"args":[1], "expected":1}],
              "checkpoint":"提交前检查什么"}
    try:
        error = ""
        for _ in range(2):
            raw = await llm.structured_output([{"role":"user", "content":prompt + error}], schema,
                                            system_prompt="你是Python练习命题教师。严格输出JSON，优先满足当前学生请求。", cache_user_id=user_id)
            try:
                candidate = validate_lab(dict(raw))
                review = await llm.structured_output([{"role":"user", "content":
                    "独立核对这道编程练习是否满足学生当前请求，题目、函数、测试期望值和参考解是否一致。"
                    "不要要求超出题目输入范围的特性。若不一致，明确问题。\n请求：" + request[:1200]
                    + "\n练习：" + json.dumps(candidate, ensure_ascii=False)}],
                    {"ok": True, "reason":"核对结论"}, system_prompt="你是编程题审查者，只输出JSON。", cache_user_id=user_id)
                if review.get("ok") is not True:
                    raise ValueError(str(review.get("reason") or "选题或测试不一致"))
                candidate["validation"]["semantic_review"] = str(review.get("reason") or "已核对")[:600]
                return candidate
            except (ValueError, TypeError, SyntaxError, KeyError) as exc:
                error = "\n上一版检查失败，请重新设计：" + str(exc)[:500]
        raise ValueError("代码练习未通过题目与测试一致性检查：" + error[-400:])
    finally:
        if owned:
            await llm.close()


def lab_output(lab: dict[str, Any], *, topic: str, node_ref: str, source_ref: str) -> dict[str, Any]:
    source = lab["starter_source"]
    refs = [source_ref]
    def block(identity, kind, text, **extra):
        return {"contract":"darya.artifact-block.v1", "block_id":identity, "type":kind,
                "data":{"text":text, **extra}, "knowledge_refs":[node_ref], "source_refs":refs,
                "pedagogy":{}, "interaction_policy":{}, "evidence_policy":{},
                "accessibility":{"text_equivalent":text[:1000]}}
    return {"title":str(lab["title"])[:200], "content":source, "raw_data": {
        "agent":"code", "kind":"code", "language":"python", "source":source,
        "generation_status":"generated",
        "canonical_blocks":[block("code-heading","HEADING",lab["title"],level=1),
                            block("code-task","TASK",lab["task"]),
                            block("code-lab-source","RUNNABLE_CODE",source,language="python",code=source),
                            block("code-check","CHECKPOINT",lab.get("checkpoint") or "先运行检查输出，再提交服务端测试。")],
        "canonical_purpose":{"experience":"PERSONALIZED_CODE_LAB", "learning_goal":topic,
                             "knowledge_refs":[node_ref], "success_criteria":[lab["task"]]},
        "canonical_personalization":{"why_this":"按你本轮提出的练习目标生成，先补代码，再运行和提交。"},
        "canonical_source_refs":refs,
        "interaction_policy":{"run_is_submission":False,"explicit_submit":True,"python_only":True},
        "evidence_policy":{"run_is_evidence":False,"eligible_event":"code_submission_judged"},
        "generation_validation":lab["validation"],
        "judge_contract_private":{"contract":"darya.function-judge.v1", "function_name":lab["function_name"],
                                  "cases":lab["cases"], "tests_total":len(lab["cases"]),
                                  "judge_source":lab["reference_source"]},
    }}
