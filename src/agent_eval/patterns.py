"""Automatic failure/thinking pattern grouping, manual label import, and LLM-judge dataset export."""

from __future__ import annotations

import collections
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agent_eval.db import upsert_annotation
from agent_eval.routes import compress_route
from agent_eval.sanitize import load_sanitize_rules, sanitize_text

EDIT_TOOLS = {"edit", "create", "write", "apply_patch"}
VERIFY_TOOLS = {"bash", "shell", "powershell"}
READ_TOOLS = {"view", "read", "grep", "glob", "ls", "find"}
REFUSAL_RE = re.compile(
    r"\b(i cannot fulfill|against my policy|as an ai|cannot assist with that|unable to comply)\b",
    re.IGNORECASE,
)


def detect_session_patterns(
    conn: sqlite3.Connection,
    session_id: str,
) -> dict[str, Any]:
    """Identify candidate failure patterns and agent thinking/behaviour patterns for one session."""
    tools = [
        dict(r)
        for r in conn.execute(
            """
            SELECT tool_name, skill_name, subagent_name, success, error
            FROM tool_calls
            WHERE session_id = ?
            ORDER BY COALESCE(timestamp, '') ASC, rowid ASC
            """,
            (session_id,),
        ).fetchall()
    ]
    messages = [
        dict(r)
        for r in conn.execute(
            """
            SELECT role, content
            FROM trace_messages
            WHERE session_id = ?
            ORDER BY seq ASC
            """,
            (session_id,),
        ).fetchall()
    ]

    failure_patterns: list[str] = []
    thinking_patterns: list[str] = []

    # 1. Consecutive tool retry loop (same tool failing >=2 times in a row)
    streak = 0
    prev_tool = None
    for t in tools:
        if t["success"] == 0 and t["tool_name"] == prev_tool:
            streak += 1
        elif t["success"] == 0:
            streak = 1
            prev_tool = t["tool_name"]
        else:
            streak = 0
            prev_tool = None
        if streak >= 2 and "tool_retry_loop" not in failure_patterns:
            failure_patterns.append("tool_retry_loop")

    # 2. High tool error rate
    total_t = len(tools)
    failed_t = sum(1 for t in tools if t["success"] == 0)
    if total_t >= 5 and (failed_t / total_t) >= 0.25:
        failure_patterns.append("high_tool_failure_rate")

    # 3. Edit without subsequent shell verification / bypassed skill before edit
    edit_indices = [i for i, t in enumerate(tools) if str(t["tool_name"]).lower() in EDIT_TOOLS]
    if edit_indices:
        last_edit = edit_indices[-1]
        verified_after = any(str(t["tool_name"]).lower() in VERIFY_TOOLS for t in tools[last_edit + 1 :])
        if not verified_after:
            failure_patterns.append("unverified_edit")
        first_edit = edit_indices[0]
        skill_before = any(t.get("skill_name") for t in tools[:first_edit])
        if not skill_before:
            thinking_patterns.append("bypassed_prescribed_skill")
        else:
            thinking_patterns.append("skill_guided_edit")
        if first_edit <= 1:
            thinking_patterns.append("premature_edit")

    # 4. Read-heavy exploration without action
    read_count = sum(1 for t in tools if str(t["tool_name"]).lower() in READ_TOOLS)
    if read_count >= 12 and not edit_indices:
        thinking_patterns.append("heavy_exploration_only")

    # 5. Policy refusal / hedging language in assistant output
    if any(m["role"] == "assistant" and REFUSAL_RE.search(m["content"]) for m in messages):
        failure_patterns.append("policy_refusal_language")

    # 6. Subagent delegation pattern
    if any(t.get("subagent_name") for t in tools):
        thinking_patterns.append("subagent_delegation")

    return {
        "session_id": session_id,
        "failure_patterns": failure_patterns,
        "thinking_patterns": thinking_patterns,
        "tool_count": total_t,
        "failed_tools": failed_t,
        "observed_route": compress_route(tools, max_items=14),
    }


