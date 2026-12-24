"""Ingest Pi coding agent session JSONL files (~/.pi/agent/sessions/**/*.jsonl)."""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from agent_eval.db import upsert_session, upsert_span, upsert_tool_call, upsert_trace_message
from agent_eval.ingest.copilot_otel import (
    _classify_span_kind,
    _float_or_none,
    _int_or_none,
    _iso_to_ns,
    _truncate_dict,
)

_SKILL_PATH_RE = re.compile(r"skills/([^/]+)/SKILL\.md", re.IGNORECASE)


def _extract_pi_skill(tool_name: str, args: dict[str, Any]) -> str | None:
    if tool_name.lower() in ("skill", "read_skill"):
        val = args.get("skill") or args.get("name")
        if val:
            return str(val)
    for k in ("path", "file_path", "file"):
        v = args.get(k)
        if isinstance(v, str):
            m = _SKILL_PATH_RE.search(v)
            if m:
                return m.group(1)
    return None


def _extract_pi_usage(usage: Any) -> tuple[int | None, int | None, float | None]:
    if not isinstance(usage, dict):
        return None, None, None
    inp = _int_or_none(usage.get("input") or usage.get("inputTokens") or usage.get("input_tokens"))
    out = _int_or_none(usage.get("output") or usage.get("outputTokens") or usage.get("output_tokens"))
    cost_raw = usage.get("cost")
    if isinstance(cost_raw, dict):
        cost = _float_or_none(cost_raw.get("total"))
    else:
        cost = _float_or_none(cost_raw)
    return inp, out, cost


def _iter_pi_files(target: Path) -> list[Path]:
    if target.is_file():
        return [target]
    if not target.exists():
        return []
    return sorted(target.rglob("*.jsonl"))


