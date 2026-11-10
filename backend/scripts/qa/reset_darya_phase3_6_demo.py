"""Create or reset the safe local Phase 3.6 demo identity.

The generated password is stored only under ``.runtime`` and must never be
copied into review evidence or a submission archive.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from config import settings
from database.connection import close_db, get_db_session, init_db
from services.darya_competition_demo import DEMO_USERNAME, reset_demo_identity
from utils.auth import hash_password


CREDENTIAL_PATH = ROOT / ".runtime" / "phase3-6-demo-credentials.json"
EVIDENCE_PATH = Path(os.environ.get(
    "DARYA_PHASE36_EVIDENCE_DIR",
    ROOT / "codex_delivery" / "DARYA_PHASE_3_6_COMPETITION_EVALUATION_REPRODUCIBILITY" / "evidence",
)) / "demo-reset-latest.json"


async def run(memory_policy: str) -> dict:
    password = "D36-" + secrets.token_urlsafe(18)
    # The deployed backend starts with ``backend`` as its working directory,
    # and the current .env intentionally uses a relative SQLite URL.  Match
    # that runtime resolution so the reset cannot silently target a shadow DB.
    os.chdir(BACKEND)
    await init_db(settings.DATABASE_URL)
    try:
        async with get_db_session() as db:
            result = await reset_demo_identity(
                db,
                username=DEMO_USERNAME,
                password_hash=hash_password(password),
                memory_policy=memory_policy,
            )
            await db.commit()
            public = result.public_dict()
    finally:
        await close_db()

    CREDENTIAL_PATH.parent.mkdir(parents=True, exist_ok=True)
    CREDENTIAL_PATH.write_text(json.dumps({
        "username": DEMO_USERNAME,
        "password": password,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "warning": "LOCAL RUNTIME CREDENTIAL - DO NOT PACKAGE",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    EVIDENCE_PATH.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE_PATH.write_text(json.dumps({
        **public,
        "credential_file": str(CREDENTIAL_PATH),
        "credential_packaged": False,
        "reset_at": datetime.now(timezone.utc).isoformat(),
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    return public


def main() -> int:
    parser = argparse.ArgumentParser(description="Reset the allow-listed DARYA Phase 3.6 demo identity")
    parser.add_argument("--memory-policy", choices=("clear", "preserve"), default="clear")
    args = parser.parse_args()
    report = asyncio.run(run(args.memory_policy))
    print(json.dumps({
        "success": True,
        "username": report["username"],
        "scope": report["scope"],
        "normal_users_unchanged": report["normal_users_unchanged"],
        "credential_file": str(CREDENTIAL_PATH),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
