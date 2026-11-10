from __future__ import annotations

import asyncio
import json
import os
import secrets
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from playwright.sync_api import BrowserContext, Page, expect, sync_playwright
from sqlalchemy import select


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from config import settings
from database.connection import close_db, get_db_session, init_db
from database.models import AIImpression, ChatSession, DaryaLearningLoopState, DaryaLearningRouteState, User
from services.tide_long_term_memory import persist_explicit_memory
from utils.auth import hash_password


BASE = "http://127.0.0.1:5174"
OUT = ROOT / "docs" / "product-completion-05a" / "evidence"
SHOTS = OUT / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)
SHOTS.mkdir(parents=True, exist_ok=True)
NODE = "python:closure_rebinding_nonlocal"


async def setup_users() -> dict[str, Any]:
    os.chdir(ROOT / "backend")
    await init_db(settings.DATABASE_URL)
    suffix = datetime.utcnow().strftime("%m%d%H%M%S") + secrets.token_hex(2)
    password = "Pc05a-" + secrets.token_urlsafe(12)
    result: dict[str, Any] = {"password": password}
    try:
        async with get_db_session() as db:
            users = {}
            for role in ("a", "b", "fresh"):
                user = User(username=f"pc05a_{role}_{suffix}", password_hash=hash_password(password))
                db.add(user)
                await db.flush()
                users[role] = user
                result[role] = {"id": user.id, "username": user.username}
            thread_id = f"pc05a-a-{suffix}"
            db.add_all([
                ChatSession(user_id=users["a"].id, thread_id=thread_id, messages=[], message_count=0),
                DaryaLearningLoopState(
                    user_id=users["a"].id,
                    thread_id=thread_id,
                    concept_key=NODE,
                    mastery_estimate=.72,
                    current_misconception="需要迁移验证",
                    diagnosis_confidence=.88,
                    support_level="L1",
                    last_observation="已能解释闭包读取和基础 nonlocal 规则",
                    evidence=[{"outcome": "correct", "quality": "SERVER_JUDGED"}],
                    change_history=[],
                    latest_cycle={},
                    cycle_count=2,
                    revision=2,
                ),
                DaryaLearningRouteState(
                    user_id=users["a"].id,
                    thread_id=thread_id,
                    domain_id="python_scope_closure_v1",
                    learner_goal="解释何时需要 nonlocal，并迁移到只读与对象修改变体。",
                    target_node_id=NODE,
                    current_node_id=NODE,
                    latest_plan={"next_node_title": "闭包里的 nonlocal"},
                    route_history=[],
                    revision=2,
                ),
                AIImpression(
                    user_id=users["a"].id,
                    impression_key="pace:pause-before-help",
                    dimension="learning_pace",
                    summary="遇到陌生概念时，你有时希望先停一下自己想。",
                    confidence=.78,
                    scope="learning",
                    evidence_count=2,
                    evidence_refs=[],
                    first_observed_at=datetime.utcnow(),
                    last_observed_at=datetime.utcnow(),
                    status="active",
                    source_type="ai_inference",
                    confirmed_by_user=False,
                    schema_version=1,
                ),
            ])
            result["a"]["thread_id"] = thread_id
            b_memory = await persist_explicit_memory(
                db,
                user_id=users["b"].id,
                thread_id=f"pc05a-b-{suffix}",
                source_message_id="fixture-b-confirmed",
                message="我喜欢先看一条简短规则，然后马上做题练习。",
            )
            result["b"]["memory_id"] = b_memory.id
            await db.commit()
    finally:
        await close_db()
    return result


def login(context: BrowserContext, username: str, password: str, viewport: dict[str, int]) -> Page:
    page = context.new_page()
    page.set_viewport_size(viewport)
    page.goto(f"{BASE}/login", wait_until="domcontentloaded", timeout=30_000)
    page.get_by_test_id("auth-phone").fill(username)
    page.get_by_test_id("auth-password").fill(password)
    page.get_by_test_id("auth-submit").click()
    page.wait_for_url(lambda url: "/login" not in str(url), timeout=20_000)
    if "/onboarding" in page.url:
        page.get_by_test_id("onboarding-direct-start").click()
        page.wait_for_timeout(900)
    page.goto(f"{BASE}/ai-learning", wait_until="domcontentloaded", timeout=30_000)
    page.locator("#input").wait_for(state="visible", timeout=20_000)
    return page


