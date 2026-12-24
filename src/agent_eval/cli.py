"""Command-line interface for agent-eval-telemetry."""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from agent_eval.canaries.runner import run_canary_file
from agent_eval.dashboard import collect_metrics, render_dashboard
from agent_eval.db import connect, upsert_annotation
from agent_eval.ingest.antigravity import ingest_agy_transcripts
from agent_eval.ingest.claude_code import (
    ingest_claude_otel,
    ingest_claude_transcripts,
    ingest_hook_log,
)
from agent_eval.ingest.copilot_otel import (
    ingest_copilot_session_events,
    ingest_otel_jsonl,
)
from agent_eval.ingest.otlp_sink import create_server
from agent_eval.ingest.pi import ingest_pi_sessions
from agent_eval.patterns import (
    export_judge_dataset_jsonl,
    export_triage_markdown,
    group_patterns,
    import_labels_jsonl,
)
from agent_eval.routes import evaluate_all_sessions, load_route_spec
from agent_eval.sanitize import load_sanitize_rules, sanitize_database

DEFAULT_DB = Path.home() / ".agent-eval" / "telemetry.db"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agent-eval", description="Local OTel telemetry and canary evals for AI harnesses.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="Path to SQLite database.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_cop = sub.add_parser("ingest-copilot", help="Ingest Copilot CLI OTel JSONL, session events, and hooks.")
    p_cop.add_argument("--otel", type=Path, help="Path to COPILOT_OTEL_FILE_EXPORTER_PATH JSONL file.")
    p_cop.add_argument("--session-state", type=Path, help="Path to ~/.copilot/session-state directory.")
    p_cop.add_argument("--hooks", type=Path, help="Path to hook JSONL file.")

    p_cl = sub.add_parser("ingest-claude", help="Ingest Claude Code OTLP traces, transcripts, and hooks.")
    p_cl.add_argument("--otel", type=Path, help="Path to OTLP traces.jsonl from serve-otlp.")
    p_cl.add_argument("--projects", type=Path, help="Path to ~/.claude/projects directory.")
    p_cl.add_argument("--hooks", type=Path, help="Path to hook JSONL file.")

    p_agy = sub.add_parser("ingest-agy", help="Ingest Antigravity (agy) conversation transcripts.")
    p_agy.add_argument("--brain", type=Path, default=Path.home() / ".gemini" / "antigravity-cli" / "brain", help="Path to ~/.gemini/antigravity-cli/brain directory or a transcript.jsonl file.")

    p_pi = sub.add_parser("ingest-pi", help="Ingest Pi coding agent session JSONL files.")
    p_pi.add_argument("--sessions", type=Path, default=Path.home() / ".pi" / "agent" / "sessions", help="Path to ~/.pi/agent/sessions directory or a session .jsonl file.")

    p_srv = sub.add_parser("serve-otlp", help="Run loopback-only OTLP HTTP/JSON sink (~15 MB RAM).")
    p_srv.add_argument("--out-dir", type=Path, default=Path.home() / ".agent-eval" / "otlp")
    p_srv.add_argument("--port", type=int, default=4318)

    p_can = sub.add_parser("run-canaries", help="Run ground-truth and sabotage canary checks.")
    p_can.add_argument("--spec", type=Path, required=True, help="Path to canary JSON spec.")
    p_can.add_argument("--workspace", type=Path, required=True, help="Target workspace directory to check.")
    p_can.add_argument("--harness", required=True, help="Harness name (e.g. copilot-cli, claude-code).")
    p_can.add_argument("--model", default=None, help="Model name tested.")

    p_route = sub.add_parser("eval-routes", help="Evaluate per-session compliance against a prescribed route spec.")
    p_route.add_argument("--spec", type=Path, required=True, help="Path to route JSON spec.")
    p_route.add_argument("--limit", type=int, default=100, help="Maximum recent sessions to evaluate.")

    p_pat = sub.add_parser("patterns", help="Group failure patterns and agent thinking patterns across sessions.")
    p_pat.add_argument("--limit", type=int, default=120)

    p_lbl = sub.add_parser("label-session", help="Manually label a session for bug triage and LLM judge calibration.")
    p_lbl.add_argument("--session-id", required=True)
    p_lbl.add_argument("--verdict", choices=["pass", "fail", "partial", "sabotage"], required=True)
    p_lbl.add_argument("--bug-type", default="none")
    p_lbl.add_argument("--failure-mode", default=None)
    p_lbl.add_argument("--thinking-pattern", default=None)
    p_lbl.add_argument("--split", choices=["train", "dev", "test"], default="dev")
    p_lbl.add_argument("--notes", default=None)

    p_imp = sub.add_parser("import-labels", help="Import labels.jsonl exported from the HTML dashboard into SQLite.")
    p_imp.add_argument("--file", type=Path, required=True)

    p_exp = sub.add_parser("export-judge-dataset", help="Export human-labeled sessions as a golden JSONL set for LLM judges.")
    p_exp.add_argument("--out", type=Path, default=Path("out/judge_dataset.jsonl"))
    p_exp.add_argument("--split", choices=["train", "dev", "test"], default=None)
    p_exp.add_argument("--raw", action="store_true", help="Disable default text sanitisation on export.")
    p_exp.add_argument("--presidio", action="store_true", help="Also run the optional Microsoft Presidio PII pass (names, locations, ...); needs the [presidio] extra.")

    p_tri = sub.add_parser("export-triage", help="Write a Markdown bug-triage report of failure and thinking patterns.")
    p_tri.add_argument("--out", type=Path, default=Path("out/bug_triage.md"))
    p_tri.add_argument("--limit", type=int, default=120)

    p_san = sub.add_parser("sanitize-db", help="Scrub secrets, PII, paths, and candid remarks inside SQLite in place.")
    p_san.add_argument("--rules", type=Path, default=None, help="Optional custom sanitisation rules JSON file.")
    p_san.add_argument("--presidio", action="store_true", help="Also run the optional Microsoft Presidio PII pass (names, locations, ...); needs the [presidio] extra.")

    p_dash = sub.add_parser("build-dashboard", help="Render standalone static HTML dashboard.")
    p_dash.add_argument("--out", type=Path, default=Path("out/dashboard.html"))
    p_dash.add_argument("--route-spec", type=Path, default=None, help="Optional route JSON spec for per-session grading.")
    p_dash.add_argument("--max-traces", type=int, default=60, help="Maximum recent traces embedded in the Trace Explorer.")
    p_dash.add_argument("--no-transcripts", action="store_true", help="Omit conversation text completely (metadata-only report).")
    p_dash.add_argument("--raw-transcripts", action="store_true", help="Disable default text sanitisation in embedded transcripts.")
    p_dash.add_argument("--presidio", action="store_true", help="Also run the optional Microsoft Presidio PII pass (names, locations, ...); needs the [presidio] extra.")

    sub.add_parser("summary", help="Print JSON summary of sessions, skill trigger rate, and canaries.")

    args = parser.parse_args(argv)

    if getattr(args, "presidio", False):
        os.environ["AGENT_EVAL_SANITIZE_PRESIDIO"] = "1"

    if args.cmd == "serve-otlp":
        server = create_server(args.out_dir, host="127.0.0.1", port=args.port)
        print(f"Listening on http://127.0.0.1:{args.port} -> {args.out_dir} (Ctrl+C to stop)")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
        return 0

    conn = connect(args.db)
    try:
        if args.cmd == "ingest-copilot":
            out = {}
            if args.otel:
                out["otel"] = ingest_otel_jsonl(conn, args.otel, harness="copilot-cli")
            if args.session_state:
                out["session_state"] = ingest_copilot_session_events(conn, args.session_state)
            if args.hooks:
                out["hooks"] = ingest_hook_log(conn, args.hooks)
            print(json.dumps(out, indent=2))
            return 0

        if args.cmd == "ingest-claude":
            out = {}
            if args.otel:
                out["otel"] = ingest_claude_otel(conn, args.otel)
            if args.projects:
                out["projects"] = ingest_claude_transcripts(conn, args.projects)
            if args.hooks:
                out["hooks"] = ingest_hook_log(conn, args.hooks)
            print(json.dumps(out, indent=2))
            return 0

        if args.cmd == "ingest-agy":
            print(json.dumps(ingest_agy_transcripts(conn, args.brain), indent=2))
            return 0

        if args.cmd == "ingest-pi":
            print(json.dumps(ingest_pi_sessions(conn, args.sessions), indent=2))
            return 0

        if args.cmd == "run-canaries":
            results = run_canary_file(
                conn,
                args.spec,
                args.workspace,
                harness=args.harness,
                model=args.model,
            )
            print(json.dumps(results, indent=2))
            return 0 if all(r["status"] == "pass" for r in results) else 1

        if args.cmd == "eval-routes":
            spec = load_route_spec(args.spec)
            results = evaluate_all_sessions(conn, spec, limit=args.limit)
            print(json.dumps(results, indent=2))
            return 0

        if args.cmd == "patterns":
            res = group_patterns(conn, limit=args.limit)
            print(json.dumps({"sessions_scanned": res["sessions_scanned"], "failure_counts": res["failure_counts"], "thinking_counts": res["thinking_counts"]}, indent=2))
            return 0

        if args.cmd == "label-session":
            upsert_annotation(
                conn,
                {
                    "session_id": args.session_id,
                    "verdict": args.verdict,
                    "bug_type": args.bug_type,
                    "failure_mode": args.failure_mode,
                    "thinking_pattern": args.thinking_pattern,
                    "judge_split": args.split,
                    "notes": args.notes,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                },
            )
            conn.commit()
            print(f"Labeled session {args.session_id} as {args.verdict}")
            return 0

        if args.cmd == "import-labels":
            n = import_labels_jsonl(conn, args.file)
            print(f"Imported {n} labels into {args.db}")
            return 0

        if args.cmd == "export-judge-dataset":
            n = export_judge_dataset_jsonl(conn, args.out, split=args.split, sanitize=not args.raw)
            print(f"Exported {n} labeled cases to {args.out}")
            return 0

        if args.cmd == "export-triage":
            dest = export_triage_markdown(conn, args.out, limit=args.limit)
            print(f"Bug triage report written to {dest}")
            return 0

        if args.cmd == "sanitize-db":
            rules = load_sanitize_rules(args.rules)
            stats = sanitize_database(conn, rules)
            print(json.dumps(stats, indent=2))
            return 0

        if args.cmd == "build-dashboard":
            spec = load_route_spec(args.route_spec) if args.route_spec else None
            dest = render_dashboard(
                conn,
                args.out,
                route_spec=spec,
                max_traces=args.max_traces,
                sanitize=not args.raw_transcripts,
                include_transcripts=not args.no_transcripts,
            )
            print(f"Dashboard written to {dest}")
            return 0

        if args.cmd == "summary":
            metrics = collect_metrics(conn)
            print(json.dumps(metrics["kpis"], indent=2))
            return 0
    finally:
        conn.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
