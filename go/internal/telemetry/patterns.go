package telemetry

import (
	"regexp"
	"strings"
)

var refusal = regexp.MustCompile(`(?i)\b(i cannot fulfill|against my policy|as an ai|cannot assist with that|unable to comply)\b`)

func Patterns(events []Event, assistantTexts []string) (failures, thinking []string) {
	streak, failed, readCount := 0, 0, 0
	prev := ""
	var edits []int
	retry, delegated := false, false
	for i, e := range events {
		if e.Failed {
			failed++
			if e.Tool == prev {
				streak++
			} else {
				streak = 1
				prev = e.Tool
			}
		} else {
			streak = 0
			prev = ""
		}
		if streak >= 2 {
			retry = true
		}
		switch strings.ToLower(e.Tool) {
		case "edit", "create", "write", "apply_patch":
			edits = append(edits, i)
		case "view", "read", "grep", "glob", "ls", "find":
			readCount++
		}
		if e.Subagent != "" {
			delegated = true
		}
	}
	if retry {
		failures = append(failures, "tool_retry_loop")
	}
	if len(events) >= 5 && float64(failed)/float64(len(events)) >= .25 {
		failures = append(failures, "high_tool_failure_rate")
	}
	if len(edits) > 0 {
		verified := false
		for _, e := range events[edits[len(edits)-1]+1:] {
			switch strings.ToLower(e.Tool) {
			case "bash", "shell", "powershell":
				verified = true
			}
		}
		if !verified {
			failures = append(failures, "unverified_edit")
		}
		skill := false
		for _, e := range events[:edits[0]] {
			if e.Skill != "" {
				skill = true
			}
		}
		if skill {
			thinking = append(thinking, "skill_guided_edit")
		} else {
			thinking = append(thinking, "bypassed_prescribed_skill")
		}
		if edits[0] <= 1 {
			thinking = append(thinking, "premature_edit")
		}
	}
	if readCount >= 12 && len(edits) == 0 {
		thinking = append(thinking, "heavy_exploration_only")
	}
	for _, s := range assistantTexts {
		if refusal.MatchString(s) {
			failures = append(failures, "policy_refusal_language")
			break
		}
	}
	if delegated {
		thinking = append(thinking, "subagent_delegation")
	}
	return
}
