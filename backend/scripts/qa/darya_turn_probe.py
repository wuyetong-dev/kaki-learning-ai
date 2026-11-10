"""Send turns at a running DARYA and print, per turn, what it decided and what it cost.

Written because answering "why did this turn do that?" used to mean reading the
SSE stream by hand, grepping the database for the conversation action, and
counting model calls out of the server log. One command now does all three.

Usage (backend must be running on 127.0.0.1:8001)::

    .venv311\\Scripts\\python.exe scripts/qa/darya_turn_probe.py "什么是闭包？" "你画一下"

    # keep the thread going for a follow-up, and reuse an account
    python scripts/qa/darya_turn_probe.py --thread workspace_x --user burdenabc "再举一个例子"

Each turn prints one block:

    turn 2  "这个关系我想象不出来，你画一下"
      8.8s  3 model calls  ~7300 tokens  [3200, 1600, 1600]
      orchestration: recommended=DEMONSTRATE turn_mode=LEARNING source=structured_model
      action:        DEMONSTRATE ready  (blackboard ops=40, elements=39)
      route log:     [route] kind=DEMONSTRATE v2=NONE authoritative=True ...

The route log line comes from `rjianb.conversation_capability.route`, which the
capability planner writes once per turn; it is the fastest answer to "which
branch did this take".
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import time
import urllib.error
import urllib.request
import uuid

BASE = "http://127.0.0.1:8001"
DEFAULT_PASSWORD = "Shizi92245101!A"
# <repo>/backend/scripts/qa/this_file -> <repo>/.runtime/backend.err.log
LOG_PATH = pathlib.Path(__file__).resolve().parents[3] / ".runtime" / "backend.err.log"


def _post(path: str, payload: dict, token: str | None = None, stream: bool = False):
    request = urllib.request.Request(
        BASE + path,
        data=json.dumps(payload, ensure_ascii=False).encode(),
        method="POST",
    )
    request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", "Bearer " + token)
    if stream:
        request.add_header("Accept", "text/event-stream")
    return urllib.request.urlopen(request, timeout=300)


def login_or_register(username: str, password: str) -> tuple[int, str]:
    """Reuse the account if it exists; a fresh probe user otherwise."""
    try:
        body = json.loads(_post("/api/auth/login", {"username": username, "password": password}).read())
        data = body.get("data") or body
        return data["user_id"], data["token"]
    except urllib.error.HTTPError:
        body = json.loads(
            _post("/api/auth/register", {"username": username, "password": password}).read()
        )
        return body["data"]["user_id"], body["data"]["token"]


def _log_lines() -> list[str]:
    try:
        return LOG_PATH.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def run_turn(*, token: str, user_id: int, thread_id: str, message: str) -> dict:
    before = len(_log_lines())
    started = time.time()
    orchestration = None
    action = None
    status_events: list[str] = []

    with _post("/api/chat/stream", {
        "message": message,
        "history": [],
        "thread_id": thread_id,
        "user_id": user_id,
        "style": "normal",
        "message_id": str(uuid.uuid4()),
        "retry": False,
        "experience": "tide_v1",
    }, token=token, stream=True) as response:
        for raw in response:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            try:
                event = json.loads(line[5:].strip())
            except ValueError:
                continue
            kind = event.get("type")
            status_events.append(kind)
            if kind == "cognition_orchestration":
                orchestration = event.get("orchestration")
            elif kind == "conversation_action":
                action = event.get("action")

    elapsed = round(time.time() - started, 1)
    time.sleep(0.5)
    fresh = _log_lines()[before:]
    requests = [l for l in fresh if "[DeepSeek] request:" in l]
    responses = [l for l in fresh if "[DeepSeek] response:" in l]
    tokens = []
    for line in responses:
        match = re.search(r"tokens=(\d+)", line)
        if match:
            tokens.append(int(match.group(1)))
    route = next((l.split("] ", 1)[-1] for l in fresh if "[route]" in l), "")
    context = next((l.split("] ", 1)[-1] for l in fresh if "[context] layers=" in l), "")
    guard = next((l.split("] ", 1)[-1] for l in fresh if "[hallucination]" in l), "")
    return {
        "elapsed": elapsed,
        "model_calls": len(requests),
        "max_tokens": [l.split("max_tokens=")[1].strip() for l in requests],
        "tokens": tokens,
        "orchestration": orchestration,
        "action": action,
        "route": route,
        "context": context,
        "guard": guard,
        "events": sorted(set(status_events)),
    }


def report(index: int, message: str, result: dict) -> None:
    print(f'turn {index}  "{message}"')
    print(f"  {result['elapsed']}s  {result['model_calls']} model calls  "
          f"~{sum(result['tokens'])} tokens  {result['max_tokens']}")
    orchestration = result["orchestration"] or {}
    if orchestration:
        print(f"  orchestration: recommended={orchestration.get('recommended_capability')} "
              f"turn_mode={orchestration.get('turn_mode')} source={orchestration.get('source')}")
    action = result["action"]
    if action:
        extra = ""
        script = action.get("blackboard_script") or {}
        if script:
            extra = f"  (blackboard ops={len(script.get('ops') or [])}, elements={len(script.get('elements') or [])})"
        print(f"  action:        {action.get('kind')} {action.get('status')}{extra}")
    else:
        print("  action:        (none - answered in conversation)")
    if result["context"]:
        print(f"  context:       {result['context']}")
    if result["route"]:
        print(f"  route log:     {result['route']}")
    if result["guard"]:
        print(f"  guard:         {result['guard']}")
    print()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("messages", nargs="+", help="one or more user turns, sent in order")
    parser.add_argument("--user", default="", help="account to reuse; a throwaway one is created otherwise")
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument("--thread", default="", help="existing thread_id to continue")
    parser.add_argument("--json", action="store_true", help="emit raw JSON instead of the readable report")
    args = parser.parse_args()

    username = args.user or "probe" + uuid.uuid4().hex[:8]
    try:
        user_id, token = login_or_register(username, args.password)
    except urllib.error.URLError as exc:
        print(f"cannot reach the backend at {BASE}: {exc}", file=sys.stderr)
        return 2
    print(f"account={username} user_id={user_id}")

    thread_id = args.thread
    if not thread_id:
        thread_id = json.loads(
            _post("/api/chat/conversations", {"title": "turn probe"}, token=token).read()
        )["data"]["thread_id"]
    print(f"thread={thread_id}\n")

    collected = []
    for index, message in enumerate(args.messages, start=1):
        result = run_turn(token=token, user_id=user_id, thread_id=thread_id, message=message)
        collected.append({"message": message, **result})
        if args.json:
            continue
        report(index, message, result)
    if args.json:
        print(json.dumps(collected, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
