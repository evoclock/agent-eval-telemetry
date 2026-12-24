"""Unified SQLite store for harness-agnostic agent telemetry and canary evaluations."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    harness TEXT NOT NULL,
    model TEXT,
    reasoning_effort TEXT,
    cwd TEXT,
    started_at TEXT,
    ended_at TEXT,
    source_path TEXT
);

CREATE TABLE IF NOT EXISTS spans (
    span_id TEXT PRIMARY KEY,
    trace_id TEXT NOT NULL,
    parent_span_id TEXT,
    session_id TEXT,
    harness TEXT NOT NULL,
    name TEXT NOT NULL,
    kind TEXT,
    model TEXT,
    status TEXT,
    start_ns INTEGER,
    end_ns INTEGER,
    duration_ms REAL,
    input_tokens INTEGER,
    output_tokens INTEGER,
    cost REAL,
    attributes_json TEXT
);

CREATE TABLE IF NOT EXISTS tool_calls (
    call_id TEXT PRIMARY KEY,
    session_id TEXT,
    trace_id TEXT,
    harness TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    skill_name TEXT,
    subagent_name TEXT,
    success INTEGER,
    duration_ms REAL,
    timestamp TEXT,
    error TEXT,
    metadata_json TEXT
);

CREATE TABLE IF NOT EXISTS canary_runs (
    run_id TEXT PRIMARY KEY,
    suite_name TEXT NOT NULL,
    case_id TEXT NOT NULL,
    harness TEXT NOT NULL,
    model TEXT,
    status TEXT NOT NULL,
    checks_passed INTEGER NOT NULL,
    checks_total INTEGER NOT NULL,
    findings_json TEXT NOT NULL,
    ran_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS trace_messages (
    msg_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    harness TEXT NOT NULL,
    seq INTEGER NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    timestamp TEXT
);

CREATE TABLE IF NOT EXISTS session_annotations (
    session_id TEXT PRIMARY KEY,
    verdict TEXT NOT NULL,
    failure_mode TEXT,
    thinking_pattern TEXT,
    bug_type TEXT,
    notes TEXT,
    judge_split TEXT DEFAULT 'dev',
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_spans_session ON spans(session_id);
CREATE INDEX IF NOT EXISTS idx_spans_harness ON spans(harness);
CREATE INDEX IF NOT EXISTS idx_tool_calls_skill ON tool_calls(skill_name);
CREATE INDEX IF NOT EXISTS idx_tool_calls_harness ON tool_calls(harness);
CREATE INDEX IF NOT EXISTS idx_canary_runs_harness ON canary_runs(harness, suite_name);
CREATE INDEX IF NOT EXISTS idx_messages_session ON trace_messages(session_id, seq);
"""


def connect(db_path: Path | str) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_SQL)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(sessions)").fetchall()}
    if "reasoning_effort" not in cols:
        conn.execute("ALTER TABLE sessions ADD COLUMN reasoning_effort TEXT")
        conn.commit()
    return conn


def upsert_session(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    harness: str,
    model: str | None = None,
    reasoning_effort: str | None = None,
    cwd: str | None = None,
    started_at: str | None = None,
    ended_at: str | None = None,
    source_path: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO sessions (session_id, harness, model, reasoning_effort, cwd, started_at, ended_at, source_path)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(session_id) DO UPDATE SET
            model = COALESCE(excluded.model, sessions.model),
            reasoning_effort = COALESCE(excluded.reasoning_effort, sessions.reasoning_effort),
            cwd = COALESCE(excluded.cwd, sessions.cwd),
            started_at = CASE
                WHEN sessions.started_at IS NULL THEN excluded.started_at
                WHEN excluded.started_at IS NULL THEN sessions.started_at
                WHEN excluded.started_at < sessions.started_at THEN excluded.started_at
                ELSE sessions.started_at
            END,
            ended_at = CASE
                WHEN sessions.ended_at IS NULL THEN excluded.ended_at
                WHEN excluded.ended_at IS NULL THEN sessions.ended_at
                WHEN excluded.ended_at > sessions.ended_at THEN excluded.ended_at
                ELSE sessions.ended_at
            END,
            source_path = COALESCE(excluded.source_path, sessions.source_path)
        """,
        (session_id, harness, model, reasoning_effort, cwd, started_at, ended_at, source_path),
    )


def upsert_span(conn: sqlite3.Connection, span: dict[str, Any]) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO spans (
            span_id, trace_id, parent_span_id, session_id, harness, name, kind,
            model, status, start_ns, end_ns, duration_ms, input_tokens,
            output_tokens, cost, attributes_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            span["span_id"],
            span["trace_id"],
            span.get("parent_span_id"),
            span.get("session_id"),
            span["harness"],
            span["name"],
            span.get("kind"),
            span.get("model"),
            span.get("status"),
            span.get("start_ns"),
            span.get("end_ns"),
            span.get("duration_ms"),
            span.get("input_tokens"),
            span.get("output_tokens"),
            span.get("cost"),
            json.dumps(span.get("attributes") or {}, sort_keys=True),
        ),
    )


def upsert_tool_call(conn: sqlite3.Connection, call: dict[str, Any]) -> None:
    raw_err = call.get("error")
    if isinstance(raw_err, (dict, list)):
        err_text: str | None = json.dumps(raw_err, sort_keys=True)
    elif raw_err is None:
        err_text = None
    else:
        err_text = str(raw_err)
    conn.execute(
        """
        INSERT OR REPLACE INTO tool_calls (
            call_id, session_id, trace_id, harness, tool_name, skill_name,
            subagent_name, success, duration_ms, timestamp, error, metadata_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            call["call_id"],
            call.get("session_id"),
            call.get("trace_id"),
            call["harness"],
            call["tool_name"],
            call.get("skill_name"),
            call.get("subagent_name"),
            call.get("success"),
            call.get("duration_ms"),
            call.get("timestamp"),
            err_text,
            json.dumps(call.get("metadata") or {}, sort_keys=True),
        ),
    )


def insert_canary_run(conn: sqlite3.Connection, run: dict[str, Any]) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO canary_runs (
            run_id, suite_name, case_id, harness, model, status,
            checks_passed, checks_total, findings_json, ran_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run["run_id"],
            run["suite_name"],
            run["case_id"],
            run["harness"],
            run.get("model"),
            run["status"],
            run["checks_passed"],
            run["checks_total"],
            json.dumps(run.get("findings") or [], sort_keys=True),
            run["ran_at"],
        ),
    )


def upsert_trace_message(conn: sqlite3.Connection, msg: dict[str, Any]) -> None:
    content = str(msg.get("content") or "")
    if len(content) > 2000:
        content = content[:2000] + "\n...(truncated)"
    conn.execute(
        """
        INSERT OR REPLACE INTO trace_messages (
            msg_id, session_id, harness, seq, role, content, timestamp
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            msg["msg_id"],
            msg["session_id"],
            msg["harness"],
            int(msg["seq"]),
            msg["role"],
            content,
            msg.get("timestamp"),
        ),
    )


def upsert_annotation(conn: sqlite3.Connection, ann: dict[str, Any]) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO session_annotations (
            session_id, verdict, failure_mode, thinking_pattern,
            bug_type, notes, judge_split, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            ann["session_id"],
            ann["verdict"],
            ann.get("failure_mode"),
            ann.get("thinking_pattern"),
            ann.get("bug_type"),
            ann.get("notes"),
            ann.get("judge_split") or "dev",
            ann["updated_at"],
        ),
    )
