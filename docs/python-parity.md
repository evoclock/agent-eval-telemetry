# Python dashboard

Python is the primary implementation for our use. This branch adds a standard-library generator matching the supported Go option. See [dashboard implementations](../README.md#dashboard-implementations) for both branch-specific commands and measured build times. The Go option requires Go 1.27, `CGO_ENABLED=1`, and a C compiler. Python does not invoke a Go executable, Node, npm, or Bun.

Run the command from the repository root inside a Git checkout, with Python 3.12 or newer. The generator calls `git rev-parse HEAD` to record the source revision. The telemetry database must already exist.

```sh
PYTHONPATH=src python3 -m agent_eval.parity_dashboard \
  --db "$HOME/.agent-eval/telemetry.db" \
  --route-spec fixtures/routes/pstack_route.json \
  --faultline-counts fixtures/faultline/rerun1_counts_sample.json \
  --max-traces 60 --out-dir out/python-site
```

The command writes `index.html`, `faultline.html`, `trace.html`, `app.js`, pinned Lets-Plot and Mermaid bundles, their two licenses, the Flockmate logo and `build-manifest.json`. The manifest is written last. Replacements are atomic per file, not transactional across the directory. A failed freshness gate writes nothing unless explicitly overridden; the override remains red in the UI.

## Pages and inputs

The overview includes time/harness/model/effort filters, KPIs, the trace explorer above session distribution, pattern/route/skill/tool charts, an Integrity evaluation section with a visible full-results link, and route/harness/canary/tool tables. The detail page keeps raw FAULTLINE results separate from the reviewer reading. The trace page provides waterfall, Mermaid, transcript search and local label save/copy/import/export views. Labels stay in browser local storage until explicitly exported or imported by the user.

Both generators use the same read-only database snapshot semantics, route fixture, FAULTLINE sample, 100-session analysis window, 60-trace detail window, 250-span/40-message per-trace caps, deterministic 150-point/model packing, four canaries and sanitiser rule set. `--no-transcripts` removes messages but does not disable the full-corpus contamination scan. Project rules are merged before owner-local rules. Sanitisation is best effort, not a privacy guarantee.

## Implementation

`parity_snapshot.py` reads the data. `parity_analysis.py` evaluates routes and patterns. `parity_plots.py` builds raw Lets-Plot specs and packs points. `parity_dashboard.py` validates inputs, runs canaries, sanitises dynamic output and writes files. `parity_template.py` interprets only the reviewed template's bounded field/condition/loop syntax; it never evaluates Python or arbitrary code. Ordinary values are escaped. JSON and static CSS use explicitly named raw slots.

`parity_assets/page.tpl`, chart schemas, CSS and browser JavaScript are ported from the reviewed Go source so the browser surface does not drift. Chart schemas contain presentation definitions, not telemetry records. The Python generator reads the actual input and recomputes all chart data, coordinates, payloads and canaries on every invocation. The legacy single-file renderer remains for existing CLI compatibility/tests; it is not the benchmark implementation.

## Verification

```sh
uv run --with pytest==9.0.2 pytest
python3 scripts/check-dashboard-parity.py /path/to/go-site /path/to/python-site --report /path/to/parity.json
python3 scripts/verify-parity-browser.py --site /path/to/python-site --out /path/to/screenshots --profile .scratch/chrome-python
```

The parity checker compares file sets, all three visible page surfaces, controls, payloads and chart specs. It ignores only manifest build time/git SHA and footer timestamps. Numeric comparisons allow floating-point rounding at `1e-11` relative / `1e-8` absolute tolerance. The browser verifier exercises filters, empty slices, route label bounds, collision geometry, Mermaid modes, span inspection, transcript search and local labels. Browser rendering time is not part of generator timings.

## Assets and style

Lets-Plot 4.11.0 and Mermaid 11.4.1 are self-hosted with pinned SHA-384/SRI. The palette SHA-256 is `67eaa633bb0cca1070bb0c24bd0847503574ade88daf56c9188da57067fc3db5`. The cream Flockmate logo SHA-256 is `ae40c94e66d4c0247047f4a5f00a50ead4f3badaddd17fe7773b38a82e40be94`. The prior hummingbird is not emitted. See `src/agent_eval/parity_assets/THIRD_PARTY.md` for provenance and licenses.

Plots use light50 first, `#fffdfa` ground, solid hairline major grids and no minor grids or dashed lines. Route axes show short model-only labels; full model/effort remain in hover data. Session distribution uses a horizontal gradient bar with its title above it.

No deployment, installation, merge or model invocation is part of this prototype.
