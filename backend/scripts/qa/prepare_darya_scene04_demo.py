from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

from sqlalchemy import func, select

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from config import settings
from database.connection import close_db, get_db_session, init_db
from database.models import CanonicalGameState, ChatSession, DaryaLearningRouteState, GraphNode, LearningEvaluation, User, WorkspaceLearningEvent
from services.darya_competition_demo import DEMO_USERNAME
from services.darya_game_state import get_or_create_game_state, project_game_state, replace_game_state

OUT = ROOT / "docs" / "darya-game-scene04-broadcast-room-01" / "runtime"


async def learning_snapshot(db, user_id: int) -> dict:
    route = await db.scalar(select(DaryaLearningRouteState).where(DaryaLearningRouteState.user_id == user_id).order_by(DaryaLearningRouteState.id.desc()))
    nodes = list((await db.scalars(select(GraphNode).where(GraphNode.user_id == user_id).order_by(GraphNode.id))).all())
    sessions = list((await db.scalars(select(ChatSession).where(ChatSession.user_id == user_id).order_by(ChatSession.id))).all())
    return {
        "workspace_learning_events": int(await db.scalar(select(func.count(WorkspaceLearningEvent.id)).where(WorkspaceLearningEvent.user_id == user_id)) or 0),
        "learning_evaluations": int(await db.scalar(select(func.count(LearningEvaluation.id)).where(LearningEvaluation.user_id == user_id)) or 0),
        "conversation_count": len(sessions),
        "conversation_ids": [row.thread_id for row in sessions],
        "active_route": {"id": route.id, "revision": route.revision, "thread_id": route.thread_id, "current_node_id": route.current_node_id, "latest_plan": route.latest_plan} if route else None,
        "relevant_mastery": [{"node_id": row.external_id, "title": row.title, "mastery_score": row.mastery_score} for row in nodes if "closure" in str(row.external_id).lower() or "nonlocal" in str(row.title).lower()],
    }


async def main() -> None:
    os.chdir(ROOT / "backend")
    OUT.mkdir(parents=True, exist_ok=True)
    await init_db(settings.DATABASE_URL)
    try:
        async with get_db_session() as db:
            user = await db.scalar(select(User).where(User.username == DEMO_USERNAME))
            if user is None:
                raise RuntimeError("controlled demo user is unavailable")
            before_learning = await learning_snapshot(db, int(user.id))
            current = await get_or_create_game_state(db, int(user.id))
            story = {
                "openingCompleted": True, "scene01ReadyToEnter": True, "scene01Completed": True,
                "scene02Entered": True, "speakerInspected": True, "zhouPowerChecked": True,
                "unpoweredBroadcastTriggered": True, "unpoweredBroadcastCompleted": True,
                "cameraReviewTriggered": True, "cameraTangJiSeen": True, "nakedEyePositionChecked": True,
                "cameraObservationConflictConfirmed": True, "scene03Entered": True,
                "evacRosterFound": True, "evacRequired117Seen": True, "evacConfirmed116Seen": True,
                "temporaryVisitorRecordFound": True, "visitorFiveFourSeen": True,
                "historicalIdentityClueFound": True, "tangJiNameKnown": True,
                "cameraHistoricalLinkSuspected": True, "humanTruthFragment01": True,
                "systemTruthFragment01": True, "scene03CoreInvestigationCompleted": True,
                "scene04Ready": True,
            }
            saved = await replace_game_state(db, int(user.id), base_revision=current.revision,
                current_scene="scene04Ready", story_state=story,
                presentation_checkpoint={"authority": "scene_registry", "version": 1, "qa_seed": "scene04_entry"})
            receipt = {"identity": {"user_id": int(user.id), "username": user.username}, "game_state": project_game_state(saved), "learning_before_scene04": before_learning}
            (OUT / "before_scene04_learning.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            print(json.dumps({"user_id": int(user.id), "current_scene": saved.current_scene, "revision": saved.revision, "conversation_count": before_learning["conversation_count"], "events": before_learning["workspace_learning_events"], "evaluations": before_learning["learning_evaluations"]}, ensure_ascii=False))
    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(main())
