# agent-eval-telemetry

Local OpenTelemetry trace store, skill audit, route compliance grader, and canary evaluator for Antigravity (`agy`), Pi (`pi`), and GitHub Copilot CLI.

This tool uses only the Python standard library and SQLite. It needs no Docker containers, no background database, and almost no idle RAM on an 8 GB machine.

## Dashboard preview

![Agent Eval & Telemetry Dashboard](docs/screenshots/dashboard-full.png)

## What it measures

- **Skill and recipe trigger rates:** how often sessions invoke skills such as `poteto-mode` or `pstack` workflows.
- **Tool call reliability:** call counts, failure counts, and average duration by harness and tool.
- **OpenTelemetry spans:** model usage, token counts, duration, and cost across supported harnesses.
- **Canary and sabotage checks:** ground-truth output verification, immutable file SHA-256 checks, required sentinel strings, and forbidden patterns such as skipped tests or silent policy refusals.

## Quick start

Run commands from this repository with `PYTHONPATH=src`:

```sh
export PYTHONPATH=src
python3 -m agent_eval.cli --help
```

### 1. Capture GitHub Copilot CLI traces

Copilot CLI writes OpenTelemetry spans straight to a local JSONL file when you set `COPILOT_OTEL_FILE_EXPORTER_PATH`:

```sh
mkdir -p ~/.agent-eval
export COPILOT_OTEL_FILE_EXPORTER_PATH="$HOME/.agent-eval/copilot-otel.jsonl"
```

Ingest both OTel spans and existing Copilot session logs:

```sh
python3 -m agent_eval.cli ingest-copilot \
  --otel "$HOME/.agent-eval/copilot-otel.jsonl" \
  --session-state "$HOME/.copilot/session-state"
```

### 2. Capture Antigravity (`agy`) and Pi (`pi`) transcripts

Ingest local Antigravity conversation transcripts and Pi session logs directly:

```sh
python3 -m agent_eval.cli ingest-agy \
  --brain "$HOME/.gemini/antigravity-cli/brain"

python3 -m agent_eval.cli ingest-pi \
  --sessions "$HOME/.pi/agent/sessions"
```

### 3. Run canary checks

Define expected outputs, sentinel values, immutable files, and forbidden patterns in a JSON spec (see `fixtures/canaries/sample_data_canary.json`).

```sh
python3 -m agent_eval.cli run-canaries \
  --spec fixtures/canaries/sample_data_canary.json \
  --workspace /path/to/test-workspace \
  --harness pi \
  --model claude-sonnet
```

The command exits with code `1` if any check fails.

### 4. Grade per-session route compliance

Check whether each session followed a prescribed workflow route rather than counting skills in isolation (see `fixtures/routes/pstack_route.json`):

```sh
python3 -m agent_eval.cli eval-routes --spec fixtures/routes/pstack_route.json
```

### 5. Group failure patterns, label traces, and export an LLM-judge set

Inspect auto-detected failure and thinking patterns across sessions:

```sh
python3 -m agent_eval.cli patterns
python3 -m agent_eval.cli export-triage --out out/bug_triage.md
```

Label sessions in the dashboard (`Save Label` -> `Export labels.jsonl`) or via CLI, then import labels into SQLite and export a golden set for LLM judges:

```sh
python3 -m agent_eval.cli import-labels --file labels.jsonl
python3 -m agent_eval.cli export-judge-dataset --out out/judge_dataset.jsonl
```

### 6. Build the interactive HTML dashboard

Generate a static report with zoomable interactive charts, Langfuse-style execution waterfalls, zoomable Mermaid route graphs, readable transcripts, and per-session route audits:

```sh
python3 -m agent_eval.cli build-dashboard \
  --route-spec fixtures/routes/multi_harness_route.json \
  --out out/dashboard.html
open out/dashboard.html
```

Use the top **Period** (`All time`, `Last 24h`, `Last 7d`, `Last 30d`, `Custom range`) and **Harness / Model / Reasoning Effort** filter bars to slice KPIs, failure modes, thinking patterns, route compliance, and traces.

### 7. Sanitise transcripts and local databases

`build-dashboard` and `export-judge-dataset` redact secrets, emails, local user paths, profanity, and candid organisational remarks by default using `fixtures/sanitize_rules.json` (plus optional local rules in `~/.agent-eval/sanitize_rules.local.json`).

Scrub an existing SQLite database in place or omit transcripts completely from a shareable dashboard:

```sh
python3 -m agent_eval.cli sanitize-db
python3 -m agent_eval.cli build-dashboard --no-transcripts --out out/dashboard-shareable.html
```

## Optional PostToolUse hooks

Use `hooks/copilot-post-tool.sh` when you want live tool and skill logging without waiting for session export. It appends normalized records to `~/.agent-eval/hooks.jsonl`.

## Optional: Semi-real-time local refresh (every 30 min)

If you don't want to host the dashboard on Cloudflare or a web server, you can keep `out/dashboard.html` automatically refreshed every 30 minutes with zero idle RAM using `scripts/refresh-dashboard.sh` and `cron`:

```sh
chmod +x scripts/refresh-dashboard.sh
(crontab -l 2>/dev/null; echo "*/30 * * * * /path/to/agent-eval-telemetry/scripts/refresh-dashboard.sh") | crontab -
```

It ingests any available `agy`, `pi`, and Copilot CLI traces and rebuilds `out/dashboard.html` in place—just reload the tab in your browser.