def token(page: Page) -> str:
    return page.evaluate("sessionStorage.getItem('ai_workspace_test_token') || localStorage.getItem('auth_token') || localStorage.getItem('ml_auth_token')")


def set_thread(page: Page, thread_id: str) -> None:
    page.evaluate("id => sessionStorage.setItem('ai_workspace_test_thread_id', id)", thread_id)
    page.goto(f"{BASE}/ai-learning", wait_until="domcontentloaded", timeout=30_000)
    page.locator("#input").wait_for(state="visible", timeout=20_000)


def understanding(page: Page) -> dict[str, Any]:
    return page.evaluate(
        """async () => {
          const auth = sessionStorage.getItem('ai_workspace_test_token') || localStorage.getItem('auth_token') || localStorage.getItem('ml_auth_token');
          const response = await fetch('/api/darya/self-understanding', {headers:{Authorization:`Bearer ${auth}`}});
          return {status:response.status, body:await response.json()};
        }"""
    )


def send_preference(page: Page, text: str, expected_statement: str) -> None:
    page.locator("#input").fill(text)
    page.locator("#send").click()
    page.wait_for_function(
        """async expected => {
          const auth = sessionStorage.getItem('ai_workspace_test_token') || localStorage.getItem('auth_token') || localStorage.getItem('ml_auth_token');
          const response = await fetch('/api/darya/self-understanding', {headers:{Authorization:`Bearer ${auth}`}});
          if (!response.ok) return false;
          const body = await response.json();
          return (body.data?.claims || []).some(item => item.statement === expected);
        }""",
        arg=expected_statement,
        timeout=45_000,
    )
    try:
        expect(page.locator("#send")).to_be_enabled(timeout=90_000)
    except AssertionError:
        page.locator("#stop").click()


def history(page: Page, thread_id: str) -> list[dict[str, Any]]:
    return page.evaluate(
        """async threadId => {
          const auth = sessionStorage.getItem('ai_workspace_test_token') || localStorage.getItem('auth_token') || localStorage.getItem('ml_auth_token');
          const userId = sessionStorage.getItem('ai_workspace_test_user_id') || localStorage.getItem('user_id');
          const response = await fetch(`/api/chat/history/${encodeURIComponent(userId)}?thread_id=${encodeURIComponent(threadId)}`, {headers:{Authorization:`Bearer ${auth}`}});
          const body = await response.json(); const sessions=body.data||[];
          return (sessions.find(item => item.thread_id===threadId)||sessions[0]||{}).messages||[];
        }""",
        thread_id,
    )


def send_handout(page: Page, thread_id: str, text: str) -> dict[str, Any]:
    before_keys = {
        str(action.get("action_key"))
        for item in history(page, thread_id)
        for action in [item.get("conversation_action") if item.get("role") == "assistant" else None]
        if isinstance(action, dict) and action.get("kind") == "HANDOUT" and action.get("action_key")
    }
    page.locator("#input").fill(text)
    page.locator("#send").click()
    action = None
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline and action is None:
        for item in reversed(history(page, thread_id)):
            candidate = item.get("conversation_action") if item.get("role") == "assistant" else None
            if (
                isinstance(candidate, dict)
                and candidate.get("kind") == "HANDOUT"
                and candidate.get("action_key")
                and candidate.get("action_key") not in before_keys
            ):
                action = candidate
                break
        if action is None:
            page.wait_for_timeout(250)
    if not isinstance(action, dict):
        raise AssertionError("new handout action not found in durable history")
    wrap = page.locator(f'.conversation-action-wrap[data-action-key="{action["action_key"]}"]')
    try:
        expect(wrap).to_be_visible(timeout=8_000)
    except AssertionError:
        page.reload(wait_until="domcontentloaded", timeout=30_000)
        page.locator("#input").wait_for(state="visible", timeout=20_000)
        wrap = page.locator(f'.conversation-action-wrap[data-action-key="{action["action_key"]}"]')
        expect(wrap).to_be_visible(timeout=20_000)
    expect(wrap.locator(".inline-artifact-entry")).to_have_attribute("data-status", "ready", timeout=60_000)
    return action


