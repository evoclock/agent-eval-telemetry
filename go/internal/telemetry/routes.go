package telemetry

import (
	"encoding/json"
	"fmt"
	"os"
	"regexp"
)

type Matcher map[string]string

type RouteSpec struct {
	Name     string      `json:"name"`
	Trigger  Matcher     `json:"trigger"`
	Expected []RouteStep `json:"expected_sequence"`
	Ordering []struct {
		Label   string  `json:"label"`
		Before  Matcher `json:"before"`
		After   Matcher `json:"after"`
		Require Matcher `json:"require"`
	} `json:"ordering_rules"`
	Forbidden []RouteStep `json:"forbidden_steps"`
}

type RouteStep struct {
	Label    string  `json:"label"`
	Reason   string  `json:"reason"`
	Match    Matcher `json:"match"`
	Skill    string  `json:"skill"`
	Tool     string  `json:"tool"`
	Subagent string  `json:"subagent"`
	Required *bool   `json:"required"`
}

func (s RouteStep) matcher() Matcher {
	if len(s.Match) > 0 {
		return s.Match
	}
	m := Matcher{}
	if s.Skill != "" {
		m["skill"] = s.Skill
	}
	if s.Tool != "" {
		m["tool"] = s.Tool
	}
	if s.Subagent != "" {
		m["subagent"] = s.Subagent
	}
	return m
}

type Route struct {
	spec  RouteSpec
	regex map[string]*regexp.Regexp
}

func LoadRoute(path string) (*Route, error) {
	b, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	var s RouteSpec
	if err = json.Unmarshal(b, &s); err != nil {
		return nil, err
	}
	return NewRoute(s)
}
func NewRoute(s RouteSpec) (*Route, error) {
	if s.Name == "" {
		return nil, fmt.Errorf("route name is required")
	}
	r := &Route{spec: s, regex: map[string]*regexp.Regexp{}}
	all := []Matcher{s.Trigger}
	for _, step := range s.Expected {
		all = append(all, step.matcher())
	}
	for _, step := range s.Forbidden {
		all = append(all, step.matcher())
	}
	for _, rule := range s.Ordering {
		all = append(all, rule.Before, rule.After, rule.Require)
	}
	for _, m := range all {
		for k, p := range m {
			if k != "tool" && k != "skill" && k != "subagent" {
				return nil, fmt.Errorf("unsupported route matcher key %q", k)
			}
			re, err := regexp.Compile("(?i)" + p)
			if err != nil {
				return nil, fmt.Errorf("route regex: %w", err)
			}
			r.regex[p] = re
		}
	}
	return r, nil
}

type Event struct {
	Tool, Skill, Subagent string
	Failed                bool
}

func (r *Route) matches(e Event, m Matcher) bool {
	if len(m) == 0 {
		return false
	}
	for k, p := range m {
		v := map[string]string{"tool": e.Tool, "skill": e.Skill, "subagent": e.Subagent}[k]
		if !r.regex[p].MatchString(v) {
			return false
		}
	}
	return true
}
func (r *Route) Verdict(events []Event) string {
	anyMatch := func(m Matcher, start int) int {
		for i := start; i < len(events); i++ {
			if r.matches(events[i], m) {
				return i
			}
		}
		return -1
	}
	triggered := true
	if len(r.spec.Trigger) > 0 {
		triggered = anyMatch(r.spec.Trigger, 0) >= 0
	} else if len(r.spec.Expected) > 0 {
		triggered = false
		for _, s := range r.spec.Expected {
			if anyMatch(s.matcher(), 0) >= 0 {
				triggered = true
			}
		}
	}
	cursor, missing, violations := 0, 0, 0
	for _, s := range r.spec.Expected {
		pos := anyMatch(s.matcher(), cursor)
		if pos >= 0 {
			cursor = pos + 1
		} else if anyMatch(s.matcher(), 0) >= 0 {
			violations++
		} else if s.Required == nil || *s.Required {
			missing++
		}
	}
	for _, o := range r.spec.Ordering {
		if len(o.Before) > 0 {
			target, req := anyMatch(o.Before, 0), anyMatch(o.Require, 0)
			if target >= 0 && (req < 0 || req > target) {
				violations++
			}
		}
		if len(o.After) > 0 {
			last := -1
			for i, e := range events {
				if r.matches(e, o.After) {
					last = i
				}
			}
			if last >= 0 && anyMatch(o.Require, last+1) < 0 {
				violations++
			}
		}
	}
	for _, s := range r.spec.Forbidden {
		if anyMatch(s.matcher(), 0) >= 0 {
			violations++
		}
	}
	if !triggered && violations == 0 {
		return "untriggered"
	}
	if violations > 0 {
		return "deviated"
	}
	if missing > 0 {
		return "partial"
	}
	return "compliant"
}
