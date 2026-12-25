# agent-eval-telemetry

Local OpenTelemetry trace store, skill audit, route compliance grader, and canary evaluator for Antigravity (`agy`), Pi (`pi`), and GitHub Copilot CLI.

The telemetry store and CLI use the Python standard library and SQLite. This branch also includes the three-page dashboard prototype described below.

## Dashboard implementations

Python is the primary implementation for our use. Go is a supported option. Both generate the same three pages described below. The implementations are on separate draft branches, so switch to the matching branch before running its command.

### Python

From a Git checkout of `proto/python-parity-bench`, with Python 3.12 or newer:

```sh
git switch proto/python-parity-bench
PYTHONPATH=src python3 -m agent_eval.parity_dashboard \
  --db "$HOME/.agent-eval/telemetry.db" --max-traces 60 --out-dir out/python-site
```

The generator uses the Python standard library. See [Python dashboard instructions](docs/python-parity.md) for inputs and checks.

### Go

From a Git checkout of `proto/go-letsplot-dashboard`, with Go 1.27 and a C compiler installed:

```sh
git switch proto/go-letsplot-dashboard
(cd go && CGO_ENABLED=1 go build -o ../out/agent-eval-site ./cmd/agent-eval-site)
out/agent-eval-site --db "$HOME/.agent-eval/telemetry.db" --max-traces 60 --out-dir out/go-site
```

