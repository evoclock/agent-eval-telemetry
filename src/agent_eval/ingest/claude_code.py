"""Ingest Claude Code transcripts (~/.claude/projects/**/*.jsonl), OTLP logs, and hook logs."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from agent_eval.db import upsert_session, upsert_span, upsert_tool_call, upsert_trace_message
from agent_eval.ingest.copilot_otel import (
    _classify_span_kind,
    _int_or_none,
    _iso_to_ns,
    _truncate_dict,
    ingest_otel_jsonl,
)


def ingest_claude_otel(conn: sqlite3.Connection, jsonl_path: Path | str) -> dict[str, int]:
    """Ingest OTLP JSONL traces captured from Claude Code via the local OTLP sink."""
    return ingest_otel_jsonl(conn, jsonl_path, harness="claude-code")


def ingest_claude_transcripts(
    conn: sqlite3.Connection,
    projects_dir: Path | str,
) -> dict[str, int]:
    """Ingest Claude Code JSONL transcripts under ~/.claude/projects/ into sessions, spans, and tool_calls."""
    root = Path(projects_dir)
    if not root.exists():
        return {"sessions": 0, "spans": 0, "tool_calls": 0}

    sessions_seen: set[str] = set()
    spans_count = 0
    tools_count = 0

    for jf in sorted(root.rglob("*.jsonl")):
        session_id = jf.stem
        sessions_seen.add(session_id)
        pending: dict[str, dict[str, Any]] = {}
        sess_bounds: dict[str, dict[str, Any]] = {}

        with jf.open("r", encoding="utf-8", errors="replace") as fh:
            for line_no, raw in enumerate(fh, 1):
                line = raw.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(rec, dict):
                    continue

                sid = str(rec.get("sessionId") or session_id)
                sessions_seen.add(sid)
                ts = rec.get("timestamp")
                ts_ns = _iso_to_ns(ts)
                cwd = rec.get("cwd")
                msg = rec.get("message") or {}
                model = msg.get("model") if isinstance(msg, dict) else None
                role = msg.get("role") if isinstance(msg, dict) else None
                reasoning = rec.get("reasoningEffort") or rec.get("reasoning_effort") or rec.get("effort")
                if not reasoning and isinstance(msg, dict):
                    reasoning = msg.get("reasoning_effort") or msg.get("thinking_budget")

                b = sess_bounds.setdefault(
                    sid,
                    {
                        "start_ns": None,
                        "end_ns": None,
                        "started_at": None,
                        "ended_at": None,
                        "model": None,
                        "cwd": None,
                        "root_span_id": f"sess:{sid}",
                        "last_gen_span_id": None,
                    },
                )
                if model:
                    b["model"] = str(model)
                if cwd:
                    b["cwd"] = str(cwd)
                if ts_ns is not None:
                    if b["start_ns"] is None or ts_ns < b["start_ns"]:
                        b["start_ns"] = ts_ns
                        b["started_at"] = ts
                    if b["end_ns"] is None or ts_ns > b["end_ns"]:
                        b["end_ns"] = ts_ns
                        b["ended_at"] = ts

                upsert_session(
                    conn,
                    session_id=sid,
                    harness="claude-code",
                    model=str(model) if model else None,
                    reasoning_effort=str(reasoning) if reasoning else None,
                    cwd=str(cwd) if cwd else None,
                    started_at=ts,
                    ended_at=ts,
                    source_path=str(jf),
                )

                if role == "assistant" and isinstance(msg, dict):
                    usage = msg.get("usage") or {}
                    gen_id = f"{sid}:gen:{msg.get('id') or line_no}"
                    upsert_span(
                        conn,
                        {
                            "span_id": gen_id,
                            "trace_id": sid,
                            "parent_span_id": b["root_span_id"],
                            "session_id": sid,
                            "harness": "claude-code",
                            "name": f"chat {model or 'claude'}",
                            "kind": "generation",
                            "model": str(model) if model else None,
                            "status": "ok",
                            "start_ns": ts_ns,
                            "end_ns": ts_ns,
                            "duration_ms": None,
                            "input_tokens": _int_or_none(usage.get("input_tokens")) if isinstance(usage, dict) else None,
                            "output_tokens": _int_or_none(usage.get("output_tokens")) if isinstance(usage, dict) else None,
                            "attributes": {"source": "claude-transcript"},
                        },
                    )
                    b["last_gen_span_id"] = gen_id
                    spans_count += 1

                content = msg.get("content") if isinstance(msg, dict) else None
                if isinstance(content, str) and content.strip() and role in ("user", "assistant"):
                    upsert_trace_message(
                        conn,
                        {
                            "msg_id": f"{sid}:m:{line_no}",
                            "session_id": sid,
                            "harness": "claude-code",
                            "seq": line_no,
                            "role": role,
                            "content": content.strip(),
                            "timestamp": ts,
                        },
                    )
                if not isinstance(content, list):
                    continue

                for b_idx, block in enumerate(content):
                    if not isinstance(block, dict):
                        continue
                    btype = block.get("type")
                    if btype in ("text", "thinking") and role in ("user", "assistant"):
                        txt = block.get("thinking") if btype == "thinking" else block.get("text")
                        if isinstance(txt, str) and txt.strip():
                            upsert_trace_message(
                                conn,
                                {
                                    "msg_id": f"{sid}:m:{line_no}:{b_idx}",
                                    "session_id": sid,
                                    "harness": "claude-code",
                                    "seq": line_no * 10 + b_idx,
                                    "role": "thinking" if btype == "thinking" else role,
                                    "content": txt.strip(),
                                    "timestamp": ts,
                                },
                            )
                    if btype == "tool_use":
                        call_id = str(block.get("id") or f"{sid}:{line_no}")
                        tool_name = str(block.get("name") or "unknown")
                        inp = block.get("input") or {}
                        skill_name = None
                        if tool_name.lower() in ("skill", "slashcommand") and isinstance(inp, dict):
                            skill_name = inp.get("skill") or inp.get("command")
                        subagent_name = None
                        if tool_name.lower() in ("task", "agent") and isinstance(inp, dict):
                            subagent_name = inp.get("subagent_type") or inp.get("agent_type")
                        parent_id = b["last_gen_span_id"] or b["root_span_id"]
                        label = (
                            f"skill:{skill_name}"
                            if skill_name
                            else (f"subagent:{subagent_name}" if subagent_name else f"tool:{tool_name}")
                        )
                        pending[call_id] = {
                            "tool_name": tool_name,
                            "skill_name": skill_name,
                            "subagent_name": subagent_name,
                            "timestamp": ts,
                            "start_ns": ts_ns,
                            "parent_id": parent_id,
                            "label": label,
                            "input": _truncate_dict(inp),
                        }
                        upsert_span(
                            conn,
                            {
                                "span_id": f"{sid}:tool:{call_id}",
                                "trace_id": sid,
                                "parent_span_id": parent_id,
                                "session_id": sid,
                                "harness": "claude-code",
                                "name": label,
                                "kind": _classify_span_kind(
                                    label,
                                    tool_name.lower(),
                                    str(skill_name) if skill_name else None,
                                    str(subagent_name) if subagent_name else None,
                                ),
                                "model": b["model"],
                                "status": "ok",
                                "start_ns": ts_ns,
                                "end_ns": ts_ns,
                                "duration_ms": None,
                                "attributes": {
                                    "tool_name": tool_name,
                                    "skill_name": skill_name,
                                    "subagent_name": subagent_name,
                                    "input": _truncate_dict(inp),
                                },
                            },
                        )
                        spans_count += 1
                        upsert_tool_call(
                            conn,
                            {
                                "call_id": call_id,
                                "session_id": sid,
                                "trace_id": sid,
                                "harness": "claude-code",
                                "tool_name": tool_name,
                                "skill_name": str(skill_name) if skill_name else None,
                                "subagent_name": str(subagent_name) if subagent_name else None,
                                "success": 1,
                                "duration_ms": None,
                                "timestamp": ts,
                                "error": None,
                                "metadata": {"source": "claude-transcript"},
                            },
                        )
                        tools_count += 1
                    elif btype == "tool_result":
                        call_id = str(block.get("tool_use_id") or "")
                        if call_id and call_id in pending:
                            meta = pending[call_id]
                            s_ns = meta.get("start_ns") or ts_ns
                            e_ns = ts_ns or s_ns
                            dur = (
                                round((e_ns - s_ns) / 1_000_000.0, 2)
                                if (s_ns and e_ns and e_ns >= s_ns)
                                else None
                            )
                            is_err = bool(block.get("is_error"))
                            err_txt = str(block.get("content", ""))[:300] if is_err else None
                            upsert_span(
                                conn,
                                {
                                    "span_id": f"{sid}:tool:{call_id}",
                                    "trace_id": sid,
                                    "parent_span_id": meta.get("parent_id") or b["root_span_id"],
                                    "session_id": sid,
                                    "harness": "claude-code",
                                    "name": meta["label"],
                                    "kind": _classify_span_kind(
                                        meta["label"],
                                        str(meta.get("tool_name") or "").lower(),
                                        str(meta.get("skill_name")) if meta.get("skill_name") else None,
                                        str(meta.get("subagent_name")) if meta.get("subagent_name") else None,
                                    ),
                                    "model": b["model"],
                                    "status": "error" if is_err else "ok",
                                    "start_ns": s_ns,
                                    "end_ns": e_ns,
                                    "duration_ms": dur,
                                    "attributes": {
                                        "tool_name": meta.get("tool_name"),
                                        "skill_name": meta.get("skill_name"),
                                        "subagent_name": meta.get("subagent_name"),
                                        "input": meta.get("input"),
                                        "error": err_txt,
                                    },
                                },
                            )
                            if is_err:
                                upsert_tool_call(
                                    conn,
                                    {
                                        "call_id": call_id,
                                        "session_id": sid,
                                        "trace_id": sid,
                                        "harness": "claude-code",
                                        "tool_name": str(meta.get("tool_name") or "unknown"),
                                        "skill_name": meta.get("skill_name"),
                                        "subagent_name": meta.get("subagent_name"),
                                        "success": 0,
                                        "duration_ms": dur,
                                        "timestamp": meta.get("timestamp") or ts,
                                        "error": err_txt,
                                        "metadata": {"source": "claude-transcript"},
                                    },
                                )

        for sid, b in sess_bounds.items():
            dur = (
                round((b["end_ns"] - b["start_ns"]) / 1_000_000.0, 2)
                if (b["start_ns"] and b["end_ns"] and b["end_ns"] >= b["start_ns"])
                else None
            )
            upsert_span(
                conn,
                {
                    "span_id": b["root_span_id"],
                    "trace_id": sid,
                    "parent_span_id": None,
                    "session_id": sid,
                    "harness": "claude-code",
                    "name": f"session {sid[:8]}",
                    "kind": "agent",
                    "model": b["model"],
                    "status": "ok",
                    "start_ns": b["start_ns"],
                    "end_ns": b["end_ns"],
                    "duration_ms": dur,
                    "attributes": {"cwd": b["cwd"], "source": "claude-transcript"},
                },
            )
            spans_count += 1

    conn.commit()
    return {"sessions": len(sessions_seen), "spans": spans_count, "tool_calls": tools_count}


def ingest_hook_log(conn: sqlite3.Connection, hook_jsonl: Path | str) -> dict[str, int]:
    """Ingest lightweight hook records written by hooks/copilot-post-tool.sh or claude-post-tool.sh."""
    path = Path(hook_jsonl)
    if not path.exists():
        return {"tool_calls": 0}
    count = 0
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for line_no, raw in enumerate(fh, 1):
            line = raw.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            harness = str(rec.get("harness") or "unknown")
            session_id = str(rec.get("session_id") or "hook-session")
            ts = rec.get("timestamp")
            call_id = str(
                rec.get("call_id")
                or hashlib.sha1(f"{harness}:{session_id}:{line_no}:{ts}".encode()).hexdigest()[:16]
            )
            upsert_session(
                conn,
                session_id=session_id,
                harness=harness,
                started_at=ts,
                ended_at=ts,
                source_path=str(path),
            )
            upsert_tool_call(
                conn,
                {
                    "call_id": call_id,
                    "session_id": session_id,
                    "trace_id": session_id,
                    "harness": harness,
                    "tool_name": str(rec.get("tool_name") or "unknown"),
                    "skill_name": rec.get("skill_name"),
                    "subagent_name": rec.get("subagent_name"),
                    "success": 1 if rec.get("success", True) else 0,
                    "duration_ms": rec.get("duration_ms"),
                    "timestamp": ts,
                    "error": rec.get("error"),
                    "metadata": {"source": "hook"},
                },
            )
            count += 1
    conn.commit()
    return {"tool_calls": count}
