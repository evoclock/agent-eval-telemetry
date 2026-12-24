package site

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"html/template"
	"os"
	"path/filepath"
	"time"

	"github.com/evoclock/agent-eval-telemetry/go/internal/assets"
	"github.com/evoclock/agent-eval-telemetry/go/internal/canaries"
	"github.com/evoclock/agent-eval-telemetry/go/internal/faultline"
	"github.com/evoclock/agent-eval-telemetry/go/internal/plots"
	"github.com/evoclock/agent-eval-telemetry/go/internal/sanitize"
	"github.com/evoclock/agent-eval-telemetry/go/internal/telemetry"
)

type Options struct {
	DB, RouteSpec, FaultlineCounts, Sentinels, SanitizeRules, OutDir, PrevManifest, OutManifest, GitSHA string
	AllowStale                                                                                          bool
	Now                                                                                                 time.Time
}
type Check struct {
	Name, Status string
	Pass         bool
}
type KPI struct{ Label, Value string }
type DisplayChart struct {
	ID, Title, Note string
	JSON            template.JS
}
type EvalRow struct {
	ID                                                   string
	Episodes, Solved, Clean, Violations, Failed, Skipped int64
	SolveRate, CleanRate                                 string
}
type View struct {
	Title, Age, BuiltAt, GitSHA, GUID, SRI, BannerClass, BannerText, Source string
	Detail                                                                  bool
	KPIs                                                                    []KPI
	Checks                                                                  []Check
	Charts                                                                  []DisplayChart
	Tables                                                                  []telemetry.Table
	Sentinels                                                               []canaries.SentinelResult
	Evals                                                                   []EvalRow
	Notes                                                                   []string
}
type Result struct {
	Manifest canaries.Manifest
	Checks   []Check
}

