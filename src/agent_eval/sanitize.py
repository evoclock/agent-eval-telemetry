"""Deterministic text sanitiser for transcripts, span attributes, and judge exports.

Redacts secrets, PII, local user paths, and configurable candid/controversial phrases
before data is embedded in shareable HTML dashboards or LLM-judge datasets.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

DEFAULT_RULES: list[dict[str, str]] = [
    {
        "name": "secret_token",
        "pattern": r"\b(?:ghp|gho|ghu|ghs|ghr|sk|xoxb|xoxp)_[A-Za-z0-9_\-]{12,}\b",
        "replacement": "[REDACTED:secret]",
    },
    {
        "name": "email",
        "pattern": r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b",
        "replacement": "[REDACTED:email]",
    },
    {
        "name": "user_home_path",
        "pattern": r"/(?:Users|home)/[A-Za-z0-9._\-]+/",
        "replacement": "~/",
    },
    {
        "name": "candid_org_critique",
        "pattern": r"[^.!?\n]*\b(?:myopic|idiotic|stupid|braindead|incompetent|useless policy|broken policy|do not trust|don't trust)\b[^.!?\n]*[.!?]?",
        "replacement": "[REDACTED:candid-remark]",
    },
    {
        "name": "profanity",
        "pattern": r"\b(?:damn(?:ed)?|hell|shit|fuck(?:ing)?|crap|bullshit|bastard)\b",
        "replacement": "[REDACTED:tone]",
    },
]


def load_sanitize_rules(rules_path: Path | str | None = None) -> list[dict[str, str]]:
    """Load default sanitisation rules merged with optional project and local user rule files."""
    rules: list[dict[str, str]] = list(DEFAULT_RULES)
    candidates: list[Path] = []
    if rules_path:
        candidates.append(Path(rules_path))
    else:
        repo_default = Path(__file__).resolve().parents[2] / "fixtures" / "sanitize_rules.json"
        if repo_default.exists():
            candidates.append(repo_default)
    local_override = Path.home() / ".agent-eval" / "sanitize_rules.local.json"
    if local_override.exists():
        candidates.append(local_override)

    seen_names = {r["name"] for r in rules}
    for path in candidates:
        if not path.exists():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        for item in data.get("rules", []):
            if item.get("name") and item.get("pattern") and item.get("replacement"):
                if item["name"] in seen_names:
                    rules = [r for r in rules if r["name"] != item["name"]]
                rules.append(
                    {
                        "name": str(item["name"]),
                        "pattern": str(item["pattern"]),
                        "replacement": str(item["replacement"]),
                    }
                )
                seen_names.add(str(item["name"]))
    return rules


def sanitize_text(
    text: str,
    rules: list[dict[str, str]] | None = None,
) -> tuple[str, list[str]]:
    """Apply all sanitisation rules to a string and return (clean_text, triggered_rule_names)."""
    if not text:
        return text, []
    active = rules if rules is not None else load_sanitize_rules()
    out = text
    hits: list[str] = []
    for rule in active:
        new_out, n = re.subn(rule["pattern"], rule["replacement"], out, flags=re.IGNORECASE)
        if n > 0:
            hits.append(rule["name"])
            out = new_out
    return out, hits


def sanitize_database(
    conn: sqlite3.Connection,
    rules: list[dict[str, str]] | None = None,
) -> dict[str, int]:
    """Scrub trace_messages and span attributes in place inside SQLite."""
    active = rules if rules is not None else load_sanitize_rules()
    msgs_updated = 0
    spans_updated = 0

    rows = conn.execute("SELECT msg_id, content FROM trace_messages").fetchall()
    for r in rows:
        clean, hits = sanitize_text(r["content"], active)
        if hits:
            conn.execute(
                "UPDATE trace_messages SET content = ? WHERE msg_id = ?",
                (clean, r["msg_id"]),
            )
            msgs_updated += 1

    s_rows = conn.execute("SELECT span_id, attributes_json FROM spans WHERE attributes_json IS NOT NULL").fetchall()
    for r in s_rows:
        clean, hits = sanitize_text(r["attributes_json"], active)
        if hits:
            conn.execute(
                "UPDATE spans SET attributes_json = ? WHERE span_id = ?",
                (clean, r["span_id"]),
            )
            spans_updated += 1

    conn.commit()
    return {"messages_redacted": msgs_updated, "spans_redacted": spans_updated}
