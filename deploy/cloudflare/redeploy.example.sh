#!/usr/bin/env bash
# Rebuild the dashboard from local telemetry and redeploy the Worker.
# Usage: redeploy.sh [extra build-dashboard flags, e.g. --no-transcripts]
set -euo pipefail
REPO=/path/to/agent-eval-telemetry
DEPLOY=/path/to/agent-eval-deploy/worker   # holds wrangler.jsonc, worker.js, public/

cd "$REPO"
PYTHONPATH=src python3 -m agent_eval.cli build-dashboard \
  --route-spec fixtures/routes/multi_harness_route.json \
  --out "$DEPLOY/public/index.html" "$@"
cd "$DEPLOY"
npx wrangler deploy
