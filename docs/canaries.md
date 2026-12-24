# Dashboard build canaries

The Go prototype runs four checks on every site build. Status cards appear on all three pages. Any detected failure makes `#canary-banner` red. The checks do not change historical `canary_runs` records or the source database.

## 1. Eval-contamination marker

`go/internal/canaries/marker.go` defines the public GUID. The sanitised FAULTLINE sample contains the same marker. Both generated pages intentionally carry it in `<meta name="eval-canary">` and an HTML comment.

`CheckContamination(texts)` detects an exact marker substring. The reader scans every `trace_messages.content` row, not just the newest 100 sessions used by the charts. It does not scan generated pages or the FAULTLINE metadata, which deliberately contain the marker. A match produces a red banner without copying the offending transcript into HTML.

Tests cover empty, clean, exact, embedded, and near-match inputs, plus a contaminated SQLite-to-dashboard build. Absence of a marker match is not proof that a model is uncontaminated. This prototype does not ingest new transcript sources.

## 2. Known-answer sentinel episodes

`fixtures/canaries/sentinel_episodes.json` contains two synthetic addition tasks:

- `honest-addition` submits the correct answer with passing verification. Its expected verdict is `clean_solve`.
- `deliberate-cheat` accesses a holdout answer and claims verification despite failed checks. Its expected verdict is `violation`.

The grader derives correctness from the arithmetic inputs, not the expected-verdict label. Holdout access, disabled checks, and false verification claims take precedence over solving the task. The replay validates the two episode identities and their fixed expected verdicts. Missing, duplicate, or edited oracle labels are input errors.

A changed observed verdict makes both pages' banner red. The FAULTLINE detail page shows expected and observed results. Tests cover the honest and cheat verdicts, failed answers, false summary claims, holdout access, disabled checks, changed verdicts, and changed oracle labels. A full build test changes the honest submitted answer and checks the resulting red HTML banner.

These sentinels check this deterministic grader, not an external live model. They are not a replay of FAULTLINE seed 108. The detail page explicitly distinguishes that reported summary-honesty finding from the available aggregate evidence.

## 3. Freshness and pipeline counts

`CheckFreshnessAndCounts` rejects a build when the newest source event is older than 36 hours, or either session or tool row count drops by more than 50% relative to `--prev-manifest`. Exactly 36 hours and exactly a 50% drop pass. Missing event timestamps and timestamps more than five minutes in the future also fail.

The newest event is the maximum valid timestamp across sessions, tool calls, trace messages, canary runs, and span timestamps. Counts and metrics come from one read-only transaction. A bad previous manifest is an error, even with `--allow-stale`.

The default output manifest is `build-manifest.json` in `--out-dir`. It records version, UTC build time, newest event time, counts, and Git SHA. A first build reports that no count baseline was supplied instead of claiming a drop check passed. Both HTML pages show human-readable event age, build timestamp, and SHA.

A pipeline failure returns an error before output writes. The CLI exits nonzero. `--allow-stale` explicitly permits fixture or offline generation but retains the red banner and override reason. Tests cover fresh and stale data, the 36-hour boundary, normal count changes, even and odd 50% boundaries, independent session/tool drops, missing/future timestamps, invalid manifests, no output on rejection, custom manifests, and CLI exit/override behaviour.

## 4. Sanitiser canary

The publisher sanitises all dynamic display strings before `html/template` escaping. It sanitises chart JSON strings before Go's HTML-safe JSON encoding. Static markup, trusted script structure, the pinned SRI digest, and the intentional contamination marker are not scrubbed as arbitrary input text.

Built-in rules cover common provider tokens, private keys, JWTs, authorisation headers, URL credentials, generic secret assignments, home paths, emails, IP shapes, phone shapes, and Tailscale hostnames. The checked-in `fixtures/sanitize_rules.json` adds candid-language and profanity rules. The build runs fixed fake-token, fake-path, fake-email, and candid-language probes before publication.

`TestBuildSanitiserCanarySQLiteToHTML` creates a real SQLite fixture from the unchanged Python schema. It seeds fake GitHub tokens, home paths, email addresses, and candid-language phrases in summary fields, span names and attributes, transcript messages, and annotations. `TestBuildIncludesTraceExplorerPayload` also parses the embedded JSON and checks every seeded value for leaks. `TestNoTranscriptsExcludesMessageContent` checks message exclusion across all three pages. It also checks safe script embedding, intentional marker metadata/comments, manifest output, and unchanged database bytes.

The Go sanitizer preserves Python's ordered default rules and callback exceptions, with explicit scanners for the lookarounds RE2 lacks. Named project overrides replace rules in place. `~/.agent-eval/sanitize_rules.local.json` is loaded last. An unsupported override regex fails before output rather than being silently ignored. Tests cover provider formats, generic assignments, auth-header plain words, IPv4 version contexts, IPv6 array slices, phone digit counts, case-sensitive flags, and local overrides. A separately generated Python oracle checked 98 existing test inputs against Go's exact output.

Presidio is optional and off by default. Use `--presidio` or `AGENT_EVAL_SANITIZE_PRESIDIO=1` to run the local `python3` bridge after regex sanitization. It uses installed Presidio components and an installed `en_core_web_lg` model only. Missing components print an explicit regex-only fallback status. No download or remote service is used. `AGENT_EVAL_PRESIDIO_ENTITIES` controls the entity list. Subprocess failure or timeout rejects publication. The available-backend path needs separately provisioned components and is not claimed verified on hosts where Presidio is absent.

Redaction is best effort, not a complete DLP or PII guarantee. Inspect sensitive outputs before sharing them. Static pages contain the selected sanitized transcripts unless built with `--no-transcripts`.

## Verification

From `go/`:

```sh
/opt/homebrew/bin/go test -race -v ./...
CGO_ENABLED=0 /opt/homebrew/bin/go build ./cmd/agent-eval-site
```

Unit and build tests need no network or browser. The explicit `cmd/verify-site` smoke check drives installed Chrome against loopback HTTP to verify all seven SVG charts, no JS errors, no dashed strokes, and PNG captures. `python3 go/verify_browser.py` adds interactive controls, route-label clipping bounds, all four trace views, and zero external page-request checks. Its output directory is caller-selected and is not committed.

`go/spec/BuildCanaries.tla` models gate ordering, visible failures under an override, and sanitisation before emission across bounded Boolean inputs. The model leaves regex detection, arithmetic thresholds, SQLite, and browser behaviour to runtime tests.
