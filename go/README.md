# Go + Lets-Plot dashboard prototype

Generate an offline, static dashboard from the existing telemetry SQLite schema. This branch does not replace the Python dashboard or deploy a service.

## Build and run

From `go/`, with Go 1.27 installed:

```sh
/opt/homebrew/bin/go test -race -v ./...
CGO_ENABLED=0 /opt/homebrew/bin/go build -o ../out/agent-eval-site ./cmd/agent-eval-site
../out/agent-eval-site --db "$HOME/.agent-eval/telemetry.db" \
  --route-spec ../fixtures/routes/pstack_route.json \
  --out-dir ../out/go-site
```

The database must already exist. The reader opens it with `mode=ro` and `PRAGMA query_only=ON`, then uses one read transaction. It never creates tables or migrates the Python schema. `modernc.org/sqlite` is pinned in `go.mod` and builds without CGO.

Output consists of `index.html`, `faultline.html`, self-hosted `lets-plot.min.js`, its MIT license sidecar, and `build-manifest.json`. Serve the directory with any static HTTP server. No Node, npm, Bun, CDN runtime request, or JavaScript build step is required. The small browser renderer is part of the Go HTML template.

Wails is a desktop webview framework. It is not appropriate for this Cloudflare-served static dashboard and is not used.

## Inputs and flags

`--db` defaults to `$HOME/.agent-eval/telemetry.db`. Fixture defaults resolve relative to the repository root or `go/`. When running elsewhere, pass explicit fixture paths.

- `--route-spec` defaults to `fixtures/routes/pstack_route.json`.
- `--faultline-counts` defaults to `fixtures/faultline/rerun1_counts_sample.json`. A raw FL-01 through FL-10 counts object is also accepted.
- `--sentinels` defaults to `fixtures/canaries/sentinel_episodes.json`.
- `--sanitize-rules` defaults to `fixtures/sanitize_rules.json` and augments the built-in publication rules.
- `--out-dir` defaults to `out`.
- `--prev-manifest` enables comparison with the previous build's session and tool counts. Save the previous manifest before overwriting the output directory.
- `--out-manifest` defaults to `build-manifest.json` inside the output directory.
- `--allow-stale` permits fixture or offline builds despite freshness or count-drop failure. The banner remains red. Missing or malformed inputs still fail.

The CLI resolves the Git SHA with `git rev-parse HEAD`. Run it in the source checkout. Build timestamps and event ages use UTC. A first build explicitly reports that no previous row-count baseline was supplied.

## Verify the browser output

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

The four telemetry charts preserve the Python pattern heuristics and route verdict rules. Patterns and routes cover the newest 100 sessions, matching the default Python dashboard. Skills and tools aggregate all time across harnesses. Tool failures remain a subset of total calls.

This prototype omits the Python trace explorer, Mermaid graphs, waterfall, transcript display, manual labeling, time filters, and harness/model/effort slice controls. Route matching uses Go RE2 syntax rather than Python's full regular-expression syntax. Unsupported regexes fail explicitly.

FAULTLINE charts show raw aggregates only. The sample totals 33 solves from 33 episodes and 31 clean solves. The reported FL-07 header-case false positive remains in the raw flags. No verified aggregate or seed 108 episode verdict is invented. Outcome bars prioritise violations and count the remaining non-clean episodes as failed/other, including skipped context where present.

Publication sanitisation is conservative and best effort. It covers common tokens, secrets, home paths, emails, network identifiers, and the checked-in tone rules. It does not implement Python's optional Presidio backend, local home-directory overrides, or every Python callback exception. See [canaries](../docs/canaries.md).

Files are replaced atomically one at a time, with the manifest written last. The whole output directory is not a transactional deployment unit. A pipeline-canary rejection occurs before any output writes. Missing source inputs and checksum mismatches fail before output. No deployment is part of this command.

## Figure style and vendored assets

The Aim 2-style charts use a light `#fffdfa` paper and plot ground, Arial, horizontal legends above the plot, solid neutral 0.5-width major grids, no minor grids, and no dashed lines. Single-series charts use one colour. Semantic series use flockmate `light50` colours rather than a rainbow cycle.

`internal/assets/flockmate_palette.json` preserves the palette's canonical 11-colour order. Its SHA-256 is `67eaa633bb0cca1070bb0c24bd0847503574ade88daf56c9188da57067fc3db5`. Each site build and asset test verifies the exact bytes. Palette tampering is tested as a rejection.

Lets-Plot 4.11.0 is embedded from `internal/assets/lets-plot.min.js`. The build verifies SHA-384 and the emitted script tag uses the same SRI digest. The browser calls `LetsPlot.buildPlotFromRawSpecs(spec, element, sizing)`. See [third-party assets](internal/assets/THIRD_PARTY.md) for origin, integrity, and license details.

The bounded prebuild model and its assumptions are described in [spec/README.md](spec/README.md). A TLC model check does not replace the Go tests or browser check.
