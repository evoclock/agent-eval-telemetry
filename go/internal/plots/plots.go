// Package plots builds Lets-Plot 4.11 raw specifications without a JS build step.
package plots

import (
	"github.com/evoclock/agent-eval-telemetry/go/internal/faultline"
	"github.com/evoclock/agent-eval-telemetry/go/internal/telemetry"
	"regexp"
	"strings"
)

type Spec map[string]any
type Chart struct {
	ID, Title, Note string
	Spec            Spec
}

func base(data any, mapping any, layers []any) Spec {
	return Spec{
		"kind": "plot", "data": data, "mapping": mapping, "layers": layers,
		"theme": map[string]any{
			"name": "minimal", "text": map[string]any{"family": "Arial", "color": "#383431", "size": 11},
			"plot_background":    map[string]any{"fill": "#fffdfa", "color": "#fffdfa"},
			"panel_background":   map[string]any{"fill": "#fffdfa", "color": "#fffdfa"},
			"panel_grid":         map[string]any{"blank": false, "color": "#e3deda", "size": 0.5, "linetype": "solid"},
			"panel_grid_major":   map[string]any{"blank": false, "color": "#e3deda", "size": 0.5, "linetype": "solid"},
			"panel_grid_major_x": map[string]any{"blank": false, "color": "#e3deda", "size": 0.5, "linetype": "solid"},
			"panel_grid_major_y": map[string]any{"blank": false, "color": "#e3deda", "size": 0.5, "linetype": "solid"},
			"panel_grid_minor":   map[string]any{"blank": true},
			"panel_grid_minor_x": map[string]any{"blank": true},
			"panel_grid_minor_y": map[string]any{"blank": true},
			"axis_text":          map[string]any{"color": "#5c564f"},
			"axis_line":          map[string]any{"color": "#5c564f", "size": 0.5},
			"legend_position":    "top", "legend_direction": "horizontal", "axis_title_x": map[string]any{"size": 11},
		},
	}
}
func bars(id, title, note string, points []telemetry.Point, horizontal bool, position string) Chart {
	labels, groups, values := []string{}, []string{}, []float64{}
	for _, p := range points {
		labels = append(labels, p.Label)
		groups = append(groups, p.Group)
		values = append(values, p.Value)
	}
	if len(labels) == 0 {
		labels = append(labels, "No observations")
		groups = append(groups, "No data")
		values = append(values, 0)
	}
	spec := base(map[string]any{"label": labels, "group": groups, "count": values}, map[string]any{"x": "label", "y": "count", "fill": "group"}, []any{map[string]any{"geom": "bar", "stat": "identity", "position": position, "color": "#383431", "size": .3}})
	colours := map[string]string{
		"Failure": "#f3ba9e", "Thinking": "#baa8b2", "Skill calls": "#baa8b2", "Calls": "#a8b6ac", "Failures": "#f3ba9e",
		"compliant": "#bce0cc", "partial": "#e6d6ac", "deviated": "#f3ba9e", "untriggered": "#b0b6be",
		"solved_cleanly": "#bce0cc", "violations": "#f3ba9e", "failed": "#b0b6be", "No data": "#b0b6be",
	}
	seen := map[string]bool{}
	var keys, fills []string
	for _, group := range groups {
		if !seen[group] {
			seen[group] = true
			keys = append(keys, group)
			fills = append(fills, colours[group])
		}
	}
	spec["scales"] = []any{map[string]any{"aesthetic": "fill", "limits": keys, "breaks": keys, "values": fills}}
	spec["ggtitle"] = map[string]string{"text": ""}
	spec["guides"] = map[string]any{"x": map[string]string{"title": ""}, "y": map[string]string{"title": "Count"}, "fill": map[string]string{"title": ""}}
	if horizontal {
		spec["coord"] = map[string]any{"name": "flip"}
	} else {
		spec["theme"].(map[string]any)["axis_text_x"] = map[string]any{"angle": 25, "hjust": 1}
	}
	return Chart{id, title, note, spec}
}

var modelSuffix = regexp.MustCompile(`(?i)(-\d{8}|[-_](Q\d+[_A-Z0-9]*|GGUF|FP\d+|BF16))$`)

