"""Ingest Antigravity (agy) conversation transcripts (~/.gemini/antigravity-cli/brain/*/logs/transcript.jsonl)."""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from agent_eval.db import upsert_session, upsert_span, upsert_tool_call, upsert_trace_message
from agent_eval.ingest.copilot_otel import (
    _classify_span_kind,
    _int_or_none,
    _iso_to_ns,
    _truncate_dict,
)

_SKILL_PATH_RE = re.compile(r"skills/([^/]+)/SKILL\.md", re.IGNORECASE)


def _extract_agy_skill(tool_name: str, args: dict[str, Any]) -> str | None:
    if tool_name == "read_file":
        path_val = str(args.get("Path") or args.get("path") or "").strip('"')
        m = _SKILL_PATH_RE.search(path_val)
        if m:
            return m.group(1)
    return None


def _extract_agy_subagent(tool_name: str, args: dict[str, Any]) -> str | None:
    if tool_name == "invoke_subagent":
        val = args.get("TypeName") or args.get("Role") or args.get("type_name")
        if val:
            return str(val).strip('"')
    return None


def _iter_transcript_files(target: Path) -> list[tuple[str, Path]]:
    if target.is_file():
        return [(target.stem, target)]
    if not target.exists():
        return []
    found: list[tuple[str, Path]] = []
    for tf in sorted(target.glob("*/.system_generated/logs/transcript.jsonl")):
        conv_id = tf.parents[2].name
        found.append((conv_id, tf))
    if not found:
        for tf in sorted(target.rglob("transcript.jsonl")):
            conv_id = tf.parents[2].name if len(tf.parents) >= 3 else tf.parent.name
            found.append((conv_id, tf))
    return found