def action_behavior(page: Page, action: dict[str, Any]) -> dict[str, Any]:
    summary = action.get("artifact") or {}
    artifact = page.evaluate(
        """async id => {
          const auth=sessionStorage.getItem('ai_workspace_test_token')||localStorage.getItem('auth_token')||localStorage.getItem('ml_auth_token');
          const response=await fetch(`/api/chat/tasks/artifacts/${id}`, {headers:{Authorization:`Bearer ${auth}`}});
          const body=await response.json(); if (!response.ok) throw new Error(JSON.stringify(body)); return body.data;
        }""",
        summary.get("artifact_id"),
    )
    canonical = artifact.get("canonical") or {}
    personalization = canonical.get("personalization") or {}
    plan = personalization.get("plan") or {}
    blocks = canonical.get("blocks") or []
    return {
        "action_key": action.get("action_key"),
        "artifact_id": summary.get("artifact_id"),
        "first_learning_blocks": [item.get("block_id") for item in blocks[:4]],
        "why_this_order": plan.get("why_this_order"),
        "confirmed_presentation_preference": plan.get("confirmed_presentation_preference"),
        "preference_used_for_mastery": plan.get("preference_used_for_mastery"),
        "support_level": plan.get("support_level"),
        "action_difficulty": plan.get("action_difficulty"),
    }


def layout(page: Page) -> dict[str, Any]:
    return page.evaluate(
        """() => ({
          viewport:{width:innerWidth,height:innerHeight},
          document:{scrollWidth:document.documentElement.scrollWidth,clientWidth:document.documentElement.clientWidth},
          surface:(() => { const el=document.getElementById('selfUnderstandingSurface'); const r=el.getBoundingClientRect(); return {left:r.left,right:r.right,top:r.top,bottom:r.bottom,visible:!el.hidden}; })(),
          rawMarkers:['memory_id','confidence=','support_level','learning_preference:','USER_CONFIRMED'].filter(x => document.body.innerText.includes(x))
        })"""
    )


def shot(page: Page, name: str, report: dict[str, Any]) -> None:
    page.wait_for_timeout(350)
    target = SHOTS / f"{name}.png"
    page.screenshot(path=str(target), full_page=False)
    report["screenshots"].append(str(target.relative_to(OUT)).replace("\\", "/"))
    report["layouts"][name] = layout(page)