def group_patterns(conn: sqlite3.Connection, *, limit: int = 120) -> dict[str, Any]:
    """Group candidate failure and thinking patterns across recent sessions."""
    sessions = conn.execute(
        """
        SELECT session_id, harness, model, reasoning_effort
        FROM sessions
        ORDER BY COALESCE(started_at, ended_at, '') DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()

    fail_counts: collections.Counter[str] = collections.Counter()
    think_counts: collections.Counter[str] = collections.Counter()
    by_session: dict[str, dict[str, Any]] = {}

    for s in sessions:
        det = detect_session_patterns(conn, s["session_id"])
        det["harness"] = s["harness"]
        det["model"] = s["model"] or "-"
        det["reasoning_effort"] = s["reasoning_effort"] or "-"
        by_session[s["session_id"]] = det
        for fp in det["failure_patterns"]:
            fail_counts[fp] += 1
        for tp in det["thinking_patterns"]:
            think_counts[tp] += 1

    return {
        "sessions_scanned": len(sessions),
        "failure_counts": [{"pattern": k, "sessions": v} for k, v in fail_counts.most_common()],
        "thinking_counts": [{"pattern": k, "sessions": v} for k, v in think_counts.most_common()],
        "by_session": by_session,
    }


def import_labels_jsonl(conn: sqlite3.Connection, jsonl_path: Path | str) -> int:
    """Import human labels (exported from the dashboard or edited manually) into SQLite."""
    path = Path(jsonl_path)
    if not path.exists():
        return 0
    count = 0
    now_iso = datetime.now(timezone.utc).isoformat()
    with path.open("r", encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line:
                continue
            rec = json.loads(line)
            if not rec.get("session_id") or not rec.get("verdict"):
                continue
            upsert_annotation(
                conn,
                {
                    "session_id": str(rec["session_id"]),
                    "verdict": str(rec["verdict"]),
                    "failure_mode": rec.get("failure_mode"),
                    "thinking_pattern": rec.get("thinking_pattern"),
                    "bug_type": rec.get("bug_type"),
                    "notes": rec.get("notes"),
                    "judge_split": rec.get("judge_split") or "dev",
                    "updated_at": rec.get("updated_at") or now_iso,
                },
            )
            count += 1
    conn.commit()
    return count


def export_judge_dataset_jsonl(
    conn: sqlite3.Connection,
    out_path: Path | str,
    *,
    split: str | None = None,
    sanitize: bool = True,
) -> int:
    """Export human-labeled sessions as a golden JSONL dataset for calibrating LLM judges."""
    san_rules = load_sanitize_rules() if sanitize else None
    sql = """
        SELECT a.session_id, a.verdict, a.failure_mode, a.thinking_pattern,
               a.bug_type, a.notes, a.judge_split, a.updated_at,
               s.harness, s.model, s.reasoning_effort
        FROM session_annotations a
        LEFT JOIN sessions s ON s.session_id = a.session_id
    """
    params: list[Any] = []
    if split:
        sql += " WHERE a.judge_split = ?"
        params.append(split)
    sql += " ORDER BY a.updated_at DESC"

    rows = conn.execute(sql, params).fetchall()
    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with dest.open("w", encoding="utf-8") as fh:
        for r in rows:
            sid = r["session_id"]
            msgs = []
            for m in conn.execute(
                "SELECT role, content FROM trace_messages WHERE session_id = ? ORDER BY seq ASC LIMIT 30",
                (sid,),
            ).fetchall():
                txt = m["content"]
                if san_rules is not None:
                    txt, _ = sanitize_text(txt, san_rules)
                msgs.append({"role": m["role"], "content": txt})
            tools = [
                dict(t)
                for t in conn.execute(
                    "SELECT tool_name, skill_name, subagent_name, success FROM tool_calls WHERE session_id = ? ORDER BY COALESCE(timestamp, '') ASC, rowid ASC",
                    (sid,),
                ).fetchall()
            ]
            record = {
                "session_id": sid,
                "harness": r["harness"],
                "model": r["model"],
                "reasoning_effort": r["reasoning_effort"],
                "split": r["judge_split"],
                "human_label": {
                    "verdict": r["verdict"],
                    "failure_mode": r["failure_mode"],
                    "thinking_pattern": r["thinking_pattern"],
                    "bug_type": r["bug_type"],
                    "notes": r["notes"],
                },
                "observed_route": compress_route(tools, max_items=20),
                "transcript": msgs,
            }
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
            count += 1
    return count


def export_triage_markdown(conn: sqlite3.Connection, out_path: Path | str, *, limit: int = 120) -> Path:
    """Write a concise Markdown bug-triage report grouping auto-detected patterns and human annotations."""
    grouped = group_patterns(conn, limit=limit)
    anns = [
        dict(r)
        for r in conn.execute(
            """
            SELECT session_id, verdict, failure_mode, thinking_pattern, bug_type, notes
            FROM session_annotations
            ORDER BY updated_at DESC
            """
        ).fetchall()
    ]
    lines = [
        "# Agent Eval Bug Triage Report",
        "",
        f"Scanned **{grouped['sessions_scanned']}** recent sessions.",
        "",
        "## Auto-detected failure patterns",
        "",
    ]
    if grouped["failure_counts"]:
        for item in grouped["failure_counts"]:
            lines.append(f"- `{item['pattern']}`: {item['sessions']} sessions")
    else:
        lines.append("- None detected.")

    lines += ["", "## Auto-detected thinking and workflow patterns", ""]
    if grouped["thinking_counts"]:
        for item in grouped["thinking_counts"]:
            lines.append(f"- `{item['pattern']}`: {item['sessions']} sessions")
    else:
        lines.append("- None detected.")

    lines += ["", "## Human-labeled cases for prompt/harness fixes and LLM judges", ""]
    if anns:
        for a in anns:
            lines.append(
                f"- `{a['session_id'][:12]}` | **{a['verdict']}** | bug=`{a['bug_type'] or 'none'}` "
                f"| failure=`{a['failure_mode'] or '-'}` | thinking=`{a['thinking_pattern'] or '-'}` "
                f"— {a['notes'] or 'No notes'}"
            )
    else:
        lines.append("- No manual labels recorded yet.")

    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return dest