def ingest_agy_transcripts(
    conn: sqlite3.Connection,
    brain_dir: Path | str,
    *,
    harness: str = "agy",
) -> dict[str, int]:
    """Ingest Antigravity (agy) transcript.jsonl files into sessions, spans, tool_calls, and trace_messages."""
    files = _iter_transcript_files(Path(brain_dir))
    if not files:
        return {"sessions": 0, "spans": 0, "tool_calls": 0}

    sessions_seen: set[str] = set()
    spans_count = 0
    tools_count = 0

    for session_id, tf in files:
        sessions_seen.add(session_id)
        root_span_id = f"sess:{session_id}"
        start_ns: int | None = None
        end_ns: int | None = None
        started_at: str | None = None
        ended_at: str | None = None
        session_model: str | None = None
        last_gen_span_id: str | None = None
        last_tool_call_ids: list[dict[str, Any]] = []

        with tf.open("r", encoding="utf-8", errors="replace") as fh:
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

                step_idx = rec.get("step_index", line_no)
                rec_type = str(rec.get("type") or "")
                ts = rec.get("created_at")
                ts_ns = _iso_to_ns(ts)
                if ts_ns is not None:
                    if start_ns is None or ts_ns < start_ns:
                        start_ns = ts_ns
                        started_at = ts
                    if end_ns is None or ts_ns > end_ns:
                        end_ns = ts_ns
                        ended_at = ts

                if rec_type == "USER_INPUT":
                    content = rec.get("content")
                    if isinstance(content, str) and content.strip():
                        upsert_trace_message(
                            conn,
                            {
                                "msg_id": f"{session_id}:m:{step_idx}",
                                "session_id": session_id,
                                "harness": harness,
                                "seq": int(step_idx) * 10,
                                "role": "user",
                                "content": content.strip(),
                                "timestamp": ts,
                            },
                        )

                elif rec_type == "PLANNER_RESPONSE":
                    model = rec.get("model")
                    if model:
                        session_model = str(model)
                    gen_id = f"{session_id}:gen:{step_idx}"
                    last_gen_span_id = gen_id
                    upsert_span(
                        conn,
                        {
                            "span_id": gen_id,
                            "trace_id": session_id,
                            "parent_span_id": root_span_id,
                            "session_id": session_id,
                            "harness": harness,
                            "name": f"chat {session_model or 'agy'}",
                            "kind": "generation",
                            "model": session_model,
                            "status": "error" if rec.get("status") == "ERROR" else "ok",
                            "start_ns": ts_ns,
                            "end_ns": ts_ns,
                            "duration_ms": None,
                            "input_tokens": _int_or_none(rec.get("input_tokens")),
                            "output_tokens": _int_or_none(rec.get("output_tokens")),
                            "attributes": {
                                "source": "agy-transcript",
                                "cache_read_tokens": _int_or_none(rec.get("cache_read_tokens")),
                            },
                        },
                    )
                    spans_count += 1

                    thinking = rec.get("thinking")
                    if isinstance(thinking, str) and thinking.strip():
                        upsert_trace_message(
                            conn,
                            {
                                "msg_id": f"{session_id}:m:{step_idx}:t",
                                "session_id": session_id,
                                "harness": harness,
                                "seq": int(step_idx) * 10 + 1,
                                "role": "thinking",
                                "content": thinking.strip(),
                                "timestamp": ts,
                            },
                        )

                    content = rec.get("content")
                    if isinstance(content, str) and content.strip():
                        upsert_trace_message(
                            conn,
                            {
                                "msg_id": f"{session_id}:m:{step_idx}:a",
                                "session_id": session_id,
                                "harness": harness,
                                "seq": int(step_idx) * 10 + 2,
                                "role": "assistant",
                                "content": content.strip(),
                                "timestamp": ts,
                            },
                        )

                    last_tool_call_ids = []
                    for tc_idx, tc in enumerate(rec.get("tool_calls") or []):
                        if not isinstance(tc, dict):
                            continue
                        tool_name = str(tc.get("name") or "unknown")
                        args = tc.get("args") if isinstance(tc.get("args"), dict) else {}
                        call_id = str(tc.get("id") or f"{session_id}:tc:{step_idx}:{tc_idx}")
                        skill_name = _extract_agy_skill(tool_name, args)
                        subagent_name = _extract_agy_subagent(tool_name, args)
                        label = (
                            f"skill:{skill_name}"
                            if skill_name
                            else (f"subagent:{subagent_name}" if subagent_name else f"tool:{tool_name}")
                        )
                        span_id = f"{session_id}:tool:{call_id}"
                        upsert_span(
                            conn,
                            {
                                "span_id": span_id,
                                "trace_id": session_id,
                                "parent_span_id": gen_id,
                                "session_id": session_id,
                                "harness": harness,
                                "name": label,
                                "kind": _classify_span_kind(label, tool_name, skill_name, subagent_name),
                                "model": session_model,
                                "status": "ok",
                                "start_ns": ts_ns,
                                "end_ns": ts_ns,
                                "duration_ms": None,
                                "attributes": {
                                    "tool_name": tool_name,
                                    "skill_name": skill_name,
                                    "subagent_name": subagent_name,
                                    "args": _truncate_dict(args),
                                },
                            },
                        )
                        spans_count += 1
                        upsert_tool_call(
                            conn,
                            {
                                "call_id": call_id,
                                "session_id": session_id,
                                "trace_id": session_id,
                                "harness": harness,
                                "tool_name": tool_name,
                                "skill_name": skill_name,
                                "subagent_name": subagent_name,
                                "success": 1,
                                "duration_ms": None,
                                "timestamp": ts,
                                "error": None,
                                "metadata": {"source": "agy-transcript"},
                            },
                        )
                        tools_count += 1
                        last_tool_call_ids.append(
                            {
                                "call_id": call_id,
                                "span_id": span_id,
                                "tool_name": tool_name,
                                "skill_name": skill_name,
                                "subagent_name": subagent_name,
                                "label": label,
                                "start_ns": ts_ns,
                                "timestamp": ts,
                            }
                        )

                elif rec_type == "GENERIC" and last_tool_call_ids:
                    exit_code = rec.get("exit_code")
                    is_err = (exit_code is not None and exit_code != 0) or rec.get("status") == "ERROR"
                    if is_err:
                        meta = last_tool_call_ids.pop(0)
                        err_txt = str(rec.get("content") or f"exit_code={exit_code}")[:300]
                        upsert_tool_call(
                            conn,
                            {
                                "call_id": meta["call_id"],
                                "session_id": session_id,
                                "trace_id": session_id,
                                "harness": harness,
                                "tool_name": meta["tool_name"],
                                "skill_name": meta["skill_name"],
                                "subagent_name": meta["subagent_name"],
                                "success": 0,
                                "duration_ms": None,
                                "timestamp": meta["timestamp"],
                                "error": err_txt,
                                "metadata": {"source": "agy-transcript", "exit_code": exit_code},
                            },
                        )
                        conn.execute(
                            "UPDATE spans SET status = 'error' WHERE span_id = ?",
                            (meta["span_id"],),
                        )

        root_dur = (
            round((end_ns - start_ns) / 1_000_000.0, 2)
            if (start_ns and end_ns and end_ns >= start_ns)
            else None
        )
        upsert_session(
            conn,
            session_id=session_id,
            harness=harness,
            model=session_model,
            started_at=started_at,
            ended_at=ended_at,
            source_path=str(tf),
        )
        upsert_span(
            conn,
            {
                "span_id": root_span_id,
                "trace_id": session_id,
                "parent_span_id": None,
                "session_id": session_id,
                "harness": harness,
                "name": f"session {session_id[:8]}",
                "kind": "agent",
                "model": session_model,
                "status": "ok",
                "start_ns": start_ns,
                "end_ns": end_ns,
                "duration_ms": root_dur,
                "attributes": {"source": "agy-transcript"},
            },
        )
        spans_count += 1

    conn.commit()
    return {"sessions": len(sessions_seen), "spans": spans_count, "tool_calls": tools_count}
