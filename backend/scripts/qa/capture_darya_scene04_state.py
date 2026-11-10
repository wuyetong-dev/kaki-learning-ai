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
from database.models import CanonicalGameState, ChatSession, DaryaLearningRouteState, GeneratedItemCodeRun, InteractiveQuestionAttempt, LearningEvaluation, User, WorkspaceLearningEvent
from services.darya_competition_demo import DEMO_USERNAME
from services.darya_game_state import project_game_state

OUT = ROOT / "docs" / "darya-game-scene04-broadcast-room-01" / "runtime"


async def main(stage: str) -> None:
    os.chdir(ROOT / "backend")
    await init_db(settings.DATABASE_URL)
    try:
        async with get_db_session() as db:
            user = await db.scalar(select(User).where(User.username == DEMO_USERNAME))
            game = await db.scalar(select(CanonicalGameState).where(CanonicalGameState.user_id == user.id))
            route = await db.scalar(select(DaryaLearningRouteState).where(DaryaLearningRouteState.user_id == user.id).order_by(DaryaLearningRouteState.id.desc()))
            sessions = list((await db.scalars(select(ChatSession).where(ChatSession.user_id == user.id).order_by(ChatSession.id))).all())
            payload = {
                "stage": stage, "user_id": int(user.id), "game_state": project_game_state(game),
                "conversation_count": len(sessions), "conversation_ids": [row.thread_id for row in sessions],
                "workspace_learning_events": int(await db.scalar(select(func.count(WorkspaceLearningEvent.id)).where(WorkspaceLearningEvent.user_id == user.id)) or 0),
                "learning_evaluations": int(await db.scalar(select(func.count(LearningEvaluation.id)).where(LearningEvaluation.user_id == user.id)) or 0),
                "code_runs": int(await db.scalar(select(func.count(GeneratedItemCodeRun.id)).where(GeneratedItemCodeRun.user_id == user.id)) or 0),
                "eligible_attempts": int(await db.scalar(select(func.count(InteractiveQuestionAttempt.id)).where(InteractiveQuestionAttempt.user_id == user.id)) or 0),
                "active_route": {"id": route.id, "revision": route.revision, "thread_id": route.thread_id, "current_node_id": route.current_node_id, "latest_plan": route.latest_plan} if route else None,
            }
            OUT.mkdir(parents=True, exist_ok=True)
            (OUT / f"{stage}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            print(json.dumps({key: payload[key] for key in ("stage", "conversation_count", "workspace_learning_events", "learning_evaluations", "code_runs", "eligible_attempts")}, ensure_ascii=False))
    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "snapshot"))
