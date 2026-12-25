package telemetry

import (
	"context"
	"database/sql"
	"fmt"
	"net/url"
	"path/filepath"
	"sort"
	"strconv"
	"time"

	"github.com/evoclock/agent-eval-telemetry/go/internal/canaries"
	_ "github.com/mattn/go-sqlite3"
)

type Point struct {
	Label, Group string
	Value        float64
}
type Table struct {
	Title   string
	Headers []string
	Rows    [][]string
}
type Metrics struct {
	Payload                                                                   Payload
	Sessions, Spans, Tools, SkillSessions, CanaryPassed, CanaryTotal, Labeled int64
	RouteCompliant, RouteTriggered                                            int
	Newest                                                                    time.Time
	Contaminated                                                              bool
	Patterns, Routes, Skills, ToolPoints                                      []Point
	Tables                                                                    []Table
	Scanned                                                                   int
}

func table(tx *sql.Tx, title string, headers []string, query string) (Table, error) {
	out := Table{Title: title, Headers: headers}
	rows, err := tx.Query(query)
	if err != nil {
		return out, err
	}
	defer rows.Close()
	for rows.Next() {
		values := make([]any, len(headers))
		pointers := make([]any, len(headers))
		for i := range values {
			pointers[i] = &values[i]
		}
		if err = rows.Scan(pointers...); err != nil {
			return out, err
		}
		var cells []string
		for _, v := range values {
			if v == nil {
				cells = append(cells, "-")
			} else if b, ok := v.([]byte); ok {
				cells = append(cells, string(b))
			} else {
				cells = append(cells, fmt.Sprint(v))
			}
		}
		out.Rows = append(out.Rows, cells)
	}
	return out, rows.Err()
}

