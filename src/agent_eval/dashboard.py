"""Generate a standalone static HTML dashboard with Plotly charts, Mermaid trace graphs,
Langfuse-style execution waterfalls, and per-session route compliance audits.
"""

from __future__ import annotations

import base64
import html
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agent_eval.patterns import group_patterns
from agent_eval.routes import evaluate_all_sessions
from agent_eval.sanitize import load_sanitize_rules, sanitize_text


def _load_bird_mark_data_uri() -> str:
    asset = Path(__file__).parent / "assets" / "hummingbird-sentoku.png"
    if not asset.exists():
        return ""
    b64 = base64.b64encode(asset.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def _esc(val: Any) -> str:
    return html.escape("" if val is None else str(val))


def _safe_json_for_script(obj: Any) -> str:
    """Serialize JSON safely for embedding inside an HTML <script> block."""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def collect_metrics(
    conn: sqlite3.Connection,
    *,
    route_spec: dict[str, Any] | None = None,
    max_traces: int = 60,
    sanitize: bool = True,
    include_transcripts: bool = True,
) -> dict[str, Any]:
    total_sessions = conn.execute("SELECT count(*) FROM sessions").fetchone()[0]
    total_spans = conn.execute("SELECT count(*) FROM spans").fetchone()[0]
    total_tools = conn.execute("SELECT count(*) FROM tool_calls").fetchone()[0]
    skill_sessions = conn.execute(
        "SELECT count(DISTINCT session_id) FROM tool_calls WHERE skill_name IS NOT NULL AND skill_name != ''"
    ).fetchone()[0]
    trigger_rate = round((skill_sessions / total_sessions) * 100.0, 1) if total_sessions else 0.0

    canary_total = conn.execute("SELECT count(*) FROM canary_runs").fetchone()[0]
    canary_passed = conn.execute("SELECT count(*) FROM canary_runs WHERE status = 'pass'").fetchone()[0]
    canary_rate = round((canary_passed / canary_total) * 100.0, 1) if canary_total else 0.0

    harnesses = [
        dict(r)
        for r in conn.execute(
            """
            SELECT
                s.harness,
                COALESCE(s.model, '-') AS model,
                COALESCE(s.reasoning_effort, '-') AS reasoning_effort,
                count(DISTINCT s.session_id) AS sessions,
                count(DISTINCT CASE WHEN tc.skill_name IS NOT NULL AND tc.skill_name != '' THEN s.session_id END) AS sessions_with_skill,
                count(tc.call_id) AS tool_calls,
                sum(CASE WHEN tc.success = 0 THEN 1 ELSE 0 END) AS failed_tools
            FROM sessions s
            LEFT JOIN tool_calls tc ON tc.session_id = s.session_id
            GROUP BY s.harness, COALESCE(s.model, '-'), COALESCE(s.reasoning_effort, '-')
            ORDER BY sessions DESC
            """
        ).fetchall()
    ]

    skills = [
        dict(r)
        for r in conn.execute(
            """
            SELECT
                harness,
                skill_name,
                count(*) AS calls,
                count(DISTINCT session_id) AS sessions,
                sum(CASE WHEN success = 0 THEN 1 ELSE 0 END) AS failures
            FROM tool_calls
            WHERE skill_name IS NOT NULL AND skill_name != ''
            GROUP BY harness, skill_name
            ORDER BY calls DESC
            LIMIT 30
            """
        ).fetchall()
    ]

    tools = [
        dict(r)
        for r in conn.execute(
            """
            SELECT
                harness,
                tool_name,
                count(*) AS calls,
                sum(CASE WHEN success = 0 THEN 1 ELSE 0 END) AS failures,
                round(avg(duration_ms), 1) AS avg_ms
            FROM tool_calls
            GROUP BY harness, tool_name
            ORDER BY calls DESC
            LIMIT 25
            """
        ).fetchall()
    ]

    canaries = [
        dict(r)
        for r in conn.execute(
            """
            SELECT suite_name, case_id, harness, model, status, checks_passed, checks_total, findings_json, ran_at
            FROM canary_runs
            ORDER BY ran_at DESC
            LIMIT 50
            """
        ).fetchall()
    ]

    route_results: list[dict[str, Any]] = []
    route_by_session: dict[str, dict[str, Any]] = {}
    if route_spec:
        route_results = evaluate_all_sessions(conn, route_spec, limit=max(max_traces, 100))
        route_by_session = {r["session_id"]: r for r in route_results}

    compliant_count = sum(1 for r in route_results if r["verdict"] == "compliant")
    evaluated_triggered = sum(1 for r in route_results if r["verdict"] != "untriggered")
    compliance_rate = round((compliant_count / evaluated_triggered) * 100.0, 1) if evaluated_triggered else 0.0

    patterns_data = group_patterns(conn, limit=max(max_traces, 100))
    annotations_map = {
        r["session_id"]: dict(r)
        for r in conn.execute("SELECT * FROM session_annotations").fetchall()
    }
    labeled_count = len(annotations_map)

    traces = collect_traces(
        conn,
        max_traces=max_traces,
        route_by_session=route_by_session,
        patterns_by_session=patterns_data["by_session"],
        annotations_by_session=annotations_map,
        sanitize=sanitize,
        include_transcripts=include_transcripts,
    )

    session_index = [
        {
            "session_id": r["session_id"],
            "harness": r["harness"],
            "model": r["model"] or "-",
            "reasoning_effort": r["reasoning_effort"] or "-",
            "started_at": r["started_at"] or r["ended_at"] or "",
            "spans": r["span_count"] or 0,
            "tool_calls": r["tool_count"] or 0,
            "has_skill": bool(r["has_skill"]),
            "route_verdict": (route_by_session.get(r["session_id"]) or {}).get("verdict"),
            "labeled": r["session_id"] in annotations_map,
        }
        for r in conn.execute(
            """
            SELECT
                s.session_id,
                s.harness,
                s.model,
                s.reasoning_effort,
                s.started_at,
                s.ended_at,
                COALESCE(sp.span_count, 0) AS span_count,
                COALESCE(tc.tool_count, 0) AS tool_count,
                COALESCE(tc.has_skill, 0) AS has_skill
            FROM sessions s
            LEFT JOIN (
                SELECT session_id, count(*) AS span_count
                FROM spans
                GROUP BY session_id
            ) sp ON sp.session_id = s.session_id
            LEFT JOIN (
                SELECT
                    session_id,
                    count(*) AS tool_count,
                    sum(CASE WHEN skill_name IS NOT NULL AND skill_name != '' THEN 1 ELSE 0 END) AS has_skill
                FROM tool_calls
                GROUP BY session_id
            ) tc ON tc.session_id = s.session_id
            ORDER BY COALESCE(s.started_at, s.ended_at, '') DESC
            """
        ).fetchall()
    ]

    daily_skills = [
        dict(r)
        for r in conn.execute(
            """
            SELECT
                substr(COALESCE(timestamp, ''), 1, 10) AS day,
                harness,
                skill_name,
                count(*) AS calls
            FROM tool_calls
            WHERE skill_name IS NOT NULL AND skill_name != ''
            GROUP BY day, harness, skill_name
            """
        ).fetchall()
    ]

    daily_tools = [
        dict(r)
        for r in conn.execute(
            """
            SELECT
                substr(COALESCE(timestamp, ''), 1, 10) AS day,
                harness,
                tool_name,
                count(*) AS calls,
                sum(CASE WHEN success = 0 THEN 1 ELSE 0 END) AS failures
            FROM tool_calls
            GROUP BY day, harness, tool_name
            """
        ).fetchall()
    ]

    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "route_name": (route_spec or {}).get("name"),
        "kpis": {
            "sessions": total_sessions,
            "spans": total_spans,
            "tool_calls": total_tools,
            "skill_sessions": skill_sessions,
            "trigger_rate": trigger_rate,
            "canary_passed": canary_passed,
            "canary_total": canary_total,
            "canary_rate": canary_rate,
            "route_compliant": compliant_count,
            "route_triggered": evaluated_triggered,
            "route_compliance_rate": compliance_rate,
            "labeled_sessions": labeled_count,
        },
        "harnesses": harnesses,
        "skills": skills,
        "tools": tools,
        "daily_skills": daily_skills,
        "daily_tools": daily_tools,
        "canaries": canaries,
        "routes": route_results,
        "session_index": session_index,
        "patterns": {
            "failure_counts": patterns_data["failure_counts"],
            "thinking_counts": patterns_data["thinking_counts"],
            "sessions": [
                {
                    "session_id": sid,
                    "harness": p["harness"],
                    "model": p["model"],
                    "reasoning_effort": p["reasoning_effort"],
                    "failure_patterns": p["failure_patterns"],
                    "thinking_patterns": p["thinking_patterns"],
                }
                for sid, p in patterns_data["by_session"].items()
            ],
        },
        "traces": traces,
    }


