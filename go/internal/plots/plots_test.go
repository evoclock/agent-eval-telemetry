package plots

import (
	"encoding/json"
	"strings"
	"testing"

	"github.com/evoclock/agent-eval-telemetry/go/internal/assets"
	"github.com/evoclock/agent-eval-telemetry/go/internal/faultline"
	"github.com/evoclock/agent-eval-telemetry/go/internal/telemetry"
)

func TestSixRawSpecsAndAim2Theme(t *testing.T) {
	_, evals, err := faultline.Load("../../../fixtures/faultline/rerun1_counts_sample.json")
	if err != nil {
		t.Fatal(err)
	}
	charts := Build(telemetry.Metrics{}, evals)
	if len(charts) != 6 {
		t.Fatal("expected all six charts")
	}
	palette, err := assets.Palette()
	if err != nil {
		t.Fatal(err)
	}
	for _, c := range charts {
		if c.Spec["kind"] != "plot" {
			t.Error("not a raw plot specification")
		}
		theme := c.Spec["theme"].(map[string]any)
		if theme["legend_position"] != "top" || theme["legend_direction"] != "horizontal" {
			t.Fatal("legend not a horizontal top band")
		}
		for _, name := range []string{"plot_background", "panel_background"} {
			if theme[name].(map[string]any)["fill"] != palette.Light["panel"] {
				t.Fatal("not flockmate light ground")
			}
		}
		grid := theme["panel_grid_major"].(map[string]any)
		if grid["blank"] != false || grid["size"] != 0.5 || grid["linetype"] != "solid" || grid["color"] != "#e3deda" {
			t.Fatal("major gridline style mismatch")
		}
		if theme["panel_grid_minor"].(map[string]any)["blank"] != true {
			t.Fatal("minor gridlines enabled")
		}
		b, err := json.Marshal(c.Spec)
		if err != nil {
			t.Fatal(err)
		}
		if strings.Contains(string(b), "dashed") {
			t.Fatal("prohibited dashed line")
		}
	}
	scatter := charts[4].Spec
	layers := scatter["layers"].([]any)
	reference := layers[0].(map[string]any)
	if reference["geom"] != "abline" || reference["slope"] != 1 || reference["intercept"] != 0 {
		t.Fatal("missing y=x reference")
	}
	data := scatter["data"].(map[string]any)
	if data["solve"].([]float64)[0] != 100 || data["clean"].([]float64)[0] < 93.9 || data["clean"].([]float64)[0] > 94 {
		t.Fatal("wrong raw aggregate rates")
	}
}
