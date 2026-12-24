package telemetry

import (
	"database/sql"
	"encoding/json"
	"fmt"
	"sort"
)

type ReadOptions struct {
	MaxTraces     int
	NoTranscripts bool
}
type Session struct {
	ID       string  `json:"session_id"`
	Harness  string  `json:"harness"`
	Model    string  `json:"model"`
	Effort   string  `json:"reasoning_effort"`
	Started  string  `json:"started_at"`
	Spans    int     `json:"spans"`
	Tools    int     `json:"tool_calls"`
	Failures int     `json:"failed_tools"`
	HasSkill bool    `json:"has_skill"`
	Labeled  bool    `json:"labeled"`
	Verdict  string  `json:"route_verdict"`
	Duration float64 `json:"duration_ms"`
}
type Payload struct {
	Sessions      []Session        `json:"session_index"`
	Traces        []map[string]any `json:"traces"`
	Routes        []map[string]any `json:"routes"`
	Patterns      map[string]any   `json:"patterns"`
	Skills        []map[string]any `json:"daily_skills"`
	Tools         []map[string]any `json:"daily_tools"`
	Canaries      []map[string]any `json:"canaries"`
	NoTranscripts bool             `json:"no_transcripts"`
}

func records(tx *sql.Tx, q string, args ...any) ([]map[string]any, error) {
	rows, err := tx.Query(q, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	cols, err := rows.Columns()
	if err != nil {
		return nil, err
	}
	out := []map[string]any{}
	for rows.Next() {
		v := make([]any, len(cols))
		p := make([]any, len(cols))
		for i := range v {
			p[i] = &v[i]
		}
		if err = rows.Scan(p...); err != nil {
			return nil, err
		}
		r := map[string]any{}
		for i, c := range cols {
			if b, ok := v[i].([]byte); ok {
				v[i] = string(b)
			}
			r[c] = v[i]
		}
		out = append(out, r)
	}
	return out, rows.Err()
}
func str(x any) string {
	if x == nil {
		return ""
	}
	return fmt.Sprint(x)
}
func num(x any) float64 {
	switch v := x.(type) {
	case int64:
		return float64(v)
	case float64:
		return v
	}
	return 0
}
func (s Session) identity() map[string]any {
	return map[string]any{"session_id": s.ID, "harness": s.Harness, "model": s.Model, "reasoning_effort": s.Effort}
}
func readPayload(tx *sql.Tx, route *Route, o ReadOptions) (Payload, error) {
	p := Payload{Sessions: []Session{}, Traces: []map[string]any{}, Routes: []map[string]any{}, NoTranscripts: o.NoTranscripts}
	if o.MaxTraces <= 0 {
		o.MaxTraces = 60
	}
	rows, err := records(tx, `SELECT s.session_id,s.harness,COALESCE(s.model,'-') model,COALESCE(s.reasoning_effort,'-') effort,COALESCE(s.started_at,s.ended_at,'') started,
 (SELECT count(*) FROM spans WHERE session_id=s.session_id) spans,
 COALESCE(tc.tools,0) tools, COALESCE(tc.failures,0) failures, COALESCE(tc.has_skill,0) has_skill,
 EXISTS(SELECT 1 FROM session_annotations WHERE session_id=s.session_id) labeled,
 COALESCE((julianday(s.ended_at)-julianday(s.started_at))*86400000,0) duration
 FROM sessions s LEFT JOIN (SELECT session_id,count(*) tools,sum(CASE WHEN success=0 THEN 1 ELSE 0 END) failures,max(CASE WHEN COALESCE(skill_name,'')!='' THEN 1 ELSE 0 END) has_skill FROM tool_calls GROUP BY session_id) tc ON tc.session_id=s.session_id ORDER BY COALESCE(s.started_at,s.ended_at,'') DESC,s.session_id`)
	if err != nil {
		return p, err
	}
	for _, r := range rows {
		p.Sessions = append(p.Sessions, Session{ID: str(r["session_id"]), Harness: str(r["harness"]), Model: str(r["model"]), Effort: str(r["effort"]), Started: str(r["started"]), Spans: int(num(r["spans"])), Tools: int(num(r["tools"])), Failures: int(num(r["failures"])), HasSkill: num(r["has_skill"]) != 0, Labeled: num(r["labeled"]) != 0, Duration: num(r["duration"])})
	}
	p.Skills, err = records(tx, `SELECT session_id,harness,skill_name,substr(COALESCE(timestamp,''),1,10) day,count(*) calls FROM tool_calls WHERE COALESCE(skill_name,'')!='' GROUP BY session_id,harness,skill_name,day`)
	if err != nil {
		return p, err
	}
	p.Tools, err = records(tx, `SELECT session_id,harness,tool_name,substr(COALESCE(timestamp,''),1,10) day,count(*) calls,sum(CASE WHEN success=0 THEN 1 ELSE 0 END) failures,avg(duration_ms) avg_ms,count(duration_ms) duration_samples FROM tool_calls GROUP BY session_id,harness,tool_name,day`)
	if err != nil {
		return p, err
	}
	p.Canaries, err = records(tx, `SELECT suite_name,case_id,harness,model,status,checks_passed,checks_total,findings_json,ran_at FROM canary_runs ORDER BY ran_at DESC`)
	if err != nil {
		return p, err
	}
	patterns := []map[string]any{}
	fc, tc := map[string]int{}, map[string]int{}
	limit := 100
	if o.MaxTraces > limit {
		limit = o.MaxTraces
	}
	for i := range p.Sessions {
		if i >= limit {
			break
		}
		s := &p.Sessions[i]
		tools, err := records(tx, `SELECT call_id,tool_name,COALESCE(skill_name,'') skill_name,COALESCE(subagent_name,'') subagent_name,success,duration_ms,timestamp,error FROM tool_calls WHERE session_id=? ORDER BY COALESCE(timestamp,''),rowid`, s.ID)
		if err != nil {
			return p, err
		}
		events := []Event{}
		for _, r := range tools {
			events = append(events, Event{Tool: str(r["tool_name"]), Skill: str(r["skill_name"]), Subagent: str(r["subagent_name"]), Failed: num(r["success"]) == 0})
		}
		texts, err := records(tx, `SELECT content FROM trace_messages WHERE session_id=? AND role='assistant' ORDER BY seq`, s.ID)
		if err != nil {
			return p, err
		}
		messages := []string{}
		for _, r := range texts {
			messages = append(messages, str(r["content"]))
		}
		fails, thinking := Patterns(events, messages)
		if fails == nil {
			fails = []string{}
		}
		if thinking == nil {
			thinking = []string{}
		}
		pat := s.identity()
		pat["failure_patterns"] = fails
		pat["thinking_patterns"] = thinking
		patterns = append(patterns, pat)
		for _, v := range fails {
			fc[v]++
		}
		for _, v := range thinking {
			tc[v]++
		}
		var audit map[string]any
		if route != nil {
			audit = route.Audit(events)
			for k, v := range s.identity() {
				audit[k] = v
			}
			s.Verdict = str(audit["verdict"])
			p.Routes = append(p.Routes, audit)
		}
		if i >= o.MaxTraces {
			continue
		}
		spans, err := records(tx, `SELECT span_id id,parent_span_id parent,name,COALESCE(kind,'span') kind,model,COALESCE(status,'ok') status,start_ns,end_ns,duration_ms,input_tokens in_tokens,output_tokens out_tokens,cost,attributes_json FROM spans WHERE session_id=? ORDER BY COALESCE(start_ns,0),rowid LIMIT 250`, s.ID)
		if err != nil {
			return p, err
		}
		if len(spans) == 0 {
			root := "sess:" + s.ID
			spans = append(spans, map[string]any{"id": root, "name": "session " + s.ID, "kind": "agent", "status": "ok", "model": s.Model, "start_ns": int64(0), "end_ns": int64(0)})
			for j, r := range tools {
				if j >= 200 {
					break
				}
				name, kind := "tool:"+str(r["tool_name"]), "tool"
				if str(r["skill_name"]) != "" {
					name = "skill:" + str(r["skill_name"])
					kind = "skill"
				} else if str(r["subagent_name"]) != "" {
					name = "subagent:" + str(r["subagent_name"])
					kind = "subagent"
				}
				status := "ok"
				if num(r["success"]) == 0 {
					status = "error"
				}
				attrs, _ := json.Marshal(map[string]any{"tool_name": r["tool_name"], "error": r["error"]})
				spans = append(spans, map[string]any{"id": s.ID + ":tc:" + str(r["call_id"]), "parent": root, "name": name, "kind": kind, "status": status, "model": s.Model, "start_ns": int64(j) * 1000000, "end_ns": int64(j+1) * 1000000, "duration_ms": r["duration_ms"], "attributes_json": string(attrs)})
			}
		}
		// Preserve integer nanoseconds until subtraction; converting epoch ns first loses precision.
		var min, max int64
		for _, r := range spans {
			a, _ := r["start_ns"].(int64)
			b, _ := r["end_ns"].(int64)
			if a > 0 && (min == 0 || a < min) {
				min = a
			}
			if b > max {
				max = b
			}
		}
		inTok, outTok, errors := 0., 0., 0
		skillSet := map[string]bool{}
		for _, r := range spans {
			a, _ := r["start_ns"].(int64)
			b, _ := r["end_ns"].(int64)
			if a == 0 {
				a = min
			}
			off := float64(a-min) / 1e6
			if off < 0 {
				off = 0
			}
			r["offset_ms"] = off
			if r["duration_ms"] == nil {
				dur := float64(b-a) / 1e6
				if dur < 0 {
					dur = 0
				}
				r["duration_ms"] = dur
			}
			attrs := map[string]any{}
			_ = json.Unmarshal([]byte(str(r["attributes_json"])), &attrs)
			r["attrs"] = attrs
			delete(r, "attributes_json")
			delete(r, "start_ns")
			delete(r, "end_ns")
			if sk := str(attrs["skill_name"]); sk != "" {
				skillSet[sk] = true
			}
			if str(r["kind"]) == "skill" {
				n := str(r["name"])
				if len(n) > 6 && n[:6] == "skill:" {
					skillSet[n[6:]] = true
				}
			}
			inTok += num(r["in_tokens"])
			outTok += num(r["out_tokens"])
			if str(r["status"]) == "error" {
				errors++
			}
		}
		skills := []string{}
		for k := range skillSet {
			skills = append(skills, k)
		}
		sort.Strings(skills)
		msgs := []map[string]any{}
		if !o.NoTranscripts {
			msgs, err = records(tx, `SELECT role,content,timestamp ts FROM trace_messages WHERE session_id=? ORDER BY seq LIMIT 40`, s.ID)
			if err != nil {
				return p, err
			}
		}
		ann, err := records(tx, `SELECT * FROM session_annotations WHERE session_id=?`, s.ID)
		if err != nil {
			return p, err
		}
		trace := s.identity()
		trace["started_at"] = s.Started
		trace["total_ms"] = float64(max-min) / 1e6
		trace["span_count"] = len(spans)
		trace["in_tokens"] = inTok
		trace["out_tokens"] = outTok
		trace["errors"] = errors
		trace["skills"] = skills
		trace["spans"] = spans
		trace["messages"] = msgs
		trace["failure_patterns"] = fails
		trace["thinking_patterns"] = thinking
		trace["route"] = audit
		if len(ann) > 0 {
			trace["annotation"] = ann[0]
		}
		p.Traces = append(p.Traces, trace)
	}
	counts := func(m map[string]int) []map[string]any {
		out := []map[string]any{}
		keys := []string{}
		for k := range m {
			keys = append(keys, k)
		}
		sort.Strings(keys)
		for _, k := range keys {
			out = append(out, map[string]any{"pattern": k, "count": m[k]})
		}
		return out
	}
	p.Patterns = map[string]any{"sessions": patterns, "failure_counts": counts(fc), "thinking_counts": counts(tc)}
	return p, nil
}
