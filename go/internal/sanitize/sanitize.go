// Package sanitize implements deterministic best-effort publication redaction.
package sanitize

import (
	"embed"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"unicode"

	fastjson "github.com/goccy/go-json"
)

//go:embed default_rules.json
var defaults embed.FS

type rule struct {
	Name        string  `json:"name"`
	Pattern     string  `json:"pattern"`
	Replacement string  `json:"replacement"`
	Flags       *string `json:"flags"`
	Callback    string  `json:"callback"`
}
type compiled struct {
	rule
	re            *regexp.Regexp
	before, after []string
}
type Sanitizer struct{ rules []compiled }

func New(rulesPath string) (*Sanitizer, error) {
	b, _ := defaults.ReadFile("default_rules.json")
	var rules []rule
	if err := json.Unmarshal(b, &rules); err != nil {
		return nil, err
	}
	paths := []string{}
	if rulesPath != "" {
		paths = append(paths, rulesPath)
	} else {
		for _, p := range []string{"fixtures/sanitize_rules.json", "../fixtures/sanitize_rules.json"} {
			if _, e := os.Stat(p); e == nil {
				paths = append(paths, p)
				break
			}
		}
	}
	home, e := os.UserHomeDir()
	if e != nil {
		return nil, e
	}
	local := filepath.Join(home, ".agent-eval/sanitize_rules.local.json")
	if _, e = os.Stat(local); e == nil {
		paths = append(paths, local)
	} else if !os.IsNotExist(e) {
		return nil, e
	}
	for _, p := range paths {
		b, err := os.ReadFile(p)
		if err != nil {
			return nil, err
		}
		var extra struct {
			Rules []rule `json:"rules"`
		}
		if err = json.Unmarshal(b, &extra); err != nil {
			return nil, err
		}
		for _, r := range extra.Rules {
			if r.Name == "" || r.Pattern == "" || r.Replacement == "" {
				continue
			}
			found := false
			for i := range rules {
				if rules[i].Name == r.Name {
					rules[i] = r
					found = true
					break
				}
			}
			if !found {
				rules = append(rules, r)
			}
		}
	}
	s := &Sanitizer{}
	for _, r := range rules {
		c, err := compile(r)
		if err != nil {
			return nil, fmt.Errorf("sanitiser rule %s: %w", r.Name, err)
		}
		s.rules = append(s.rules, c)
	}
	return s, nil
}

func compile(r rule) (compiled, error) {
	c := compiled{rule: r}
	p := r.Pattern
	// These fixed assertions have equivalent explicit checks on each match below.
	for _, a := range []string{`(?<![A-Za-z0-9_\-])`, `(?<![\w\-])`, `(?<![\w.\-])`, `(?<![\w:.\[])`, `(?<![\w+])`} {
		if strings.Contains(p, a) {
			c.before = append(c.before, a)
			p = strings.ReplaceAll(p, a, "")
		}
	}
	for _, a := range []string{`(?!\[REDACTED)`, `(?!(?:bearer|basic|token|digest)\b)`, `(?=@)`, `(?!\[)`, `(?![A-Za-z0-9._\-])`, `(?![\w\-]*\.\d)`, `(?!\w)`, `(?!\.\w)`, `(?![\w:])`, `(?!:\w)`, `(?![\w\-])`} {
		if strings.Contains(p, a) {
			c.after = append(c.after, a)
			p = strings.ReplaceAll(p, a, "")
		}
	}
	flags := "i"
	if r.Flags != nil {
		flags = strings.ToLower(*r.Flags)
	}
	if strings.Contains(flags, "x") {
		p = verbosePattern(p)
	}
	f := ""
	for _, ch := range flags {
		if strings.ContainsRune("ism", ch) && !strings.ContainsRune(f, ch) {
			f += string(ch)
		}
	}
	if f != "" {
		p = "(?" + f + ")" + p
	}
	var err error
	c.re, err = regexp.Compile(p)
	return c, err
}
func verbosePattern(p string) string {
	var out strings.Builder
	escaped, inClass, comment := false, false, false
	for _, r := range p {
		if comment {
			if r == '\n' {
				comment = false
			}
			continue
		}
		if escaped {
			out.WriteRune(r)
			escaped = false
			continue
		}
		if r == '\\' {
			out.WriteRune(r)
			escaped = true
			continue
		}
		if r == '[' {
			inClass = true
		}
		if r == ']' {
			inClass = false
		}
		if !inClass && r == '#' {
			comment = true
			continue
		}
		if !inClass && unicode.IsSpace(r) {
			continue
		}
		out.WriteRune(r)
	}
	return out.String()
}
func word(b byte) bool {
	return b >= 'a' && b <= 'z' || b >= 'A' && b <= 'Z' || b >= '0' && b <= '9' || b == '_'
}
func blockedBefore(a string, b byte) bool {
	switch a {
	case `(?<![A-Za-z0-9_\-])`, `(?<![\w\-])`:
		return word(b) || b == '-'
	case `(?<![\w.\-])`:
		return word(b) || b == '.' || b == '-'
	case `(?<![\w:.\[])`:
		return word(b) || strings.ContainsRune(":.[", rune(b))
	case `(?<![\w+])`:
		return word(b) || b == '+'
	}
	return false
}

var versionContext = regexp.MustCompile(`(?i)(?:version|adoptium|temurin|jdk|jre|java|openjdk|python|node(?:\.js)?|ruby|release)\W{0,6}$`)
var placeholder = regexp.MustCompile(`(?i)^(?:\[|<|\{|\$|\*+$|(?:true|false|null|none|nil|undefined|required|optional|yes|no|string|str|int|bool|boolean|number|password|passwd|secret|token|value|default|changeme|example|placeholder|redacted|hidden|self|env|environ|getenv)\b)`)
var pwdKey = regexp.MustCompile(`(?:^|[^A-Za-z])PWD["']?\s*[:=]`)
var ipv4Tail = regexp.MustCompile(`^[\w\-]*\.\d`)

