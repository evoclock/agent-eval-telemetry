// Package sanitize implements best-effort, deterministic publication redaction.
package sanitize

import (
	"encoding/json"
	"fmt"
	"os"
	"regexp"
	"strings"
)

type rule struct {
	Pattern     string  `json:"pattern"`
	Replacement string  `json:"replacement"`
	Flags       *string `json:"flags"`
}
type compiled struct {
	re          *regexp.Regexp
	replacement string
}
type Sanitizer struct{ rules []compiled }

func New(rulesPath string) (*Sanitizer, error) {
	s := &Sanitizer{}
	defaults := []rule{
		{Pattern: `(?s)-----BEGIN[ A-Z0-9_-]{0,40}PRIVATE KEY(?: BLOCK)?-----.*?-----END[ A-Z0-9_-]{0,40}PRIVATE KEY(?: BLOCK)?-----`, Replacement: "[REDACTED:private-key]"},
		{Pattern: `\beyJ[A-Za-z0-9_-]{5,}\.eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}`, Replacement: "[REDACTED:jwt]"},
		{Pattern: `\b(?:sk-ant-|sk-(?:(?:proj|svcacct|admin)-)?)[A-Za-z0-9_-]{20,}`, Replacement: "[REDACTED:api-key]"},
		{Pattern: `\b(?:gh[pousr]_[A-Za-z0-9_\-]{12,255}|github_pat_[A-Za-z0-9_]{22,255})\b`, Replacement: "[REDACTED:github-token]"},
		{Pattern: `\b(?:glpat-|gl(?:dt|rt|cbt|ptt|ft|imt|agent|soat|oas|ffct)-)[A-Za-z0-9_-]{20,}`, Replacement: "[REDACTED:gitlab-token]"},
		{Pattern: `\b(?:xox[abpers]-|xapp-\d-)[A-Za-z0-9-]{10,}`, Replacement: "[REDACTED:slack-token]"},
		{Pattern: `https://hooks\.slack\.com/(?:services|workflows|triggers)/[A-Za-z0-9+/=_-]{20,}`, Replacement: "[REDACTED:slack-webhook]"},
		{Pattern: `\b(?:hf_[A-Za-z0-9]{30,}|npm_[A-Za-z0-9]{36}|pypi-AgEIcHlwaS5vcmc[A-Za-z0-9_-]{50,}|AIza[0-9A-Za-z_-]{35}|(?:AKIA|ASIA|ABIA|ACCA|A3T[A-Z0-9])[A-Z2-7]{16})\b`, Replacement: "[REDACTED:provider-key]"},
		{Pattern: `\b(?:(?:sk|rk)_(?:live|test|prod)|whsec)_[A-Za-z0-9]{16,}`, Replacement: "[REDACTED:stripe-key]"},
		{Pattern: `\bSG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}`, Replacement: "[REDACTED:sendgrid-key]"},
		{Pattern: `\b(?:do[por]_v1_[a-f0-9]{64}|shp(?:at|ca|pa|ss)_[a-f0-9]{32})\b`, Replacement: "[REDACTED:provider-key]"},
		{Pattern: `\b(?:gh[pousr]|sk|xox[baprs])_[A-Za-z0-9_-]{12,}`, Replacement: "[REDACTED:secret]"},
		{Pattern: `\b(?:bearer|basic)\s+[A-Za-z0-9._~+/=-]{16,}`, Replacement: "[REDACTED:authorization]"},
		{Pattern: `\b(?:authorization|proxy-authorization)["']?\s*[:=]\s*["']?(?:(?:bearer|basic|token|digest)\s+)?[A-Za-z0-9._~+/=-]{8,}`, Replacement: "[REDACTED:authorization]"},
		{Pattern: `\b[a-z][a-z0-9+.\-]*://[^\s/:@"'<>]+:[^\s/@"'<>]+@`, Replacement: "[REDACTED:url-credentials]@"},
		{Pattern: `\b[\w.\-]*(?:api[_-]?key|apikey|secret|password|passwd|pwd|token|credentials?|private[_-]?key|access[_-]?key)[\w.\-]*["']?\s*[:=]\s*["']?[^\s"',;)\]}]{6,}`, Replacement: "[REDACTED:secret-assignment]"},
		{Pattern: `\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b`, Replacement: "[REDACTED:email]"},
		{Pattern: `/(?:Users|home)/[A-Za-z0-9._\-]+`, Replacement: "~"},
		{Pattern: `\b[A-Za-z]:\\{1,2}Users\\{1,2}[A-Za-z0-9._\-]+`, Replacement: "~"},
		{Pattern: `\b(?:[a-z0-9][a-z0-9\-]*\.){1,4}ts\.net\b`, Replacement: "[REDACTED:tailscale-host]"},
		{Pattern: `\b(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?:\.(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3}\b`, Replacement: "[REDACTED:ip]"},
		{Pattern: `(?:\b[0-9a-f]{1,4}:){2,7}[0-9a-f:]{0,28}|::(?:ffff:)?[0-9a-f:.]{1,24}`, Replacement: "[REDACTED:ip]"},
		{Pattern: `\+[1-9]\d{0,2}(?:[ .\-]?\(?\d{1,4}\)?){2,5}`, Replacement: "[REDACTED:phone]"},
	}
	if rulesPath != "" {
		b, err := os.ReadFile(rulesPath)
		if err != nil {
			return nil, err
		}
		var extra struct {
			Rules []rule `json:"rules"`
		}
		if err = json.Unmarshal(b, &extra); err != nil {
			return nil, err
		}
		defaults = append(defaults, extra.Rules...)
	}
	for _, r := range defaults {
		flags := "i"
		if r.Flags != nil {
			flags = *r.Flags
		}
		if strings.ContainsAny(flags, "^):") {
			return nil, fmt.Errorf("unsupported sanitiser flags")
		}
		pattern := r.Pattern
		if flags != "" {
			pattern = "(?" + flags + ")" + pattern
		}
		re, err := regexp.Compile(pattern)
		if err != nil {
			return nil, fmt.Errorf("sanitiser rule: %w", err)
		}
		s.rules = append(s.rules, compiled{re, r.Replacement})
	}
	return s, nil
}

func (s *Sanitizer) Text(text string) string {
	for _, r := range s.rules {
		text = r.re.ReplaceAllString(text, r.replacement)
	}
	return text
}

// JSON redacts string values before encoding, retaining Go's HTML-safe JSON escaping.
func (s *Sanitizer) JSON(value any) ([]byte, error) {
	b, err := json.Marshal(value)
	if err != nil {
		return nil, err
	}
	var v any
	if err = json.Unmarshal(b, &v); err != nil {
		return nil, err
	}
	var walk func(any) any
	walk = func(x any) any {
		switch x := x.(type) {
		case string:
			return s.Text(x)
		case []any:
			for i := range x {
				x[i] = walk(x[i])
			}
			return x
		case map[string]any:
			out := make(map[string]any, len(x))
			for k, v := range x {
				out[s.Text(k)] = walk(v)
			}
			return out
		default:
			return x
		}
	}
	return json.Marshal(walk(v))
}

func (s *Sanitizer) SelfTest() error {
	probes := []string{"ghp_" + strings.Repeat("A", 40), "sk-" + strings.Repeat("b", 32), "/Users/fakeuser/private-repo", "fake.person@example.invalid"}
	for _, p := range probes {
		if strings.Contains(s.Text(p), p) {
			return fmt.Errorf("sanitiser canary failed")
		}
	}
	return nil
}
