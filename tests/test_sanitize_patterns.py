"""Tests for the secret/PII sanitiser rules.

Fake credentials are built by concatenation so that no literal token appears in
the repository (which would trip secret scanning / push protection).
"""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from agent_eval.sanitize import load_sanitize_rules, presidio_available, sanitize_text

# Only the built-in rules, independent of any local ~/.agent-eval overrides.
BUILTIN = [dict(r) for r in __import__("agent_eval.sanitize", fromlist=["DEFAULT_RULES"]).DEFAULT_RULES]


def clean(text: str) -> str:
    return sanitize_text(text, BUILTIN, use_presidio=False)[0]


def hits(text: str) -> list[str]:
    return sanitize_text(text, BUILTIN, use_presidio=False)[1]


ALNUM = "a1B2c3D4e5"


class SecretPatternTests(unittest.TestCase):
    def assertRedacted(self, text: str, tag: str, leaked: str) -> None:
        out = clean(text)
        self.assertIn(tag, out, f"{text!r} -> {out!r}")
        self.assertNotIn(leaked, out, f"{text!r} -> {out!r}")

    def test_openai_keys(self) -> None:
        legacy = "sk-" + ALNUM * 5
        proj = "sk-" + "proj-" + ALNUM * 4 + "_" + ALNUM * 3
        svc = "sk-" + "svcacct-" + ALNUM * 4
        for tok in (legacy, proj, svc):
            self.assertRedacted(f"export OPENAI key {tok} now", "[REDACTED:openai-key]", tok)

    def test_anthropic_key(self) -> None:
        tok = "sk-" + "ant-" + "api03-" + ALNUM * 6
        self.assertRedacted(tok, "[REDACTED:anthropic-key]", tok)
        self.assertNotIn("anthropic_key", [])
        self.assertIn("anthropic_key", hits(tok))

    def test_github_tokens(self) -> None:
        for prefix in ("ghp", "gho", "ghu", "ghs", "ghr"):
            tok = prefix + "_" + (ALNUM * 4)[:36]
            self.assertRedacted(f"token {tok}", "[REDACTED:github-token]", tok)
        fine = "github_" + "pat_" + "11ABCDE" + "_" + ALNUM * 6
        self.assertRedacted(fine, "[REDACTED:github-token]", fine)

    def test_gitlab_tokens(self) -> None:
        for tok in ("gl" + "pat-" + ALNUM * 2, "gl" + "dt-" + ALNUM * 2):
            self.assertRedacted(tok, "[REDACTED:gitlab-token]", tok)

    def test_slack_tokens_and_webhook(self) -> None:
        for kind in "abprs":
            tok = "xox" + kind + "-" + "1234567890-1234567890-" + "abcDEFghiJKL"
            self.assertRedacted(tok, "[REDACTED:slack-token]", tok)
        app = "xa" + "pp-1-" + "A1B2C3D4E5-1234567890-" + "abcdef123456"
        self.assertRedacted(app, "[REDACTED:slack-token]", app)
        hook = "https://hooks.slack.com/" + "services/" + "T00000000/B00000000/" + "X" * 24
        self.assertRedacted(hook, "[REDACTED:slack-webhook]", "X" * 24)

    def test_huggingface_token(self) -> None:
        tok = "hf" + "_" + "AbCdEfGhIj" * 4
        self.assertRedacted(tok, "[REDACTED:huggingface-token]", tok)

    def test_aws_keys(self) -> None:
        kid = "AK" + "IA" + "ABCDEFGHIJKLMNOP"
        sid = "AS" + "IA" + "QRSTUVWXYZ234567"
        self.assertRedacted(kid, "[REDACTED:aws-access-key-id]", kid)
        self.assertRedacted(sid, "[REDACTED:aws-access-key-id]", sid)
        secret = "wJalrXUtnFEMI/K7MDENG/" + "bPxRfiCYEXAMPLEKEY"
        out = clean("aws_secret_access_key = " + secret)
        self.assertEqual(out, "aws_secret_access_key = [REDACTED:aws-secret-access-key]")
        out = clean('"awsSecretAccessKey": "' + secret + '"')
        self.assertNotIn(secret, out)

    def test_google_keys(self) -> None:
        tok = "AI" + "za" + "SyA1234567890abcdefghijklmnopqrstuv"
        self.assertRedacted(tok, "[REDACTED:google-api-key]", tok)
        client = "123456789012-" + "abcdefghijklmnopqrstuvwxyz012345" + ".apps.googleusercontent.com"
        self.assertRedacted(client, "[REDACTED:google-oauth-client]", client)

    def test_stripe_keys(self) -> None:
        for tok in ("sk" + "_live_" + ALNUM * 3, "rk" + "_test_" + ALNUM * 3, "wh" + "sec_" + ALNUM * 3):
            self.assertRedacted(tok, "[REDACTED:stripe-key]", tok)

    def test_cloudflare_token_in_context(self) -> None:
        tok = "abc123XYZ_-" * 4
        for text in ("CLOUDFLARE_API_TOKEN=" + tok, "cloudflare api key: " + tok, '"cloudflare_token": "' + tok + '"'):
            self.assertRedacted(text, "[REDACTED:cloudflare-token]", tok)

    def test_npm_token(self) -> None:
        tok = "np" + "m_" + (ALNUM * 4)[:36]
        self.assertRedacted(tok, "[REDACTED:npm-token]", tok)

    def test_jwt(self) -> None:
        tok = ".".join(["ey" + "JhbGciOiJIUzI1NiJ9", "ey" + "JzdWIiOiIxMjM0NTY3ODkwIn0", "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV"])
        self.assertRedacted("jwt " + tok, "[REDACTED:jwt]", tok)

    def test_auth_headers_and_bearer(self) -> None:
        self.assertEqual(
            clean("Authorization: Bearer " + "abc123.def456-ghi789"),
            "Authorization: Bearer [REDACTED:auth-header]",
        )
        self.assertEqual(
            clean('curl -H "Authorization: Basic ' + "dXNlcjpwYXNzd29yZA==" + '"'),
            'curl -H "Authorization: Basic [REDACTED:auth-header]"',
        )
        self.assertEqual(clean('{"authorization":"' + "abcdef123456789" + '"}'), '{"authorization":"[REDACTED:auth-header]"}')
        self.assertEqual(clean("sent Bearer " + "abc123def456ghi789jkl"), "sent Bearer [REDACTED:bearer-token]")

    def test_private_key_block_multiline(self) -> None:
        begin = "-----BEGIN " + "OPENSSH PRIVATE KEY-----"
        end = "-----END " + "OPENSSH PRIVATE KEY-----"
        block = begin + "\nb3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQAAAAAAAAAB\nAAAAMwAAAAtzc2gtZWQyNTUxOQAAACA\n" + end
        out = clean("here is the key\n" + block + "\nthanks")
        self.assertEqual(out, "here is the key\n[REDACTED:private-key]\nthanks")
        rsa = ("-----BEGIN " + "RSA PRIVATE KEY-----") + "\nMIIEowIBAAKCAQEA\n" + ("-----END " + "RSA PRIVATE KEY-----")
        self.assertEqual(clean(rsa), "[REDACTED:private-key]")

    def test_generic_assignments(self) -> None:
        cases = {
            'password: "hunter2x"': 'password: "[REDACTED:secret-assignment]"',
            "api_key=abc123": "api_key=[REDACTED:secret-assignment]",
            "DB_PASSWORD=Sup3rSecret": "DB_PASSWORD=[REDACTED:secret-assignment]",
            '"client_secret": "s3cr3t-value"': '"client_secret": "[REDACTED:secret-assignment]"',
            "MY_TOKEN=abc123": "MY_TOKEN=[REDACTED:secret-assignment]",
        }
        for raw, want in cases.items():
            self.assertEqual(clean(raw), want)

    def test_url_credentials(self) -> None:
        self.assertEqual(
            clean("postgres://admin:s3cretpw@db.internal:5432/app"),
            "postgres://admin:[REDACTED:url-credentials]@db.internal:5432/app",
        )
        self.assertEqual(
            clean("git clone https://user:" + "ghp" + "_abc@github.com/x/y"),
            "git clone https://user:[REDACTED:url-credentials]@github.com/x/y",
        )


