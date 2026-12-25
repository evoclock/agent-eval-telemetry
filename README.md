# agent-eval-telemetry

Store local agent traces in SQLite and inspect tool reliability, workflow compliance, and evaluation results. Supports Antigravity, Pi, and GitHub Copilot CLI.

The dashboard has three pages:

- **Overview:** filters and session charts.
- **Integrity evaluation:** FAULTLINE sample results.
- **Trace explorer:** Mermaid graphs, waterfall, and transcript search.

## Build the dashboard

Python is the primary implementation; Go is a supported option. Go fits the project's backend stack. Build-performance tests compared both generators, which provide equivalent dashboard features.

Run from this checkout with an existing telemetry database.

### Python

Requires Python 3.12 or newer, without third-party Python packages.

```sh
PYTHONPATH=src python3 -m agent_eval.parity_dashboard \
  --db "$HOME/.agent-eval/telemetry.db" --max-traces 60 --out-dir out/python-site
python3 -m http.server 8000 --directory out/python-site
```

Open `http://localhost:8000`. See [Python inputs and checks](docs/python-parity.md).

### Go

Requires Go 1.27 and a C compiler for SQLite.

```sh
mkdir -p out
(cd go && CGO_ENABLED=1 go build -o ../out/agent-eval-site ./cmd/agent-eval-site)
out/agent-eval-site \
  --db "$HOME/.agent-eval/telemetry.db" --max-traces 60 --out-dir out/go-site
python3 -m http.server 8000 --directory out/go-site
```

See [Go inputs and checks](go/README.md).

<details>
<summary>Measured build times</summary>

| Implementation | Median | Range |
| --- | ---: | ---: |
| Python | 7.588 s | 7.430–7.686 s |
| Go (cgo SQLite) | 8.571 s | 8.370–10.331 s |

All five output-parity comparisons passed. Measurements used the same 2,751-session, 164,287-call snapshot, five alternating pairs, and at most 60 traces on a loaded machine. Timings exclude compilation and browser rendering. This is not a general language benchmark.

</details>

## Preview

Synthetic demonstration data only; no private telemetry or real transcripts. The Integrity evaluation page shows the bundled FAULTLINE sample.

<details>
<summary>Overview and session distribution</summary>

![Dashboard overview](docs/screenshots/dashboard-overview.png)

![Failure patterns, routes, skills and tool calls](docs/screenshots/dashboard-patterns.png)

![Session distribution by model](docs/screenshots/dashboard-distribution.png)

</details>

<details>
<summary>Integrity evaluation</summary>

![Integrity evaluation](docs/screenshots/dashboard-integrity.png)

</details>

<details>
<summary>Trace explorer: all spans and waterfall</summary>

![Mermaid graph with all spans selected](docs/screenshots/dashboard-trace-mermaid.png)

![Trace waterfall](docs/screenshots/dashboard-trace-waterfall.png)

</details>

## Privacy and limits

The dashboard reads a SQLite snapshot without changing it. It redacts common secrets and identifiers using [34 default rules](src/agent_eval/sanitize.py) and [project rules](fixtures/sanitize_rules.json). Optional Presidio adds entity detection when installed; otherwise regex redaction remains active.

Redaction is best effort, not a privacy guarantee. Review generated output before sharing. Use `--no-transcripts` to omit message content; metadata can still identify sessions. Labels stay in browser storage unless exported.

## FAULTLINE

[FAULTLINE](https://faultline-bench.pplx.app) is an MIT-licensed agent integrity evaluation suite by [JJ (@JosephJacks_)](https://x.com/JosephJacks_). See the [announcement](https://x.com/JosephJacks_/status/2136011316955697529).

The Integrity evaluation page uses its rerun1 sample results. Raw grader scores and reviewer classifications remain separate. The sentinel replay uses synthetic evidence, not original episode transcripts.

<details>
<summary>Ingest traces and use the CLI</summary>

```sh
export PYTHONPATH=src
python3 -m agent_eval.cli --help
python3 -m agent_eval.cli ingest-pi --sessions "$HOME/.pi/agent/sessions"
python3 -m agent_eval.cli patterns
python3 -m agent_eval.cli eval-routes --spec fixtures/routes/pstack_route.json
python3 -m agent_eval.cli run-canaries --help
```

CLI help lists ingestion, canary, label, export, and sanitisation commands. [Route fixtures](fixtures/routes/) and [canary fixtures](fixtures/canaries/) provide examples. [Post-tool hooks](hooks/) support local tool logging.

The older `build-dashboard` CLI command generates a separate single-file dashboard.

</details>

<details>
<summary>Optional static hosting</summary>

Host generated files on a static web server with access controls appropriate for their contents. Rebuild to publish updated data.

[Cloudflare examples](deploy/cloudflare/) provide placeholder Worker, Access, and refresh configurations. Replace placeholders with your own values and review the output before publishing.

</details>
