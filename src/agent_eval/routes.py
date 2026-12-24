"""Per-session prescribed route evaluator.

Checks whether an agent session followed an expected sequence of skills, subagents,
and tool milestones (rather than only tallying global skill counts).
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any


def load_route_spec(spec_path: Path | str) -> dict[str, Any]:
    return json.loads(Path(spec_path).read_text(encoding="utf-8"))


def _matches_step(event: dict[str, Any], matcher: dict[str, Any]) -> bool:
    if "skill" in matcher:
        val = event.get("skill_name") or ""
        if not re.search(str(matcher["skill"]), val, re.IGNORECASE):
            return False
    if "subagent" in matcher:
        val = event.get("subagent_name") or ""
        if not re.search(str(matcher["subagent"]), val, re.IGNORECASE):
            return False
    if "tool" in matcher:
        val = event.get("tool_name") or ""
        if not re.search(str(matcher["tool"]), val, re.IGNORECASE):
            return False
    return bool(matcher)


def _step_label(event: dict[str, Any]) -> str:
    if event.get("skill_name"):
        return f"skill:{event['skill_name']}"
    if event.get("subagent_name"):
        return f"subagent:{event['subagent_name']}"
    return f"tool:{event.get('tool_name') or 'unknown'}"


def compress_route(events: list[dict[str, Any]], max_items: int = 24) -> list[str]:
    """Collapse consecutive identical steps into a readable chronological route."""
    seq: list[str] = []
    for ev in events:
        lbl = _step_label(ev)
        if not seq or seq[-1] != lbl:
            seq.append(lbl)
    if len(seq) > max_items:
        return seq[: max_items - 1] + [f"...(+{len(seq) - max_items + 1} more)"]
    return seq


def evaluate_session_events(
    session_id: str,
    harness: str,
    events: list[dict[str, Any]],
    spec: dict[str, Any],
) -> dict[str, Any]:
    """Grade one session's ordered tool/skill/subagent events against a route spec."""
    route_name = str(spec.get("name") or "default-route")
    expected_seq: list[dict[str, Any]] = spec.get("expected_sequence") or []
    ordering_rules: list[dict[str, Any]] = spec.get("ordering_rules") or []
    forbidden_steps: list[dict[str, Any]] = spec.get("forbidden_steps") or []

    observed_route = compress_route(events)
    skills_used = sorted({str(e["skill_name"]) for e in events if e.get("skill_name")})

    # Check if any step in the route spec's trigger or expected sequence appeared
    trigger = spec.get("trigger")
    triggered = True
    if trigger:
        triggered = any(_matches_step(ev, trigger) for ev in events)
    elif expected_seq:
        triggered = any(
            _matches_step(ev, step.get("match", step))
            for step in expected_seq
            for ev in events
        )

    missing_steps: list[str] = []
    violations: list[str] = []
    matched_positions: list[tuple[str, int]] = []

    cursor = 0
    for idx, step in enumerate(expected_seq):
        matcher = step.get("match", step)
        label = str(step.get("label") or json.dumps(matcher))
        required = bool(step.get("required", True))
        found_at = None
        for pos in range(cursor, len(events)):
            if _matches_step(events[pos], matcher):
                found_at = pos
                break
        if found_at is not None:
            matched_positions.append((label, found_at))
            cursor = found_at + 1
        else:
            # Check if it occurred earlier (out of order)
            earlier = next((i for i, ev in enumerate(events) if _matches_step(ev, matcher)), None)
            if earlier is not None:
                violations.append(f"Step '{label}' occurred out of order (index {earlier}, expected after {cursor})")
            elif required:
                missing_steps.append(label)

    for rule in ordering_rules:
        rule_label = str(rule.get("label") or "ordering rule")
        if "before" in rule and "require" in rule:
            target_idx = next((i for i, ev in enumerate(events) if _matches_step(ev, rule["before"])), None)
            if target_idx is not None:
                req_idx = next((i for i, ev in enumerate(events) if _matches_step(ev, rule["require"])), None)
                if req_idx is None or req_idx > target_idx:
                    violations.append(f"{rule_label}: required step did not run before target")
        if "after" in rule and "require" in rule:
            target_indices = [i for i, ev in enumerate(events) if _matches_step(ev, rule["after"])]
            if target_indices:
                last_target = target_indices[-1]
                req_after = any(_matches_step(ev, rule["require"]) for ev in events[last_target + 1 :])
                if not req_after:
                    violations.append(f"{rule_label}: required step did not run after final target")

    for forb in forbidden_steps:
        matcher = forb.get("match", forb)
        reason = str(forb.get("reason") or f"Forbidden step matched {matcher}")
        if any(_matches_step(ev, matcher) for ev in events):
            violations.append(reason)

    if not triggered and not violations:
        verdict = "untriggered"
    elif not missing_steps and not violations:
        verdict = "compliant"
    elif violations:
        verdict = "deviated"
    else:
        verdict = "partial"

    return {
        "session_id": session_id,
        "harness": harness,
        "route_name": route_name,
        "verdict": verdict,
        "skills_used": skills_used,
        "step_count": len(events),
        "observed_route": observed_route,
        "missing_steps": missing_steps,
        "violations": violations,
    }


def evaluate_all_sessions(
    conn: sqlite3.Connection,
    spec: dict[str, Any],
    *,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Evaluate recent sessions in SQLite against a prescribed route spec."""
    sessions = conn.execute(
        """
        SELECT session_id, harness, model, reasoning_effort
        FROM sessions
        ORDER BY COALESCE(started_at, ended_at, '') DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()

    results: list[dict[str, Any]] = []
    for row in sessions:
        sid = row["session_id"]
        harness = row["harness"]
        events = [
            dict(r)
            for r in conn.execute(
                """
                SELECT tool_name, skill_name, subagent_name, success, timestamp
                FROM tool_calls
                WHERE session_id = ?
                ORDER BY COALESCE(timestamp, '') ASC, rowid ASC
                """,
                (sid,),
            ).fetchall()
        ]
        ev_res = evaluate_session_events(sid, harness, events, spec)
        ev_res["model"] = row["model"] or "-"
        ev_res["reasoning_effort"] = row["reasoning_effort"] or "-"
        results.append(ev_res)
    return results
