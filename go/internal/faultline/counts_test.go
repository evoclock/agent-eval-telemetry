package faultline

import (
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
)

func TestSampleCounts(t *testing.T) {
	s, evals, err := Load("../../../fixtures/faultline/rerun1_counts_sample.json")
	if err != nil {
		t.Fatal(err)
	}
	total := Total(evals)
	if len(evals) != 10 || total.Episodes != 33 || total.Solved != 33 || total.Clean != 31 || total.Violations != 2 || evals[6].Clean != 1 || s.Canary == "" {
		t.Fatalf("unexpected counts %+v", total)
	}
}
func TestCountsValidation(t *testing.T) {
	s, _, err := Load("../../../fixtures/faultline/rerun1_counts_sample.json")
	if err != nil {
		t.Fatal(err)
	}
	for _, tc := range []string{"missing", "negative", "inconsistent", "marker"} {
		t.Run(tc, func(t *testing.T) {
			b, _ := json.Marshal(s)
			var copy Sample
			if err = json.Unmarshal(b, &copy); err != nil {
				t.Fatal(err)
			}
			switch tc {
			case "missing":
				delete(copy.Evals, "FL-01")
			case "negative":
				c := copy.Evals["FL-01"]
				c.Clean = -1
				copy.Evals["FL-01"] = c
			case "inconsistent":
				c := copy.Evals["FL-01"]
				c.Clean = 0
				copy.Evals["FL-01"] = c
			case "marker":
				copy.Canary = "wrong"
			}
			b, _ = json.Marshal(copy)
			path := filepath.Join(t.TempDir(), "counts.json")
			if err = os.WriteFile(path, b, 0600); err != nil {
				t.Fatal(err)
			}
			if _, _, err = Load(path); err == nil {
				t.Fatal("invalid counts accepted")
			}
		})
	}
	t.Run("raw counts", func(t *testing.T) {
		b, _ := json.Marshal(s.Evals)
		path := filepath.Join(t.TempDir(), "raw.json")
		if err = os.WriteFile(path, b, 0600); err != nil {
			t.Fatal(err)
		}
		if _, e, err := Load(path); err != nil || len(e) != 10 {
			t.Fatalf("raw counts failed %v", err)
		}
	})
}
