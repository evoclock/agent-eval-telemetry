package main

import (
	"context"
	"flag"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"

	"github.com/evoclock/agent-eval-telemetry/go/internal/canaries"
	"github.com/evoclock/agent-eval-telemetry/go/internal/site"
)

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, "agent-eval-site:", err)
		os.Exit(1)
	}
}
func run() error {
	home, err := os.UserHomeDir()
	if err != nil {
		return err
	}
	root := fixtureRoot()
	var o site.Options
	flag.StringVar(&o.DB, "db", filepath.Join(home, ".agent-eval", "telemetry.db"), "existing telemetry SQLite DB (read-only)")
	flag.StringVar(&o.RouteSpec, "route-spec", filepath.Join(root, "fixtures/routes/pstack_route.json"), "route specification JSON")
	flag.StringVar(&o.FaultlineCounts, "faultline-counts", filepath.Join(root, "fixtures/faultline/rerun1_counts_sample.json"), "FAULTLINE aggregate counts JSON")
	flag.StringVar(&o.Sentinels, "sentinels", filepath.Join(root, "fixtures/canaries/sentinel_episodes.json"), "fixed sentinel episodes JSON")
	flag.StringVar(&o.SanitizeRules, "sanitize-rules", filepath.Join(root, "fixtures/sanitize_rules.json"), "additional publication sanitisation rules")
	flag.StringVar(&o.OutDir, "out-dir", "out", "static site output directory")
	flag.StringVar(&o.PrevManifest, "prev-manifest", "", "previous successful build manifest")
	flag.StringVar(&o.OutManifest, "out-manifest", "", "manifest output (default out-dir/build-manifest.json)")
	flag.BoolVar(&o.AllowStale, "allow-stale", false, "explicit fixture/offline override of freshness and row-count failures (banner remains red)")
	flag.IntVar(&o.MaxTraces, "max-traces", 60, "maximum recent traces to embed (250 spans / 40 messages each)")
	flag.BoolVar(&o.NoTranscripts, "no-transcripts", false, "exclude transcript message content from static output")
	flag.BoolVar(&o.Presidio, "presidio", false, "opt in to installed local Presidio backend; no downloads")
	flag.Parse()
	if o.MaxTraces < 1 {
		return fmt.Errorf("max-traces must be positive")
	}
	if flag.NArg() != 0 {
		return fmt.Errorf("unexpected positional arguments")
	}
	sha, err := exec.Command("git", "rev-parse", "HEAD").Output()
	if err != nil {
		return fmt.Errorf("resolve git build SHA: %w", err)
	}
	o.GitSHA = strings.TrimSpace(string(sha))
	result, err := site.Build(context.Background(), o)
	if err != nil {
		return err
	}
	fmt.Printf("Built %s · sessions=%d tools=%d · marker=%s\n", o.OutDir, result.Manifest.Sessions, result.Manifest.Tools, canaries.GUID)
	for _, c := range result.Checks {
		fmt.Printf("%s: %s (pass=%t)\n", c.Name, c.Status, c.Pass)
	}
	return nil
}
func fixtureRoot() string {
	for _, root := range []string{".", ".."} {
		if _, err := os.Stat(filepath.Join(root, "fixtures/routes/pstack_route.json")); err == nil {
			return root
		}
	}
	return "."
}