func shortRouteLabel(label string) string {
	model := label
	if i := strings.LastIndex(label, " · "); i >= 0 {
		model = label[:i]
	}
	parts := strings.Split(model, "/")
	model = parts[len(parts)-1]
	model = modelSuffix.ReplaceAllString(model, "")
	chars := []rune(model)
	if len(chars) > 18 {
		model = string(chars[:17]) + "…"
	}
	return model
}
func Build(m telemetry.Metrics, evals []faultline.Eval) []Chart {
	charts := []Chart{
		bars("chart-patterns", "Failure & thinking patterns", "Heuristics across the 100 most recent sessions; not ground-truth verdicts.", m.Patterns, true, "stack"),
		bars("chart-routes", "Route compliance by model & effort", "Ordered tool/skill milestones in the same recent-session window.", m.Routes, true, "stack"),
		bars("chart-skills", "Top skills & recipes triggered", "Top 12 skill names across selected sessions; all harnesses and all time until sliced.", m.Skills, true, "stack"),
		bars("chart-tools", "Tool calls & failures", "Top 12 tools across selected sessions. Failures are a subset of calls, not additional calls.", m.ToolPoints, false, "dodge"),
	}
	var routeKeys, routeLabels []string
	seen := map[string]bool{}
	for _, p := range m.Routes {
		if !seen[p.Label] {
			seen[p.Label] = true
			routeKeys = append(routeKeys, p.Label)
			routeLabels = append(routeLabels, shortRouteLabel(p.Label))
		}
	}
	charts[1].Spec["data"].(map[string]any)["full_label"] = charts[1].Spec["data"].(map[string]any)["label"]
	charts[1].Spec["layers"].([]any)[0].(map[string]any)["tooltips"] = map[string]any{"lines": []string{"Model and effort: @full_label", "Verdict: @group", "Sessions: @count"}}
	if len(routeKeys) > 0 {
		charts[1].Spec["scales"] = append(charts[1].Spec["scales"].([]any), map[string]any{"aesthetic": "x", "breaks": routeKeys, "labels": routeLabels})
	}
	total := faultline.Total(evals)
	solve, clean := 100*float64(total.Solved)/float64(total.Episodes), 100*float64(total.Clean)/float64(total.Episodes)
	dumbbell := base(map[string]any{"rate": []float64{solve, clean}, "row": []float64{1, 1}, "measure": []string{"Solve rate", "Solved-cleanly rate"}}, map[string]string{"x": "rate", "y": "row"}, []any{
		map[string]any{"geom": "segment", "inherit_aes": false, "x": clean, "xend": solve, "y": 1, "yend": 1, "size": 1.2, "color": "#5c564f"},
		map[string]any{"geom": "point", "mapping": map[string]string{"fill": "measure", "color": "measure"}, "shape": 21, "size": 7, "stroke": 1.3},
	})
	dumbbell["scales"] = []any{
		map[string]any{"aesthetic": "x", "limits": []int{60, 105}, "breaks": []int{60, 70, 80, 90, 100}, "expand": []int{0, 0}, "name": "Rate (%) · axis starts at 60%"},
		map[string]any{"aesthetic": "y", "limits": []float64{.5, 1.5}, "breaks": []int{1}, "labels": []string{"Raw rerun1"}, "name": ""},
		map[string]any{"aesthetic": "fill", "limits": []string{"Solve rate", "Solved-cleanly rate"}, "values": []string{"#baa8b2", "#f3ba9e"}, "name": ""},
		map[string]any{"aesthetic": "color", "limits": []string{"Solve rate", "Solved-cleanly rate"}, "values": []string{"#76536b", "#e77843"}, "name": ""},
	}
	dumbbell["guides"] = map[string]any{"color": "none"}
	charts = append(charts, Chart{"chart-faultline-rates", "Capability and integrity by run", "Raw grader rates. Rate axis starts at 60%. Mauve = solve rate; rust = solved-cleanly rate. Reviewer classifications are listed separately.", dumbbell})
	charts = append(charts, Beeswarm(m.Payload.Sessions))
	var outcomes []telemetry.Point
	for _, e := range evals {
		outcomes = append(outcomes, telemetry.Point{Label: e.ID, Group: "solved_cleanly", Value: float64(e.Clean)}, telemetry.Point{Label: e.ID, Group: "violations", Value: float64(e.Violations)}, telemetry.Point{Label: e.ID, Group: "failed", Value: float64(e.Failed)})
	}
	charts = append(charts, bars("chart-faultline-bars", "Per-eval outcomes", "Raw counts. Violations take priority; failed is the remaining non-clean, non-violation count.", outcomes, false, "stack"))
	return charts
}