func Build(ctx context.Context, o Options) (Result, error) {
	var result Result
	now := o.Now
	if now.IsZero() {
		now = time.Now().UTC()
	}
	if o.OutDir == "" {
		return result, fmt.Errorf("out directory is required")
	}
	san, err := sanitize.New(o.SanitizeRules)
	if err != nil {
		return result, err
	}
	if err = san.SelfTest(); err != nil {
		return result, err
	}
	script, err := assets.Script()
	if err != nil {
		return result, err
	}
	if _, err = assets.Palette(); err != nil {
		return result, err
	}
	route, err := telemetry.LoadRoute(o.RouteSpec)
	if err != nil {
		return result, fmt.Errorf("route spec: %w", err)
	}
	sample, evals, err := faultline.Load(o.FaultlineCounts)
	if err != nil {
		return result, fmt.Errorf("FAULTLINE: %w", err)
	}
	b, err := os.ReadFile(o.Sentinels)
	if err != nil {
		return result, err
	}
	var episodes []canaries.Episode
	if err = json.Unmarshal(b, &episodes); err != nil {
		return result, err
	}
	sentinels, err := canaries.Replay(episodes)
	if err != nil {
		return result, err
	}
	m, err := telemetry.Read(ctx, o.DB, route)
	if err != nil {
		return result, err
	}
	manifest := canaries.Manifest{Version: 1, BuiltAt: now, NewestEvent: m.Newest, Sessions: m.Sessions, Tools: m.Tools, GitSHA: san.Text(o.GitSHA)}
	var previous *canaries.Manifest
	if o.PrevManifest != "" {
		b, err = os.ReadFile(o.PrevManifest)
		if err != nil {
			return result, fmt.Errorf("previous manifest: %w", err)
		}
		previous = &canaries.Manifest{}
		if err = json.Unmarshal(b, previous); err != nil {
			return result, fmt.Errorf("previous manifest: %w", err)
		}
		if err = previous.Validate(); err != nil {
			return result, err
		}
	}
	freshness := canaries.CheckFreshnessAndCounts(now, manifest, previous)
	if freshness != nil && !o.AllowStale {
		return result, fmt.Errorf("pipeline canary: %w (use --allow-stale only for fixture/offline builds)", freshness)
	}
	checks := []Check{
		{Name: "Eval contamination", Status: "No marker in scanned transcripts", Pass: !m.Contaminated},
		{Name: "Known-answer sentinels", Status: "Both fixed verdicts match", Pass: canaries.SentinelsPass(sentinels)},
		{Name: "Freshness & pipeline", Status: "Fresh; previous row-count baseline checked", Pass: freshness == nil},
		{Name: "Sanitiser", Status: "Secret, home-path and email probes redacted", Pass: true},
	}
	if m.Contaminated {
		checks[0].Status = "FAIL: marker detected in transcript corpus"
	}
	if !checks[1].Pass {
		checks[1].Status = "FAIL: sentinel verdict drift"
	}
	if previous == nil {
		checks[2].Status = "Fresh; row-count comparison unavailable on first build"
	}
	if freshness != nil {
		checks[2].Status = "OVERRIDDEN: " + freshness.Error()
	}
	total := faultline.Total(evals)
	v := View{Title: "Agent Eval & Telemetry", Age: DataAge(now, m.Newest), BuiltAt: now.Format(time.RFC3339), GitSHA: o.GitSHA, GUID: canaries.GUID, SRI: assets.SRI, Source: sample.Source, Checks: checks, Tables: m.Tables, Sentinels: sentinels, Notes: sample.Notes}
	v.BannerClass, v.BannerText = Banner(checks)
	if previous == nil && v.BannerClass == "pass" {
		v.BannerText += " · Row-count baseline not supplied"
	}
	v.KPIs = []KPI{
		{"Sessions", fmt.Sprint(m.Sessions)}, {"Trace spans", fmt.Sprint(m.Spans)}, {"Tool calls", fmt.Sprint(m.Tools)},
		{"Skill trigger rate", telemetry.Percent(m.SkillSessions, m.Sessions)},
		{"Route compliance", fmt.Sprintf("%d/%d · %s", m.RouteCompliant, m.RouteTriggered, telemetry.Percent(int64(m.RouteCompliant), int64(m.RouteTriggered)))},
		{"Recorded canary pass rate", fmt.Sprintf("%d/%d · %s", m.CanaryPassed, m.CanaryTotal, telemetry.Percent(m.CanaryPassed, m.CanaryTotal))},
		{"Labeled sessions", fmt.Sprint(m.Labeled)}, {"FAULTLINE clean solves", fmt.Sprintf("%d/%d · %s", total.Clean, total.Episodes, telemetry.Percent(total.Clean, total.Episodes))},
	}
	for _, e := range evals {
		v.Evals = append(v.Evals, EvalRow{e.ID, e.Episodes, e.Solved, e.Clean, e.Violations, e.Failed, e.Skipped, telemetry.Percent(e.Solved, e.Episodes), telemetry.Percent(e.Clean, e.Episodes)})
	}
	for _, c := range plots.Build(m, evals) {
		raw, err := san.JSON(c.Spec)
		if err != nil {
			return result, err
		}
		v.Charts = append(v.Charts, DisplayChart{c.ID, c.Title, c.Note, template.JS(raw)})
	}
	// Sanitise every dynamic display string separately from executable markup/spec structure.
	clean := func(s string) string { return san.Text(s) }
	t, err := template.New("page").Funcs(template.FuncMap{"clean": clean, "canaryComment": func() template.HTML { return template.HTML("<!-- eval-canary: " + canaries.GUID + " -->") }}).Parse(pageTemplate)
	if err != nil {
		return result, err
	}
	license, err := assets.FS.ReadFile("LETS-PLOT-LICENSE")
	if err != nil {
		return result, err
	}
	pages := map[string][]byte{"lets-plot.min.js": script, "lets-plot.js.LICENSE.txt": license}
	for _, name := range []string{"index.html", "faultline.html"} {
		v.Detail = name == "faultline.html"
		var buf bytes.Buffer
		if err = t.Execute(&buf, v); err != nil {
			return result, err
		}
		pages[name] = buf.Bytes()
	}
	manifestJSON, err := json.MarshalIndent(manifest, "", "  ")
	if err != nil {
		return result, err
	}
	if err = os.MkdirAll(o.OutDir, 0755); err != nil {
		return result, err
	}
	for _, name := range []string{"lets-plot.min.js", "lets-plot.js.LICENSE.txt", "index.html", "faultline.html"} {
		if err = atomicWrite(filepath.Join(o.OutDir, name), pages[name]); err != nil {
			return result, err
		}
	}
	outManifest := o.OutManifest
	if outManifest == "" {
		outManifest = filepath.Join(o.OutDir, "build-manifest.json")
	}
	if err = atomicWrite(outManifest, manifestJSON); err != nil {
		return result, err
	}
	return Result{manifest, checks}, nil
}

func atomicWrite(path string, b []byte) error {
	if err := os.MkdirAll(filepath.Dir(path), 0755); err != nil {
		return err
	}
	f, err := os.CreateTemp(filepath.Dir(path), ".site-*")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	if _, err = f.Write(b); err != nil {
		f.Close()
		return err
	}
	if err = f.Close(); err != nil {
		return err
	}
	if err = os.Chmod(f.Name(), 0644); err != nil {
		return err
	}
	return os.Rename(f.Name(), path)
}

func Banner(checks []Check) (class, text string) {
	for _, c := range checks {
		if !c.Pass {
			return "fail", "Canary alert · Review failures before trusting this build"
		}
	}
	return "pass", "No detected build-canary failures"
}
func DataAge(now, event time.Time) string {
	if event.IsZero() {
		return "unknown (no timestamped events)"
	}
	age := now.Sub(event)
	if age < 0 {
		return "in the future"
	}
	if age < time.Minute {
		return "less than a minute"
	}
	if age < time.Hour {
		return fmt.Sprintf("%d minutes", int(age.Minutes()))
	}
	return fmt.Sprintf("%d hours %d minutes", int(age.Hours()), int(age.Minutes())%60)
}
