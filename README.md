# agent-eval-telemetry

Local OpenTelemetry trace store, skill audit, route compliance grader, and canary evaluator for Antigravity (`agy`), Pi (`pi`), GitHub Copilot CLI, and Claude Code.

This tool uses only the Python standard library and SQLite. It needs no Docker containers, no background database, and almost no idle RAM on an 8 GB machine.

## Dashboard preview

![Dashboard overview with period filter, KPI cards, and interactive charts](docs/screenshots/dashboard-overview.png)

![Interactive trace explorer with execution waterfall, Mermaid route graph, and span inspector](docs/screenshots/trace-explorer.png)

![Per-session route compliance table across agy, pi, claude-code, and copilot-cli](docs/screenshots/route-compliance.png)

## What it measures

- **Skill and recipe trigger rates:** how often sessions invoke skills such as `poteto-mode` or `pstack` workflows.
- **Tool call reliability:** call counts, failure counts, and average duration by harness and tool.
- **OpenTelemetry spans:** model usage, token counts, duration, and cost across Copilot CLI and Claude Code.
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

### 2. Capture Claude Code traces

Start the loopback OTLP sink only during a Claude Code trial (~15 MB RAM, bound to `127.0.0.1` only):

```sh
python3 -m agent_eval.cli serve-otlp --port 4318
```

Point Claude Code at the local sink:

```sh
export CLAUDE_CODE_ENABLE_TELEMETRY=1
export OTEL_TRACES_EXPORTER=otlp
export OTEL_EXPORTER_OTLP_PROTOCOL=http/json
export OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318
```

Ingest OTLP traces and Claude Code project transcripts:

```sh
python3 -m agent_eval.cli ingest-claude \
  --otel "$HOME/.agent-eval/otlp/traces.jsonl" \
  --projects "$HOME/.claude/projects"
```

### 2b. Capture Antigravity (`agy`) and Pi (`pi`) transcripts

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
  --harness claude-code \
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

Use `hooks/copilot-post-tool.sh` or `hooks/claude-post-tool.sh` when you want live tool and skill logging without waiting for session export. Both scripts append normalized records to `~/.agent-eval/hooks.jsonl`.

## Limits

- This repository records local evidence; it does not block a harness from editing files during a run.
- Passing a canary suite checks only the rules in your spec. Update canary specs whenever you trial a new task shape or model.
