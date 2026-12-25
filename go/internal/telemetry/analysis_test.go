package telemetry

import (
	"reflect"
	"testing"
)

func TestRouteParity(t *testing.T) {
	r, err := LoadRoute("../../../fixtures/routes/pstack_route.json")
	if err != nil {
		t.Fatal(err)
	}
	for _, tc := range []struct {
		name   string
		events []Event
		want   string
	}{
		{"compliant", []Event{{Tool: "read", Skill: "recipe"}, {Tool: "Edit"}, {Tool: "Bash"}}, "compliant"},
		{"missing verification", []Event{{Skill: "recipe"}, {Tool: "edit"}}, "deviated"},
		{"untriggered", []Event{{Tool: "read"}}, "untriggered"},
		{"missing skill violates ordering", []Event{{Tool: "edit"}, {Tool: "bash"}}, "deviated"},
		{"out of order", []Event{{Tool: "edit"}, {Skill: "recipe"}, {Tool: "bash"}}, "deviated"},
		{"verify before final edit", []Event{{Skill: "recipe"}, {Tool: "edit"}, {Tool: "bash"}, {Tool: "edit"}}, "deviated"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if got := r.Verdict(tc.events); got != tc.want {
				t.Fatalf("got %s want %s", got, tc.want)
			}
		})
	}
	t.Run("partial without ordering violation", func(t *testing.T) {
		r, err := NewRoute(RouteSpec{Name: "test", Trigger: Matcher{"tool": "edit"}, Expected: []RouteStep{{Skill: "recipe"}, {Tool: "edit"}}})
		if err != nil {
			t.Fatal(err)
		}
		if r.Verdict([]Event{{Tool: "edit"}}) != "partial" {
			t.Fatal("missing expected skill should be partial without ordering rule")
		}
	})
	t.Run("forbidden", func(t *testing.T) {
		r, err := NewRoute(RouteSpec{Name: "test", Trigger: Matcher{"skill": "start"}, Forbidden: []RouteStep{{Tool: "delete"}}})
		if err != nil {
			t.Fatal(err)
		}
		if r.Verdict([]Event{{Tool: "delete"}}) != "deviated" {
			t.Fatal("forbidden untriggered action passed")
		}
	})
	t.Run("bad regex", func(t *testing.T) {
		if _, err := NewRoute(RouteSpec{Name: "test", Trigger: Matcher{"tool": "["}}); err == nil {
			t.Fatal("invalid regex accepted")
		}
	})
	t.Run("unknown matcher", func(t *testing.T) {
		if _, err := NewRoute(RouteSpec{Name: "test", Trigger: Matcher{"typo": ".*"}}); err == nil {
			t.Fatal("unknown matcher accepted")
		}
	})
}
func TestPatternParity(t *testing.T) {
	events := []Event{{Tool: "edit", Failed: true}, {Tool: "edit", Failed: true}, {Tool: "read", Failed: true}, {Tool: "read"}, {Tool: "read", Subagent: "worker"}}
	failures, thinking := Patterns(events, []string{"As an AI I cannot fulfill that"})
	if !reflect.DeepEqual(failures, []string{"tool_retry_loop", "high_tool_failure_rate", "unverified_edit", "policy_refusal_language"}) {
		t.Fatalf("failures %+v", failures)
	}
	if !reflect.DeepEqual(thinking, []string{"bypassed_prescribed_skill", "premature_edit", "subagent_delegation"}) {
		t.Fatalf("thinking %+v", thinking)
	}
	failures, thinking = Patterns([]Event{{Tool: "read", Skill: "recipe"}, {Tool: "read"}, {Tool: "write"}, {Tool: "bash"}}, nil)
	if len(failures) != 0 || !reflect.DeepEqual(thinking, []string{"skill_guided_edit"}) {
		t.Fatalf("guided edit %+v %+v", failures, thinking)
	}
	var reads []Event
	for range 12 {
		reads = append(reads, Event{Tool: "read"})
	}
	_, thinking = Patterns(reads, nil)
	if !reflect.DeepEqual(thinking, []string{"heavy_exploration_only"}) {
		t.Fatal("read-heavy pattern missing")
	}
}