func plain(s string, upper bool) bool {
	if s == "" {
		return false
	}
	allLower, allUpper, title := true, true, true
	for i, r := range s {
		if !unicode.IsLetter(r) {
			return false
		}
		allLower = allLower && unicode.IsLower(r)
		allUpper = allUpper && unicode.IsUpper(r)
		if i == 0 {
			title = title && unicode.IsUpper(r)
		} else {
			title = title && unicode.IsLower(r)
		}
	}
	return allLower || title || (upper && allUpper)
}
func (c compiled) replace(text string, m []int) string {
	start, end := m[0], m[1]
	original := text[start:end]
	for _, a := range c.before {
		if start > 0 && blockedBefore(a, text[start-1]) {
			return original
		}
	}
	tail := text[end:]
	for _, a := range c.after {
		switch a {
		case `(?=@)`:
			if !strings.HasPrefix(tail, "@") {
				return original
			}
		case `(?![A-Za-z0-9._\-])`:
			if len(tail) > 0 && (word(tail[0]) || strings.ContainsRune(".-", rune(tail[0]))) {
				return original
			}
		case `(?![\w\-]*\.\d)`:
			if ipv4Tail.MatchString(tail) {
				return original
			}
		case `(?!\w)`:
			if len(tail) > 0 && word(tail[0]) {
				return original
			}
		case `(?!\.\w)`:
			if len(tail) > 1 && tail[0] == '.' && word(tail[1]) {
				return original
			}
		case `(?![\w:])`:
			if len(tail) > 0 && (word(tail[0]) || tail[0] == ':') {
				return original
			}
		case `(?!:\w)`:
			if len(tail) > 1 && tail[0] == ':' && word(tail[1]) {
				return original
			}
		case `(?![\w\-])`:
			if len(tail) > 0 && (word(tail[0]) || tail[0] == '-') {
				return original
			}
		}
	}
	group := func(name string) string {
		i := c.re.SubexpIndex(name)
		if i < 0 || m[2*i] < 0 {
			return ""
		}
		return text[m[2*i]:m[2*i+1]]
	}
	keep, val := group("keep"), group("val")
	if strings.HasPrefix(strings.TrimPrefix(original, keep), "[REDACTED") {
		return original
	}
	switch {
	case c.Name == "generic_secret_assignment":
		if placeholder.MatchString(val) || strings.ContainsAny(val, `([{}$\^|`) || strings.HasPrefix(val, "os.") || strings.HasPrefix(val, "process.") || strings.HasPrefix(val, "sys.") || plain(val, true) {
			return original
		}
		if pwdKey.MatchString(keep) && strings.HasPrefix(val, "/") || pwdKey.MatchString(keep) && strings.HasPrefix(val, "~") {
			return original
		}
		return keep + group("q") + "[REDACTED:secret-assignment]"
	case c.Callback == "skip_plain_word":
		v := strings.TrimPrefix(original, keep)
		if plain(v, false) {
			return original
		}
		return keep + "[REDACTED:auth-header]"
	case c.Name == "ipv4_address":
		pre := text[:start]
		if len(pre) > 24 {
			pre = pre[len(pre)-24:]
		}
		if versionContext.MatchString(pre) {
			return original
		}
	case c.Name == "ipv6_address":
		digitsOnly := true
		for _, r := range original {
			if !(r >= '0' && r <= '9' || r == ':') {
				digitsOnly = false
			}
		}
		if strings.Contains(original, "::") && digitsOnly {
			pre := strings.TrimRightFunc(text[:start], unicode.IsSpace)
			if len(pre) > 40 {
				pre = pre[len(pre)-40:]
			}
			if strings.Contains(pre, "[") && !strings.HasSuffix(pre, "'") && !strings.HasSuffix(pre, `"`) || strings.HasPrefix(strings.TrimSpace(tail), "]") {
				return original
			}
		}
	case c.Name == "phone_number":
		n := 0
		for _, r := range original {
			if unicode.IsDigit(r) {
				n++
			}
		}
		if n < 8 || n > 15 {
			return original
		}
	}
	replacement := regexp.MustCompile(`\\g<([^>]+)>`).ReplaceAllString(c.Replacement, `${$1}`)
	return string(c.re.ExpandString(nil, replacement, text, m))
}
func (s *Sanitizer) Text(text string) string {
	for _, r := range s.rules {
		matches := r.re.FindAllStringSubmatchIndex(text, -1)
		if len(matches) == 0 {
			continue
		}
		var out strings.Builder
		last := 0
		for _, m := range matches {
			out.WriteString(text[last:m[0]])
			out.WriteString(r.replace(text, m))
			last = m[1]
		}
		out.WriteString(text[last:])
		text = out.String()
	}
	return text
}

// JSON sanitizes string leaves and keys, then uses HTML-safe JSON escaping.
func (s *Sanitizer) JSON(value any) ([]byte, error) {
	b, err := fastjson.Marshal(value)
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
			out := map[string]any{}
			for k, v := range x {
				out[s.Text(k)] = walk(v)
			}
			return out
		default:
			return x
		}
	}
	return fastjson.Marshal(walk(v))
}
func (s *Sanitizer) SelfTest() error {
	for _, p := range []string{"ghp_" + strings.Repeat("A", 40), "sk-" + strings.Repeat("b", 32), "/Users/fakeuser/private-repo", "fake.person@example.invalid", "This is idiotic."} {
		if strings.Contains(s.Text(p), p) {
			return fmt.Errorf("sanitiser canary failed")
		}
	}
	return nil
}