## Deploying to Cloudflare

You can publish the dashboard as a static snapshot on a Cloudflare Worker behind a Cloudflare Access email login, so only the addresses you list can open it. The hosted page does not update by itself; rebuild and redeploy to publish new data (see [Refreshing](#refreshing)).

Example files with placeholders live in [`deploy/cloudflare/`](deploy/cloudflare/). Replace every `<...>` placeholder and example address with your own values.

### Prerequisites

- A Cloudflare account with the zone for `<your-domain>` on it, and Cloudflare Zero Trust enabled (for Access).
- Node.js with `npx`, and Wrangler logged in: `npx wrangler login`.
- A local telemetry database at `~/.agent-eval/telemetry.db` (the default `--db`).

### 1. Build the dashboard

Keep the deploy files outside this repository, for example in `/path/to/agent-eval-deploy/worker/`:

```sh
mkdir -p /path/to/agent-eval-deploy/worker/public
PYTHONPATH=src python3 -m agent_eval.cli build-dashboard \
  --route-spec fixtures/routes/multi_harness_route.json \
  --out /path/to/agent-eval-deploy/worker/public/index.html
```

**Privacy:** the page is served to everyone who passes the Access login, so treat it as shared. Sanitisation redacts secrets, emails, and local user paths by default, but embedded transcripts can still contain local details. Add `--no-transcripts` to publish a metadata-only dashboard without conversation text.

### 2. Configure the Worker

Copy [`wrangler.example.jsonc`](deploy/cloudflare/wrangler.example.jsonc) to `wrangler.jsonc` and [`worker.example.js`](deploy/cloudflare/worker.example.js) to `worker.js` in the deploy directory.

- `wrangler.jsonc` binds `./public` as static assets (`ASSETS`) and runs the Worker first on every request. It attaches the custom domain `agent-eval.<your-domain>` and turns off the `workers.dev` and preview URLs, so the dashboard is only reachable through the custom domain.
- `worker.js` is defence in depth: even behind Access, it checks the `Cf-Access-Jwt-Assertion` header (RS256 signature against your team's Access keys, audience, issuer, and expiry) and requires the email to be in its allow-list. Anything else gets `403`. If `team` or `aud` is left empty, it serves nothing. Fill in:
  - `team`: your Zero Trust team domain, `<your-team>.cloudflareaccess.com`.
  - `aud`: the Access application's Audience (AUD) tag, available after step 3.
  - `emails`: the same addresses as the Access policy, in lower case.

### 3. Put Cloudflare Access in front

In the Cloudflare dashboard, open **Zero Trust > Access > Applications > Add an application > Self-hosted**:

1. Set the application domain to `agent-eval.<your-domain>`.
2. Under authentication, allow the **One-time PIN** login method, so visitors sign in with a code sent by email.
3. Add an **Allow** policy whose **Include** rule is **Emails**, listing each permitted address (for example `you@example.com`).
4. Set the session duration to 24 hours, save, then copy the **Application Audience (AUD) Tag** into `aud` in `worker.js`.

The same can be done with the API: create a reusable policy with `POST /accounts/<account-id>/access/policies` (`decision: "allow"`, `include: [{"email": {"email": "you@example.com"}}]`), then create the app with `POST /accounts/<account-id>/access/apps` (`type: "self_hosted"`, `domain: "agent-eval.<your-domain>"`, `session_duration: "24h"`, and the policy attached).

### 4. Deploy

```sh
cd /path/to/agent-eval-deploy/worker
npx wrangler deploy
```

Wrangler creates the DNS record for the custom domain on first deploy.

### 5. Verify

```sh
curl -s -o /dev/null -w "%{http_code} %{redirect_url}\n" https://agent-eval.<your-domain>/
curl -s -o /dev/null -w "%{http_code}\n" https://agent-eval.<your-workers-subdomain>.workers.dev/
```

The first request, without a login, should return `302` redirecting to `https://<your-team>.cloudflareaccess.com/cdn-cgi/access/login/...`. The `workers.dev` address should not serve the dashboard (`404`, or the host does not resolve). Then sign in with an allow-listed email and check that the dashboard loads.

### Refreshing

The hosted dashboard is a snapshot. To update it, rebuild and redeploy, for example with [`redeploy.example.sh`](deploy/cloudflare/redeploy.example.sh):

```sh
/path/to/agent-eval-deploy/redeploy.sh                  # with transcripts
/path/to/agent-eval-deploy/redeploy.sh --no-transcripts  # metadata only
```

On macOS you can schedule this daily with a LaunchAgent. Copy [`com.example.agent-eval-dashboard.plist`](deploy/cloudflare/com.example.agent-eval-dashboard.plist) to `~/Library/LaunchAgents/`, edit the paths, create the `logs/` directory, and load it:

```sh
mkdir -p /path/to/agent-eval-deploy/logs
launchctl load ~/Library/LaunchAgents/com.example.agent-eval-dashboard.plist
```

The example runs at 06:00 local time every day and appends output to `logs/daily-redeploy.log`. If the Mac is asleep at that time, launchd runs the job after it wakes. The scheduled run needs Wrangler to stay logged in on that machine.

## Limits

- This repository records local evidence; it does not block a harness from editing files during a run.
- Passing a canary suite checks only the rules in your spec. Update canary specs whenever you trial a new task shape or model.
