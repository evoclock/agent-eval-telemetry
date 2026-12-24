"""Ingest GitHub Copilot CLI OpenTelemetry JSONL files and session-state events."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agent_eval.db import upsert_session, upsert_span, upsert_tool_call, upsert_trace_message


def _iso_to_ns(ts: Any) -> int | None:
    if not ts or not isinstance(ts, str):
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return int(dt.timestamp() * 1_000_000_000)
    except ValueError:
        return None


def _truncate_dict(val: Any, limit: int = 800) -> Any:
    if val is None:
        return None
    try:
        raw = json.dumps(val, ensure_ascii=False)
    except TypeError:
        raw = str(val)
    if len(raw) <= limit:
        return val
    return raw[:limit] + "...(truncated)"


def _classify_span_kind(name: str, tool_name: str | None, skill_name: str | None, subagent_name: str | None) -> str:
    low = name.lower()
    if skill_name or tool_name == "skill":
        return "skill"
    if subagent_name or tool_name in ("task", "agent"):
        return "subagent"
    if low.startswith("execute_tool") or tool_name:
        return "tool"
    if low.startswith("chat") or "model" in low or "generation" in low:
        return "generation"
    if low.startswith("invoke_agent") or low == "session":
        return "agent"
    if "hook" in low:
        return "hook"
    if "turn" in low or low == "plan":
        return "turn"
    return "span"


def _ns_to_iso(ns: int | None) -> str | None:
    if not ns:
        return None
    try:
        return datetime.fromtimestamp(ns / 1_000_000_000, tz=timezone.utc).isoformat()
    except (OSError, OverflowError, ValueError):
        return None


def _decode_otlp_value(val: Any) -> Any:
    if not isinstance(val, dict):
        return val
    for key in ("stringValue", "intValue", "doubleValue", "boolValue"):
        if key in val:
            raw = val[key]
            if key == "intValue":
                try:
                    return int(raw)
                except (TypeError, ValueError):
                    return raw
            return raw
    if "arrayValue" in val:
        return [_decode_otlp_value(v) for v in val["arrayValue"].get("values", [])]
    if "kvlistValue" in val:
        return {kv["key"]: _decode_otlp_value(kv.get("value")) for kv in val["kvlistValue"].get("values", [])}
    return val


def _attrs_to_dict(attrs: Any) -> dict[str, Any]:
    if isinstance(attrs, dict):
        return {k: _decode_otlp_value(v) for k, v in attrs.items()}
    if isinstance(attrs, list):
        out: dict[str, Any] = {}
        for item in attrs:
            if isinstance(item, dict) and "key" in item:
                out[item["key"]] = _decode_otlp_value(item.get("value"))
        return out
    return {}


def _extract_spans_from_record(rec: dict[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Return list of (resource_attrs, raw_span) pairs from OTLP or flat JSONL records."""
    pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    if "resourceSpans" in rec:
        for rs in rec.get("resourceSpans", []):
            res_attrs = _attrs_to_dict(rs.get("resource", {}).get("attributes", []))
            for ss in rs.get("scopeSpans", []):
                for sp in ss.get("spans", []):
                    pairs.append((res_attrs, sp))
    elif "spans" in rec and isinstance(rec["spans"], list):
        res_attrs = _attrs_to_dict(rec.get("resource", {}).get("attributes", []))
        for sp in rec["spans"]:
            pairs.append((res_attrs, sp))
    elif "spanId" in rec or "span_id" in rec:
        res_attrs = _attrs_to_dict(rec.get("resource", {}))
        pairs.append((res_attrs, rec))
    return pairs


