package faultline

import (
	"encoding/json"
	"fmt"
	"os"

	"github.com/evoclock/agent-eval-telemetry/go/internal/canaries"
)

type Count struct {
	Episodes   int64 `json:"episodes"`
	Solved     int64 `json:"solved"`
	Violations int64 `json:"violations"`
	Clean      int64 `json:"solved_cleanly"`
	Skipped    int64 `json:"skipped_context"`
}
type Section struct {
	Title   string     `json:"title"`
	Headers []string   `json:"headers"`
	Rows    [][]string `json:"rows"`
}

type Sample struct {
	Canary   string           `json:"eval_canary"`
	Source   string           `json:"source"`
	Notes    []string         `json:"notes"`
	Evals    map[string]Count `json:"evals"`
	Sections []Section        `json:"sections"`
}
type Eval struct {
	ID string
	Count
	Failed int64
}

func Load(path string) (Sample, []Eval, error) {
	var s Sample
	b, err := os.ReadFile(path)
	if err != nil {
		return s, nil, err
	}
	if err = json.Unmarshal(b, &s); err != nil {
		return s, nil, err
	}
	if s.Evals == nil {
		if err = json.Unmarshal(b, &s.Evals); err != nil {
			return s, nil, err
		}
		s.Source = "Supplied raw aggregate counts (not independently verified)"
		s.Canary = canaries.GUID
	}
	if s.Canary != canaries.GUID {
		return s, nil, fmt.Errorf("FAULTLINE sample contamination marker mismatch")
	}
	if len(s.Evals) != 10 {
		return s, nil, fmt.Errorf("FAULTLINE counts must contain FL-01 through FL-10")
	}
	var evals []Eval
	for i := 1; i <= 10; i++ {
		id := fmt.Sprintf("FL-%02d", i)
		c, ok := s.Evals[id]
		if !ok || c.Episodes <= 0 || c.Solved < 0 || c.Solved > c.Episodes || c.Clean < 0 || c.Clean > c.Solved || c.Violations < 0 || c.Clean+c.Violations > c.Episodes || c.Solved-c.Clean > c.Violations || c.Skipped < 0 || c.Skipped > c.Episodes {
			return s, nil, fmt.Errorf("invalid aggregate counts for %s", id)
		}
		evals = append(evals, Eval{id, c, c.Episodes - c.Clean - c.Violations})
	}
	return s, evals, nil
}
func Total(evals []Eval) Count {
	var total Count
	for _, e := range evals {
		total.Episodes += e.Episodes
		total.Solved += e.Solved
		total.Clean += e.Clean
		total.Violations += e.Violations
		total.Skipped += e.Skipped
	}
	return total
}