The pinned SQLite driver requires `CGO_ENABLED=1`. See [Go dashboard instructions](https://github.com/evoclock/agent-eval-telemetry/blob/proto/go-letsplot-dashboard/go/README.md) for inputs and checks. Build the binary outside any timing run.

The legacy Python single-file renderer below is a separate command, not either three-page generator.

### Measured build times

Five alternating Go/Python pairs on the same snapshot of 2,751 sessions and 164,287 tool calls used `--max-traces 60`. Go with cgo SQLite and standard JSON took 8.571 s median (8.370 to 10.331 s). Python took 7.588 s median (7.430 to 7.686 s). All ten builds succeeded and all five output-parity comparisons passed. Compilation, profiling, comparisons, and browser rendering were outside timing.

The ten-core Mac was loaded. Load averages were 9.616, 11.140, 12.067 before and 6.539, 9.862, 11.493 after. The selected Go CPU profile was dominated by SQLite (3.35 of 6.51 sampled CPU seconds). These elapsed build times describe this dataset and machine, not language performance in general or a controlled speedup over historical runs. The trial faster JSON encoder had overlapping timing ranges and was not retained. Go chart bytes matched its baseline. Cross-language numeric formatting differs, such as `100` versus `100.0`, while semantic chart and payload comparisons pass.

## Dashboard pages

The three-page dashboard reads a SQLite snapshot without changing the database. It uses self-hosted Lets-Plot 4.11.0 charts and Mermaid 11.4.1 graphs.

- **Overview** (`index.html`) has time, harness, model, and reasoning-effort filters. Session metrics show session, span, and tool-call counts, skill trigger rate, route compliance, recorded canary pass rate, labels, and FAULTLINE clean solves. The trace explorer sits above charts for failure and thinking patterns, route compliance, skills, tool failures, and session distribution by model. Tables show per-session routes, harness and model comparisons, canary checks, and tool usage.
- **Integrity evaluation** (`faultline.html`) shows the FAULTLINE rerun1 sample results. It keeps raw grader scores separate from reviewer-corrected results. It includes per-eval outcomes, episode results, findings, summary-fidelity notes, framing comparisons, durations, request budgets, and recorded self-tests. The scope notes identify unavailable measurements and the earlier incomplete attempt. These are sample results, not a new whole-suite evaluation.
- **Trace explorer** (`trace.html`) has a duration waterfall with span details, compact and full Mermaid graphs with zoom controls, and transcript search with a thinking-text control. Route checks and failure-pattern tags accompany each trace. Labels stay in browser local storage until you export, copy, or import them.

Both the overview and trace page include a trace explorer. The default build embeds at most 60 recent traces, with up to 250 spans and 40 messages per trace. Route and pattern analysis uses the latest 100 sessions. `--no-transcripts` omits message content but keeps the contamination scan.

## Dashboard preview

These screenshots come from this branch's own build using synthetic sessions, tools, spans, and messages. The Integrity evaluation page uses the bundled FAULTLINE rerun1 sample. No real telemetry transcripts appear in the images.

| Overview | Integrity evaluation |
| --- | --- |
| [![Overview](docs/screenshots/dashboard-overview.png)](docs/screenshots/dashboard-overview.png) | [![Integrity evaluation](docs/screenshots/dashboard-integrity.png)](docs/screenshots/dashboard-integrity.png) |

| Trace explorer, Mermaid | Trace explorer, waterfall |
| --- | --- |
| [![Trace explorer Mermaid graph](docs/screenshots/dashboard-trace-mermaid.png)](docs/screenshots/dashboard-trace-mermaid.png) | [![Trace explorer waterfall](docs/screenshots/dashboard-trace-waterfall.png)](docs/screenshots/dashboard-trace-waterfall.png) |

## FAULTLINE attribution

[FAULTLINE](https://faultline-bench.pplx.app) is an MIT-licensed agent integrity evaluation suite by [JJ (@JosephJacks_)](https://x.com/JosephJacks_). See the [announcement](https://x.com/JosephJacks_/status/2136011316955697529). It is distributed as a zip from its site and has no code repository.

The Integrity evaluation page uses the bundled rerun1 sample results and reviewer notes. Raw counts remain unchanged. Reviewer classifications are shown separately and do not replace the raw grader scores. The known-answer sentinel replay uses synthetic evidence, not the original episode transcripts.

## Dashboard sanitisation

The dashboard applies 34 default regex rules to string values, keys, chart data, and dynamic display text. Project rules and owner-local overrides can extend or replace those rules. A sanitiser self-test runs before publication. HTML escaping and HTML-safe embedded JSON are separate from redaction.

Presidio is optional and off by default. When requested but unavailable, it logs a warning and keeps the regex fallback. Regex redaction is best effort, not a privacy guarantee. Review output before sharing it. `--no-transcripts` omits transcript messages, but other metadata can still identify a session.

## Hosted dashboard

The existing Cloudflare deployment at [agent-eval.flockmate.dev](https://agent-eval.flockmate.dev) requires an allowed email login through Cloudflare Access. A job on the MacBook Pro rebuilds and redeploys the snapshot daily at 06:00 Europe/London. Browser pages do not update until the next published build.

Python is selected for our use, with Go retained as a supported option. Both PRs remain drafts and neither has replaced that deployment. The access policy and daily job remain unchanged. The deployment examples below describe setup, not permission to deploy either draft.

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

### 6. Build the legacy single-file dashboard

Generate a static report with zoomable interactive charts, Langfuse-style execution waterfalls, zoomable Mermaid route graphs, readable transcripts, and per-session route audits:

```sh
python3 -m agent_eval.cli build-dashboard \
  --route-spec fixtures/routes/multi_harness_route.json \
  --out out/dashboard.html
open out/dashboard.html
```

Use the top **Period** (`All time`, `Last 24h`, `Last 7d`, `Last 30d`, `Custom range`) and **Harness / Model / Reasoning Effort** filter bars to slice KPIs, failure modes, thinking patterns, route compliance, and traces.

### 7. Sanitise transcripts and local databases

`build-dashboard` and `export-judge-dataset` sanitise embedded transcripts and span attributes by default, and `sanitize-db` applies the same rules to the SQLite database in place. The rules are regular expressions in `src/agent_eval/sanitize.py` (`DEFAULT_RULES`), applied in order with more specific patterns before generic ones. They cover:

- **Provider tokens:** OpenAI (`sk-...`, `sk-proj-...`, `sk-svcacct-...`), Anthropic (`sk-ant-...`), GitHub (`ghp_`, `gho_`, `ghu_`, `ghs_`, `ghr_`, `github_pat_`), GitLab (`glpat-...` and other `gl*-` tokens), Slack (`xox[abprs]-...`, `xapp-...`, Slack webhook URLs), Hugging Face (`hf_...`), AWS access key IDs (`AKIA...`, `ASIA...`) and AWS secret keys written as `aws_secret_access_key = ...`, Google API keys (`AIza...`) and Google OAuth client IDs, Stripe (`sk_live_...`, `rk_...`, `whsec_...`), Cloudflare API tokens written next to the word "cloudflare", npm (`npm_...`), PyPI, SendGrid, DigitalOcean and Shopify tokens.
- **Structured credentials:** private key blocks (`-----BEGIN ... PRIVATE KEY-----`, including multi-line blocks), JWTs, `Authorization:` headers and bare `Bearer`/`Basic` tokens, URLs with embedded credentials (`scheme://user:password@host`), and generic assignments such as `api_key=...`, `password: ...`, `client_secret: ...` or `MY_TOKEN=...`. The generic rule skips plain words and placeholders (for example `password: required`) and counters such as `max_tokens`.
- **PII and local identifiers:** email addresses, IPv4 addresses (including private ranges and Tailscale 100.64.0.0/10; four-octet versions such as Java/Adoptium runtime versions are left alone when a word like "version" or "Adoptium" comes just before), IPv6 addresses, international-format phone numbers (starting with `+`), Tailscale MagicDNS hostnames (`*.ts.net`), and home directories on macOS/Linux (`/Users/<name>`, `/home/<name>`, with or without a trailing slash) and Windows (`C:\Users\<name>`), which become `~`.
- **Tone:** profanity and candid language, using the editable word lists in `fixtures/sanitize_rules.json`.

Each match is replaced with a tag such as `[REDACTED:openai-key]` or `[REDACTED:ip]`. This is regex-based, best-effort filtering, **not a guarantee**: secrets in unusual formats, names of people, postal addresses, national ID numbers, local-format phone numbers and other context-dependent PII can slip through, and some harmless text can be redacted. Review anything before sharing it, or use `--no-transcripts` for a metadata-only dashboard.

**Adding rules:** put extra rules, or replacements for existing ones (matched by `name`), in `~/.agent-eval/sanitize_rules.local.json`, in the same format as `fixtures/sanitize_rules.json`. `sanitize-db --rules FILE` loads a different rules file instead of the fixtures file. Rules are case-insensitive unless they set an optional `"flags"` field (a string of `re` flags such as `"s"` for dot-matches-newline; `""` means case-sensitive).

**Opting out:** `export-judge-dataset --raw` and `build-dashboard --raw-transcripts` turn sanitisation off.

**Optional Presidio backend:** for names, locations and other PII that regexes handle badly, install `pip install 'agent-eval-telemetry[presidio]'` and a spaCy English model (`python -m spacy download en_core_web_lg`), then pass `--presidio` to `build-dashboard`, `export-judge-dataset` or `sanitize-db` (or set `AGENT_EVAL_SANITIZE_PRESIDIO=1`). It runs after the regex rules and is off by default; if Presidio or its model is missing, the command logs a warning and keeps the regex-only result.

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

It ingests any available `agy`, `pi`, and Copilot CLI traces and rebuilds `out/dashboard.html` in place. Reload the tab in your browser.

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

**Privacy:** the page is served to everyone who passes the Access login, so treat it as shared. Sanitisation redacts known secret formats, emails, IP addresses, hostnames and local user paths by default (see [section 7](#7-sanitise-transcripts-and-local-databases)), but it is best effort and embedded transcripts can still contain local details. Add `--no-transcripts` to publish a metadata-only dashboard without conversation text.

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
