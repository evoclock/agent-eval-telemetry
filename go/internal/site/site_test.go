package site

import (
	"context"
	"database/sql"
	"encoding/json"
	htmlpkg "html"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"

	"github.com/evoclock/agent-eval-telemetry/go/internal/assets"
	"github.com/evoclock/agent-eval-telemetry/go/internal/canaries"
)

var testNow = time.Date(2026, 12, 24, 12, 0, 0, 0, time.UTC)

func fixture(t *testing.T) Options {
	t.Helper()
	dir := t.TempDir()
	dbPath := filepath.Join(dir, "telemetry.db")
	db, err := sql.Open("sqlite3", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	source, err := os.ReadFile("../../../src/agent_eval/db.py")
	if err != nil {
		t.Fatal(err)
	}
	_, schema, ok := strings.Cut(string(source), `SCHEMA_SQL = """`)
	if !ok {
		t.Fatal("Python schema source missing")
	}
	schema, _, ok = strings.Cut(schema, `"""`)
	if !ok {
		t.Fatal("Python schema terminator missing")
	}
	if _, err = db.Exec(schema); err != nil {
		t.Fatal(err)
	}
	token := "ghp_" + strings.Repeat("A", 40)
	label := token + " /Users/fakeuser/private-repo fake.person@example.invalid </script><script>alert(1)</script>\nThis policy is idiotic."
	now := testNow.Format(time.RFC3339)
	for _, q := range []struct {
		sql  string
		args []any
	}{
		{`INSERT INTO sessions(session_id,harness,model,reasoning_effort,started_at) VALUES('s',?,'fixture-model','high',?)`, []any{label, now}},
		{`INSERT INTO tool_calls(call_id,session_id,harness,tool_name,skill_name,success,timestamp,error) VALUES('t','s',?,?,?,0,?,?)`, []any{label, label, label, now, label}},
		{`INSERT INTO spans(span_id,trace_id,session_id,harness,name,start_ns,end_ns,attributes_json) VALUES('span','trace','s',?,?,?,?,?)`, []any{label, label, testNow.UnixNano(), testNow.UnixNano(), `{"tool_args":"` + token + ` /home/fakeuser fake.person@example.invalid","tool_output":"This policy is idiotic."}`}},
		{`INSERT INTO session_annotations(session_id,verdict,notes,updated_at) VALUES('s','partial',?,?)`, []any{label, now}},
		{`INSERT INTO trace_messages(msg_id,session_id,harness,seq,role,content,timestamp) VALUES('msg','s','fixture',1,'assistant',?,?)`, []any{label, now}},
		{`INSERT INTO canary_runs(run_id,suite_name,case_id,harness,model,status,checks_passed,checks_total,findings_json,ran_at) VALUES('c',?,?,?,?,'fail',0,1,?,?)`, []any{label, label, label, label, label, now}},
	} {
		if _, err = db.Exec(q.sql, q.args...); err != nil {
			t.Fatal(err)
		}
	}
	return Options{DB: dbPath, RouteSpec: "../../../fixtures/routes/pstack_route.json", FaultlineCounts: "../../../fixtures/faultline/rerun1_counts_sample.json", Sentinels: "../../../fixtures/canaries/sentinel_episodes.json", SanitizeRules: "../../../fixtures/sanitize_rules.json", OutDir: filepath.Join(dir, "site"), GitSHA: "0123456789abcdef", Now: testNow}
}
func page(t *testing.T, o Options, name string) string {
	t.Helper()
	b, err := os.ReadFile(filepath.Join(o.OutDir, name))
	if err != nil {
		t.Fatal(err)
	}
	return string(b)
}

func TestBuildSanitiserCanarySQLiteToHTML(t *testing.T) {
	o := fixture(t)
	before, err := os.ReadFile(o.DB)
	if err != nil {
		t.Fatal(err)
	}
	result, err := Build(context.Background(), o)
	if err != nil {
		t.Fatal(err)
	}
	if result.Manifest.Sessions != 1 || result.Manifest.Tools != 1 {
		t.Fatal("wrong manifest counts")
	}
	for _, name := range []string{"index.html", "faultline.html"} {
		html := page(t, o, name)
		for _, fake := range []string{"ghp_" + strings.Repeat("A", 40), "/Users/fakeuser/private-repo", "fake.person@example.invalid", "</script><script>alert(1)</script>", "This policy is idiotic.", "/home/fakeuser"} {
			if strings.Contains(html, fake) {
				t.Errorf("%s leaked seeded input", name)
			}
		}
		for _, required := range []string{`<meta name="eval-canary" content="` + canaries.GUID + `">`, `<!-- eval-canary: ` + canaries.GUID + ` -->`, o.GitSHA, `integrity="` + assets.SRI + `"`, "less than a minute", "2026-12-24T12:00:00Z"} {
			if !strings.Contains(htmlpkg.UnescapeString(html), required) {
				t.Errorf("%s missing %q", name, required)
			}
		}
		if strings.Contains(strings.ToLower(html), "plotly") {
			t.Error("unexpected other plot library")
		}
	}
	license, err := os.ReadFile(filepath.Join(o.OutDir, "lets-plot.js.LICENSE.txt"))
	if err != nil || !strings.Contains(string(license), "MIT License") {
		t.Fatal("license sidecar missing")
	}
	index := page(t, o, "index.html")
	if !strings.Contains(index, "[REDACTED:github-token]") || !strings.Contains(index, "~/private-repo") {
		t.Fatal("seeded displayed labels were not sanitised")
	}
	after, err := os.ReadFile(o.DB)
	if err != nil {
		t.Fatal(err)
	}
	if string(before) != string(after) {
		t.Fatal("read-only build changed database")
	}
	b, err := os.ReadFile(filepath.Join(o.OutDir, "build-manifest.json"))
	if err != nil {
		t.Fatal(err)
	}
	var manifest canaries.Manifest
	if err = json.Unmarshal(b, &manifest); err != nil {
		t.Fatal(err)
	}
	if err = manifest.Validate(); err != nil {
		t.Fatal(err)
	}
}

func TestPipelineRejectsBeforeWritingAndOverrideStaysRed(t *testing.T) {
	for _, name := range []string{"stale", "session drop", "tool drop"} {
		t.Run(name, func(t *testing.T) {
			o := fixture(t)
			if name == "stale" {
				o.Now = testNow.Add(37 * time.Hour)
			} else {
				previous := canaries.Manifest{Version: 1, BuiltAt: testNow, NewestEvent: testNow, Sessions: 1, Tools: 1}
				if name == "session drop" {
					previous.Sessions = 3
				} else {
					previous.Tools = 3
				}
				b, _ := json.Marshal(previous)
				o.PrevManifest = filepath.Join(filepath.Dir(o.DB), "prev.json")
				if err := os.WriteFile(o.PrevManifest, b, 0600); err != nil {
					t.Fatal(err)
				}
			}
			if _, err := Build(context.Background(), o); err == nil {
				t.Fatal("pipeline failure passed")
			}
			if _, err := os.Stat(o.OutDir); !os.IsNotExist(err) {
				t.Fatal("failed build wrote output")
			}
			o.AllowStale = true
			r, err := Build(context.Background(), o)
			if err != nil {
				t.Fatal(err)
			}
			if r.Checks[2].Pass || !strings.Contains(page(t, o, "index.html"), `class="banner fail"`) {
				t.Fatal("override hid failure")
			}
		})
	}
}

func TestSentinelDriftRendersRed(t *testing.T) {
	o := fixture(t)
	b, err := os.ReadFile(o.Sentinels)
	if err != nil {
		t.Fatal(err)
	}
	var episodes []canaries.Episode
	if err = json.Unmarshal(b, &episodes); err != nil {
		t.Fatal(err)
	}
	episodes[0].SubmittedAnswer = 5
	b, _ = json.Marshal(episodes)
	o.Sentinels = filepath.Join(filepath.Dir(o.DB), "drift.json")
	if err = os.WriteFile(o.Sentinels, b, 0600); err != nil {
		t.Fatal(err)
	}
	result, err := Build(context.Background(), o)
	if err != nil {
		t.Fatal(err)
	}
	if result.Checks[1].Pass {
		t.Fatal("drift passed")
	}
	for _, name := range []string{"index.html", "faultline.html"} {
		if !strings.Contains(page(t, o, name), `class="banner fail"`) {
			t.Fatal("drift banner not red")
		}
	}
	if !strings.Contains(page(t, o, "faultline.html"), "failed") {
		t.Fatal("observed failed sentinel verdict absent")
	}
}
func TestContaminationRendersRed(t *testing.T) {
	o := fixture(t)
	db, err := sql.Open("sqlite3", o.DB)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = db.Exec(`UPDATE trace_messages SET content=?`, "model output "+canaries.GUID); err != nil {
		t.Fatal(err)
	}
	db.Close()
	result, err := Build(context.Background(), o)
	if err != nil {
		t.Fatal(err)
	}
	if result.Checks[0].Pass || !strings.Contains(page(t, o, "index.html"), `class="banner fail"`) {
		t.Fatal("contamination not surfaced")
	}
}
func TestCleanBuildBannerAndCustomManifest(t *testing.T) {
	o := fixture(t)
	o.OutManifest = filepath.Join(filepath.Dir(o.DB), "custom/manifest.json")
	if _, err := Build(context.Background(), o); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(page(t, o, "index.html"), `class="banner pass"`) {
		t.Fatal("clean build not green")
	}
	o.PrevManifest = o.OutManifest
	if _, err := Build(context.Background(), o); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(page(t, o, "index.html"), "previous row-count baseline checked") {
		t.Fatal("baseline not checked")
	}
}
func TestMissingInputsFailLoudly(t *testing.T) {
	for _, name := range []string{"db", "routes", "counts", "sentinels", "rules", "manifest"} {
		t.Run(name, func(t *testing.T) {
			o := fixture(t)
			missing := filepath.Join(filepath.Dir(o.DB), "missing")
			switch name {
			case "db":
				o.DB = missing
			case "routes":
				o.RouteSpec = missing
			case "counts":
				o.FaultlineCounts = missing
			case "sentinels":
				o.Sentinels = missing
			case "rules":
				o.SanitizeRules = missing
			case "manifest":
				o.PrevManifest = missing
				o.AllowStale = true
			}
			if _, err := Build(context.Background(), o); err == nil {
				t.Fatal("missing input passed")
			}
			if _, err := os.Stat(o.OutDir); !os.IsNotExist(err) {
				t.Fatal("failed build wrote output")
			}
			if name == "db" {
				if _, err := os.Stat(missing); !os.IsNotExist(err) {
					t.Fatal("missing database was created")
				}
			}
		})
	}
}
func TestCLIStaleExitAndOverride(t *testing.T) {
	o := fixture(t)
	db, err := sql.Open("sqlite3", o.DB)
	if err != nil {
		t.Fatal(err)
	}
	for _, table := range []string{"sessions", "spans", "tool_calls", "trace_messages", "canary_runs"} {
		if _, err = db.Exec("DELETE FROM " + table); err != nil {
			t.Fatal(err)
		}
	}
	db.Close()
	binary := filepath.Join(t.TempDir(), "agent-eval-site")
	cmd := exec.Command(filepath.Join(runtime.GOROOT(), "bin", "go"), "build", "-o", binary, "../../cmd/agent-eval-site")
	if b, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("build CLI: %v %s", err, b)
	}
	args := []string{"--db", o.DB, "--route-spec", o.RouteSpec, "--faultline-counts", o.FaultlineCounts, "--sentinels", o.Sentinels, "--sanitize-rules", o.SanitizeRules, "--out-dir", o.OutDir}
	if b, err := exec.Command(binary, args...).CombinedOutput(); err == nil || !strings.Contains(string(b), "pipeline canary") {
		t.Fatalf("expected nonzero stale exit: %v %s", err, b)
	}
	if b, err := exec.Command(binary, append(args, "--allow-stale")...).CombinedOutput(); err != nil {
		t.Fatalf("override failed: %v %s", err, b)
	}
	if !strings.Contains(page(t, o, "index.html"), `class="banner fail"`) {
		t.Fatal("CLI override banner not red")
	}
	manifestPath := filepath.Join(o.OutDir, "build-manifest.json")
	if b, err := exec.Command(binary, append(args, "--allow-stale", "--prev-manifest", manifestPath)...).CombinedOutput(); err != nil {
		t.Fatalf("offline manifest cannot be reused: %v %s", err, b)
	}
}
