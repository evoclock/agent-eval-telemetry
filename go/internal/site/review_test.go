package site

import (
	"context"
	"strings"
	"testing"
)

func TestReviewLayoutAndLiteralWording(t *testing.T) {
	o := fixture(t)
	if _, err := Build(context.Background(), o); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"index.html", "faultline.html", "trace.html"} {
		html := page(t, o, name)
		for _, forbidden := range []string{"SHAP", "dumbbell", "dumbell", "whole story", "A clearer view", "Go + Lets-Plot", "hummingbird-sentoku.png"} {
			if strings.Contains(html, forbidden) {
				t.Errorf("%s contains %q", name, forbidden)
			}
		}
		if !strings.Contains(html, `src="flockmate-logo.svg"`) || !strings.Contains(html, "Agent Eval &amp; Telemetry") {
			t.Error("brand absent")
		}
	}
	html := page(t, o, "index.html")
	if !strings.Contains(html, "<h2>Agent observatory</h2>") {
		t.Error("overview title changed")
	}
	if strings.Index(html, `class="explorer"`) > strings.Index(html, `id="chart-beeswarm"`) {
		t.Error("explorer must precede session distribution")
	}
	if !strings.Contains(html, `href="faultline.html">Full FAULTLINE results →</a>`) {
		t.Error("full results link absent")
	}
	if strings.Contains(html, "<h2>Per-episode results</h2>") {
		t.Error("detail-only additions leaked onto overview")
	}
	if !strings.Contains(page(t, o, "faultline.html"), "<h2>Per-episode results</h2>") {
		t.Error("retained detail absent")
	}
}
