#!/usr/bin/env sh
# Lightweight PostToolUse hook for GitHub Copilot CLI.
# Reads hook JSON from stdin and appends a normalized line to ~/.agent-eval/hooks.jsonl.
set -eu
mkdir -p "$HOME/.agent-eval"
python3 -c '
import json, sys
from datetime import datetime, timezone
raw = sys.stdin.read().strip()
if not raw:
    raise SystemExit(0)
ev = json.loads(raw)
tool = ev.get("toolName") or ev.get("tool_name") or "unknown"
args = ev.get("toolArgs") or ev.get("arguments") or {}
if isinstance(args, str):
    try:
        args = json.loads(args)
    except Exception:
        args = {}
rec = {
    "harness": "copilot-cli",
    "session_id": ev.get("sessionId") or ev.get("session_id") or "copilot-hook",
    "tool_name": tool,
    "skill_name": args.get("skill") if tool == "skill" and isinstance(args, dict) else None,
    "subagent_name": args.get("agent_type") if tool == "task" and isinstance(args, dict) else None,
    "success": ev.get("success", True),
    "timestamp": datetime.now(timezone.utc).isoformat(),
}
with open(f"{sys.argv[1]}/hooks.jsonl", "a", encoding="utf-8") as fh:
    fh.write(json.dumps(rec, separators=(",", ":")) + "\n")
' "$HOME/.agent-eval"