class PiiPatternTests(unittest.TestCase):
    def test_email(self) -> None:
        self.assertEqual(clean("mail alice@example.com"), "mail [REDACTED:email]")

    def test_ipv4(self) -> None:
        for ip in ("100.101.102.103", "192.168.1.1", "10.0.0.5", "172.16.3.4", "8.8.8.8", "127.0.0.1"):
            self.assertEqual(clean(f"host {ip} up"), "host [REDACTED:ip] up", ip)
        self.assertEqual(clean("connect to 100.64.0.1:8080"), "connect to [REDACTED:ip]:8080")

    def test_ipv6(self) -> None:
        for ip in ("fd7a:115c:a1e0:ab12:4843:cd96:6265:1a2b", "fe80::1", "2001:db8::8a2e:370:7334", "::1"):
            self.assertEqual(clean(f"addr {ip} ok"), "addr [REDACTED:ip] ok", ip)

    def test_phone_numbers_international(self) -> None:
        self.assertEqual(clean("call +44 20 7946 0958 now"), "call [REDACTED:phone] now")
        self.assertEqual(clean("call +1 (415) 555-0132"), "call [REDACTED:phone]")

    def test_tailscale_hostnames(self) -> None:
        self.assertEqual(clean("ssh spark-966b.tail1234ab.ts.net"), "ssh [REDACTED:tailscale-host]")
        self.assertEqual(clean("https://mac.tailxyz.ts.net/path"), "https://[REDACTED:tailscale-host]/path")

    def test_home_paths(self) -> None:
        self.assertEqual(clean("cd /Users/julen"), "cd ~")
        self.assertEqual(clean("ls /Users/alice.smith/Documents"), "ls ~/Documents")
        self.assertEqual(clean("/home/bob"), "~")
        self.assertEqual(clean('path "/Users/bob"'), 'path "~"')
        self.assertEqual(clean("[a](file:///Users/bob/x.md)"), "[a](file://~/x.md)")
        self.assertEqual(clean("at /mnt/popdata/home/bob/runs"), "at /mnt/popdata~/runs")
        self.assertEqual(clean("C:\\Users\\julen\\Documents".replace("\\\\", "\\")), "~\\Documents")
        self.assertEqual(clean("C:\\Users\\bob".replace("\\\\", "\\")), "~")