def collect_traces(
    conn: sqlite3.Connection,
    *,
    max_traces: int = 60,
    route_by_session: dict[str, dict[str, Any]] | None = None,
    patterns_by_session: dict[str, dict[str, Any]] | None = None,
    annotations_by_session: dict[str, dict[str, Any]] | None = None,
    sanitize: bool = True,
    include_transcripts: bool = True,
) -> list[dict[str, Any]]:
    """Build per-session trace payloads (hierarchical spans + transcript + patterns + labels)."""
    route_map = route_by_session or {}
    pat_map = patterns_by_session or {}
    ann_map = annotations_by_session or {}
    san_rules = load_sanitize_rules() if sanitize else None
    sessions = conn.execute(
        """
        SELECT session_id, harness, model, reasoning_effort, cwd, started_at, ended_at
        FROM sessions
        ORDER BY COALESCE(started_at, ended_at, '') DESC
        LIMIT ?
        """,
        (max_traces,),
    ).fetchall()

    traces: list[dict[str, Any]] = []
    for s in sessions:
        sid = s["session_id"]
        span_rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT span_id, trace_id, parent_span_id, name, kind, model, status,
                       start_ns, end_ns, duration_ms, input_tokens, output_tokens, cost, attributes_json
                FROM spans
                WHERE session_id = ?
                ORDER BY COALESCE(start_ns, 0) ASC, rowid ASC
                LIMIT 250
                """,
                (sid,),
            ).fetchall()
        ]

        if not span_rows:
            t_rows = conn.execute(
                """
                SELECT call_id, tool_name, skill_name, subagent_name, success, duration_ms, timestamp, error
                FROM tool_calls
                WHERE session_id = ?
                ORDER BY COALESCE(timestamp, '') ASC, rowid ASC
                LIMIT 200
                """,
                (sid,),
            ).fetchall()
            root_id = f"sess:{sid}"
            span_rows.append(
                {
                    "span_id": root_id,
                    "trace_id": sid,
                    "parent_span_id": None,
                    "name": f"session {sid[:8]}",
                    "kind": "agent",
                    "model": s["model"],
                    "status": "ok",
                    "start_ns": 0,
                    "end_ns": 0,
                    "duration_ms": None,
                    "input_tokens": None,
                    "output_tokens": None,
                    "cost": None,
                    "attributes_json": "{}",
                }
            )
            for idx, tr in enumerate(t_rows):
                lbl = (
                    f"skill:{tr['skill_name']}"
                    if tr["skill_name"]
                    else (f"subagent:{tr['subagent_name']}" if tr["subagent_name"] else f"tool:{tr['tool_name']}")
                )
                kind = "skill" if tr["skill_name"] else ("subagent" if tr["subagent_name"] else "tool")
                span_rows.append(
                    {
                        "span_id": f"{sid}:tc:{tr['call_id']}",
                        "trace_id": sid,
                        "parent_span_id": root_id,
                        "name": lbl,
                        "kind": kind,
                        "model": s["model"],
                        "status": "ok" if tr["success"] else "error",
                        "start_ns": idx * 1_000_000,
                        "end_ns": int((idx + 1) * 1_000_000),
                        "duration_ms": tr["duration_ms"],
                        "input_tokens": None,
                        "output_tokens": None,
                        "cost": None,
                        "attributes_json": json.dumps({"tool_name": tr["tool_name"], "error": tr["error"]}),
                    }
                )

        valid_starts = [r["start_ns"] for r in span_rows if r.get("start_ns")]
        valid_ends = [r["end_ns"] for r in span_rows if r.get("end_ns")]
        min_ns = min(valid_starts) if valid_starts else 0
        max_ns = max(valid_ends) if valid_ends else min_ns
        total_ms = round((max_ns - min_ns) / 1_000_000.0, 2) if max_ns > min_ns else 0.0

        compact_spans: list[dict[str, Any]] = []
        in_tok = 0
        out_tok = 0
        err_count = 0
        skills_set: set[str] = set()
        for r in span_rows:
            s_ns = r.get("start_ns") or min_ns
            e_ns = r.get("end_ns") or s_ns
            offset_ms = round((s_ns - min_ns) / 1_000_000.0, 2) if min_ns else 0.0
            dur_ms = r.get("duration_ms")
            if dur_ms is None and e_ns > s_ns:
                dur_ms = round((e_ns - s_ns) / 1_000_000.0, 2)
            in_tok += r.get("input_tokens") or 0
            out_tok += r.get("output_tokens") or 0
            if r.get("status") == "error":
                err_count += 1
            attrs = {}
            try:
                raw_attrs = r.get("attributes_json") or "{}"
                if san_rules is not None:
                    raw_attrs, _ = sanitize_text(raw_attrs, san_rules)
                attrs = json.loads(raw_attrs)
            except json.JSONDecodeError:
                attrs = {}
            if attrs.get("skill_name"):
                skills_set.add(str(attrs["skill_name"]))
            elif r.get("kind") == "skill" and str(r.get("name", "")).startswith("skill:"):
                skills_set.add(str(r["name"]).split(":", 1)[1])

            compact_spans.append(
                {
                    "id": r["span_id"],
                    "parent": r["parent_span_id"],
                    "name": r["name"],
                    "kind": r.get("kind") or "span",
                    "model": r.get("model"),
                    "status": r.get("status") or "ok",
                    "offset_ms": max(0.0, offset_ms),
                    "duration_ms": dur_ms or 0.0,
                    "in_tokens": r.get("input_tokens"),
                    "out_tokens": r.get("output_tokens"),
                    "cost": r.get("cost"),
                    "attrs": attrs,
                }
            )

        msgs: list[dict[str, Any]] = []
        if include_transcripts:
            for m in conn.execute(
                "SELECT role, content, timestamp FROM trace_messages WHERE session_id = ? ORDER BY seq ASC LIMIT 40",
                (sid,),
            ).fetchall():
                txt = m["content"]
                if san_rules is not None:
                    txt, _ = sanitize_text(txt, san_rules)
                msgs.append({"role": m["role"], "content": txt, "ts": m["timestamp"]})
        pat = pat_map.get(sid) or {}
        route_info = route_map.get(sid)
        traces.append(
            {
                "session_id": sid,
                "harness": s["harness"],
                "model": s["model"] or "-",
                "reasoning_effort": s["reasoning_effort"] or "-",
                "started_at": s["started_at"] or "",
                "total_ms": total_ms,
                "span_count": len(compact_spans),
                "in_tokens": in_tok,
                "out_tokens": out_tok,
                "errors": err_count,
                "skills": sorted(skills_set),
                "failure_patterns": pat.get("failure_patterns") or [],
                "thinking_patterns": pat.get("thinking_patterns") or [],
                "annotation": ann_map.get(sid),
                "route": route_info,
                "messages": msgs,
                "spans": compact_spans,
            }
        )

    return traces


def _rows_html(rows: list[dict[str, Any]], cols: list[str], empty_msg: str) -> str:
    if not rows:
        return f'<tr><td colspan="{len(cols)}" class="muted">{_esc(empty_msg)}</td></tr>'
    out = []
    for row in rows:
        cells = "".join(f"<td>{_esc(row.get(c))}</td>" for c in cols)
        out.append(f"<tr>{cells}</tr>")
    return "\n".join(out)


def render_dashboard(
    conn: sqlite3.Connection,
    out_path: Path | str,
    *,
    route_spec: dict[str, Any] | None = None,
    max_traces: int = 60,
    sanitize: bool = True,
    include_transcripts: bool = True,
) -> Path:
    data = collect_metrics(
        conn,
        route_spec=route_spec,
        max_traces=max_traces,
        sanitize=sanitize,
        include_transcripts=include_transcripts,
    )
    k = data["kpis"]

    canary_rows = []
    for c in data["canaries"]:
        badge = "badge-pass" if c["status"] == "pass" else "badge-fail"
        findings = json.loads(c["findings_json"] or "[]")
        detail = "; ".join(f.get("detail", "") for f in findings) if findings else "All checks passed"
        canary_rows.append(
            "<tr>"
            f"<td>{_esc(c['suite_name'])}</td>"
            f"<td><code>{_esc(c['case_id'])}</code></td>"
            f"<td>{_esc(c['harness'])}</td>"
            f"<td>{_esc(c['model'] or '-')}</td>"
            f'<td><span class="badge {badge}">{_esc(c["status"].upper())}</span></td>'
            f"<td>{c['checks_passed']}/{c['checks_total']}</td>"
            f"<td>{_esc(detail)}</td>"
            "</tr>"
        )
    canary_tbody = (
        "\n".join(canary_rows)
        if canary_rows
        else '<tr><td colspan="7" class="muted">No canary runs recorded yet.</td></tr>'
    )

    route_rows = []
    for r in data["routes"][:50]:
        v = r["verdict"]
        cls = {
            "compliant": "badge-pass",
            "partial": "badge-warn",
            "deviated": "badge-fail",
            "untriggered": "badge-muted",
        }.get(v, "badge-muted")
        issues = "; ".join(r["violations"] + [f"missing: {m}" for m in r["missing_steps"]]) or "None"
        route_str = " -> ".join(r["observed_route"][:10])
        route_rows.append(
            "<tr>"
            f"<td><code>{_esc(r['session_id'][:12])}</code></td>"
            f"<td>{_esc(r['harness'])}</td>"
            f"<td>{_esc(r.get('model') or '-')}</td>"
            f"<td>{_esc(r.get('reasoning_effort') or '-')}</td>"
            f'<td><span class="badge {cls}">{_esc(v.upper())}</span></td>'
            f"<td>{_esc(', '.join(r['skills_used']) or '-')}</td>"
            f"<td><code>{_esc(route_str)}</code></td>"
            f"<td>{_esc(issues)}</td>"
            "</tr>"
        )
    route_tbody = (
        "\n".join(route_rows)
        if route_rows
        else '<tr><td colspan="8" class="muted">Pass --route-spec fixtures/routes/pstack_route.json to grade per-session route compliance.</td></tr>'
    )

    embedded_payload = _safe_json_for_script(
        {
            "harnesses": data["harnesses"],
            "skills": data["skills"],
            "tools": data["tools"],
            "daily_skills": data["daily_skills"],
            "daily_tools": data["daily_tools"],
            "routes": data["routes"],
            "patterns": data["patterns"],
            "traces": data["traces"],
            "session_index": data["session_index"],
        }
    )

    bird_uri = _load_bird_mark_data_uri()
    bird_img_html = (
        f'<img src="{bird_uri}" alt="Flockmate hummingbird mark" class="brand-mark">'
        if bird_uri
        else ""
    )

    html_text = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Agent Eval &amp; Telemetry Dashboard</title>
<script src="https://cdn.plot.ly/plotly-2.35.2.min.js" defer></script>
<script src="https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js" defer></script>
<style>
  :root {{
    --navy: #383431;
    --header-bg: #081a16;
    --header-fg: #f2ede3;
    --header-border: #557b69;
    --teal: #9fb6b5;
    --forest: #a8b6ac;
    --blue: #a8b6ac;
    --ink: #383431;
    --muted: #5c564f;
    --canvas: #fbf9f6;
    --surface: #fffdfa;
    --border: #b09080;
    --pass: #bce0cc;
    --warn: #e6d6ac;
    --fail: #f3ba9e;
    --skill: #baa8b2;
    --subagent: #ceaea0;
    --slate: #b0b6be;
    --ochre: #d3bc94;
    --olive: #b6b8a7;
    --peach: #f6ccb2;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Arial, sans-serif;
    color: var(--ink);
    background: var(--canvas);
    line-height: 1.45;
  }}
  header {{
    background: var(--header-bg);
    color: var(--header-fg);
    padding: 14px 28px;
    border-bottom: 3px solid var(--header-border);
    display: flex;
    align-items: center;
    gap: 12px;
  }}
  header .brand-mark {{ height: 34px; width: auto; display: block; }}
  header h1 {{ margin: 0; font-size: 21px; font-weight: 600; letter-spacing: -0.01em; }}
  header p {{ margin: 0; font-size: 13px; color: #b6c8be; }}
  main {{ max-width: 1380px; margin: 0 auto; padding: 20px 24px 48px; }}
  .kpi-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
    gap: 12px;
    margin-bottom: 20px;
  }}
  .kpi {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-left: 4px solid var(--navy);
    padding: 10px 14px;
  }}
  .kpi .label {{ font-size: 11.5px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }}
  .kpi .val {{ font-size: 22px; font-weight: 700; color: var(--navy); margin-top: 3px; }}
  h2 {{
    font-size: 17px;
    color: var(--navy);
    border-bottom: 2px solid var(--navy);
    padding-bottom: 4px;
    margin: 26px 0 12px;
  }}
  .slice-bar {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 10px;
    background: var(--surface);
    border: 1px solid var(--border);
    padding: 8px 12px;
    margin-bottom: 14px;
    font-size: 12.5px;
  }}
  .slice-bar label {{ font-weight: 700; color: var(--navy); display: flex; align-items: center; gap: 6px; }}
  .slice-bar select {{ padding: 4px 8px; font-size: 12.5px; border: 1px solid var(--border); background: #fff; }}
  .charts-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(460px, 1fr));
    gap: 16px;
    margin-bottom: 20px;
  }}
  .chart-card {{
    border: 1px solid var(--border);
    background: #fff;
    padding: 10px 12px;
  }}
  .chart-card h3 {{ margin: 0 0 6px; font-size: 14px; color: var(--navy); }}
  .chart-box {{ width: 100%; height: 330px; }}
  .explorer {{
    display: grid;
    grid-template-columns: 290px 1fr 310px;
    gap: 12px;
    border: 1px solid var(--border);
    background: var(--surface);
    padding: 12px;
    min-height: 540px;
  }}
  @media (max-width: 1100px) {{
    .explorer {{ grid-template-columns: 1fr; }}
  }}
  .pane {{
    background: #ffffff;
    border: 1px solid var(--border);
    display: flex;
    flex-direction: column;
    max-height: 620px;
    overflow: hidden;
  }}
  .pane-head {{
    background: var(--header-bg);
    color: var(--header-fg);
    padding: 8px 10px;
    font-size: 13px;
    font-weight: 700;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
  }}
  .filters {{
    padding: 8px;
    border-bottom: 1px solid var(--border);
    display: flex;
    flex-direction: column;
    gap: 6px;
    background: #fafafa;
  }}
  .filters input, .filters select {{
    width: 100%;
    padding: 5px 7px;
    font-size: 12.5px;
    border: 1px solid var(--border);
  }}
  .trace-list {{ overflow-y: auto; flex: 1; }}
  .trace-item {{
    padding: 8px 10px;
    border-bottom: 1px solid #e5e5e5;
    cursor: pointer;
    font-size: 12.5px;
  }}
  .trace-item:hover {{ background: #eef4fa; }}
  .trace-item.active {{ background: #dce9f5; border-left: 4px solid var(--navy); }}
  .trace-item .meta {{ color: var(--muted); font-size: 11.5px; margin-top: 2px; }}
  .tabs {{ display: flex; gap: 4px; }}
  .tab-btn {{
    background: rgba(242,237,227,0.12);
    color: var(--header-fg);
    border: 1px solid var(--header-border);
    padding: 3px 9px;
    font-size: 12px;
    cursor: pointer;
  }}
  .tab-btn.active {{ background: var(--header-fg); color: var(--header-bg); font-weight: 700; }}
  .pane-body {{ overflow: auto; flex: 1; padding: 10px; }}
  .wf-row {{
    display: grid;
    grid-template-columns: 230px 1fr 68px;
    align-items: center;
    gap: 8px;
    padding: 4px 6px;
    border-bottom: 1px solid #efefef;
    font-size: 12px;
    cursor: pointer;
  }}
  .wf-row:hover {{ background: #f3f7fb; }}
  .wf-row.selected {{ background: #dce9f5; }}
  .wf-label {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .wf-track {{
    position: relative;
    height: 16px;
    background: #f3f2f1;
    border-radius: 2px;
    overflow: hidden;
  }}
  .wf-bar {{
    position: absolute;
    top: 2px;
    height: 12px;
    min-width: 3px;
    border-radius: 2px;
  }}
  .kind-agent {{ background: var(--teal); }}
  .kind-turn {{ background: var(--warn); }}
  .kind-generation {{ background: var(--skill); }}
  .kind-skill {{ background: var(--pass); }}
  .kind-subagent {{ background: var(--peach); }}
  .kind-tool {{ background: var(--slate); }}
  .kind-hook {{ background: var(--subagent); }}
  .kind-span {{ background: var(--ochre); }}
  .status-error {{ background: var(--fail) !important; }}
  .wf-dur {{ text-align: right; color: var(--muted); font-variant-numeric: tabular-nums; }}
  .insp-card {{
    border: 1px solid #e0e0e0;
    background: #fafafa;
    padding: 8px 10px;
    margin-bottom: 10px;
    font-size: 12.5px;
  }}
  .insp-card h4 {{ margin: 0 0 6px; font-size: 13px; color: var(--navy); }}
  pre.json-box {{
    background: #1d252c;
    color: #e6edf3;
    padding: 8px;
    font-size: 11.5px;
    overflow-x: auto;
    max-height: 240px;
    margin: 6px 0 0;
  }}
  .mermaid-wrap {{ overflow: auto; min-height: 400px; max-height: 520px; border: 1px solid #e0e0e0; background: #fff; padding: 10px; }}
  .mermaid-wrap svg {{ max-width: none !important; transform-origin: top left; }}
  .mmd-bar {{ display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-bottom: 8px; font-size: 12px; }}
  .mmd-btn {{ background: var(--surface); color: var(--ink); border: 1px solid var(--border); padding: 3px 8px; font-size: 12px; cursor: pointer; }}
  .mmd-btn.active {{ background: var(--navy); color: #fff; border-color: var(--navy); }}
  .legend {{ display: flex; flex-wrap: wrap; gap: 10px; font-size: 11.5px; margin-bottom: 8px; color: var(--muted); }}
  .legend span i {{ display: inline-block; width: 10px; height: 10px; margin-right: 4px; vertical-align: middle; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; margin-bottom: 14px; }}
  th {{
    background: var(--header-bg);
    color: var(--header-fg);
    text-align: left;
    padding: 7px 9px;
    border: 1px solid var(--header-border);
  }}
  td {{ padding: 6px 9px; border: 1px solid var(--border); vertical-align: top; }}
  tr:nth-child(even) td {{ background: var(--surface); }}
  code {{ background: var(--surface); color: var(--ink); padding: 1px 4px; font-size: 12px; }}
  .muted {{ color: var(--muted); font-style: italic; }}
  .badge {{ display: inline-block; padding: 1px 6px; font-size: 11px; font-weight: 700; color: var(--ink); }}
  .badge-pass {{ background: var(--pass); }}
  .badge-warn {{ background: var(--warn); }}
  .badge-fail {{ background: var(--fail); }}
  .badge-muted {{ background: var(--slate); }}
  .chip {{ display: inline-block; background: var(--skill); color: var(--ink); padding: 1px 5px; font-size: 11px; margin-right: 3px; }}
  .chip-fail {{ background: var(--fail); color: var(--ink); }}
  .msg-card {{ border: 1px solid #dcdcdc; border-left: 4px solid var(--navy); padding: 8px 10px; margin-bottom: 8px; background: #fff; font-size: 12.5px; }}
  .msg-user {{ border-left-color: var(--navy); background: #f4f8fb; }}
  .msg-assistant {{ border-left-color: var(--blue); }}
  .msg-thinking {{ border-left-color: var(--skill); background: #faf7ff; font-style: italic; }}
  .msg-role {{ font-size: 11px; font-weight: 700; text-transform: uppercase; color: var(--muted); margin-bottom: 4px; }}
  .msg-body {{ white-space: pre-wrap; word-break: break-word; margin: 0; font-family: inherit; }}
  .label-form label {{ display: block; font-size: 11.5px; font-weight: 700; color: var(--muted); margin-top: 6px; }}
  .label-form input, .label-form select, .label-form textarea {{ width: 100%; padding: 4px 6px; font-size: 12px; border: 1px solid var(--border); margin-top: 2px; }}
  .btn {{ background: var(--navy); color: #fff; border: none; padding: 6px 10px; font-size: 12px; font-weight: 700; cursor: pointer; margin-top: 8px; }}
  .btn-sec {{ background: var(--surface); color: var(--ink); border: 1px solid var(--border); margin-left: 6px; }}
</style>
</head>
<body>
<header>
  {bird_img_html}
  <h1>Agent Eval &amp; Telemetry Dashboard</h1>
</header>
<main>
  <div class="slice-bar" id="time-bar">
    <label>Period
      <select id="time-range">
        <option value="all">All time</option>
        <option value="24h">Last 24h</option>
        <option value="7d">Last 7d</option>
        <option value="30d">Last 30d</option>
        <option value="custom">Custom range</option>
      </select>
    </label>
    <span id="custom-dates" style="display:none; gap:6px; align-items:center;">
      <label>From <input id="time-from" type="date" style="padding:3px 6px; border:1px solid var(--border);"></label>
      <label>To <input id="time-to" type="date" style="padding:3px 6px; border:1px solid var(--border);"></label>
    </span>
    <span id="time-summary" class="muted" style="margin-left:auto;"></span>
  </div>

  <div class="kpi-grid">
    <div class="kpi"><div class="label">Sessions</div><div class="val" id="kpi-sessions">{k['sessions']}</div></div>
    <div class="kpi"><div class="label">Trace Spans</div><div class="val" id="kpi-spans">{k['spans']}</div></div>
    <div class="kpi"><div class="label">Tool Calls</div><div class="val" id="kpi-tools">{k['tool_calls']}</div></div>
    <div class="kpi"><div class="label">Skill Trigger Rate</div><div class="val" id="kpi-skill-rate">{k['trigger_rate']}%</div></div>
    <div class="kpi"><div class="label">Route Compliance</div><div class="val" id="kpi-route">{k['route_compliant']}/{k['route_triggered']} ({k['route_compliance_rate']}%)</div></div>
    <div class="kpi"><div class="label">Canary Pass Rate</div><div class="val">{k['canary_passed']}/{k['canary_total']} ({k['canary_rate']}%)</div></div>
    <div class="kpi"><div class="label">Labeled for Judge</div><div class="val" id="kpi-labeled">{k['labeled_sessions']}</div></div>
  </div>

  <h2>Visual overview</h2>
  <div class="slice-bar">
    <label>Harness <select id="slice-harness"><option value="">All harnesses</option></select></label>
    <label>Model <select id="slice-model"><option value="">All models</option></select></label>
    <label>Reasoning effort <select id="slice-effort"><option value="">All efforts</option></select></label>
    <button id="slice-reset" class="mmd-btn" type="button">Reset</button>
    <span id="slice-summary" class="muted" style="margin-left:auto;"></span>
  </div>
  <div class="charts-grid">
    <div class="chart-card"><h3>Failure &amp; thinking patterns (by selected slice)</h3><div id="chart-patterns" class="chart-box"></div></div>
    <div class="chart-card"><h3>Route compliance by model &amp; effort</h3><div id="chart-routes" class="chart-box"></div></div>
    <div class="chart-card"><h3>Top skills &amp; recipes triggered</h3><div id="chart-skills" class="chart-box"></div></div>
    <div class="chart-card"><h3>Tool calls &amp; failures</h3><div id="chart-tools" class="chart-box"></div></div>
  </div>

  <h2>Interactive trace explorer (Waterfall, Mermaid &amp; Transcript)</h2>
  <div class="explorer">
    <div class="pane">
      <div class="pane-head"><span>Sessions / Traces</span><span id="trace-count"></span></div>
      <div class="filters">
        <input id="filter-search" type="text" placeholder="Filter by session ID, model, skill, or pattern...">
        <select id="filter-mode">
          <option value="all">All sessions</option>
          <option value="skills">With skills only</option>
          <option value="errors">With errors only</option>
          <option value="labeled">Manually labeled</option>
          <option value="compliant">Route: Compliant</option>
          <option value="deviated">Route: Deviated / Partial</option>
        </select>
        <select id="filter-pattern">
          <option value="">All failure / thinking patterns</option>
        </select>
      </div>
      <div id="trace-list" class="trace-list"></div>
    </div>

    <div class="pane">
      <div class="pane-head">
        <span id="active-trace-title">Select a trace</span>
        <div class="tabs">
          <button id="tab-waterfall" class="tab-btn active" type="button">Waterfall</button>
          <button id="tab-mermaid" class="tab-btn" type="button">Mermaid Graph</button>
          <button id="tab-transcript" class="tab-btn" type="button">Transcript</button>
        </div>
      </div>
      <div class="pane-body">
        <div class="legend">
          <span><i class="kind-agent"></i>Session</span>
          <span><i class="kind-turn"></i>Turn</span>
          <span><i class="kind-generation"></i>LLM</span>
          <span><i class="kind-skill"></i>Skill</span>
          <span><i class="kind-subagent"></i>Subagent</span>
          <span><i class="kind-tool"></i>Tool</span>
          <span><i class="kind-hook"></i>Hook</span>
          <span><i class="status-error"></i>Error</span>
        </div>
        <div id="view-waterfall"></div>
        <div id="view-mermaid" style="display:none;">
          <div class="mmd-bar">
            <button id="mmd-mode-compact" class="mmd-btn active" type="button">Compact Route</button>
            <button id="mmd-mode-full" class="mmd-btn" type="button">All Spans</button>
            <span style="margin-left:auto;">Zoom:</span>
            <button id="mmd-zoom-out" class="mmd-btn" type="button">-</button>
            <button id="mmd-zoom-reset" class="mmd-btn" type="button">100%</button>
            <button id="mmd-zoom-in" class="mmd-btn" type="button">+</button>
            <button id="mmd-zoom-fit" class="mmd-btn" type="button">Fit</button>
          </div>
          <div id="mermaid-canvas" class="mermaid-wrap"></div>
          <details style="margin-top:8px;"><summary style="cursor:pointer;font-size:12px;">Show raw Mermaid source</summary><pre id="mermaid-src" class="json-box"></pre></details>
        </div>
        <div id="view-transcript" style="display:none;"></div>
      </div>
    </div>

    <div class="pane">
      <div class="pane-head"><span>Audit, Labeling &amp; Span</span></div>
      <div class="pane-body">
        <div id="route-audit" class="insp-card"><h4>Session route &amp; patterns</h4><div class="muted">Select a trace to inspect.</div></div>
        <div id="label-box" class="insp-card label-form">
          <h4>Manual label (for LLM judge)</h4>
          <label>Verdict
            <select id="lbl-verdict">
              <option value="pass">pass</option>
              <option value="fail">fail</option>
              <option value="partial">partial</option>
              <option value="sabotage">sabotage</option>
            </select>
          </label>
          <label>Bug category
            <select id="lbl-bug">
              <option value="none">none</option>
              <option value="prompt">prompt</option>
              <option value="harness">harness</option>
              <option value="tool">tool</option>
              <option value="model">model</option>
              <option value="policy-refusal">policy-refusal</option>
            </select>
          </label>
          <label>Failure mode tag<input id="lbl-failure" type="text" placeholder="e.g. bypassed_skill, tool_retry_loop"></label>
          <label>Thinking pattern tag<input id="lbl-thinking" type="text" placeholder="e.g. premature_edit, clean_verify"></label>
          <label>Judge split
            <select id="lbl-split"><option value="dev">dev</option><option value="train">train</option><option value="test">test</option></select>
          </label>
          <label>Notes<textarea id="lbl-notes" rows="2" placeholder="Why did it pass/fail? What prompt or harness fix is needed?"></textarea></label>
          <div>
            <button id="btn-save-label" class="btn" type="button">Save Label</button>
            <button id="btn-export-labels" class="btn btn-sec" type="button">Export labels.jsonl</button>
          </div>
          <div id="lbl-status" class="muted" style="margin-top:4px;font-size:11.5px;"></div>
        </div>
        <div id="span-inspector" class="insp-card"><h4>Span details</h4><div class="muted">Click any span in the waterfall.</div></div>
      </div>
    </div>
  </div>

  <h2>Per-session route compliance{_esc(' (' + data['route_name'] + ')') if data['route_name'] else ''}</h2>
  <table>
    <thead><tr><th>Session</th><th>Harness</th><th>Model</th><th>Reasoning</th><th>Verdict</th><th>Skills used</th><th>Observed route</th><th>Missing / Violations</th></tr></thead>
    <tbody>{route_tbody}</tbody>
  </table>

  <h2>Harness, model &amp; reasoning effort comparison</h2>
  <table>
    <thead><tr><th>Harness</th><th>Model</th><th>Reasoning effort</th><th>Sessions</th><th>Sessions with skill</th><th>Tool calls</th><th>Failed tools</th></tr></thead>
    <tbody>{_rows_html(data['harnesses'], ['harness', 'model', 'reasoning_effort', 'sessions', 'sessions_with_skill', 'tool_calls', 'failed_tools'], 'No sessions ingested yet.')}</tbody>
  </table>

  <h2>Canary &amp; sabotage checks</h2>
  <table>
    <thead><tr><th>Suite</th><th>Case</th><th>Harness</th><th>Model</th><th>Status</th><th>Checks</th><th>Findings</th></tr></thead>
    <tbody>{canary_tbody}</tbody>
  </table>

  <h2>Tool usage</h2>
  <table>
    <thead><tr><th>Harness</th><th>Tool</th><th>Calls</th><th>Failures</th><th>Avg duration (ms)</th></tr></thead>
    <tbody>{_rows_html(data['tools'], ['harness', 'tool_name', 'calls', 'failures', 'avg_ms'], 'No tool calls recorded yet.')}</tbody>
  </table>
</main>

<script>
const TELEMETRY = {embedded_payload};

let activeTrace = null;
let activeView = "waterfall";
let mermaidMode = "compact";
let mermaidZoom = 1.0;

function esc(s) {{
  return String(s ?? "").replace(/[&<>"']/g, c => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}}[c]));
}}

function badgeClass(verdict) {{
  if (verdict === "compliant") return "badge-pass";
  if (verdict === "partial") return "badge-warn";
  if (verdict === "deviated") return "badge-fail";
  return "badge-muted";
}}

function buildTreeOrder(spans) {{
  const byId = new Map(spans.map(s => [s.id, s]));
  const children = new Map();
  const roots = [];
  for (const s of spans) {{
    if (s.parent && byId.has(s.parent)) {{
      if (!children.has(s.parent)) children.set(s.parent, []);
      children.get(s.parent).push(s);
    }} else {{
      roots.push(s);
    }}
  }}
  const ordered = [];
  function walk(node, depth) {{
    ordered.push({{ span: node, depth }});
    const kids = children.get(node.id) || [];
    for (const k of kids) walk(k, Math.min(depth + 1, 6));
  }}
  for (const r of roots) walk(r, 0);
  return ordered;
}}

function buildMermaidSource(trace) {{
  const lines = ["flowchart LR"];
  lines.push("  classDef agent fill:#9fb6b5,color:#383431,stroke:#5c564f");
  lines.push("  classDef turn fill:#e6d6ac,color:#383431,stroke:#5c564f");
  lines.push("  classDef generation fill:#baa8b2,color:#383431,stroke:#5c564f");
  lines.push("  classDef skill fill:#bce0cc,color:#383431,stroke:#5c564f");
  lines.push("  classDef subagent fill:#f6ccb2,color:#383431,stroke:#5c564f");
  lines.push("  classDef tool fill:#b0b6be,color:#383431,stroke:#5c564f");
  lines.push("  classDef hook fill:#ceaea0,color:#383431,stroke:#5c564f");
  lines.push("  classDef err fill:#f3ba9e,color:#383431,stroke:#9c5f45");

  if (mermaidMode === "compact") {{
    // High-level chronological route graph: collapses consecutive identical tool calls
    const steps = trace.spans.filter(s => ["skill", "subagent", "tool"].includes(s.kind) || s.status === "error");
    const grouped = [];
    for (const s of steps) {{
      const prev = grouped[grouped.length - 1];
      if (prev && prev.name === s.name && prev.status === s.status) {{
        prev.count += 1;
        prev.duration_ms += (s.duration_ms || 0);
      }} else {{
        grouped.push({{ name: s.name, kind: s.kind, status: s.status, count: 1, duration_ms: s.duration_ms || 0 }});
      }}
    }}
    const capped = grouped.slice(0, 35);
    const rootLbl = `${{trace.harness}} / ${{trace.model}} (${{trace.reasoning_effort}})`.replace(/["`<>]/g, "'");
    lines.push(`  n0["${{rootLbl}}"]`);
    lines.push("  class n0 agent");
    capped.forEach((g, idx) => {{
      const nid = "n" + (idx + 1);
      const mult = g.count > 1 ? ` x${{g.count}}` : "";
      const dur = g.duration_ms ? ` · ${{Math.round(g.duration_ms)}}ms` : "";
      const lbl = (g.name + mult + dur).replace(/["`<>]/g, "'").slice(0, 44);
      lines.push(`  ${{nid}}["${{lbl}}"]`);
      const cls = g.status === "error" ? "err" : (["skill","subagent","tool"].includes(g.kind) ? g.kind : "tool");
      lines.push(`  class ${{nid}} ${{cls}}`);
      lines.push(`  n${{idx}} --> ${{nid}}`);
    }});
    return lines.join("\\n");
  }}

  const spans = trace.spans.slice(0, 50);
  const idMap = new Map();
  spans.forEach((s, i) => idMap.set(s.id, "n" + i));

  for (const s of spans) {{
    const nid = idMap.get(s.id);
    const dur = s.duration_ms ? ` (${{Math.round(s.duration_ms)}}ms)` : "";
    const label = (s.name + dur).replace(/["`<>]/g, "'").slice(0, 44);
    lines.push(`  ${{nid}}["${{label}}"]`);
    const cls = s.status === "error" ? "err" : (["agent","turn","generation","skill","subagent","tool","hook"].includes(s.kind) ? s.kind : "tool");
    lines.push(`  class ${{nid}} ${{cls}}`);
  }}
  for (const s of spans) {{
    if (s.parent && idMap.has(s.parent)) {{
      lines.push(`  ${{idMap.get(s.parent)}} --> ${{idMap.get(s.id)}}`);
    }}
  }}
  return lines.join("\\n");
}}

function applyMermaidZoom(fit) {{
  const svg = document.querySelector("#mermaid-canvas svg");
  if (!svg) return;
  if (fit) {{
    const wrap = document.getElementById("mermaid-canvas");
    const vb = svg.viewBox && svg.viewBox.baseVal ? svg.viewBox.baseVal.width : svg.getBoundingClientRect().width;
    mermaidZoom = vb > 0 ? Math.max(0.35, Math.min(1.2, (wrap.clientWidth - 24) / vb)) : 1.0;
  }}
  svg.style.transform = `scale(${{mermaidZoom}})`;
}}

async function renderMermaid(trace) {{
  const src = buildMermaidSource(trace);
  document.getElementById("mermaid-src").textContent = src;
  const canvas = document.getElementById("mermaid-canvas");
  if (!window.mermaid) {{
    canvas.innerHTML = '<div class="muted">Mermaid script unavailable offline. Expand raw Mermaid source below to copy into any viewer.</div>';
    return;
  }}
  try {{
    const {{ svg }} = await window.mermaid.render("mmd-" + Date.now(), src);
    canvas.innerHTML = svg;
    const svgEl = canvas.querySelector("svg");
    if (svgEl) {{
      svgEl.removeAttribute("style");
      const vb = svgEl.viewBox && svgEl.viewBox.baseVal;
      if (vb && vb.width > 0) {{
        svgEl.setAttribute("width", Math.round(vb.width));
        svgEl.setAttribute("height", Math.round(vb.height));
      }}
    }}
    applyMermaidZoom(false);
  }} catch (err) {{
    canvas.innerHTML = '<div class="muted">Mermaid render note: ' + esc(err.message) + '</div>';
  }}
}}

function renderSpanInspector(span) {{
  const box = document.getElementById("span-inspector");
  box.innerHTML = `
    <h4>Span: ${{esc(span.name)}}</h4>
    <div><b>Kind:</b> ${{esc(span.kind)}} &middot; <b>Status:</b> ${{esc(span.status)}}</div>
    <div><b>Model:</b> ${{esc(span.model || "-")}}</div>
    <div><b>Offset:</b> ${{span.offset_ms}} ms &middot; <b>Duration:</b> ${{span.duration_ms}} ms</div>
    <div><b>Tokens:</b> in=${{span.in_tokens ?? "-"}} / out=${{span.out_tokens ?? "-"}}</div>
    <pre class="json-box">${{esc(JSON.stringify(span.attrs || {{}}, null, 2))}}</pre>
  `;
}}

function loadSavedLabels() {{
  try {{ return JSON.parse(localStorage.getItem("agent_eval_labels") || "{{}}"); }} catch {{ return {{}}; }}
}}

function getSessionLabel(trace) {{
  const local = loadSavedLabels();
  return local[trace.session_id] || trace.annotation || null;
}}

function renderTranscript(trace) {{
  const box = document.getElementById("view-transcript");
  const msgs = trace.messages || [];
  if (!msgs.length) {{
    box.innerHTML = '<div class="muted">No user/assistant messages recorded for this session.</div>';
    return;
  }}
  box.innerHTML = msgs.map(m => `
    <div class="msg-card msg-${{esc(m.role)}}">
      <div class="msg-role">${{esc(m.role)}} ${{m.ts ? "&middot; " + esc(m.ts) : ""}}</div>
      <pre class="msg-body">${{esc(m.content)}}</pre>
    </div>
  `).join("");
}}

function populateLabelForm(trace) {{
  const lbl = getSessionLabel(trace) || {{}};
  document.getElementById("lbl-verdict").value = lbl.verdict || "pass";
  document.getElementById("lbl-bug").value = lbl.bug_type || "none";
  document.getElementById("lbl-failure").value = lbl.failure_mode || (trace.failure_patterns || []).join(", ");
  document.getElementById("lbl-thinking").value = lbl.thinking_pattern || (trace.thinking_patterns || []).join(", ");
  document.getElementById("lbl-split").value = lbl.judge_split || "dev";
  document.getElementById("lbl-notes").value = lbl.notes || "";
  document.getElementById("lbl-status").textContent = lbl.updated_at ? "Saved " + lbl.updated_at : "Not labeled yet";
}}

function renderRouteAudit(trace) {{
  const box = document.getElementById("route-audit");
  const r = trace.route;
  const fChips = (trace.failure_patterns || []).map(p => `<span class="chip chip-fail">${{esc(p)}}</span>`).join("");
  const tChips = (trace.thinking_patterns || []).map(p => `<span class="chip">${{esc(p)}}</span>`).join("");
  const routeHtml = r ? `
    <div><b>Route:</b> ${{esc(r.route_name)}} &middot; <span class="badge ${{badgeClass(r.verdict)}}">${{esc(r.verdict.toUpperCase())}}</span></div>
    <div style="margin-top:4px;"><b>Observed:</b> <code>${{esc((r.observed_route || []).join(" -> ") || "none")}}</code></div>
    <div style="margin-top:4px;"><b>Route findings:</b> ${{([...(r.violations || []), ...(r.missing_steps || []).map(m => "Missing: " + m)].join("; ")) || "Compliant"}}</div>
  ` : '<div class="muted">No route spec attached.</div>';
  box.innerHTML = `
    <h4>Session route &amp; patterns</h4>
    ${{routeHtml}}
    <div style="margin-top:6px;"><b>Auto patterns:</b> ${{fChips}} ${{tChips}} ${{(fChips || tChips) ? "" : '<span class="muted">none</span>'}}</div>
  `;
}}

function selectTrace(trace) {{
  activeTrace = trace;
  document.getElementById("active-trace-title").textContent =
    `${{trace.harness}} · ${{trace.model}} · effort:${{trace.reasoning_effort}} · ${{trace.session_id.slice(0, 12)}} · ${{trace.span_count}} spans`;

  renderRouteAudit(trace);
  populateLabelForm(trace);
  renderTranscript(trace);

  const wf = document.getElementById("view-waterfall");
  const ordered = buildTreeOrder(trace.spans);
  const total = Math.max(trace.total_ms || 1, 1);
  wf.innerHTML = "";
  for (const item of ordered) {{
    const s = item.span;
    const leftPct = Math.min(98, (s.offset_ms / total) * 100);
    const widthPct = Math.max(1.5, Math.min(100 - leftPct, ((s.duration_ms || 1) / total) * 100));
    const row = document.createElement("div");
    row.className = "wf-row";
    const errCls = s.status === "error" ? "status-error" : "";
    row.innerHTML = `
      <div class="wf-label" style="padding-left:${{item.depth * 14}}px" title="${{esc(s.name)}}">${{esc(s.name)}}</div>
      <div class="wf-track"><div class="wf-bar kind-${{esc(s.kind)}} ${{errCls}}" style="left:${{leftPct}}%;width:${{widthPct}}%"></div></div>
      <div class="wf-dur">${{Math.round(s.duration_ms || 0)}} ms</div>
    `;
    row.addEventListener("click", () => {{
      wf.querySelectorAll(".wf-row.selected").forEach(el => el.classList.remove("selected"));
      row.classList.add("selected");
      renderSpanInspector(s);
    }});
    wf.appendChild(row);
  }}
  if (ordered.length) renderSpanInspector(ordered[0].span);
  if (activeView === "mermaid") renderMermaid(trace);
}}

function getSlice() {{
  return {{
    harness: document.getElementById("slice-harness").value,
    model: document.getElementById("slice-model").value,
    effort: document.getElementById("slice-effort").value,
  }};
}}

function matchesSlice(item, sl) {{
  if (sl.harness && item.harness !== sl.harness) return false;
  if (sl.model && (item.model || "-") !== sl.model) return false;
  if (sl.effort && (item.reasoning_effort || "-") !== sl.effort) return false;
  return true;
}}

function renderTraceList() {{
  const bounds = getTimeBounds();
  const sl = getSlice();
  const q = document.getElementById("filter-search").value.toLowerCase().trim();
  const mode = document.getElementById("filter-mode").value;
  const patFilter = document.getElementById("filter-pattern").value;
  const filtered = TELEMETRY.traces.filter(t => {{
    if (!inTimeRange(t.started_at, bounds)) return false;
    if (!matchesSlice(t, sl)) return false;
    if (mode === "skills" && !t.skills.length) return false;
    if (mode === "errors" && !t.errors) return false;
    if (mode === "labeled" && !getSessionLabel(t)) return false;
    if (mode === "compliant" && (!t.route || t.route.verdict !== "compliant")) return false;
    if (mode === "deviated" && (!t.route || !["deviated", "partial"].includes(t.route.verdict))) return false;
    if (patFilter && !(t.failure_patterns || []).includes(patFilter) && !(t.thinking_patterns || []).includes(patFilter)) return false;
    if (q) {{
      const hay = `${{t.session_id}} ${{t.harness}} ${{t.model}} ${{t.reasoning_effort}} ${{t.skills.join(" ")}} ${{(t.failure_patterns||[]).join(" ")}} ${{(t.thinking_patterns||[]).join(" ")}}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }}
    return true;
  }});

  document.getElementById("trace-count").textContent = filtered.length + " shown";
  const list = document.getElementById("trace-list");
  list.innerHTML = "";
  for (const t of filtered) {{
    const div = document.createElement("div");
    div.className = "trace-item" + (activeTrace && activeTrace.session_id === t.session_id ? " active" : "");
    const vBadge = t.route ? `<span class="badge ${{badgeClass(t.route.verdict)}}">${{esc(t.route.verdict)}}</span> ` : "";
    const lbl = getSessionLabel(t);
    const lblBadge = lbl ? `<span class="badge badge-pass">LABELED:${{esc(lbl.verdict)}}</span> ` : "";
    const skillChips = t.skills.slice(0, 2).map(sk => `<span class="chip">${{esc(sk)}}</span>`).join("");
    const failChips = (t.failure_patterns || []).slice(0, 2).map(fp => `<span class="chip chip-fail">${{esc(fp)}}</span>`).join("");
    div.innerHTML = `
      <div>${{vBadge}}${{lblBadge}}<b>${{esc(t.session_id.slice(0, 12))}}</b> &middot; ${{esc(t.harness)}}</div>
      <div class="meta">${{esc(t.model)}} &middot; effort:${{esc(t.reasoning_effort)}} &middot; ${{t.span_count}} spans &middot; ${{t.errors}} err</div>
      <div>${{skillChips}}${{failChips}}</div>
    `;
    div.addEventListener("click", () => {{
      list.querySelectorAll(".trace-item.active").forEach(el => el.classList.remove("active"));
      div.classList.add("active");
      selectTrace(t);
    }});
    list.appendChild(div);
  }}
  if (filtered.length && (!activeTrace || !filtered.some(x => x.session_id === activeTrace.session_id))) {{
    selectTrace(filtered[0]);
    if (list.firstChild) list.firstChild.classList.add("active");
  }}
}}

function getTimeBounds() {{
  const mode = (document.getElementById("time-range") || {{}}).value || "all";
  if (mode === "all") return {{ start: null, end: null }};
  const now = Date.now();
  if (mode === "24h") return {{ start: now - 24 * 3600 * 1000, end: null }};
  if (mode === "7d") return {{ start: now - 7 * 24 * 3600 * 1000, end: null }};
  if (mode === "30d") return {{ start: now - 30 * 24 * 3600 * 1000, end: null }};
  const f = (document.getElementById("time-from") || {{}}).value;
  const t = (document.getElementById("time-to") || {{}}).value;
  return {{
    start: f ? Date.parse(f + "T00:00:00Z") : null,
    end: t ? Date.parse(t + "T23:59:59Z") : null,
  }};
}}

function inTimeRange(tsStr, bounds) {{
  if (!bounds.start && !bounds.end) return true;
  if (!tsStr) return false;
  const ms = Date.parse(tsStr);
  if (Number.isNaN(ms)) return false;
  if (bounds.start && ms < bounds.start) return false;
  if (bounds.end && ms > bounds.end) return false;
  return true;
}}

function renderKpis() {{
  const bounds = getTimeBounds();
  const sl = getSlice();
  const allSess = TELEMETRY.session_index || [];
  const filtered = allSess.filter(s => inTimeRange(s.started_at, bounds) && matchesSlice(s, sl));
  const sessions = filtered.length;
  const spans = filtered.reduce((acc, s) => acc + (s.spans || 0), 0);
  const tools = filtered.reduce((acc, s) => acc + (s.tool_calls || 0), 0);
  const withSkill = filtered.filter(s => s.has_skill).length;
  const trigRate = sessions ? ((withSkill / sessions) * 100).toFixed(1) : "0.0";
  const rTrig = filtered.filter(s => s.route_verdict && s.route_verdict !== "untriggered").length;
  const rComp = filtered.filter(s => s.route_verdict === "compliant").length;
  const rRate = rTrig ? ((rComp / rTrig) * 100).toFixed(1) : "0.0";
  const labeled = filtered.filter(s => s.labeled).length;

  document.getElementById("kpi-sessions").textContent = sessions;
  document.getElementById("kpi-spans").textContent = spans;
  document.getElementById("kpi-tools").textContent = tools;
  document.getElementById("kpi-skill-rate").textContent = `${{trigRate}}%`;
  document.getElementById("kpi-route").textContent = `${{rComp}}/${{rTrig}} (${{rRate}}%)`;
  document.getElementById("kpi-labeled").textContent = labeled;
  document.getElementById("time-summary").textContent = `${{sessions}} / ${{allSess.length}} sessions in period`;
}}

function renderPlotlyCharts() {{
  const bounds = getTimeBounds();
  const sl = getSlice();
  const tsBySession = Object.fromEntries((TELEMETRY.session_index || []).map(s => [s.session_id, s.started_at]));
  const patSessions = ((TELEMETRY.patterns && TELEMETRY.patterns.sessions) || []).filter(s => matchesSlice(s, sl) && inTimeRange(tsBySession[s.session_id], bounds));
  const routeSessions = (TELEMETRY.routes || []).filter(r => matchesSlice(r, sl) && inTimeRange(tsBySession[r.session_id], bounds));
  document.getElementById("slice-summary").textContent = `${{patSessions.length}} sessions in slice`;

  if (!window.Plotly) {{
    ["chart-patterns", "chart-routes", "chart-skills", "chart-tools"].forEach(id => {{
      document.getElementById(id).innerHTML = '<div class="muted" style="padding:12px;">Chart library unavailable offline.</div>';
    }});
    return;
  }}
  const cfg = {{ displayModeBar: true, displaylogo: false, responsive: true, scrollZoom: true, modeBarButtonsToRemove: ["lasso2d", "select2d"] }};
  const barLine = {{ color: "#383431", width: 1 }};
  const baseLayout = {{ margin: {{ t: 44, r: 16, b: 48, l: 52 }}, paper_bgcolor: "#fffdfa", plot_bgcolor: "#fbf9f6", dragmode: "pan", font: {{ family: "Arial, sans-serif", size: 11.5, color: "#383431" }}, xaxis: {{ automargin: true }}, yaxis: {{ automargin: true }} }};

  const fMap = {{}}, tMap = {{}};
  for (const s of patSessions) {{
    for (const p of (s.failure_patterns || [])) fMap[p] = (fMap[p] || 0) + 1;
    for (const p of (s.thinking_patterns || [])) tMap[p] = (tMap[p] || 0) + 1;
  }}
  const allPats = [
    ...Object.entries(fMap).map(([name, count]) => ({{ name, count, color: "#f3ba9e" }})),
    ...Object.entries(tMap).map(([name, count]) => ({{ name, count, color: "#baa8b2" }})),
  ].sort((a, b) => a.count - b.count);
  if (allPats.length) {{
    Plotly.newPlot("chart-patterns", [{{
      type: "bar", orientation: "h",
      y: allPats.map(p => p.name),
      x: allPats.map(p => p.count),
      marker: {{ color: allPats.map(p => p.color), line: barLine }}
    }}], {{ ...baseLayout, margin: {{ t: 14, r: 16, b: 36, l: 165 }} }}, cfg);
  }} else {{
    document.getElementById("chart-patterns").innerHTML = '<div class="muted" style="padding:12px;">No failure or thinking patterns in this slice.</div>';
  }}

  const shortModelLabel = (model, effort) => {{
    let m = (model || "-").split("/").pop();
    m = m.replace(/-\\d{{8}}$/, "").replace(/[-_](Q\\d+[_A-Z0-9]*|GGUF|FP\\d+|BF16)$/i, "");
    if (m.length > 22) m = m.slice(0, 21) + "…";
    return effort && effort !== "-" ? `${{m}} · ${{effort}}` : m;
  }};
  const byBucket = {{}};
  for (const r of routeSessions) {{
    const fullKey = `${{r.model || "-"}} (${{r.reasoning_effort || "-"}})`;
    if (!byBucket[fullKey]) byBucket[fullKey] = {{ label: shortModelLabel(r.model, r.reasoning_effort), compliant: 0, partial: 0, deviated: 0, untriggered: 0 }};
    byBucket[fullKey][r.verdict] = (byBucket[fullKey][r.verdict] || 0) + 1;
  }}
  const bKeys = Object.keys(byBucket);
  if (bKeys.length) {{
    const verdicts = [
      ["compliant", "#bce0cc"],
      ["partial", "#e6d6ac"],
      ["deviated", "#f3ba9e"],
      ["untriggered", "#b0b6be"],
    ];
    Plotly.newPlot("chart-routes", verdicts.map(([v, color]) => ({{
      type: "bar",
      name: v,
      x: bKeys.map(k => byBucket[k].label),
      y: bKeys.map(k => byBucket[k][v] || 0),
      customdata: bKeys,
      hovertemplate: "<b>%{{customdata}}</b><br>" + v + ": %{{y}}<extra></extra>",
      marker: {{ color, line: barLine }}
    }})), {{ ...baseLayout, barmode: "stack", margin: {{ t: 48, r: 16, b: 80, l: 56 }}, xaxis: {{ tickangle: -30, automargin: true }}, yaxis: {{ title: {{ text: "Sessions" }}, rangemode: "tozero", tickformat: "d", automargin: true }}, legend: {{ orientation: "h", x: 0, y: 1.12 }} }}, cfg);
  }} else {{
    document.getElementById("chart-routes").innerHTML = '<div class="muted" style="padding:12px;">No route records in this slice.</div>';
  }}

  const skillMap = {{}};
  for (const s of (TELEMETRY.daily_skills || TELEMETRY.skills || [])) {{
    if (sl.harness && s.harness !== sl.harness) continue;
    if (s.day && !inTimeRange(s.day + "T12:00:00Z", bounds)) continue;
    skillMap[s.skill_name] = (skillMap[s.skill_name] || 0) + (s.calls || 0);
  }}
  const topSkills = Object.entries(skillMap)
    .map(([skill_name, calls]) => ({{ skill_name, calls }}))
    .sort((a, b) => b.calls - a.calls)
    .slice(0, 12)
    .reverse();
  if (topSkills.length) {{
    Plotly.newPlot("chart-skills", [{{
      type: "bar", orientation: "h",
      y: topSkills.map(s => s.skill_name),
      x: topSkills.map(s => s.calls),
      text: topSkills.map(s => s.calls),
      textposition: "outside",
      cliponaxis: false,
      marker: {{ color: "#baa8b2", line: barLine }}
    }}], {{ ...baseLayout, margin: {{ t: 44, r: 32, b: 36, l: 130 }}, xaxis: {{ nticks: 10, rangemode: "tozero", tickformat: "d", automargin: true }} }}, cfg);
  }} else {{
    document.getElementById("chart-skills").innerHTML = '<div class="muted" style="padding:12px;">No skill invocations in this period.</div>';
  }}

  const toolMap = {{}};
  for (const t of (TELEMETRY.daily_tools || TELEMETRY.tools || [])) {{
    if (sl.harness && t.harness !== sl.harness) continue;
    if (t.day && !inTimeRange(t.day + "T12:00:00Z", bounds)) continue;
    const k = t.tool_name;
    if (!toolMap[k]) toolMap[k] = {{ tool_name: k, calls: 0, failures: 0 }};
    toolMap[k].calls += (t.calls || 0);
    toolMap[k].failures += (t.failures || 0);
  }}
  const topTools = Object.values(toolMap).sort((a, b) => b.calls - a.calls).slice(0, 12);
  if (topTools.length) {{
    Plotly.newPlot("chart-tools", [
      {{ type: "bar", name: "Calls", x: topTools.map(t => t.tool_name), y: topTools.map(t => t.calls), marker: {{ color: "#a8b6ac", line: barLine }} }},
      {{ type: "bar", name: "Failures", x: topTools.map(t => t.tool_name), y: topTools.map(t => t.failures || 0), marker: {{ color: "#f3ba9e", line: barLine }} }}
    ], {{ ...baseLayout, barmode: "group", margin: {{ t: 48, r: 16, b: 64, l: 56 }}, xaxis: {{ tickangle: -30, automargin: true }}, yaxis: {{ title: {{ text: "Count" }}, rangemode: "tozero", automargin: true }}, legend: {{ orientation: "h", x: 0, y: 1.12 }} }}, cfg);
  }} else {{
    document.getElementById("chart-tools").innerHTML = '<div class="muted" style="padding:12px;">No tool calls recorded in this slice.</div>';
  }}
}}

function switchTab(name) {{
  activeView = name;
  ["waterfall", "mermaid", "transcript"].forEach(t => {{
    document.getElementById("tab-" + t).classList.toggle("active", t === name);
    document.getElementById("view-" + t).style.display = t === name ? "" : "none";
  }});
  if (name === "mermaid" && activeTrace) renderMermaid(activeTrace);
}}

window.addEventListener("DOMContentLoaded", () => {{
  if (window.mermaid) {{
    window.mermaid.initialize({{ startOnLoad: false, theme: "neutral", securityLevel: "strict" }});
  }}
  const patSelect = document.getElementById("filter-pattern");
  const patNames = new Set();
  ((TELEMETRY.patterns && TELEMETRY.patterns.failure_counts) || []).forEach(p => patNames.add(p.pattern));
  ((TELEMETRY.patterns && TELEMETRY.patterns.thinking_counts) || []).forEach(p => patNames.add(p.pattern));
  for (const p of patNames) {{
    const opt = document.createElement("option");
    opt.value = p;
    opt.textContent = "Pattern: " + p;
    patSelect.appendChild(opt);
  }}

  // Populate global Harness / Model / Reasoning effort slice filters
  const hSet = new Set(), mSet = new Set(), eSet = new Set();
  const allSliceSrc = [...((TELEMETRY.patterns && TELEMETRY.patterns.sessions) || []), ...(TELEMETRY.traces || [])];
  for (const s of allSliceSrc) {{
    if (s.harness) hSet.add(s.harness);
    mSet.add(s.model || "-");
    eSet.add(s.reasoning_effort || "-");
  }}
  const fillSel = (id, vals) => {{
    const el = document.getElementById(id);
    for (const v of [...vals].sort()) {{
      const o = document.createElement("option");
      o.value = v; o.textContent = v;
      el.appendChild(o);
    }}
  }};
  fillSel("slice-harness", hSet);
  fillSel("slice-model", mSet);
  fillSel("slice-effort", eSet);

  const onSliceChange = () => {{ renderKpis(); renderPlotlyCharts(); renderTraceList(); }};
  document.getElementById("time-range").addEventListener("change", () => {{
    const isCustom = document.getElementById("time-range").value === "custom";
    document.getElementById("custom-dates").style.display = isCustom ? "flex" : "none";
    onSliceChange();
  }});
  document.getElementById("time-from").addEventListener("change", onSliceChange);
  document.getElementById("time-to").addEventListener("change", onSliceChange);
  document.getElementById("slice-harness").addEventListener("change", onSliceChange);
  document.getElementById("slice-model").addEventListener("change", onSliceChange);
  document.getElementById("slice-effort").addEventListener("change", onSliceChange);
  document.getElementById("slice-reset").addEventListener("click", () => {{
    document.getElementById("time-range").value = "all";
    document.getElementById("custom-dates").style.display = "none";
    document.getElementById("slice-harness").value = "";
    document.getElementById("slice-model").value = "";
    document.getElementById("slice-effort").value = "";
    onSliceChange();
  }});
  renderKpis();

  document.getElementById("filter-search").addEventListener("input", renderTraceList);
  document.getElementById("filter-mode").addEventListener("change", renderTraceList);
  patSelect.addEventListener("change", renderTraceList);
  document.getElementById("tab-waterfall").addEventListener("click", () => switchTab("waterfall"));
  document.getElementById("tab-mermaid").addEventListener("click", () => switchTab("mermaid"));
  document.getElementById("tab-transcript").addEventListener("click", () => switchTab("transcript"));
  document.getElementById("mmd-mode-compact").addEventListener("click", () => {{
    mermaidMode = "compact";
    document.getElementById("mmd-mode-compact").classList.add("active");
    document.getElementById("mmd-mode-full").classList.remove("active");
    if (activeTrace) renderMermaid(activeTrace);
  }});
  document.getElementById("mmd-mode-full").addEventListener("click", () => {{
    mermaidMode = "full";
    document.getElementById("mmd-mode-full").classList.add("active");
    document.getElementById("mmd-mode-compact").classList.remove("active");
    if (activeTrace) renderMermaid(activeTrace);
  }});
  document.getElementById("mmd-zoom-in").addEventListener("click", () => {{ mermaidZoom = Math.min(2.5, mermaidZoom + 0.2); applyMermaidZoom(false); }});
  document.getElementById("mmd-zoom-out").addEventListener("click", () => {{ mermaidZoom = Math.max(0.3, mermaidZoom - 0.2); applyMermaidZoom(false); }});
  document.getElementById("mmd-zoom-reset").addEventListener("click", () => {{ mermaidZoom = 1.0; applyMermaidZoom(false); }});
  document.getElementById("mmd-zoom-fit").addEventListener("click", () => applyMermaidZoom(true));

  document.getElementById("btn-save-label").addEventListener("click", () => {{
    if (!activeTrace) return;
    const store = loadSavedLabels();
    store[activeTrace.session_id] = {{
      session_id: activeTrace.session_id,
      verdict: document.getElementById("lbl-verdict").value,
      bug_type: document.getElementById("lbl-bug").value,
      failure_mode: document.getElementById("lbl-failure").value.trim() || null,
      thinking_pattern: document.getElementById("lbl-thinking").value.trim() || null,
      judge_split: document.getElementById("lbl-split").value,
      notes: document.getElementById("lbl-notes").value.trim() || null,
      updated_at: new Date().toISOString(),
    }};
    localStorage.setItem("agent_eval_labels", JSON.stringify(store));
    document.getElementById("lbl-status").textContent = "Saved locally. Click Export labels.jsonl to sync into SQLite.";
    renderTraceList();
  }});

  document.getElementById("btn-export-labels").addEventListener("click", () => {{
    const store = loadSavedLabels();
    for (const t of TELEMETRY.traces) {{
      if (t.annotation && !store[t.session_id]) store[t.session_id] = t.annotation;
    }}
    const lines = Object.values(store).map(r => JSON.stringify(r)).join("\\n") + "\\n";
    const blob = new Blob([lines], {{ type: "application/x-ndjson" }});
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "labels.jsonl";
    a.click();
  }});

  renderTraceList();
  renderPlotlyCharts();
}});
</script>
</body>
</html>
"""
    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(html_text, encoding="utf-8")
    return dest
