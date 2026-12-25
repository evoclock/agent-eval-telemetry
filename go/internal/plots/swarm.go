package plots

import (
	"github.com/evoclock/agent-eval-telemetry/go/internal/telemetry"
	"math"
	"sort"
)

const SwarmCap = 150

// PackSwarm uses a conservative 600px x-axis and 5px minimum centre distance.
// Coordinates are deterministic; equal-x points stack vertically, never jitter.
func PackSwarm(xs []float64, maxX float64) []float64 {
	ys := make([]float64, len(xs))
	if maxX <= 0 {
		maxX = 1
	}
	for i, x := range xs {
		candidates := []float64{0}
		for j := 0; j < i; j++ {
			dx := (x - xs[j]) * 600 / maxX
			if math.Abs(dx) < 5 {
				dy := math.Sqrt(25-dx*dx) + .01
				candidates = append(candidates, ys[j]+dy, ys[j]-dy)
			}
		}
		sort.SliceStable(candidates, func(i, j int) bool {
			a, b := math.Abs(candidates[i]), math.Abs(candidates[j])
			if a == b {
				return candidates[i] < candidates[j]
			}
			return a < b
		})
		for _, y := range candidates {
			ok := true
			for j := 0; j < i; j++ {
				dx := (x - xs[j]) * 600 / maxX
				dy := y - ys[j]
				if dx*dx+dy*dy < 24.999 {
					ok = false
					break
				}
			}
			if ok {
				ys[i] = y
				break
			}
		}
	}
	return ys
}
func Beeswarm(sessions []telemetry.Session) Chart {
	groups := map[string][]telemetry.Session{}
	maxX := 1.
	for _, s := range sessions {
		groups[s.Model] = append(groups[s.Model], s)
		x := math.Log10(float64(s.Tools) + 1)
		if x > maxX {
			maxX = x
		}
	}
	models := []string{}
	for k := range groups {
		models = append(models, k)
	}
	sort.Slice(models, func(i, j int) bool {
		a, b := len(groups[models[i]]), len(groups[models[j]])
		if a == b {
			return models[i] < models[j]
		}
		return a > b
	})
	if len(models) > 8 {
		models = models[:8]
	}
	xs, ys, colors, modelCol := []float64{}, []float64{}, []float64{}, []string{}
	ids := []string{}
	centers, labels := []float64{}, []string{}
	q1, q3, median := []float64{}, []float64{}, []float64{}
	span := 0.
	for _, model := range models {
		row := groups[model]
		sort.Slice(row, func(i, j int) bool {
			if row[i].Tools == row[j].Tools {
				return row[i].ID < row[j].ID
			}
			return row[i].Tools < row[j].Tools
		})
		all := []float64{}
		for _, s := range row {
			all = append(all, math.Log10(float64(s.Tools)+1))
		}
		chosen := row
		if len(row) > SwarmCap {
			chosen = make([]telemetry.Session, SwarmCap)
			for i := range chosen {
				chosen[i] = row[i*(len(row)-1)/(SwarmCap-1)]
			}
		}
		xx := []float64{}
		for _, s := range chosen {
			xx = append(xx, math.Log10(float64(s.Tools)+1))
		}
		yy := PackSwarm(xx, maxX)
		extent := 0.
		for _, y := range yy {
			if math.Abs(y) > extent {
				extent = math.Abs(y)
			}
		}
		half := math.Max(35, extent+12)
		center := span + half
		span += half * 2
		centers = append(centers, center)
		labels = append(labels, shortRouteLabel(model))
		q1 = append(q1, all[(len(all)-1)/4])
		q3 = append(q3, all[3*(len(all)-1)/4])
		median = append(median, all[(len(all)-1)/2])
		for i, s := range chosen {
			xs = append(xs, xx[i])
			ys = append(ys, center+yy[i])
			rate := 0.
			if s.Tools > 0 {
				rate = float64(s.Failures) / float64(s.Tools)
			}
			colors = append(colors, rate)
			modelCol = append(modelCol, model)
			ids = append(ids, s.ID)
		}
	}
	if span == 0 {
		span = 100
	}
	layers := []any{
		map[string]any{"geom": "segment", "data": map[string]any{"lo": q1, "hi": q3, "row": centers, "model": models}, "mapping": map[string]string{"x": "lo", "xend": "hi", "y": "row", "yend": "row"}, "inherit_aes": false, "size": 8, "color": "#ede9e4"},
		map[string]any{"geom": "point", "data": map[string]any{"median": median, "row": centers}, "mapping": map[string]string{"x": "median", "y": "row"}, "inherit_aes": false, "shape": 3, "size": 5, "color": "#5c564f"},
		map[string]any{"geom": "point", "mapping": map[string]string{"fill": "failure"}, "shape": 21, "color": "#383431", "stroke": .25, "size": 1.6},
	}
	spec := base(map[string]any{"x": xs, "y": ys, "failure": colors, "model": modelCol, "session_id": ids}, map[string]string{"x": "x", "y": "y"}, layers)
	spec["scales"] = []any{map[string]any{"aesthetic": "x", "limits": []float64{0, maxX}, "expand": []int{0, 0}, "name": "log10(1 + tool calls per session)"}, map[string]any{"aesthetic": "y", "limits": []float64{0, span}, "expand": []int{0, 0}, "breaks": centers, "labels": labels, "name": "Model"}, map[string]any{"aesthetic": "fill", "scale_mapper_kind": "color_gradient", "low": "#baa8b2", "high": "#f3ba9e", "limits": []int{0, 1}, "name": "", "guide": "colorbar"}}
	spec["ggsize"] = map[string]any{"width": 1120, "height": int(math.Ceil(span)) + 110}
	spec["theme"].(map[string]any)["legend_position"] = "top"
	spec["guides"] = map[string]any{"fill": map[string]any{"name": "colorbar", "direction": "horizontal", "title_position": "top", "barwidth": 180, "barheight": 8}}
	return Chart{"chart-beeswarm", "Session distribution by model", "Top 8 models by session count; deterministic quantile cap 150 points/model. X = log10(1 + calls), colour = failure fraction. Pale IQR bars and median ticks summarize all sessions.", spec}
}
