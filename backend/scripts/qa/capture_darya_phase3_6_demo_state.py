"""Read-only TC1 dirty/reset/clean evidence for the existing demo reset scope."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import func, select

ROOT = Path(__file__).resolve().parents[3]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from config import settings
from database.connection import close_db, get_db_session, init_db
from database.models import (ChatSession, DaryaCurrentPerspectiveSnapshot, DaryaLearningLoopState,
    DaryaLearningRouteState, DaryaLongTermMemory, StudentProfile, TideArtifactAction,
    TideSharedPerspectiveSnapshot, TideUserContextClaim, TideWorkspaceObject, User, UserMemory,
    WorkspaceAgentTask, WorkspaceConversationMaterial)
from services.darya_competition_demo import DEMO_USERNAME, RESET_CONTRACT_VERSION

OUT = Path(os.environ.get("DARYA_PHASE36_EVIDENCE_DIR", ROOT / "docs" / "competition-final" / "evidence"))
MODELS = (("tide_artifact_actions", TideArtifactAction), ("workspace_conversation_materials", WorkspaceConversationMaterial),
    ("tide_user_context_claims", TideUserContextClaim), ("darya_learning_loop_states", DaryaLearningLoopState),
    ("darya_learning_route_states", DaryaLearningRouteState), ("darya_current_perspective_snapshots", DaryaCurrentPerspectiveSnapshot),
    ("tide_shared_perspective_snapshots", TideSharedPerspectiveSnapshot), ("tide_workspace_objects", TideWorkspaceObject),
    ("workspace_agent_tasks", WorkspaceAgentTask), ("chat_sessions", ChatSession), ("student_profiles", StudentProfile),
    ("darya_long_term_memories", DaryaLongTermMemory), ("user_memories", UserMemory))

async def total(db, model, demo_id, other=False):
    return int(await db.scalar(select(func.count()).select_from(model).where(model.user_id != demo_id if other else model.user_id == demo_id)) or 0)

def field(row, *names):
    for name in names:
        value = getattr(row, name, None)
        if value is not None:
            return str(value)
    return None

async def capture(stage: str, baseline: Path | None):
    os.chdir(BACKEND)
    await init_db(settings.DATABASE_URL)
    try:
        async with get_db_session() as db:
            user = (await db.execute(select(User).where(User.username == DEMO_USERNAME))).scalar_one_or_none()
            if user is None:
                raise RuntimeError("demo identity absent; run formal reset first")
            demo_id = int(user.id)
            owned = {name: await total(db, model, demo_id) for name, model in MODELS}
            other = {name: await total(db, model, demo_id, other=True) for name, model in MODELS}
            chats = (await db.execute(select(ChatSession).where(ChatSession.user_id == demo_id))).scalars().all()
            loops = (await db.execute(select(DaryaLearningLoopState).where(DaryaLearningLoopState.user_id == demo_id))).scalars().all()
            routes = (await db.execute(select(DaryaLearningRouteState).where(DaryaLearningRouteState.user_id == demo_id))).scalars().all()
            data = {"contract_version": "darya_phase3_6_tc1_demo_state_capture_v1", "stage": stage,
                "captured_at": datetime.now(timezone.utc).isoformat(), "reset_contract": RESET_CONTRACT_VERSION,
                "demo_user_id": demo_id, "username": DEMO_USERNAME, "owned_row_counts": owned,
                "other_user_row_counts": other, "other_user_count": int(await db.scalar(select(func.count(User.id)).where(User.id != demo_id)) or 0),
                "thread_ids": [field(row, "thread_id", "id") for row in chats],
                "learning_loop_identifiers": [{"thread_id": field(row, "thread_id"), "domain_id": field(row, "domain_id"), "concept_key": field(row, "concept_key", "target_concept_key")} for row in loops],
                "learning_route_identifiers": [{"thread_id": field(row, "thread_id"), "domain_id": field(row, "domain_id"), "current_node": field(row, "current_node", "current_concept_key")} for row in routes],
                "database_operation": "READ_ONLY_NO_DROP_NO_RECREATE"}
            if baseline:
                before = json.loads(baseline.read_text(encoding="utf-8"))
                data["comparison"] = {"same_demo_identity": before["demo_user_id"] == demo_id and before["username"] == DEMO_USERNAME,
                    "dirty_state_was_present": any(value > 0 for value in before["owned_row_counts"].values()),
                    "owned_rows_removed": all(value == 0 for value in owned.values()),
                    "other_users_unchanged": before["other_user_count"] == data["other_user_count"] and before["other_user_row_counts"] == other}
            return data
    finally:
        await close_db()

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", choices=("dirty-before", "clean-after"), required=True)
    parser.add_argument("--baseline", type=Path)
    args = parser.parse_args()
    data = asyncio.run(capture(args.stage, args.baseline))
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / f"demo-reset-{args.stage}.json"
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"stage": args.stage, "output": str(target), "owned_row_counts": data["owned_row_counts"], "comparison": data.get("comparison")}, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