def main() -> None:
    users = asyncio.run(setup_users())
    report: dict[str, Any] = {
        "contract_version": "darya_pc05a_browser_acceptance_v1",
        "real_login": {"a": False, "b": False, "fresh": False},
        "console_errors": [], "page_errors": [], "network_5xx": [],
        "screenshots": [], "layouts": {}, "journeys": {},
    }
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context_a = browser.new_context(viewport={"width": 1600, "height": 1000}, locale="zh-CN")
        page = login(context_a, users["a"]["username"], users["password"], {"width": 1600, "height": 1000})
        report["real_login"]["a"] = True
        page.on("pageerror", lambda error: report["page_errors"].append(str(error)))
        page.on("console", lambda message: report["console_errors"].append(message.text) if message.type == "error" else None)
        page.on("response", lambda response: report["network_5xx"].append({"status": response.status, "url": response.url}) if response.status >= 500 else None)
        set_thread(page, users["a"]["thread_id"])

        send_preference(page, "我喜欢先看例子，再理解抽象定义。", "你更容易从具体例子进入新概念。")
        before_understanding = understanding(page)["body"]["data"]
        before_action = send_handout(page, users["a"]["thread_id"], "帮我整理一下这个。")
        before_behavior = action_behavior(page, before_action)
        assert before_behavior["confirmed_presentation_preference"] == "example_first", before_behavior
        assert before_behavior["first_learning_blocks"][1] == "handout-tricky-example", before_behavior

        page.locator("#input").fill("返回后仍应保留的草稿")
        message_count_before = len(history(page, users["a"]["thread_id"]))
        page.locator("#selfUnderstandingOpen").click()
        expect(page.locator("#selfUnderstandingSurface")).to_be_visible(timeout=15_000)
        expect(page.get_by_text("你更容易从具体例子进入新概念。")).to_be_visible(timeout=15_000)
        shot(page, "existing-user-before-1600x1000", report)

        inferred_row = page.locator('.understanding-row[data-certainty="inferred"]').filter(has_text="先停一下自己想")
        inferred_row.get_by_role("button", name="对，就是这样").click()
        expect(page.locator('.understanding-row[data-certainty="confirmed"]').filter(has_text="先停一下自己想")).to_be_visible(timeout=15_000)

        memory_row = page.locator(".understanding-row").filter(has_text="你更容易从具体例子进入新概念。")
        memory_row.get_by_role("button", name="不对").click()
        memory_row.locator("textarea").fill("不对，我喜欢先看一条简短规则，然后马上做题练习。")
        memory_row.get_by_role("button", name="保存纠正").click()
        expect(page.get_by_text("你更喜欢先看一条短规则，再马上练一下。")).to_be_visible(timeout=15_000)
        correction_receipt = understanding(page)["body"]["data"]
        corrected_claim = next(item for item in correction_receipt["claims"] if item["statement"] == "你更喜欢先看一条短规则，再马上练一下。")
        report["journeys"]["surface_correction"] = {"persisted": True, "claim": corrected_claim}
        page.locator("#selfUnderstandingClose").click()
        assert page.locator("#input").input_value() == "返回后仍应保留的草稿"
        assert len(history(page, users["a"]["thread_id"])) == message_count_before

        page.reload(wait_until="domcontentloaded", timeout=30_000)
        page.locator("#input").wait_for(state="visible", timeout=20_000)
        page.locator("#selfUnderstandingOpen").click()
        expect(page.get_by_text("你更喜欢先看一条短规则，再马上练一下。")).to_be_visible(timeout=15_000)
        after_understanding = understanding(page)["body"]["data"]
        page.set_viewport_size({"width": 1440, "height": 900})
        shot(page, "corrected-after-refresh-1440x900", report)
        page.locator("#selfUnderstandingClose").click()

        after_action = send_handout(page, users["a"]["thread_id"], "再帮我整理一下这个。")
        after_behavior = action_behavior(page, after_action)
        assert after_behavior["confirmed_presentation_preference"] == "rule_then_practice", after_behavior
        assert after_behavior["first_learning_blocks"][1] == "handout-rule", after_behavior
        assert before_behavior["first_learning_blocks"][1] != after_behavior["first_learning_blocks"][1]
        assert before_behavior["support_level"] == after_behavior["support_level"] == "L1"
        assert before_behavior["preference_used_for_mastery"] is False and after_behavior["preference_used_for_mastery"] is False

        # B has its own confirmed claim and cannot mutate A's active corrected memory by guessed ID.
        context_b = browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        page_b = login(context_b, users["b"]["username"], users["password"], {"width": 1440, "height": 900})
        report["real_login"]["b"] = True
        page_b.locator("#selfUnderstandingOpen").click()
        expect(page_b.get_by_text("你更喜欢先看一条短规则，再马上练一下。")).to_be_visible(timeout=15_000)
        b_view = understanding(page_b)["body"]["data"]
        ownership_attempt = page_b.evaluate(
            """async id => {
              const auth=sessionStorage.getItem('ai_workspace_test_token')||localStorage.getItem('auth_token')||localStorage.getItem('ml_auth_token');
              const response=await fetch(`/api/darya/self-understanding/memories/${id}`, {method:'PATCH',headers:{Authorization:`Bearer ${auth}`,'Content-Type':'application/json'},body:JSON.stringify({action:'forget',expected_revision:2,correction:null})});
              return {status:response.status,body:await response.json()};
            }""",
            corrected_claim["source_id"],
        )
        assert ownership_attempt["status"] == 404, ownership_attempt
        report["journeys"]["isolation"] = {
            "a_user_id": users["a"]["id"], "b_user_id": users["b"]["id"],
            "a_claim_count": len(after_understanding["claims"]), "b_claim_count": len(b_view["claims"]),
            "guessed_id_mutation_status": ownership_attempt["status"],
        }
        context_b.close()

        # Forget is a real tombstone/suppression operation and survives refresh.
        page.locator("#selfUnderstandingOpen").click()
        forget_row = page.locator(".understanding-row").filter(has_text="你更喜欢先看一条短规则，再马上练一下。")
        forget_row.get_by_role("button", name="忘掉这条").click()
        forget_row.get_by_role("button", name="确认忘掉").click()
        expect(page.get_by_text("你更喜欢先看一条短规则，再马上练一下。")).to_have_count(0, timeout=15_000)
        forget_receipt = understanding(page)["body"]["data"]
        page.reload(wait_until="domcontentloaded", timeout=30_000)
        page.locator("#selfUnderstandingOpen").click()
        expect(page.locator("#selfUnderstandingSurface")).to_be_visible(timeout=15_000)
        expect(page.get_by_text("你更喜欢先看一条短规则，再马上练一下。")).to_have_count(0, timeout=15_000)
        page.locator("#selfUnderstandingClose").click()
        post_forget_action = send_handout(page, users["a"]["thread_id"], "最后帮我整理一下这个。")
        post_forget_behavior = action_behavior(page, post_forget_action)
        assert post_forget_behavior["confirmed_presentation_preference"] is None, post_forget_behavior

        # PC03A continuity across understanding, inline Artifact, and My Materials.
        page.locator("#input").fill("跨表面连续性草稿")
        continuity_messages = len(history(page, users["a"]["thread_id"]))
        page.locator("#selfUnderstandingOpen").click()
        expect(page.locator("#selfUnderstandingSurface")).to_be_visible(timeout=15_000)
        page.locator("#selfUnderstandingClose").click()
        page.locator(".inline-artifact-primary").last.click()
        page.get_by_test_id("artifact-shell").wait_for(timeout=20_000)
        page.get_by_role("button", name="返回聊天").click()
        page.get_by_test_id("artifact-shell").wait_for(state="detached", timeout=10_000)
        page.locator("#myMaterialsOpen").click()
        expect(page.locator("#myMaterialsSurface")).to_be_visible(timeout=15_000)
        page.locator("#myMaterialsClose").click()
        assert page.locator("#input").input_value() == "跨表面连续性草稿"
        assert len(history(page, users["a"]["thread_id"])) == continuity_messages
        report["journeys"]["pc03a_continuity"] = {"draft_preserved": True, "no_duplicate_messages": True, "inline_artifact_opened": True, "my_materials_opened": True}

        # Fresh user uses the same real login path and receives no fabricated claim.
        context_fresh = browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        page_fresh = login(context_fresh, users["fresh"]["username"], users["password"], {"width": 1440, "height": 900})
        report["real_login"]["fresh"] = True
        page_fresh.locator("#selfUnderstandingOpen").click()
        expect(page_fresh.get_by_text("我们还在慢慢认识彼此")).to_be_visible(timeout=15_000)
        fresh_view = understanding(page_fresh)["body"]["data"]
        assert fresh_view["empty"] is True and fresh_view["claims"] == []
        shot(page_fresh, "fresh-user-empty-1440x900", report)
        context_fresh.close()
        context_a.close()
        browser.close()

    report["journeys"]["causal_behavior"] = {"before": before_behavior, "after": after_behavior, "post_forget": post_forget_behavior}
    report["journeys"]["forget"] = {"active_claim_absent": all(item["source_id"] != corrected_claim["source_id"] for item in forget_receipt["claims"]), "post_forget_preference": post_forget_behavior["confirmed_presentation_preference"]}
    report["no_horizontal_overflow"] = all(item["document"]["scrollWidth"] <= item["document"]["clientWidth"] for item in report["layouts"].values())
    report["no_raw_markers"] = all(not item["rawMarkers"] for item in report["layouts"].values())

    payloads = {
        "before_understanding.json": before_understanding,
        "correction_receipt.json": correction_receipt,
        "after_understanding.json": after_understanding,
        "before_behavior.json": before_behavior,
        "after_behavior.json": after_behavior,
        "forget_receipt.json": {"surface": forget_receipt, "post_forget_behavior": post_forget_behavior},
        "fresh_user.json": fresh_view,
        "isolation.json": report["journeys"]["isolation"],
        "browser_results.json": report,
    }
    for name, payload in payloads.items():
        (OUT / name).write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(json.dumps({
        "real_login": report["real_login"],
        "screenshots": len(report["screenshots"]),
        "console_errors": len(report["console_errors"]),
        "page_errors": len(report["page_errors"]),
        "network_5xx": len(report["network_5xx"]),
        "no_horizontal_overflow": report["no_horizontal_overflow"],
        "no_raw_markers": report["no_raw_markers"],
        "causal_before": before_behavior["confirmed_presentation_preference"],
        "causal_after": after_behavior["confirmed_presentation_preference"],
        "post_forget": post_forget_behavior["confirmed_presentation_preference"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
