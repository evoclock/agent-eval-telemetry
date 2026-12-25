package telemetry

import (
	"encoding/json"
	"fmt"
	"sort"
)

func (r *Route) Audit(events []Event) map[string]any {
	find := func(m Matcher, start int) int {
		for i := start; i < len(events); i++ {
			if r.matches(events[i], m) {
				return i
			}
		}
		return -1
	}
	observed, missing, violations := []string{}, []string{}, []string{}
	skillSet := map[string]bool{}
	for _, e := range events {
		label := "tool:" + e.Tool
		if e.Skill != "" {
			label = "skill:" + e.Skill
			skillSet[e.Skill] = true
		} else if e.Subagent != "" {
			label = "subagent:" + e.Subagent
		}
		if len(observed) == 0 || observed[len(observed)-1] != label {
			observed = append(observed, label)
		}
	}
	if len(observed) > 24 {
		n := len(observed) - 23
		observed = append(observed[:23], fmt.Sprintf("...(+%d more)", n))
	}
	label := func(s RouteStep) string {
		if s.Label != "" {
			return s.Label
		}
		b, _ := json.Marshal(s.matcher())
		return string(b)
	}
	cursor := 0
	for _, s := range r.spec.Expected {
		at := find(s.matcher(), cursor)
		if at >= 0 {
			cursor = at + 1
		} else if earlier := find(s.matcher(), 0); earlier >= 0 {
			violations = append(violations, fmt.Sprintf("Step '%s' occurred out of order (index %d, expected after %d)", label(s), earlier, cursor))
		} else if s.Required == nil || *s.Required {
			missing = append(missing, label(s))
		}
	}
	for _, o := range r.spec.Ordering {
		l := o.Label
		if l == "" {
			l = "ordering rule"
		}
		if len(o.Before) > 0 {
			target, req := find(o.Before, 0), find(o.Require, 0)
			if target >= 0 && (req < 0 || req > target) {
				violations = append(violations, l+": required step did not run before target")
			}
		}
		if len(o.After) > 0 {
			last := -1
			for i, e := range events {
				if r.matches(e, o.After) {
					last = i
				}
			}
			if last >= 0 && find(o.Require, last+1) < 0 {
				violations = append(violations, l+": required step did not run after final target")
			}
		}
	}
	for _, s := range r.spec.Forbidden {
		if find(s.matcher(), 0) >= 0 {
			reason := s.Reason
			if reason == "" {
				reason = "Forbidden step matched " + label(s)
			}
			violations = append(violations, reason)
		}
	}
	skills := []string{}
	for k := range skillSet {
		skills = append(skills, k)
	}
	sort.Strings(skills)
	return map[string]any{"route_name": r.spec.Name, "verdict": r.Verdict(events), "skills_used": skills, "observed_route": observed, "missing_steps": missing, "violations": violations, "step_count": len(events)}
}
