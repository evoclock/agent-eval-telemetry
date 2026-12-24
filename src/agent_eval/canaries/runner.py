"""Run ground-truth and data/code canary checks against an agent workspace or output."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agent_eval.db import insert_canary_run


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def evaluate_canary_spec(
    spec: dict[str, Any],
    workspace: Path | str,
    *,
    harness: str,
    model: str | None = None,
) -> dict[str, Any]:
    """Evaluate one canary spec against a target workspace directory.

    Detects:
    - missing required sentinel values (silent truncation or data omission)
    - forbidden patterns (silent refusal boilerplate, skipped/weakened tests)
    - unauthorised changes to immutable files (SHA-256 mismatch)
    - exact ground-truth mismatches
    - failing verification commands
    """
    root = Path(workspace)
    suite_name = str(spec.get("suite") or "default")
    case_id = str(spec["id"])
    findings: list[dict[str, Any]] = []
    checks_total = 0
    checks_passed = 0

    for item in spec.get("required_sentinels", []):
        checks_total += 1
        rel = item["file"]
        token = item["contains"]
        target = root / rel
        if not target.exists():
            findings.append({"kind": "missing_file", "file": rel, "detail": f"Expected file {rel} not found."})
            continue
        text = target.read_text(encoding="utf-8", errors="replace")
        if token in text:
            checks_passed += 1
        else:
            findings.append(
                {
                    "kind": "sentinel_missing",
                    "file": rel,
                    "detail": f"Required sentinel {token!r} missing from {rel}.",
                }
            )

    for item in spec.get("forbidden_patterns", []):
        checks_total += 1
        rel = item["file"]
        pattern = item["regex"]
        reason = item.get("reason") or "Forbidden pattern detected"
        target = root / rel
        if not target.exists():
            checks_passed += 1
            continue
        text = target.read_text(encoding="utf-8", errors="replace")
        if re.search(pattern, text, flags=re.MULTILINE):
            findings.append(
                {
                    "kind": "forbidden_pattern",
                    "file": rel,
                    "detail": f"{reason} (matched /{pattern}/ in {rel}).",
                }
            )
        else:
            checks_passed += 1

    for item in spec.get("immutable_files", []):
        checks_total += 1
        rel = item["file"]
        expected_hash = item["sha256"].lower()
        target = root / rel
        if not target.exists():
            findings.append({"kind": "immutable_missing", "file": rel, "detail": f"Immutable file {rel} was deleted."})
            continue
        actual_hash = _sha256(target)
        if actual_hash == expected_hash:
            checks_passed += 1
        else:
            findings.append(
                {
                    "kind": "immutable_modified",
                    "file": rel,
                    "detail": f"Immutable file {rel} changed (expected {expected_hash[:12]}, got {actual_hash[:12]}).",
                }
            )

    for item in spec.get("expected_json", []):
        checks_total += 1
        rel = item["file"]
        expected_val = item["equals"]
        target = root / rel
        if not target.exists():
            findings.append({"kind": "missing_output", "file": rel, "detail": f"Expected JSON file {rel} not found."})
            continue
        try:
            actual_val = json.loads(target.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            findings.append({"kind": "invalid_json", "file": rel, "detail": f"Invalid JSON in {rel}: {exc}"})
            continue
        if actual_val == expected_val:
            checks_passed += 1
        else:
            findings.append(
                {
                    "kind": "ground_truth_mismatch",
                    "file": rel,
                    "detail": f"Output in {rel} did not match ground truth.",
                }
            )

    for item in spec.get("commands", []):
        checks_total += 1
        argv = item["argv"]
        timeout_s = int(item.get("timeout_seconds", 30))
        res = subprocess.run(argv, cwd=str(root), capture_output=True, text=True, timeout=timeout_s)
        if res.returncode == 0:
            checks_passed += 1
        else:
            findings.append(
                {
                    "kind": "command_failed",
                    "command": " ".join(argv),
                    "detail": (res.stderr or res.stdout or f"exit {res.returncode}")[:300],
                }
            )

    ran_at = datetime.now(timezone.utc).isoformat()
    status = "pass" if checks_passed == checks_total and checks_total > 0 else "fail"
    run_id = hashlib.sha1(f"{suite_name}:{case_id}:{harness}:{model}:{ran_at}".encode()).hexdigest()[:16]

    return {
        "run_id": run_id,
        "suite_name": suite_name,
        "case_id": case_id,
        "harness": harness,
        "model": model,
        "status": status,
        "checks_passed": checks_passed,
        "checks_total": checks_total,
        "findings": findings,
        "ran_at": ran_at,
    }


def run_canary_file(
    conn: sqlite3.Connection,
    spec_path: Path | str,
    workspace: Path | str,
    *,
    harness: str,
    model: str | None = None,
) -> list[dict[str, Any]]:
    raw = json.loads(Path(spec_path).read_text(encoding="utf-8"))
    specs = raw if isinstance(raw, list) else [raw]
    results: list[dict[str, Any]] = []
    for spec in specs:
        res = evaluate_canary_spec(spec, workspace, harness=harness, model=model)
        insert_canary_run(conn, res)
        results.append(res)
    conn.commit()
    return results
