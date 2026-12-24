#!/usr/bin/env sh
# Lightweight PostToolUse hook for Claude Code.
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
tool = ev.get("tool_name") or "unknown"
inp = ev.get("tool_input") or {}
rec = {
    "harness": "claude-code",
    "session_id": ev.get("session_id") or "claude-hook",
    "tool_name": tool,
    "skill_name": (inp.get("skill") or inp.get("command")) if tool.lower() in ("skill", "slashcommand") and isinstance(inp, dict) else None,
    "subagent_name": (inp.get("subagent_type") or inp.get("agent_type")) if tool.lower() in ("task", "agent") and isinstance(inp, dict) else None,
    "success": not bool((ev.get("tool_response") or {}).get("is_error", False)),
    "timestamp": datetime.now(timezone.utc).isoformat(),
}
with open(f"{sys.argv[1]}/hooks.jsonl", "a", encoding="utf-8") as fh:
    fh.write(json.dumps(rec, separators=(",", ":")) + "\n")
' "$HOME/.agent-eval"
