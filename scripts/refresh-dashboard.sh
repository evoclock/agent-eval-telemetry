#!/usr/bin/env bash
# Refresh local telemetry DB and rebuild out/dashboard.html (safe for 30-min cron/launchd).
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PYTHONPATH="$REPO_DIR/src"

AGY_BRAIN="${AGY_BRAIN:-$HOME/.gemini/antigravity-cli/brain}"
PI_SESSIONS="${PI_SESSIONS:-$HOME/.pi/agent/sessions}"
COPILOT_STATE="${COPILOT_STATE:-$HOME/.copilot/session-state}"
COPILOT_OTEL="${COPILOT_OTEL:-$HOME/.agent-eval/copilot-otel.jsonl}"
OUT_HTML="${OUT_HTML:-$REPO_DIR/out/dashboard.html}"
ROUTE_SPEC="${ROUTE_SPEC:-$REPO_DIR/fixtures/routes/multi_harness_route.json}"

if [[ -d "$AGY_BRAIN" ]]; then
  python3 -m agent_eval.cli ingest-agy --brain "$AGY_BRAIN" >/dev/null
fi

if [[ -d "$PI_SESSIONS" ]]; then
  python3 -m agent_eval.cli ingest-pi --sessions "$PI_SESSIONS" >/dev/null
fi

if [[ -d "$COPILOT_STATE" || -f "$COPILOT_OTEL" ]]; then
  args=()
  [[ -d "$COPILOT_STATE" ]] && args+=(--session-state "$COPILOT_STATE")
  [[ -f "$COPILOT_OTEL" ]] && args+=(--otel "$COPILOT_OTEL")
  python3 -m agent_eval.cli ingest-copilot "${args[@]}" >/dev/null
fi

python3 -m agent_eval.cli build-dashboard \
  --route-spec "$ROUTE_SPEC" \
  --out "$OUT_HTML" >/dev/null
