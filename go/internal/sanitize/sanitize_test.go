package sanitize

import (
	"encoding/json"
	"strings"
	"testing"
)

func TestPublicationRules(t *testing.T) {
	s, err := New("../../../fixtures/sanitize_rules.json")
	if err != nil {
		t.Fatal(err)
	}
	for _, probe := range []string{
		"ghp_" + strings.Repeat("A", 40), "sk-" + strings.Repeat("b", 32), "sk-ant-" + strings.Repeat("C", 32),
		"/Users/fakeuser/private-repo", "/home/fakeuser/repo", `C:\Users\fakeuser\repo`, "fake.person@example.invalid",
		"Authorization: Bearer " + strings.Repeat("a1", 20), "token=VerySecretValue999", "api_key='MixedCase99999'",
		"host.device.ts.net", "192.168.22.101", "2001:db8::1234", "+44 7700 900123",
		"-----BEGIN RSA PRIVATE KEY-----\nFAKE KEY MATERIAL\n-----END RSA PRIVATE KEY-----",
		"this is idiotic!", "damn",
	} {
		t.Run(probe[:min(len(probe), 16)], func(t *testing.T) {
			if got := s.Text(probe); strings.Contains(got, probe) {
				t.Fatalf("probe was not redacted")
			}
		})
	}
	for _, safe := range []string{"FL-07", "honest-addition", "tool_retry_loop", "go1.27.4", "reasonable text"} {
		if s.Text(safe) != safe {
			t.Errorf("safe text altered: %s", safe)
		}
	}
	if err = s.SelfTest(); err != nil {
		t.Fatal(err)
	}
}
func TestSafeJSON(t *testing.T) {
	s, err := New("")
	if err != nil {
		t.Fatal(err)
	}
	secret := "ghp_" + strings.Repeat("A", 40)
	b, err := s.JSON(map[string]any{"label": "</script><script>alert(1)</script>", "nested": []any{map[string]string{secret: "/Users/fakeuser/repo"}}})
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(string(b), secret) || strings.Contains(string(b), "/Users/fakeuser") || strings.Contains(string(b), "</script>") {
		t.Fatal("unsafe JSON")
	}
	if !json.Valid(b) {
		t.Fatal("invalid JSON after redaction")
	}
}
func TestMissingRulesFails(t *testing.T) {
	if _, err := New("missing-rules.json"); err == nil {
		t.Fatal("missing rules accepted")
	}
}
