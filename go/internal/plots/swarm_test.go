package plots

import (
	"github.com/evoclock/agent-eval-telemetry/go/internal/telemetry"
	"math"
	"reflect"
	"strings"
	"testing"
)

func TestSwarmDeterministicNonOverlappingAndCapped(t *testing.T) {
	xs := []float64{}
	for i := 0; i < 150; i++ {
		xs = append(xs, float64(i/40))
	}
	ys := PackSwarm(xs, 3)
	if !reflect.DeepEqual(ys, PackSwarm(xs, 3)) {
		t.Fatal("packing is nondeterministic")
	}
	for i := range xs {
		for j := 0; j < i; j++ {
			dx := (xs[i] - xs[j]) * 600 / 3
			dy := ys[i] - ys[j]
			if math.Hypot(dx, dy) < 4.999 {
				t.Fatalf("points %d/%d overlap", i, j)
			}
		}
	}
	sessions := []telemetry.Session{}
	for i := 0; i < 500; i++ {
		sessions = append(sessions, telemetry.Session{ID: string(rune(1000 + i)), Model: "fixture-model", Tools: i / 10, Failures: i / 20})
	}
	c := Beeswarm(sessions)
	if !strings.Contains(c.Note, "150") {
		t.Fatal("cap not disclosed")
	}
	data := c.Spec["data"].(map[string]any)
	if len(data["x"].([]float64)) != SwarmCap {
		t.Fatal("swarm cap violated")
	}
	if !reflect.DeepEqual(c, Beeswarm(sessions)) {
		t.Fatal("plot is nondeterministic")
	}
	if len(c.Spec["layers"].([]any)) != 3 {
		t.Fatal("IQR/median background absent")
	}
}