def _int_or_none(val: Any) -> int | None:
    if val is None:
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _float_or_none(val: Any) -> float | None:
    if val is None:
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def ingest_otel_jsonl(
    conn: sqlite3.Connection,
    jsonl_path: Path | str,
    *,
    harness: str = "copilot-cli",
) -> dict[str, int]:
    """Ingest OTLP JSONL spans (from COPILOT_OTEL_FILE_EXPORTER_PATH or OTLP sink)."""
    path = Path(jsonl_path)
    spans_count = 0
    tools_count = 0
    if not path.exists():
        return {"spans": 0, "tool_calls": 0}

    with path.open("r", encoding="utf-8", errors="replace") as fh:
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

            for res_attrs, sp in _extract_spans_from_record(rec):
                attrs = _attrs_to_dict(sp.get("attributes", []))
                span_id = str(sp.get("spanId") or sp.get("span_id") or hashlib.sha1(f"{path}:{line_no}".encode()).hexdigest()[:16])
                trace_id = str(sp.get("traceId") or sp.get("trace_id") or span_id)
                parent_id = sp.get("parentSpanId") or sp.get("parent_span_id") or None
                name = str(sp.get("name") or "unknown")

                start_ns = _int_or_none(sp.get("startTimeUnixNano") or sp.get("start_ns"))
                end_ns = _int_or_none(sp.get("endTimeUnixNano") or sp.get("end_ns"))
                duration_ms = None
                if start_ns is not None and end_ns is not None and end_ns >= start_ns:
                    duration_ms = round((end_ns - start_ns) / 1_000_000.0, 3)

                session_id = str(
                    attrs.get("gen_ai.conversation.id")
                    or attrs.get("copilot.session.id")
                    or attrs.get("session.id")
                    or res_attrs.get("session.id")
                    or trace_id
                )
                model = (
                    attrs.get("gen_ai.response.model")
                    or attrs.get("gen_ai.request.model")
                    or attrs.get("model")
                )
                input_tokens = _int_or_none(attrs.get("gen_ai.usage.input_tokens"))
                output_tokens = _int_or_none(attrs.get("gen_ai.usage.output_tokens"))
                cost = _float_or_none(attrs.get("gen_ai.usage.cost") or attrs.get("copilot.cost"))

                status_obj = sp.get("status")
                if isinstance(status_obj, dict):
                    code = status_obj.get("code")
                    status = "error" if code in (2, "STATUS_CODE_ERROR", "ERROR") else "ok"
                    error_msg = status_obj.get("message") or None
                else:
                    status = str(status_obj) if status_obj else "ok"
                    error_msg = None

                started_iso = _ns_to_iso(start_ns)
                ended_iso = _ns_to_iso(end_ns)

                reasoning = (
                    attrs.get("gen_ai.request.reasoning_effort")
                    or attrs.get("copilot.reasoning_effort")
                    or attrs.get("reasoning_effort")
                )
                upsert_session(
                    conn,
                    session_id=session_id,
                    harness=harness,
                    model=str(model) if model else None,
                    reasoning_effort=str(reasoning) if reasoning else None,
                    cwd=str(attrs.get("cwd")) if attrs.get("cwd") else None,
                    started_at=started_iso,
                    ended_at=ended_iso,
                    source_path=str(path),
                )
                tool_name_for_kind: str | None = None
                skill_for_kind: str | None = None
                subagent_for_kind: str | None = None
                if name.startswith("execute_tool") or "gen_ai.tool.name" in attrs:
                    tool_name_for_kind = str(
                        attrs.get("gen_ai.tool.name")
                        or (name.split(" ", 1)[1] if " " in name else name)
                    )
                    skill_for_kind = attrs.get("copilot.skill.name") or attrs.get("skill")
                    if tool_name_for_kind == "skill" and not skill_for_kind:
                        args_raw = (
                            attrs.get("gen_ai.tool.call.arguments")
                            or attrs.get("gen_ai.tool.arguments")
                            or attrs.get("tool.arguments")
                        )
                        if isinstance(args_raw, str):
                            try:
                                skill_for_kind = json.loads(args_raw).get("skill")
                            except json.JSONDecodeError:
                                pass
                        elif isinstance(args_raw, dict):
                            skill_for_kind = args_raw.get("skill")
                    subagent_for_kind = attrs.get("copilot.agent.name") or attrs.get("agent_type")

                span_kind = _classify_span_kind(
                    name,
                    tool_name_for_kind,
                    str(skill_for_kind) if skill_for_kind else None,
                    str(subagent_for_kind) if subagent_for_kind else None,
                )

                upsert_span(
                    conn,
                    {
                        "span_id": span_id,
                        "trace_id": trace_id,
                        "parent_span_id": parent_id,
                        "session_id": session_id,
                        "harness": harness,
                        "name": name,
                        "kind": span_kind,
                        "model": str(model) if model else None,
                        "status": status,
                        "start_ns": start_ns,
                        "end_ns": end_ns,
                        "duration_ms": duration_ms,
                        "input_tokens": input_tokens,
                        "output_tokens": output_tokens,
                        "cost": cost,
                        "attributes": attrs,
                    },
                )
                spans_count += 1

                if tool_name_for_kind:
                    upsert_tool_call(
                        conn,
                        {
                            "call_id": str(attrs.get("gen_ai.tool.call.id") or span_id),
                            "session_id": session_id,
                            "trace_id": trace_id,
                            "harness": harness,
                            "tool_name": tool_name_for_kind,
                            "skill_name": str(skill_for_kind) if skill_for_kind else None,
                            "subagent_name": str(subagent_for_kind) if subagent_for_kind else None,
                            "success": 0 if status == "error" else 1,
                            "duration_ms": duration_ms,
                            "timestamp": started_iso,
                            "error": error_msg,
                            "metadata": attrs,
                        },
                    )
                    tools_count += 1

    conn.commit()
    return {"spans": spans_count, "tool_calls": tools_count}


