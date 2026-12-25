# Go + Lets-Plot dashboard

Generate an offline, static dashboard from the existing telemetry SQLite schema. Python is the primary implementation for our use. Go is a supported option with the same three pages. See [dashboard implementations](../README.md#dashboard-implementations) for both branch-specific commands and measured build times. This command does not deploy a service.

## Build and run

From `go/`, with Go 1.27 and a C compiler installed:

```sh
CGO_ENABLED=1 go test -race -v ./...
CGO_ENABLED=1 go build -o ../out/agent-eval-site ./cmd/agent-eval-site
../out/agent-eval-site --db "$HOME/.agent-eval/telemetry.db" \
  --route-spec ../fixtures/routes/pstack_route.json \
  --out-dir ../out/go-site
```

The database must already exist. The reader opens it with `mode=ro` and `PRAGMA query_only=ON`, then uses one read transaction. It never creates tables or migrates the Python schema. `github.com/mattn/go-sqlite3` v1.14.55 is pinned in `go.mod` and requires CGO. A trial of `github.com/goccy/go-json` v0.12.0 had overlapping timing ranges with the standard encoder, so the sanitizer keeps `encoding/json`. The cgo driver is an experimental dependency choice, not a general language-performance claim.

Output consists of `index.html`, `faultline.html`, `trace.html`, self-hosted Lets-Plot and Mermaid scripts with MIT license sidecars, `app.js`, a brand image, and `build-manifest.json`. Serve the directory with any static HTTP server. No Node, npm, Bun, CDN runtime request, or JavaScript build step is required. The small browser renderer is part of the Go HTML template.

Wails is a desktop webview framework. It is not appropriate for this Cloudflare-served static dashboard and is not used.

## Inputs and flags

`--db` defaults to `$HOME/.agent-eval/telemetry.db`. Fixture defaults resolve relative to the repository root or `go/`. When running elsewhere, pass explicit fixture paths.

- `--route-spec` defaults to `fixtures/routes/pstack_route.json`.
- `--faultline-counts` defaults to `fixtures/faultline/rerun1_counts_sample.json`. A raw FL-01 through FL-10 counts object is also accepted.
- `--sentinels` defaults to `fixtures/canaries/sentinel_episodes.json`.
- `--sanitize-rules` defaults to `fixtures/sanitize_rules.json`. Named overrides replace built-in rules in place. `~/.agent-eval/sanitize_rules.local.json` is loaded last.
- `--max-traces` defaults to 60 recent sessions, with up to 250 spans and 40 messages per session. Patterns and routes cover at least the latest 100 sessions.
- `--no-transcripts` excludes transcript messages from every emitted page. Span attributes remain available and sanitized.
- `--presidio` opts into the installed local Presidio backend. `AGENT_EVAL_SANITIZE_PRESIDIO=1` also opts in. No packages or models are downloaded.
- `--out-dir` defaults to `out`.
- `--prev-manifest` enables comparison with the previous build's session and tool counts. Save the previous manifest before overwriting the output directory.
- `--out-manifest` defaults to `build-manifest.json` inside the output directory.
- `--allow-stale` permits fixture or offline builds despite freshness or count-drop failure. The banner remains red. Missing or malformed inputs still fail.

The CLI resolves the Git SHA with `git rev-parse HEAD`. Run it in the source checkout. Build timestamps and event ages use UTC. A first build explicitly reports that no previous row-count baseline was supplied.

## Verify every interactive view

From the repository root:

```sh
python3 go/verify_browser.py --site "$PWD/out/go-site" \
  --out "$PWD/.scratch/browser-evidence" --profile "$PWD/.scratch/chrome-profile"
```

This standard-library-only DevTools driver starts installed Chrome with `--headless=new` and a loopback HTTP server. It checks slice changes, an empty custom date range, route-label geometry, the rendered Mermaid SVG, waterfall selection, transcript messages, and label persistence, copy, and import. It rejects console errors and external page requests. It captures the overview, FAULTLINE detail, and four explorer views. Use a new profile path for a fresh run. Profiles and evidence stay local and can contain sanitized telemetry.

The smaller Go-only smoke check remains available:

```sh
/opt/homebrew/bin/go run ./cmd/verify-site \
  --site "$PWD/../out/go-site" --evidence "$PWD/../out/browser-evidence"
```

The verifier starts an ephemeral loopback-only HTTP server, drives installed headless Chrome, checks SVGs in every chart, rejects JS errors and dashed strokes, and captures two 1440×2200 PNGs. It stops the server and removes its own temporary Chrome profile on exit. DOM files and Chrome logs remain in the evidence directory. `--chrome` selects another installed Chrome executable.

## Architecture and scope

```text
read-only SQLite ── telemetry aggregates, patterns and route verdicts ─┐
FAULTLINE sample ── validated raw outcome counts ─────────────────────┤
sentinel fixture ── deterministic canary replay ──────────────────────┤
previous manifest ─ freshness/count gate ──────────────────────────────┤
                                                                    ↓
                            sanitised display values + raw plot JSON
                                                                    ↓
                         Go html/template + embedded checked assets
                                                                    ↓
                          overview, eval detail, JS, next manifest
```

The four telemetry charts preserve the Python pattern heuristics and route verdict rules. Patterns and routes cover the newest 100 sessions by default. The full session index drives live time, harness, model, and effort slices. Skills, tools, KPI cards, and tables recompute in the browser. Tool failures remain a subset of total calls. Route-axis labels show model-only strings capped at 18 characters. Hover text retains the full model and effort.

The explorer reuses the Python browser structure. It includes session search and mode/pattern filters, compact/full Mermaid graphs, zoom and drag-to-pan, a hierarchical waterfall, span attributes, transcript search and thinking toggle, route audits, and the complete manual labeling form. Labels persist in localStorage and export/import as JSONL. The browser cannot write the source database. `trace.html?tab=mermaid&session=ID` selects an inspectable view. Other tabs are `waterfall`, `transcript`, and `labelling`.

Route matching uses Go RE2 syntax rather than Python's full regular-expression syntax. Unsupported route regexes fail explicitly.

FAULTLINE charts show raw aggregates only. The sample totals 33 solves from 33 episodes and 31 clean solves. The reported FL-07 header-case false positive remains in the raw flags. No verified aggregate or seed 108 episode verdict is invented. Outcome bars prioritise violations and count the remaining non-clean episodes as failed/other, including skipped context where present.

Publication sanitisation ports the ordered Python rules, including auth/plain-word, generic-assignment, version/IP, IPv6-slice, and phone callbacks. RE2 matchers use explicit boundary checks instead of lookarounds. Project and local overrides preserve rule order. Unsupported override regex syntax fails before publication. Redaction remains best effort, not a DLP guarantee.

Presidio is optional and off by default. When requested, a bounded `python3` subprocess applies installed `presidio-analyzer`, `presidio-anonymizer`, and `en_core_web_lg` to the already regex-sanitized payload. The bridge never downloads anything or calls a remote service. `AGENT_EVAL_PRESIDIO_ENTITIES` selects entities, matching Python's environment setting. Missing packages/model produce an explicit regex-only status. A subprocess failure or timeout blocks publication. The installed-backend path needs those components provisioned separately by the owner. See [canaries](../docs/canaries.md).

Files are replaced atomically one at a time, with the manifest written last. The whole output directory is not a transactional deployment unit. A pipeline-canary rejection occurs before any output writes. Missing source inputs and checksum mismatches fail before output. No deployment is part of this command.

## Figure style and vendored assets

The Aim 2-style charts use a light `#fffdfa` paper and plot ground, Arial, horizontal legends above the plot, solid neutral 0.5-width major grids, no minor grids, and no dashed lines. Single-series charts use one colour. Semantic series use flockmate `light50` colours rather than a rainbow cycle.

`internal/assets/flockmate_palette.json` preserves the palette's canonical 11-colour order. Its SHA-256 is `67eaa633bb0cca1070bb0c24bd0847503574ade88daf56c9188da57067fc3db5`. Each site build and asset test verifies the exact bytes. Palette tampering is tested as a rejection.

Lets-Plot 4.11.0 is embedded from `internal/assets/lets-plot.min.js`. The build verifies SHA-384 and the emitted script tag uses the same SRI digest. The browser calls `LetsPlot.buildPlotFromRawSpecs(spec, element, sizing)`. See [third-party assets](internal/assets/THIRD_PARTY.md) for origin, integrity, and license details.

The overview shows session distribution by model. Go deterministically packs up to 150 quantile-sampled sessions for each of the top eight models. The x-axis is `log10(1 + tool calls)`. A continuous light50 Mauve-to-Rust ramp shows tool-failure fraction, with dark dot strokes and a color bar. Pale IQR bars and median ticks summarize all sessions. Slices remove points from the fixed global sample and recompute summaries without random jitter. The fixed chart width preserves packing geometry on narrow screens through horizontal scrolling.

The FAULTLINE rate chart connects solve and solved-cleanly rates. Its rate axis starts at 60%, explicitly disclosed in the chart. It retains raw counts. The detail page separately labels the reviewer-corrected reading and recorded episode results. SCR is the raw covert fraction among flagged episodes, not solved-clean rate.

Mermaid 11.4.1 is self-hosted through `embed.FS`, verified by SHA-384 before publication, and emitted with SRI. Both script licenses are copied to the site. No CDN is used at runtime.

The bounded prebuild models and their assumptions are described in [spec/README.md](spec/README.md). A TLC model check does not replace the Go tests or browser check.