def ingest_pi_sessions(
    conn: sqlite3.Connection,
    sessions_dir: Path | str,
    *,
    harness: str = "pi",
) -> dict[str, int]:
    """Ingest Pi session JSONL files into sessions, spans, tool_calls, and trace_messages."""
    files = _iter_pi_files(Path(sessions_dir))
    if not files:
        return {"sessions": 0, "spans": 0, "tool_calls": 0}

    sessions_seen: set[str] = set()
    spans_count = 0
    tools_count = 0

    for jf in files:
        session_id = jf.stem
        root_span_id = f"sess:{session_id}"
        start_ns: int | None = None
        end_ns: int | None = None
        started_at: str | None = None
        ended_at: str | None = None
        session_model: str | None = None
        session_reasoning: str | None = None
        session_cwd: str | None = None
        last_gen_span_id: str | None = None
        pending_tools: dict[str, dict[str, Any]] = {}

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

                rec_type = str(rec.get("type") or "")
                ts = rec.get("timestamp")
                ts_ns = _iso_to_ns(ts) if isinstance(ts, str) else None
                if ts_ns is not None:
                    if start_ns is None or ts_ns < start_ns:
                        start_ns = ts_ns
                        started_at = ts
                    if end_ns is None or ts_ns > end_ns:
                        end_ns = ts_ns
                        ended_at = ts

                if rec_type == "session":
                    if rec.get("id"):
                        session_id = str(rec["id"])
                        root_span_id = f"sess:{session_id}"
                    if rec.get("cwd"):
                        session_cwd = str(rec["cwd"])
                    continue

                if rec_type == "model_change":
                    if rec.get("modelId"):
                        session_model = str(rec["modelId"])
                    continue

                if rec_type == "thinking_level_change":
                    if rec.get("thinkingLevel"):
                        session_reasoning = str(rec["thinkingLevel"])
                    continue

                if rec_type != "message":
                    continue

                msg = rec.get("message")
                if not isinstance(msg, dict):
                    continue
                role = str(msg.get("role") or "")
                if msg.get("model"):
                    session_model = str(msg["model"])
                if msg.get("thinkingLevel") or msg.get("providerThinkingLevel"):
                    session_reasoning = str(msg.get("thinkingLevel") or msg.get("providerThinkingLevel"))

                if role == "assistant":
                    gen_id = f"{session_id}:gen:{rec.get('id') or line_no}"
                    last_gen_span_id = gen_id
                    inp_tok, out_tok, cost = _extract_pi_usage(msg.get("usage"))
                    dur_ms = _float_or_none(msg.get("durationMs"))
                    upsert_span(
                        conn,
                        {
                            "span_id": gen_id,
                            "trace_id": session_id,
                            "parent_span_id": root_span_id,
                            "session_id": session_id,
                            "harness": harness,
                            "name": f"chat {session_model or 'pi'}",
                            "kind": "generation",
                            "model": session_model,
                            "status": "ok",
                            "start_ns": ts_ns,
                            "end_ns": ts_ns,
                            "duration_ms": dur_ms,
                            "input_tokens": inp_tok,
                            "output_tokens": out_tok,
                            "cost": cost,
                            "attributes": {
                                "source": "pi-session",
                                "provider": msg.get("provider"),
                                "stopReason": msg.get("stopReason"),
                            },
                        },
                    )
                    spans_count += 1

                content = msg.get("content")
                if isinstance(content, str) and content.strip() and role in ("user", "assistant"):
                    upsert_trace_message(
                        conn,
                        {
                            "msg_id": f"{session_id}:m:{line_no}",
                            "session_id": session_id,
                            "harness": harness,
                            "seq": line_no * 10,
                            "role": role,
                            "content": content.strip(),
                            "timestamp": ts if isinstance(ts, str) else None,
                        },
                    )

                if role == "toolResult":
                    call_id = str(msg.get("toolCallId") or "")
                    if call_id and call_id in pending_tools:
                        meta = pending_tools[call_id]
                        is_err = bool(msg.get("isError"))
                        err_txt = None
                        if is_err:
                            err_txt = str(content)[:300]
                            upsert_tool_call(
                                conn,
                                {
                                    "call_id": call_id,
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
                                    "metadata": {"source": "pi-session"},
                                },
                            )
                            conn.execute(
                                "UPDATE spans SET status = 'error' WHERE span_id = ?",
                                (meta["span_id"],),
                            )
                    continue

                if not isinstance(content, list):
                    continue

                for b_idx, block in enumerate(content):
                    if not isinstance(block, dict):
                        continue
                    btype = str(block.get("type") or "")
                    if btype in ("text", "thinking") and role in ("user", "assistant"):
                        txt = block.get("thinking") if btype == "thinking" else block.get("text")
                        if isinstance(txt, str) and txt.strip():
                            upsert_trace_message(
                                conn,
                                {
                                    "msg_id": f"{session_id}:m:{line_no}:{b_idx}",
                                    "session_id": session_id,
                                    "harness": harness,
                                    "seq": line_no * 10 + b_idx,
                                    "role": "thinking" if btype == "thinking" else role,
                                    "content": txt.strip(),
                                    "timestamp": ts if isinstance(ts, str) else None,
                                },
                            )
                    elif btype == "toolCall":
                        call_id = str(block.get("id") or f"{session_id}:tc:{line_no}:{b_idx}")
                        tool_name = str(block.get("name") or "unknown")
                        args = block.get("arguments") if isinstance(block.get("arguments"), dict) else {}
                        skill_name = _extract_pi_skill(tool_name, args)
                        subagent_name = (
                            str(args.get("agent") or args.get("subagent_type") or args.get("role"))
                            if tool_name.lower() in ("subagent", "task", "agent")
                            and (args.get("agent") or args.get("subagent_type") or args.get("role"))
                            else None
                        )
                        label = (
                            f"skill:{skill_name}"
                            if skill_name
                            else (f"subagent:{subagent_name}" if subagent_name else f"tool:{tool_name}")
                        )
                        span_id = f"{session_id}:tool:{call_id}"
                        pending_tools[call_id] = {
                            "span_id": span_id,
                            "tool_name": tool_name,
                            "skill_name": skill_name,
                            "subagent_name": subagent_name,
                            "timestamp": ts if isinstance(ts, str) else None,
                        }
                        upsert_span(
                            conn,
                            {
                                "span_id": span_id,
                                "trace_id": session_id,
                                "parent_span_id": last_gen_span_id or root_span_id,
                                "session_id": session_id,
                                "harness": harness,
                                "name": label,
                                "kind": _classify_span_kind(label, tool_name.lower(), skill_name, subagent_name),
                                "model": session_model,
                                "status": "ok",
                                "start_ns": ts_ns,
                                "end_ns": ts_ns,
                                "duration_ms": None,
                                "attributes": {
                                    "tool_name": tool_name,
                                    "skill_name": skill_name,
                                    "subagent_name": subagent_name,
                                    "arguments": _truncate_dict(args),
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
                                "timestamp": ts if isinstance(ts, str) else None,
                                "error": None,
                                "metadata": {"source": "pi-session"},
                            },
                        )
                        tools_count += 1

        sessions_seen.add(session_id)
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
            reasoning_effort=session_reasoning,
            cwd=session_cwd,
            started_at=started_at,
            ended_at=ended_at,
            source_path=str(jf),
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
                "attributes": {"cwd": session_cwd, "source": "pi-session"},
            },
        )
        spans_count += 1

    conn.commit()
    return {"sessions": len(sessions_seen), "spans": spans_count, "tool_calls": tools_count}
