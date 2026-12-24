package plots

import (
	"encoding/json"
	"strings"
	"testing"

	"github.com/evoclock/agent-eval-telemetry/go/internal/assets"
	"github.com/evoclock/agent-eval-telemetry/go/internal/faultline"
	"github.com/evoclock/agent-eval-telemetry/go/internal/telemetry"
)

func TestSevenRawSpecsAndAim2Theme(t *testing.T) {
	_, evals, err := faultline.Load("../../../fixtures/faultline/rerun1_counts_sample.json")
	if err != nil {
		t.Fatal(err)
	}
	charts := Build(telemetry.Metrics{}, evals)
	if len(charts) != 7 {
		t.Fatal("expected four overview charts, dumbbell, beeswarm and outcomes")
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
		if c.ID != "chart-beeswarm" && (theme["legend_position"] != "top" || theme["legend_direction"] != "horizontal") {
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
	dumbbell := charts[4].Spec
	if charts[4].ID != "chart-faultline-dumbbell" {
		t.Fatal("missing dumbbell")
	}
	layer := dumbbell["layers"].([]any)[0].(map[string]any)
	if layer["geom"] != "segment" || layer["xend"] != 100.0 {
		t.Fatal("not a horizontal rate connector")
	}
	scale := dumbbell["scales"].([]any)[0].(map[string]any)
	if scale["limits"].([]int)[0] != 60 {
		t.Fatal("rate axis must start at 60%")
	}
	rates := dumbbell["data"].(map[string]any)["rate"].([]float64)
	if rates[0] != 100 || rates[1] < 93.9 || rates[1] > 94 {
		t.Fatal("wrong raw aggregate rates")
	}
	if charts[1].Spec["coord"].(map[string]any)["name"] != "flip" {
		t.Fatal("route labels must be horizontal")
	}
}
