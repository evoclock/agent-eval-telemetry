"""Deterministic text sanitiser for transcripts, span attributes, and judge exports.

Redacts secrets, PII, local user paths, and configurable candid/controversial phrases
before data is embedded in shareable HTML dashboards or LLM-judge datasets.

Detection is regex-based and best effort: it catches well-known credential formats
and a few PII shapes, but cannot guarantee that every secret or piece of personal
data is removed.

Pattern sources (adapted, not vendored):
- evoclock/hillstar-orchestrator utils/credential_redactor.py (AGPL-3.0-only,
  Julen's own repo; itself partly based on Warp's secret redaction list).
- gitleaks default configuration (MIT), https://github.com/gitleaks/gitleaks,
  which Aikido's secret scanning also builds on.
- secrets-patterns-db (CC-BY-SA-4.0), https://github.com/mazen160/secrets-patterns-db,
  consulted for coverage of common token formats.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

_CS = ""  # case-sensitive
_CIS = "is"  # case-insensitive, dot matches newlines

_OCTET = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"

DEFAULT_RULES: list[dict[str, str]] = [
    # ---- Private keys and structured credentials -------------------------------
    {
        "name": "private_key",
        "pattern": (
            r"-----BEGIN[ A-Z0-9_-]{0,40}PRIVATE KEY(?: BLOCK)?-----"
            r"[\s\S]*?"
            r"-----END[ A-Z0-9_-]{0,40}PRIVATE KEY(?: BLOCK)?-----"
        ),
        "replacement": "[REDACTED:private-key]",
        "flags": _CIS,
    },
    {
        "name": "jwt",
        "pattern": r"(?<![A-Za-z0-9_\-])eyJ[A-Za-z0-9_\-]{5,}\.eyJ[A-Za-z0-9_\-]{5,}\.[A-Za-z0-9_\-]{5,}",
        "replacement": "[REDACTED:jwt]",
    },
    {
        "name": "auth_header",
        "pattern": (
            r"(?P<keep>\b(?:authorization|proxy-authorization)[\"']?\s*[:=]\s*[\"']?"
            r"(?:(?:bearer|basic|token|digest)\s+)?)"
            r"(?!\[REDACTED)(?!(?:bearer|basic|token|digest)\b)[A-Za-z0-9\-._~+/=]{8,}"
        ),
        "replacement": r"\g<keep>[REDACTED:auth-header]",
        "callback": "skip_plain_word",
    },
    {
        "name": "bearer_token",
        "pattern": r"(?P<keep>\b(?:bearer|basic)\s+)(?!\[REDACTED)[A-Za-z0-9\-._~+/=]{16,}",
        "replacement": r"\g<keep>[REDACTED:bearer-token]",
    },
    # ---- Provider-specific tokens (specific prefixes before generic ones) ------
    {
        "name": "anthropic_key",
        "pattern": r"(?<![A-Za-z0-9_\-])sk-ant-[A-Za-z0-9_\-]{20,}",
        "replacement": "[REDACTED:anthropic-key]",
    },
    {
        "name": "openai_key",
        "pattern": r"(?<![A-Za-z0-9_\-])sk-(?:(?:proj|svcacct|admin)-)?[A-Za-z0-9_\-]{20,}",
        "replacement": "[REDACTED:openai-key]",
    },
    {
        "name": "stripe_key",
        "pattern": r"\b(?:(?:sk|rk)_(?:live|test|prod)|whsec)_[A-Za-z0-9]{16,}\b",
        "replacement": "[REDACTED:stripe-key]",
    },
    {
        "name": "github_token",
        "pattern": r"\b(?:gh[pousr]_[A-Za-z0-9]{36,255}|github_pat_[A-Za-z0-9_]{22,255})\b",
        "replacement": "[REDACTED:github-token]",
    },
    {
        "name": "gitlab_token",
        "pattern": (
            r"\b(?:glpat-[A-Za-z0-9_\-]{20,}|gl(?:dt|rt|cbt|ptt|ft|imt|agent|soat|oas|ffct)-[A-Za-z0-9_\-]{20,})\b"
        ),
        "replacement": "[REDACTED:gitlab-token]",
    },
    {
        "name": "slack_token",
        "pattern": r"\bxox[abpers]-[A-Za-z0-9\-]{10,}|\bxapp-\d-[A-Za-z0-9\-]{10,}",
        "replacement": "[REDACTED:slack-token]",
    },
    {
        "name": "slack_webhook",
        "pattern": r"https://hooks\.slack\.com/(?:services|workflows|triggers)/[A-Za-z0-9+/=_\-]{20,}",
        "replacement": "[REDACTED:slack-webhook]",
    },
    {
        "name": "huggingface_token",
        "pattern": r"\bhf_[A-Za-z0-9]{30,}\b",
        "replacement": "[REDACTED:huggingface-token]",
    },
    {
        "name": "aws_access_key_id",
        "pattern": r"\b(?:A3T[A-Z0-9]|AKIA|ASIA|ABIA|ACCA)[A-Z2-7]{16}\b",
        "replacement": "[REDACTED:aws-access-key-id]",
        "flags": _CS,
    },
    {
        "name": "aws_secret_access_key",
        "pattern": (
            r"(?P<keep>\baws_?secret_?(?:access_?)?key[\"']?\s*[:=]\s*[\"']?)"
            r"(?!\[REDACTED)[A-Za-z0-9/+=]{40}"
        ),
        "replacement": r"\g<keep>[REDACTED:aws-secret-access-key]",
    },
    {
        "name": "google_api_key",
        "pattern": r"\bAIza[0-9A-Za-z_\-]{35}",
        "replacement": "[REDACTED:google-api-key]",
        "flags": _CS,
    },
    {
        "name": "google_oauth_client",
        "pattern": r"\b\d{6,}-[0-9A-Za-z_\-]{32}\.apps\.googleusercontent\.com\b",
        "replacement": "[REDACTED:google-oauth-client]",
    },
    {
        "name": "cloudflare_token",
        "pattern": (
            r"(?P<keep>\bcloudflare[\w .\-]{0,30}?(?:api[ _\-]?)?(?:token|key)[\"']?\s*[:=]\s*[\"']?)"
            r"(?!\[REDACTED)[A-Za-z0-9_\-]{30,}"
        ),
        "replacement": r"\g<keep>[REDACTED:cloudflare-token]",
    },
    {
        "name": "npm_token",
        "pattern": r"\bnpm_[A-Za-z0-9]{36}\b",
        "replacement": "[REDACTED:npm-token]",
    },
    {
        "name": "pypi_token",
        "pattern": r"\bpypi-AgEIcHlwaS5vcmc[A-Za-z0-9_\-]{50,}",
        "replacement": "[REDACTED:pypi-token]",
        "flags": _CS,
    },
    {
        "name": "sendgrid_key",
        "pattern": r"\bSG\.[A-Za-z0-9_\-]{16,}\.[A-Za-z0-9_\-]{16,}\b",
        "replacement": "[REDACTED:sendgrid-key]",
        "flags": _CS,
    },
    {
        "name": "digitalocean_token",
        "pattern": r"\bdo[por]_v1_[a-f0-9]{64}\b",
        "replacement": "[REDACTED:digitalocean-token]",
    },
    {
        "name": "shopify_token",
        "pattern": r"\bshp(?:at|ca|pa|ss)_[a-fA-F0-9]{32}\b",
        "replacement": "[REDACTED:shopify-token]",
    },
    # Legacy rule name kept so existing local overrides that target it still apply.
    {
        "name": "secret_token",
        "pattern": r"\b(?:gh[pousr]|sk|xox[baprs])_[A-Za-z0-9_\-]{12,}\b",
        "replacement": "[REDACTED:secret]",
    },
    {
        "name": "url_credentials",
        "pattern": (
            r"(?P<keep>\b[a-z][a-z0-9+.\-]*://[^\s/:@\"'<>]+:)"
            r"(?!\[REDACTED)[^\s/@\"'<>]+(?=@)"
        ),
        "replacement": r"\g<keep>[REDACTED:url-credentials]",
    },
    # ---- Generic key/value assignments (after specific formats) -----------------
    {
        "name": "generic_secret_assignment",
        "pattern": (
            r"(?P<keep>(?<![\w\-])[\w.\-]*"
            r"(?:api[_\-]?key|apikey|secret|passw(?:or)?d|passwd|pwd|token|credentials?|private[_\-]?key|access[_\-]?key)"
            r"(?:_[\w\-]*|[.\-][\w.\-]*)?[\"']?\s*[:=]\s*)"
            r"(?P<q>[\"'])?(?P<val>(?!\[REDACTED)[^\s\"',;)\]\}]{6,})"
        ),
        "replacement": r"\g<keep>\g<q>[REDACTED:secret-assignment]",
    },
    # ---- PII and local identifiers ----------------------------------------------
    {
        "name": "email",
        "pattern": r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b",
        "replacement": "[REDACTED:email]",
    },
    {
        "name": "user_home_path",
        "pattern": r"/(?:Users|home)/(?!\[)[A-Za-z0-9._\-]+(?![A-Za-z0-9._\-])",
        "replacement": "~",
    },
    {
        "name": "windows_user_home_path",
        "pattern": r"\b[A-Za-z]:\\{1,2}Users\\{1,2}(?!\[)[A-Za-z0-9._\-]+",
        "replacement": "~",
    },
    {
        "name": "tailscale_hostname",
        "pattern": r"\b(?:[a-z0-9](?:[a-z0-9\-]{0,61}[a-z0-9])?\.){1,4}ts\.net\b",
        "replacement": "[REDACTED:tailscale-host]",
    },
    {
        "name": "ipv4_address",
        "pattern": rf"(?<![\w.\-]){_OCTET}(?:\.{_OCTET}){{3}}(?![\w\-]*\.\d)(?!\w)(?!\.\w)",
        "replacement": "[REDACTED:ip]",
    },
    {
        "name": "ipv6_address",
        "pattern": (
            r"(?<![\w:.\[])(?:"
            r"(?:[0-9a-f]{1,4}:){7}[0-9a-f]{1,4}"
            r"|(?:[0-9a-f]{1,4}:){1,6}(?::[0-9a-f]{1,4}){1,6}"
            r"|(?:[0-9a-f]{1,4}:){1,7}:"
            r"|::(?:(?:ffff:)?(?:\d{1,3}\.){3}\d{1,3}|[0-9a-f]{1,4})"
            r")(?![\w:])(?!:\w)"
        ),
        "replacement": "[REDACTED:ip]",
    },
    {
        "name": "phone_number",
        "pattern": r"(?<![\w+])\+[1-9]\d{0,2}(?:[\s.\-]?\(?\d{1,4}\)?){2,5}(?![\w\-])",
        "replacement": "[REDACTED:phone]",
    },
    # ---- Tone / candid language (editable in fixtures/sanitize_rules.json) -----
    {
        "name": "candid_language",
        "pattern": r"[^.!?\n]*\b(?:myopic|idiotic|stupid|braindead|incompetent|useless policy|broken policy|do not trust|don't trust)\b[^.!?\n]*[.!?]?",
        "replacement": "[REDACTED:candid-remark]",
    },
    {
        "name": "profanity",
        "pattern": r"\b(?:damn(?:ed)?|hell|shit|fuck(?:ing)?|crap|bullshit|bastard)\b",
        "replacement": "[REDACTED:tone]",
    },
]

_FLAG_CHARS = {"i": re.IGNORECASE, "s": re.DOTALL, "m": re.MULTILINE, "x": re.VERBOSE, "a": re.ASCII}


def _rule_flags(rule: dict[str, Any]) -> int:
    """Translate an optional per-rule ``flags`` string ("i", "s", "is", "" ...) to re flags.

    Rules without ``flags`` keep the historical behaviour: case-insensitive matching.
    """
    spec = rule.get("flags")
    if spec is None:
        return re.IGNORECASE
    flags = 0
    for ch in str(spec).lower():
        flags |= _FLAG_CHARS.get(ch, 0)
    return flags


def _normalise_rule(item: dict[str, Any]) -> dict[str, str]:
    rule = {
        "name": str(item["name"]),
        "pattern": str(item["pattern"]),
        "replacement": str(item["replacement"]),
    }
    if item.get("flags") is not None:
        rule["flags"] = str(item["flags"])
    return rule


def load_sanitize_rules(rules_path: Path | str | None = None) -> list[dict[str, str]]:
    """Load default sanitisation rules merged with optional project and local user rule files.

    A rule whose name matches an earlier rule replaces it in place, so ordering
    (specific secrets before generic assignments) is preserved. Rules may carry an
    optional ``flags`` field; without it matching is case-insensitive.
    """
    rules: list[dict[str, str]] = [dict(r) for r in DEFAULT_RULES]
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

    for path in candidates:
        if not path.exists():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        for item in data.get("rules", []):
            if not (item.get("name") and item.get("pattern") and item.get("replacement")):
                continue
            new_rule = _normalise_rule(item)
            idx = next((i for i, r in enumerate(rules) if r["name"] == new_rule["name"]), None)
            if idx is None:
                rules.append(new_rule)
            else:
                rules[idx] = new_rule
    return rules


# Values that follow a key/password/token label but are plainly not secrets.
_PLACEHOLDER_VALUE = re.compile(
    r"^(?:"
    r"\[|<|\{|\$|\*+$"
    r"|(?:true|false|null|none|nil|undefined|required|optional|yes|no|string|str|int|bool|boolean|"
    r"number|password|passwd|secret|token|value|default|changeme|example|placeholder|redacted|hidden|"
    r"self|env|environ|getenv)\b"
    r")",
    re.IGNORECASE,
)


def _generic_assignment_sub(match: re.Match[str]) -> str:
    val = match.group("val")
    if _PLACEHOLDER_VALUE.match(val):
        return match.group(0)
    # Code rather than a literal secret: calls, indexing, regexes, template strings.
    if re.search(r"[(\[{}$\\^|]", val) or val.startswith(("os.", "process.", "sys.")):
        return match.group(0)
    # PWD is the shell's current-directory variable, not a password.
    key = match.group("keep")
    if re.search(r"(?<![A-Za-z])PWD[\x22\x27]?\s*[:=]", key) and val.startswith(("/", "~", "$")):
        return match.group(0)
    # Plain words (all lower, all upper, or Capitalised) are treated as prose, not secrets.
    if val.isalpha() and (val.islower() or val.isupper() or val.istitle()):
        return match.group(0)
    has_digit = bool(re.search(r"\d", val))
    has_symbol = bool(re.search(r"[_\-./+=]", val))
    mixed_case = bool(re.search(r"[a-z]", val) and re.search(r"[A-Z]", val))
    if not (has_digit or has_symbol or mixed_case):
        return match.group(0)
    q = match.group("q") or ""
    return f"{match.group('keep')}{q}[REDACTED:secret-assignment]"


def _ipv6_sub(match: re.Match[str]) -> str:
    text = match.group(0)
    # Python/NumPy slices such as [::9] or [1::2] (also when the bracket was stripped).
    if "::" in text and re.fullmatch(r"[0-9:]*", text):
        before = match.string[: match.start()].rstrip()
        after = match.string[match.end() :].lstrip()
        if "[" in before[-40:] and not before.endswith(("'", '"')):
            return text
        if after.startswith("]"):
            return text
    return "[REDACTED:ip]"


# Four-part dotted versions (Java/Adoptium runtimes, some package versions) look like IPv4.
_VERSION_CONTEXT = re.compile(
    r"(?:version|adoptium|temurin|jdk|jre|java|openjdk|python|node(?:\.js)?|ruby|release)\W{0,6}$",
    re.IGNORECASE,
)


def _skip_plain_word_sub(match: re.Match[str]) -> str:
    value = match.group(0)[len(match.group("keep")) :]
    if value.isalpha() and (value.islower() or value.istitle()):
        return match.group(0)
    return f"{match.group('keep')}[REDACTED:auth-header]"


def _ipv4_sub(match: re.Match[str]) -> str:
    pre = match.string[max(0, match.start() - 24) : match.start()]
    if _VERSION_CONTEXT.search(pre):
        return match.group(0)
    return "[REDACTED:ip]"


def _phone_sub(match: re.Match[str]) -> str:
    digits = re.sub(r"\D", "", match.group(0))
    if 8 <= len(digits) <= 15:
        return "[REDACTED:phone]"
    return match.group(0)


# ---------------------------------------------------------------------------
# Optional Microsoft Presidio backend for PII that regexes handle badly
# (person names, locations, national IDs, card numbers, ...). Off by default.
# ---------------------------------------------------------------------------

PRESIDIO_ENV = "AGENT_EVAL_SANITIZE_PRESIDIO"
PRESIDIO_ENTITIES_ENV = "AGENT_EVAL_PRESIDIO_ENTITIES"
DEFAULT_PRESIDIO_ENTITIES = [
    "PERSON",
    "LOCATION",
    "PHONE_NUMBER",
    "CREDIT_CARD",
    "IBAN_CODE",
    "US_SSN",
    "US_BANK_NUMBER",
    "US_PASSPORT",
    "US_DRIVER_LICENSE",
    "UK_NHS",
    "MEDICAL_LICENSE",
    "CRYPTO",
]
_presidio_engine: Any = None
_presidio_warned = False


def presidio_available() -> bool:
    """Return True if presidio-analyzer and presidio-anonymizer can be imported."""
    try:
        import presidio_analyzer  # noqa: F401
        import presidio_anonymizer  # noqa: F401
    except Exception:
        return False
    return True


def _presidio_requested(use_presidio: bool | None) -> bool:
    if use_presidio is not None:
        return use_presidio
    return os.environ.get(PRESIDIO_ENV, "").strip().lower() in {"1", "true", "yes", "on"}


def _get_presidio() -> Any:
    global _presidio_engine, _presidio_warned
    if _presidio_engine is not None:
        return _presidio_engine
    try:
        from presidio_analyzer import AnalyzerEngine
        from presidio_anonymizer import AnonymizerEngine

        _presidio_engine = (AnalyzerEngine(), AnonymizerEngine())
    except Exception as exc:  # not installed, or spaCy model missing
        if not _presidio_warned:
            log.warning(
                "Presidio sanitisation requested but unavailable (%s); using regex rules only. "
                "Install with: pip install 'agent-eval-telemetry[presidio]' && "
                "python -m spacy download en_core_web_lg",
                exc,
            )
            _presidio_warned = True
        _presidio_engine = False
    return _presidio_engine


def _presidio_sanitize(text: str, hits: list[str]) -> str:
    engines = _get_presidio()
    if not engines:
        return text
    analyzer, anonymizer = engines
    entities_env = os.environ.get(PRESIDIO_ENTITIES_ENV, "").strip()
    entities = [e.strip() for e in entities_env.split(",") if e.strip()] or DEFAULT_PRESIDIO_ENTITIES
    try:
        from presidio_anonymizer.entities import OperatorConfig

        results = analyzer.analyze(text=text, language="en", entities=entities)
        # Leave spans that the regex rules already redacted alone.
        results = [r for r in results if "[REDACTED" not in text[r.start : r.end]]
        if not results:
            return text
        operators = {
            e: OperatorConfig("replace", {"new_value": f"[REDACTED:presidio-{e.lower().replace('_', '-')}]"})
            for e in {r.entity_type for r in results}
        }
        out = anonymizer.anonymize(text=text, analyzer_results=results, operators=operators).text
    except Exception as exc:
        log.warning("Presidio sanitisation failed (%s); keeping regex-only output.", exc)
        return text
    for r in results:
        name = f"presidio:{r.entity_type}"
        if name not in hits:
            hits.append(name)
    return out


def _sub_count(pattern: str, repl: Any, text: str, flags: int) -> tuple[str, int]:
    count = 0

    def _wrapped(m: re.Match[str]) -> str:
        nonlocal count
        res = repl(m)
        if res != m.group(0):
            count += 1
        return res

    return re.sub(pattern, _wrapped, text, flags=flags), count


def sanitize_text(
    text: str,
    rules: list[dict[str, str]] | None = None,
    use_presidio: bool | None = None,
) -> tuple[str, list[str]]:
    """Apply all sanitisation rules to a string and return (clean_text, triggered_rule_names).

    ``use_presidio``: None (default) follows the ``AGENT_EVAL_SANITIZE_PRESIDIO``
    environment variable; True/False forces the optional Presidio PII pass on/off.
    """
    if not text:
        return text, []
    active = rules if rules is not None else load_sanitize_rules()
    out = text
    hits: list[str] = []
    for rule in active:
        flags = _rule_flags(rule)
        name = rule["name"]
        try:
            if name == "generic_secret_assignment":
                new_out, n = _sub_count(rule["pattern"], _generic_assignment_sub, out, flags)
            elif rule.get("callback") == "skip_plain_word":
                new_out, n = _sub_count(rule["pattern"], _skip_plain_word_sub, out, flags)
            elif name == "ipv6_address":
                new_out, n = _sub_count(rule["pattern"], _ipv6_sub, out, flags)
            elif name == "ipv4_address":
                new_out, n = _sub_count(rule["pattern"], _ipv4_sub, out, flags)
            elif name == "phone_number":
                new_out, n = _sub_count(rule["pattern"], _phone_sub, out, flags)
            else:
                new_out, n = re.subn(rule["pattern"], rule["replacement"], out, flags=flags)
        except re.error as exc:
            log.warning("Skipping invalid sanitisation rule %s: %s", name, exc)
            continue
        if n > 0 and new_out != out:
            hits.append(name)
            out = new_out
    if _presidio_requested(use_presidio):
        out = _presidio_sanitize(out, hits)
    return out, hits


def sanitize_database(
    conn: sqlite3.Connection,
    rules: list[dict[str, str]] | None = None,
    use_presidio: bool | None = None,
) -> dict[str, int]:
    """Scrub trace_messages and span attributes in place inside SQLite."""
    active = rules if rules is not None else load_sanitize_rules()
    msgs_updated = 0
    spans_updated = 0

    rows = conn.execute("SELECT msg_id, content FROM trace_messages").fetchall()
    for r in rows:
        clean, hits = sanitize_text(r["content"], active, use_presidio=use_presidio)
        if hits:
            conn.execute(
                "UPDATE trace_messages SET content = ? WHERE msg_id = ?",
                (clean, r["msg_id"]),
            )
            msgs_updated += 1

    s_rows = conn.execute("SELECT span_id, attributes_json FROM spans WHERE attributes_json IS NOT NULL").fetchall()
    for r in s_rows:
        clean, hits = sanitize_text(r["attributes_json"], active, use_presidio=use_presidio)
        if hits:
            conn.execute(
                "UPDATE spans SET attributes_json = ? WHERE span_id = ?",
                (clean, r["span_id"]),
            )
            spans_updated += 1

    conn.commit()
    return {"messages_redacted": msgs_updated, "spans_redacted": spans_updated}
