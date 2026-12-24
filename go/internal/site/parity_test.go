package site

import (
	"context"
	"encoding/json"
	"strings"
	"testing"
)

func embeddedPayload(t *testing.T, html string) map[string]any {
	t.Helper()
	_, raw, ok := strings.Cut(html, "const TELEMETRY=")
	if !ok {
		t.Fatal("interactive trace payload absent")
	}
	raw, _, ok = strings.Cut(raw, ";\nwindow.__charts=")
	if !ok {
		t.Fatal("payload terminator absent")
	}
	var p map[string]any
	if err := json.Unmarshal([]byte(raw), &p); err != nil {
		t.Fatal(err)
	}
	return p
}
func TestBuildIncludesTraceExplorerPayload(t *testing.T) {
	o := fixture(t)
	if _, err := Build(context.Background(), o); err != nil {
		t.Fatal(err)
	}
	html := page(t, o, "index.html")
	p := embeddedPayload(t, html)
	traces := p["traces"].([]any)
	if len(traces) != 1 {
		t.Fatal("fixture trace missing")
	}
	trace := traces[0].(map[string]any)
	if len(trace["spans"].([]any)) != 1 || len(trace["messages"].([]any)) != 1 {
		t.Fatal("trace spans/messages missing")
	}
	raw, _ := json.Marshal(p)
	for _, secret := range []string{"ghp_" + strings.Repeat("A", 40), "/Users/fakeuser", "/home/fakeuser", "fake.person@example.invalid", "idiotic"} {
		if strings.Contains(string(raw), secret) {
			t.Fatalf("trace publication leaked fake canary %q", secret)
		}
	}
	for _, id := range []string{"mermaid-canvas", "view-waterfall", "view-transcript", "lbl-verdict", "lbl-bug", "lbl-failure", "lbl-thinking", "lbl-split", "lbl-notes", "btn-import-labels", "time-range", "slice-harness", "chart-beeswarm", "chart-faultline-dumbbell"} {
		if !strings.Contains(html, `id="`+id+`"`) {
			t.Errorf("missing view/control %s", id)
		}
	}
	if !strings.Contains(page(t, o, "trace.html"), "mermaid.min.js") {
		t.Fatal("trace page does not self-host Mermaid")
	}
}
func TestNoTranscriptsExcludesMessageContent(t *testing.T) {
	o := fixture(t)
	o.NoTranscripts = true
	if _, err := Build(context.Background(), o); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"index.html", "trace.html", "faultline.html"} {
		p := embeddedPayload(t, page(t, o, name))
		if !p["no_transcripts"].(bool) {
			t.Fatal("exclusion flag absent")
		}
		for _, trace := range p["traces"].([]any) {
			if len(trace.(map[string]any)["messages"].([]any)) != 0 {
				t.Fatal("transcript exclusion leaked messages")
			}
		}
	}
}