def ingest_copilot_session_events(
    conn: sqlite3.Connection,
    session_state_dir: Path | str,
) -> dict[str, int]:
    """Ingest per-session events.jsonl files written by Copilot CLI under ~/.copilot/session-state/.

    Emits both tool_calls and hierarchical spans (session -> turn -> generation / tool / skill / subagent / hook)
    so sessions without OTel export still render full Langfuse-style trace graphs and waterfalls.
    """
    root = Path(session_state_dir)
    if not root.exists():
        return {"sessions": 0, "spans": 0, "tool_calls": 0}

    sessions_seen: set[str] = set()
    spans_count = 0
    tools_count = 0

    for events_file in sorted(root.glob("*/events.jsonl")):
        session_id = events_file.parent.name
        sessions_seen.add(session_id)
        root_span_id = f"sess:{session_id}"
        session_start_ns: int | None = None
        session_end_ns: int | None = None
        session_model: str | None = None
        session_reasoning: str | None = None
        session_cwd: str | None = None
        session_started_iso: str | None = None
        session_ended_iso: str | None = None

        pending_tools: dict[str, dict[str, Any]] = {}
        pending_turns: dict[str, dict[str, Any]] = {}
        pending_hooks: dict[str, dict[str, Any]] = {}
        active_turn_span: str | None = None
        last_gen_span_id: str | None = None

        with events_file.open("r", encoding="utf-8", errors="replace") as fh:
            for line_no, raw in enumerate(fh, 1):
                line = raw.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                ev_type = ev.get("type", "")
                ts = ev.get("timestamp")
                ts_ns = _iso_to_ns(ts)
                if ts_ns is not None:
                    if session_start_ns is None or ts_ns < session_start_ns:
                        session_start_ns = ts_ns
                        session_started_iso = ts
                    if session_end_ns is None or ts_ns > session_end_ns:
                        session_end_ns = ts_ns
                        session_ended_iso = ts
                data = ev.get("data") or {}

                if ev_type == "session.start":
                    session_model = data.get("selectedModel") or data.get("model") or session_model
                    session_reasoning = data.get("reasoningEffort") or session_reasoning
                    ctx = data.get("context") or {}
                    session_cwd = data.get("cwd") or (ctx.get("cwd") if isinstance(ctx, dict) else None) or session_cwd
                elif ev_type == "user.message":
                    u_text = data.get("content") or ""
                    if isinstance(u_text, str) and u_text.strip():
                        upsert_trace_message(
                            conn,
                            {
                                "msg_id": f"{session_id}:m:{line_no}",
                                "session_id": session_id,
                                "harness": "copilot-cli",
                                "seq": line_no,
                                "role": "user",
                                "content": u_text.strip(),
                                "timestamp": ts,
                            },
                        )
                elif ev_type == "assistant.turn_start":
                    turn_id = str(data.get("turnId") or line_no)
                    t_span_id = f"{session_id}:turn:{turn_id}"
                    pending_turns[turn_id] = {
                        "span_id": t_span_id,
                        "start_ns": ts_ns,
                        "interaction_id": data.get("interactionId"),
                    }
                    active_turn_span = t_span_id
                elif ev_type == "assistant.turn_end":
                    turn_id = str(data.get("turnId") or line_no)
                    t_meta = pending_turns.pop(turn_id, None)
                    t_span_id = t_meta["span_id"] if t_meta else f"{session_id}:turn:{turn_id}"
                    s_ns = t_meta["start_ns"] if t_meta else ts_ns
                    e_ns = ts_ns or s_ns
                    dur = round((e_ns - s_ns) / 1_000_000.0, 2) if (s_ns and e_ns and e_ns >= s_ns) else None
                    upsert_span(
                        conn,
                        {
                            "span_id": t_span_id,
                            "trace_id": session_id,
                            "parent_span_id": root_span_id,
                            "session_id": session_id,
                            "harness": "copilot-cli",
                            "name": f"turn {turn_id}",
                            "kind": "turn",
                            "model": session_model,
                            "status": "ok",
                            "start_ns": s_ns,
                            "end_ns": e_ns,
                            "duration_ms": dur,
                            "attributes": {"turnId": turn_id},
                        },
                    )
                    spans_count += 1
                    if active_turn_span == t_span_id:
                        active_turn_span = None
                elif ev_type == "assistant.message":
                    turn_id = data.get("turnId")
                    parent_id = f"{session_id}:turn:{turn_id}" if turn_id is not None else (active_turn_span or root_span_id)
                    msg_id = str(data.get("messageId") or f"msg-{line_no}")
                    g_span_id = f"{session_id}:gen:{msg_id}"
                    m_name = data.get("model") or session_model
                    if m_name:
                        session_model = str(m_name)
                    out_tok = _int_or_none(data.get("outputTokens"))
                    t_meta = pending_turns.get(str(turn_id)) if turn_id is not None else None
                    s_ns = t_meta["start_ns"] if (t_meta and t_meta.get("start_ns")) else ts_ns
                    dur = round((ts_ns - s_ns) / 1_000_000.0, 2) if (s_ns and ts_ns and ts_ns >= s_ns) else None
                    upsert_span(
                        conn,
                        {
                            "span_id": g_span_id,
                            "trace_id": session_id,
                            "parent_span_id": parent_id,
                            "session_id": session_id,
                            "harness": "copilot-cli",
                            "name": f"chat {m_name or 'assistant'}",
                            "kind": "generation",
                            "model": str(m_name) if m_name else None,
                            "status": "ok",
                            "start_ns": s_ns,
                            "end_ns": ts_ns,
                            "duration_ms": dur,
                            "output_tokens": out_tok,
                            "attributes": {
                                "turnId": turn_id,
                                "toolRequests": len(data.get("toolRequests") or []),
                            },
                        },
                    )
                    last_gen_span_id = g_span_id
                    spans_count += 1
                    a_text = data.get("content") or ""
                    if isinstance(a_text, str) and a_text.strip():
                        upsert_trace_message(
                            conn,
                            {
                                "msg_id": f"{session_id}:m:{line_no}",
                                "session_id": session_id,
                                "harness": "copilot-cli",
                                "seq": line_no,
                                "role": "assistant",
                                "content": a_text.strip(),
                                "timestamp": ts,
                            },
                        )
                elif ev_type == "session.usage_record":
                    usage = data.get("usage") or {}
                    if isinstance(usage, dict) and last_gen_span_id:
                        u_model = usage.get("model") or session_model
                        if u_model:
                            session_model = str(u_model)
                        conn.execute(
                            """
                            UPDATE spans
                            SET model = COALESCE(?, model),
                                input_tokens = COALESCE(?, input_tokens),
                                output_tokens = COALESCE(?, output_tokens)
                            WHERE span_id = ?
                            """,
                            (
                                str(u_model) if u_model else None,
                                _int_or_none(usage.get("inputTokens")),
                                _int_or_none(usage.get("outputTokens")),
                                last_gen_span_id,
                            ),
                        )
                elif ev_type == "tool.execution_start":
                    call_id = str(data.get("toolCallId") or f"{session_id}:{line_no}")
                    tool_name = str(data.get("toolName") or "unknown")
                    args = data.get("arguments") or {}
                    skill_name = args.get("skill") if tool_name == "skill" and isinstance(args, dict) else None
                    subagent_name = args.get("agent_type") if tool_name == "task" and isinstance(args, dict) else None
                    turn_id = data.get("turnId")
                    parent_id = f"{session_id}:turn:{turn_id}" if turn_id is not None else (active_turn_span or root_span_id)
                    pending_tools[call_id] = {
                        "tool_name": tool_name,
                        "skill_name": skill_name,
                        "subagent_name": subagent_name,
                        "timestamp": ts,
                        "start_ns": ts_ns,
                        "parent_id": parent_id,
                        "model": data.get("model") or session_model,
                        "arguments": _truncate_dict(args),
                    }
                elif ev_type == "tool.execution_complete":
                    call_id = str(data.get("toolCallId") or f"{session_id}:{line_no}")
                    meta = pending_tools.pop(call_id, {})
                    tool_name = str(meta.get("tool_name") or data.get("toolName") or "unknown")
                    skill_name = meta.get("skill_name")
                    subagent_name = meta.get("subagent_name")
                    s_ns = meta.get("start_ns") or ts_ns
                    e_ns = ts_ns or s_ns
                    dur_ms = _float_or_none(data.get("durationMs"))
                    if dur_ms is None and s_ns and e_ns and e_ns >= s_ns:
                        dur_ms = round((e_ns - s_ns) / 1_000_000.0, 2)
                    ok = bool(data.get("success", True))
                    err_val = data.get("error") if not ok else None
                    parent_id = meta.get("parent_id") or (
                        f"{session_id}:turn:{data['turnId']}" if data.get("turnId") is not None else (active_turn_span or root_span_id)
                    )
                    label = (
                        f"skill:{skill_name}"
                        if skill_name
                        else (f"subagent:{subagent_name}" if subagent_name else f"tool:{tool_name}")
                    )
                    upsert_span(
                        conn,
                        {
                            "span_id": f"{session_id}:tool:{call_id}",
                            "trace_id": session_id,
                            "parent_span_id": parent_id,
                            "session_id": session_id,
                            "harness": "copilot-cli",
                            "name": label,
                            "kind": _classify_span_kind(label, tool_name, skill_name, subagent_name),
                            "model": str(meta.get("model") or session_model) if (meta.get("model") or session_model) else None,
                            "status": "ok" if ok else "error",
                            "start_ns": s_ns,
                            "end_ns": e_ns,
                            "duration_ms": dur_ms,
                            "attributes": {
                                "tool_name": tool_name,
                                "skill_name": skill_name,
                                "subagent_name": subagent_name,
                                "arguments": meta.get("arguments"),
                                "error": _truncate_dict(err_val),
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
                            "harness": "copilot-cli",
                            "tool_name": tool_name,
                            "skill_name": skill_name,
                            "subagent_name": subagent_name,
                            "success": 1 if ok else 0,
                            "duration_ms": dur_ms,
                            "timestamp": meta.get("timestamp") or ts,
                            "error": err_val,
                            "metadata": {"source": "events.jsonl"},
                        },
                    )
                    tools_count += 1
                elif ev_type == "hook.start":
                    hid = str(data.get("hookInvocationId") or f"hook-{line_no}")
                    pending_hooks[hid] = {
                        "hook_type": data.get("hookType") or "hook",
                        "start_ns": ts_ns,
                        "parent_id": active_turn_span or root_span_id,
                    }
                elif ev_type == "hook.end":
                    hid = str(data.get("hookInvocationId") or f"hook-{line_no}")
                    hmeta = pending_hooks.pop(hid, {})
                    htype = str(hmeta.get("hook_type") or data.get("hookType") or "hook")
                    s_ns = hmeta.get("start_ns") or ts_ns
                    e_ns = ts_ns or s_ns
                    dur = round((e_ns - s_ns) / 1_000_000.0, 2) if (s_ns and e_ns and e_ns >= s_ns) else None
                    ok = bool(data.get("success", True))
                    upsert_span(
                        conn,
                        {
                            "span_id": f"{session_id}:hook:{hid}",
                            "trace_id": session_id,
                            "parent_span_id": hmeta.get("parent_id") or root_span_id,
                            "session_id": session_id,
                            "harness": "copilot-cli",
                            "name": f"hook:{htype}",
                            "kind": "hook",
                            "status": "ok" if ok else "error",
                            "start_ns": s_ns,
                            "end_ns": e_ns,
                            "duration_ms": dur,
                            "attributes": {"hookType": htype, "success": ok},
                        },
                    )
                    spans_count += 1

        # Emit any turns that never saw turn_end
        for turn_id, t_meta in pending_turns.items():
            s_ns = t_meta.get("start_ns") or session_start_ns
            e_ns = session_end_ns or s_ns
            dur = round((e_ns - s_ns) / 1_000_000.0, 2) if (s_ns and e_ns and e_ns >= s_ns) else None
            upsert_span(
                conn,
                {
                    "span_id": t_meta["span_id"],
                    "trace_id": session_id,
                    "parent_span_id": root_span_id,
                    "session_id": session_id,
                    "harness": "copilot-cli",
                    "name": f"turn {turn_id}",
                    "kind": "turn",
                    "model": session_model,
                    "status": "ok",
                    "start_ns": s_ns,
                    "end_ns": e_ns,
                    "duration_ms": dur,
                    "attributes": {"turnId": turn_id, "incomplete": True},
                },
            )
            spans_count += 1

        # Emit root session span
        root_dur = (
            round((session_end_ns - session_start_ns) / 1_000_000.0, 2)
            if (session_start_ns and session_end_ns and session_end_ns >= session_start_ns)
            else None
        )
        upsert_session(
            conn,
            session_id=session_id,
            harness="copilot-cli",
            model=str(session_model) if session_model else None,
            reasoning_effort=str(session_reasoning) if session_reasoning else None,
            cwd=str(session_cwd) if session_cwd else None,
            started_at=session_started_iso,
            ended_at=session_ended_iso,
            source_path=str(events_file),
        )
        upsert_span(
            conn,
            {
                "span_id": root_span_id,
                "trace_id": session_id,
                "parent_span_id": None,
                "session_id": session_id,
                "harness": "copilot-cli",
                "name": f"session {session_id[:8]}",
                "kind": "agent",
                "model": str(session_model) if session_model else None,
                "status": "ok",
                "start_ns": session_start_ns,
                "end_ns": session_end_ns,
                "duration_ms": root_dur,
                "attributes": {"cwd": session_cwd, "source": "events.jsonl"},
            },
        )
        spans_count += 1

    conn.commit()
    return {"sessions": len(sessions_seen), "spans": spans_count, "tool_calls": tools_count}