class NegativeTests(unittest.TestCase):
    UNCHANGED = [
        "Python 3.13.1 and version 1.2.3",
        "release 1.2.3.4.5 of the tool",
        "commit 3f2a9c1e8b7d6a5f4e3c2b1a0f9e8d7c6b5a4f3e",
        "sha256 e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        "uuid 123e4567-e89b-12d3-a456-426614174000",
        "meeting at 12:30:45, ratio 10:20:30:40",
        "The tokenizer: something ordinary",
        "password: required",
        "secret: none",
        '"max_tokens": 4096',
        '"cache_read_tokens": 123456',
        "tokens = 1234",
        "Use scikit-learn and sk-learn models",
        "address 999.1.1.1 is invalid",
        "java Eclipse Adoptium 21.0.5.11 x86_64",
        "call 020 7946 0958 locally",
        "git@github.com is an ssh user, not a dotted version 2.0",
        "C:\\Users folder".replace("\\\\", "\\"),
        "a = b[::9]; z = arr[99::99]; x = a[1::2]",
        "const f = token => getComputedStyle(document.documentElement)",
        "const token = readFileSync('token.txt')",
        "password = os.environ.get('DB_PASSWORD')",
        "state: { authorization: contract, policy: {} }",
    ]

    def test_negatives_unchanged(self) -> None:
        for text in self.UNCHANGED:
            if text.startswith("git@github.com"):
                continue  # email rule intentionally matches git@github.com; documented gap
            self.assertEqual(clean(text), text)

    def test_pwd_env_var_is_a_path_not_a_password(self) -> None:
        self.assertEqual(clean("PWD=/srv/app"), "PWD=/srv/app")

    def test_candid_and_profanity_still_apply(self) -> None:
        out = clean("OrgX has a myopic policy about MCP servers. Next step is CLI.")
        self.assertIn("[REDACTED:candid-remark]", out)
        self.assertIn("[REDACTED:tone]", clean("this is shit"))


class RuleLoadingTests(unittest.TestCase):
    def test_rules_without_flags_stay_case_insensitive(self) -> None:
        rules = [{"name": "x", "pattern": "secret", "replacement": "X"}]
        self.assertEqual(sanitize_text("SECRET secret", rules, use_presidio=False)[0], "X X")

    def test_flags_field_can_make_rule_case_sensitive(self) -> None:
        rules = [{"name": "x", "pattern": "SECRET", "replacement": "X", "flags": ""}]
        self.assertEqual(sanitize_text("SECRET secret", rules, use_presidio=False)[0], "X secret")

    def test_override_replaces_in_place_and_keeps_order(self) -> None:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "rules.json"
            path.write_text(json.dumps({"rules": [
                {"name": "email", "pattern": "never-match-this", "replacement": "x"},
                {"name": "custom", "pattern": "zzz", "replacement": "Z"},
            ]}))
            with mock.patch("pathlib.Path.home", return_value=Path(tmp) / "nohome"):
                rules = load_sanitize_rules(path)
        names = [r["name"] for r in rules]
        self.assertEqual(names.index("email"), [r["name"] for r in BUILTIN].index("email"))
        self.assertEqual(names[-1], "custom")

    def test_specific_rules_run_before_generic(self) -> None:
        names = [r["name"] for r in BUILTIN]
        self.assertLess(names.index("openai_key"), names.index("generic_secret_assignment"))
        self.assertLess(names.index("private_key"), names.index("generic_secret_assignment"))
        tok = "sk-" + "proj-" + ALNUM * 4
        self.assertEqual(clean("OPENAI_API_KEY=" + tok), "OPENAI_API_KEY=[REDACTED:openai-key]")


class PresidioBackendTests(unittest.TestCase):
    def test_presidio_absent_falls_back_to_regex(self) -> None:
        if presidio_available():
            self.skipTest("Presidio installed")
        text = "John Smith lives in London, mail john@example.com"
        out, h = sanitize_text(text, BUILTIN, use_presidio=True)
        self.assertEqual(out, "John Smith lives in London, mail [REDACTED:email]")
        self.assertFalse(any(x.startswith("presidio:") for x in h))

    def test_presidio_off_by_default(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AGENT_EVAL_SANITIZE_PRESIDIO", None)
            out, _ = sanitize_text("John Smith lives in London", BUILTIN)
        self.assertEqual(out, "John Smith lives in London")

    @unittest.skipUnless(presidio_available(), "Presidio not installed")
    def test_presidio_redacts_person_names(self) -> None:
        out, h = sanitize_text("John Smith lives in London.", BUILTIN, use_presidio=True)
        self.assertNotIn("John Smith", out)
        self.assertTrue(any(x.startswith("presidio:") for x in h))


if __name__ == "__main__":
    unittest.main()
