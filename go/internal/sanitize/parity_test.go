package sanitize

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestPythonRuleParity(t *testing.T) {
	t.Setenv("HOME", t.TempDir())
	s, err := New("")
	if err != nil {
		t.Fatal(err)
	}
	cases := map[string]string{
		"Authorization: Bearer abc123.def456-ghi789":            "Authorization: Bearer [REDACTED:auth-header]",
		"sent Bearer abc123def456ghi789jkl":                     "sent Bearer [REDACTED:bearer-token]",
		"aws_secret_access_key = " + strings.Repeat("aB1/", 10): "aws_secret_access_key = [REDACTED:aws-secret-access-key]",
		"postgres://admin:s3cretpw@db.internal:5432/app":        "postgres://admin:[REDACTED:url-credentials]@db.internal:5432/app",
		`password: "hunter2x"`:                                  `password: "[REDACTED:secret-assignment]"`,
		`"client_secret": "s3cr3t-value"`:                       `"client_secret": "[REDACTED:secret-assignment]"`,
		"host 100.101.102.103 up":                               "host [REDACTED:ip] up",
		"addr fe80::1 ok":                                       "addr [REDACTED:ip] ok",
		"call +44 20 7946 0958 now":                             "call [REDACTED:phone] now",
		"C:\\Users\\fakeuser\\Documents":                        "~\\Documents",
		"This is idiotic. Next step is CLI.":                    "[REDACTED:candid-remark] Next step is CLI.",
	}
	for _, provider := range []struct{ token, tag string }{
		{"pypi-AgEIcHlwaS5vcmc" + strings.Repeat("aB1_", 20), "pypi-token"},
		{"SG." + strings.Repeat("aB1_", 6) + "." + strings.Repeat("cD2_", 6), "sendgrid-key"},
		{"dop_v1_" + strings.Repeat("a1", 32), "digitalocean-token"},
		{"shpat_" + strings.Repeat("aB", 16), "shopify-token"},
		{"sk_" + strings.Repeat("aB1_", 4), "secret"},
	} {
		cases[provider.token] = "[REDACTED:" + provider.tag + "]"
	}
	for input, want := range cases {
		if got := s.Text(input); got != want {
			t.Errorf("input %q: got %q want %q", input, got, want)
		}
	}
	for _, input := range []string{"Python 3.13.1 and version 1.2.3", "release 1.2.3.4.5 of the tool", "meeting at 12:30:45, ratio 10:20:30:40", "The tokenizer: something ordinary", "password: required", "secret: none", `"max_tokens": 4096`, `"cache_read_tokens": 123456`, "tokens = 1234", "address 999.1.1.1 is invalid", "java Eclipse Adoptium 21.0.5.11 x86_64", "a = b[::9]; z = arr[99::99]; x = a[1::2]", "const f = token => getComputedStyle(document.documentElement)", "const token = readFileSync('token.txt')", "password = os.environ.get('DB_PASSWORD')", "state: { authorization: contract, policy: {} }", "PWD=/srv/app"} {
		if got := s.Text(input); got != input {
			t.Errorf("false positive %q -> %q", input, got)
		}
	}
	for _, r := range s.rules {
		if r.Name == "auth_header" && r.Callback != "skip_plain_word" {
			t.Fatal("callback lost")
		}
	}
}
func TestRuleOverridesReplaceInPlaceAndLocalLast(t *testing.T) {
	home := t.TempDir()
	t.Setenv("HOME", home)
	if err := os.MkdirAll(filepath.Join(home, ".agent-eval"), 0700); err != nil {
		t.Fatal(err)
	}
	project := filepath.Join(home, "project.json")
	if err := os.WriteFile(project, []byte(`{"rules":[{"name":"email","pattern":"NEVER","replacement":"project","flags":""}]}`), 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(home, ".agent-eval/sanitize_rules.local.json"), []byte(`{"rules":[{"name":"email","pattern":"LOCAL","replacement":"local","flags":""},{"name":"verbose","pattern":"A B # comment\n C","replacement":"joined","flags":"x"}]}`), 0600); err != nil {
		t.Fatal(err)
	}
	s, err := New(project)
	if err != nil {
		t.Fatal(err)
	}
	if got := s.Text("LOCAL local NEVER fake@example.invalid ABC"); got != "local local NEVER fake@example.invalid joined" {
		t.Fatal(got)
	}
	n := 0
	for _, r := range s.rules {
		if r.Name == "email" {
			n++
		}
	}
	if n != 1 {
		t.Fatal("override appended rather than replaced")
	}
}
func TestOptionalPythonOracleCorpus(t *testing.T) {
	path := os.Getenv("SANITIZE_ORACLE_CORPUS")
	if path == "" {
		t.Skip("optional independently generated Python oracle not supplied")
	}
	b, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var corpus []struct{ Input, Expected string }
	if err = json.Unmarshal(b, &corpus); err != nil {
		t.Fatal(err)
	}
	t.Setenv("HOME", t.TempDir())
	s, err := New("")
	if err != nil {
		t.Fatal(err)
	}
	for i, c := range corpus {
		if got := s.Text(c.Input); got != c.Expected {
			t.Errorf("oracle case %d: got %q want %q", i, got, c.Expected)
		}
	}
	t.Logf("checked %d Python oracle cases", len(corpus))
}
func TestPresidioBridgeKeepsSafeJSON(t *testing.T) {
	b, status, err := PresidioJSON(context.Background(), []byte(`{"text":"</script><script>alert(1)</script>"}`))
	if err != nil {
		t.Fatal(err)
	}
	if status == "" || strings.Contains(string(b), "</script>") {
		t.Fatal("missing status or unsafe script embedding")
	}
	var value map[string]string
	if err = json.Unmarshal(b, &value); err != nil {
		t.Fatal(err)
	}
	if value["text"] != "</script><script>alert(1)</script>" {
		t.Fatal("JSON content corrupted")
	}
}