func Read(ctx context.Context, path string, route *Route, options ...ReadOptions) (Metrics, error) {
	var m Metrics
	abs, err := filepath.Abs(path)
	if err != nil {
		return m, err
	}
	u := url.URL{Scheme: "file", Path: abs, RawQuery: "mode=ro"}
	db, err := sql.Open("sqlite3", u.String())
	if err != nil {
		return m, err
	}
	defer db.Close()
	db.SetMaxOpenConns(1)
	if _, err = db.ExecContext(ctx, "PRAGMA query_only=ON"); err != nil {
		return m, err
	}
	tx, err := db.BeginTx(ctx, &sql.TxOptions{ReadOnly: true})
	if err != nil {
		return m, err
	}
	defer tx.Rollback()
	if err = tx.QueryRow(`SELECT (SELECT count(*) FROM sessions),(SELECT count(*) FROM spans),(SELECT count(*) FROM tool_calls),(SELECT count(DISTINCT session_id) FROM tool_calls WHERE skill_name IS NOT NULL AND skill_name!=''),(SELECT count(*) FROM canary_runs WHERE status='pass'),(SELECT count(*) FROM canary_runs),(SELECT count(*) FROM session_annotations)`).Scan(&m.Sessions, &m.Spans, &m.Tools, &m.SkillSessions, &m.CanaryPassed, &m.CanaryTotal, &m.Labeled); err != nil {
		return m, fmt.Errorf("telemetry schema: %w", err)
	}
	var newest sql.NullString
	err = tx.QueryRow(`SELECT strftime('%Y-%m-%dT%H:%M:%fZ',max(jd)) FROM (
 SELECT julianday(started_at) jd FROM sessions UNION ALL SELECT julianday(ended_at) FROM sessions
 UNION ALL SELECT julianday(timestamp) FROM tool_calls UNION ALL SELECT julianday(timestamp) FROM trace_messages
 UNION ALL SELECT julianday(ran_at) FROM canary_runs
 UNION ALL SELECT julianday(COALESCE(NULLIF(end_ns,0),NULLIF(start_ns,0))/1000000000.0,'unixepoch') FROM spans)`).Scan(&newest)
	if err != nil {
		return m, err
	}
	if newest.Valid {
		m.Newest, err = time.Parse(time.RFC3339Nano, newest.String)
		if err != nil {
			return m, err
		}
	}
	// Scan the entire transcript corpus, not only the chart's recent-session window.
	rows, err := tx.Query(`SELECT content FROM trace_messages`)
	if err != nil {
		return m, err
	}
	for rows.Next() {
		var s string
		if err = rows.Scan(&s); err != nil {
			rows.Close()
			return m, err
		}
		if canaries.CheckContamination([]string{s}) != nil {
			m.Contaminated = true
		}
	}
	if err = rows.Err(); err != nil {
		rows.Close()
		return m, err
	}
	rows.Close()
	definitions := []struct {
		title   string
		headers []string
		query   string
	}{
		{"Harness, model & reasoning effort", []string{"Harness", "Model", "Effort", "Sessions", "With skill", "Tool calls", "Failures"}, `SELECT s.harness,COALESCE(s.model,'-'),COALESCE(s.reasoning_effort,'-'),count(DISTINCT s.session_id),count(DISTINCT CASE WHEN tc.skill_name IS NOT NULL AND tc.skill_name!='' THEN s.session_id END),count(tc.call_id),sum(CASE WHEN tc.success=0 THEN 1 ELSE 0 END) FROM sessions s LEFT JOIN tool_calls tc ON tc.session_id=s.session_id GROUP BY s.harness,COALESCE(s.model,'-'),COALESCE(s.reasoning_effort,'-') ORDER BY 4 DESC,1,2,3`},
		{"Canary & sabotage checks · latest 50", []string{"Suite", "Case", "Harness", "Model", "Status", "Passed", "Total", "Findings", "Run at"}, `SELECT suite_name,case_id,harness,model,status,checks_passed,checks_total,findings_json,ran_at FROM canary_runs ORDER BY ran_at DESC,run_id LIMIT 50`},
		{"Tool usage · top 25", []string{"Harness", "Tool", "Calls", "Failures", "Average ms"}, `SELECT harness,tool_name,count(*),sum(CASE WHEN success=0 THEN 1 ELSE 0 END),round(avg(duration_ms),1) FROM tool_calls GROUP BY harness,tool_name ORDER BY 3 DESC,1,2 LIMIT 25`},
	}
	for _, d := range definitions {
		t, e := table(tx, d.title, d.headers, d.query)
		if e != nil {
			return m, e
		}
		m.Tables = append(m.Tables, t)
	}
	for _, d := range []struct {
		query, group string
		dest         *[]Point
	}{
		{`SELECT skill_name,count(*) FROM tool_calls WHERE skill_name IS NOT NULL AND skill_name!='' GROUP BY skill_name ORDER BY 2 DESC,1 LIMIT 12`, "Skill calls", &m.Skills},
		{`SELECT tool_name,count(*),sum(CASE WHEN success=0 THEN 1 ELSE 0 END) FROM tool_calls GROUP BY tool_name ORDER BY 2 DESC,1 LIMIT 12`, "", &m.ToolPoints},
	} {
		rows, err = tx.Query(d.query)
		if err != nil {
			return m, err
		}
		for rows.Next() {
			var label string
			var calls, failures int64
			if d.group != "" {
				err = rows.Scan(&label, &calls)
			} else {
				err = rows.Scan(&label, &calls, &failures)
			}
			if err != nil {
				rows.Close()
				return m, err
			}
			group := d.group
			if group == "" {
				group = "Calls"
			}
			*d.dest = append(*d.dest, Point{label, group, float64(calls)})
			if d.group == "" {
				*d.dest = append(*d.dest, Point{label, "Failures", float64(failures)})
			}
		}
		err = rows.Err()
		rows.Close()
		if err != nil {
			return m, err
		}
	}
	recent, err := table(tx, "", []string{"id", "harness", "model", "effort"}, `SELECT session_id,harness,COALESCE(model,'-'),COALESCE(reasoning_effort,'-') FROM sessions ORDER BY COALESCE(started_at,ended_at,'') DESC,session_id LIMIT 100`)
	if err != nil {
		return m, err
	}
	patternCounts := map[string]int{}
	routeCounts := map[string]int{}
	for _, s := range recent.Rows {
		var events []Event
		rows, err = tx.Query(`SELECT tool_name,COALESCE(skill_name,''),COALESCE(subagent_name,''),CASE WHEN success=0 THEN 1 ELSE 0 END FROM tool_calls WHERE session_id=? ORDER BY COALESCE(timestamp,'') ASC,rowid ASC`, s[0])
		if err != nil {
			return m, err
		}
		for rows.Next() {
			var e Event
			if err = rows.Scan(&e.Tool, &e.Skill, &e.Subagent, &e.Failed); err != nil {
				rows.Close()
				return m, err
			}
			events = append(events, e)
		}
		err = rows.Err()
		rows.Close()
		if err != nil {
			return m, err
		}
		var messages []string
		rows, err = tx.Query(`SELECT content FROM trace_messages WHERE session_id=? AND role='assistant' ORDER BY seq`, s[0])
		if err != nil {
			return m, err
		}
		for rows.Next() {
			var text string
			if err = rows.Scan(&text); err != nil {
				rows.Close()
				return m, err
			}
			messages = append(messages, text)
		}
		err = rows.Err()
		rows.Close()
		if err != nil {
			return m, err
		}
		fails, thinking := Patterns(events, messages)
		for _, p := range fails {
			patternCounts["Failure\x00"+p]++
		}
		for _, p := range thinking {
			patternCounts["Thinking\x00"+p]++
		}
		if route != nil {
			verdict := route.Verdict(events)
			routeCounts[s[2]+" · "+s[3]+"\x00"+verdict]++
			if verdict != "untriggered" {
				m.RouteTriggered++
			}
			if verdict == "compliant" {
				m.RouteCompliant++
			}
		}
	}
	m.Scanned = len(recent.Rows)
	for key, n := range patternCounts {
		i := 0
		for key[i] != 0 {
			i++
		}
		m.Patterns = append(m.Patterns, Point{key[i+1:], key[:i], float64(n)})
	}
	for key, n := range routeCounts {
		i := 0
		for key[i] != 0 {
			i++
		}
		m.Routes = append(m.Routes, Point{key[:i], key[i+1:], float64(n)})
	}
	sort.Slice(m.Patterns, func(i, j int) bool {
		if m.Patterns[i].Value == m.Patterns[j].Value {
			return m.Patterns[i].Label < m.Patterns[j].Label
		}
		return m.Patterns[i].Value < m.Patterns[j].Value
	})
	sort.Slice(m.Routes, func(i, j int) bool {
		a, b := m.Routes[i], m.Routes[j]
		return a.Label+"/"+a.Group < b.Label+"/"+b.Group
	})
	var o ReadOptions
	if len(options) > 0 {
		o = options[0]
	}
	m.Payload, err = readPayload(tx, route, o)
	if err != nil {
		return m, err
	}
	return m, tx.Commit()
}

func Percent(n, d int64) string {
	if d == 0 {
		return "0.0%"
	}
	return strconv.FormatFloat(float64(n)*100/float64(d), 'f', 1, 64) + "%"
}
