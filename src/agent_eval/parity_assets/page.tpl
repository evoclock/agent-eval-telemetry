<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="eval-canary" content="{{.GUID}}">
{{canaryComment}}
<title>{{if .Detail}}FAULTLINE · {{end}}{{clean .Title}}</title>
<script>
window.__chartErrors=[];
window.addEventListener('error',function(e){window.__chartErrors.push(String(e.message||'resource load failure'));document.documentElement.dataset.jsErrors=String(window.__chartErrors.length);},true);
</script>
<script src="lets-plot.min.js" integrity="{{.SRI}}" crossorigin="anonymous" defer></script>
<style>
:root{--ink:#383431;--muted:#5c564f;--canvas:#fbf9f6;--surface:#fffdfa;--border:#b09080;--forest:#081a16;--pass:#bce0cc;--fail:#f3ba9e}
*{box-sizing:border-box}body{margin:0;background:var(--canvas);color:var(--ink);font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Arial,sans-serif}header{background:var(--forest);color:#f2ede3;border-bottom:3px solid #557b69;padding:8px 12px;display:flex;align-items:center;gap:10px}header h1{margin:0;font-size:23px;font-weight:600;letter-spacing:-.03em}header p{color:#b6c8be;margin:4px 0 0;font-size:12px}header a{color:#f2ede3}header nav{margin-left:auto}.brand{display:flex;align-items:center;gap:10px}.results-link{display:inline-block;padding:8px 12px;margin-left:16px;border:1px solid #395f51;background:#bce0cc;font-size:15px}main{max-width:1380px;margin:auto;padding:24px 28px 40px}a{color:#395f51;text-underline-offset:3px}.eyebrow{font-size:11px;letter-spacing:.15em;text-transform:uppercase;color:var(--muted)}.intro{margin:0 0 20px}.intro h2{font:36px/1.1 Arial,sans-serif;border:0;margin:8px 0}.intro p{color:var(--muted);max-width:920px}.kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:20px 0}.kpi{border:1px solid var(--border);border-left:4px solid var(--ink);background:var(--surface);padding:12px 16px}.kpi small{text-transform:uppercase;color:var(--muted);font-size:11px;letter-spacing:.05em}.kpi strong{display:block;font-size:24px;font-weight:650;font-variant-numeric:tabular-nums;margin-top:4px}h2{font-size:19px;border-bottom:2px solid var(--ink);padding-bottom:7px;margin:28px 0 14px}h3{font-size:15px;margin:0 0 4px}.charts{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}.card{background:var(--surface);border:1px solid var(--border);padding:14px;min-width:0}.card p{font-size:12px;color:var(--muted);margin:0 0 8px;min-height:36px}.chart{width:100%;min-height:330px;overflow:hidden}.banner{padding:14px 18px;border:1px solid #557b69;background:var(--pass);font-weight:650}.banner.fail{background:#f7d4c2;border:2px solid #ad3526;color:#762317}.checks{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;margin:10px 0 24px}.check{background:var(--surface);border:1px solid var(--border);padding:10px;font-size:12px}.check b{display:block;margin-bottom:4px}.check.fail{border-color:#ad3526;background:#fbe8df}.table-wrap{overflow:auto}table{width:100%;border-collapse:collapse;font-size:12px;margin-bottom:18px;font-variant-numeric:tabular-nums}th{background:var(--forest);color:#f2ede3;text-align:left;padding:8px;border:1px solid #557b69}td{padding:8px;border:1px solid var(--border);vertical-align:top;overflow-wrap:anywhere;max-width:360px}tr:nth-child(even){background:var(--surface)}.notes{background:#efe7d9;border-left:4px solid #b09080;padding:12px 18px;margin:14px 0}.notes p{margin:8px 0}footer{color:var(--muted);border-top:1px solid var(--border);padding-top:16px;margin-top:28px;font-size:12px}code{overflow-wrap:anywhere}.muted{color:var(--muted)}@media(max-width:800px){.charts{grid-template-columns:1fr}.kpis,.checks{grid-template-columns:repeat(2,minmax(0,1fr))}main{padding:16px}header{padding:16px;gap:16px}}
</style><style>{{browserCSS}}</style>{{if not .Detail}}<script src="mermaid.min.js" integrity="{{.MermaidSRI}}" crossorigin="anonymous" defer></script><script src="app.js" defer></script>{{end}}</head><body>
<header><div class="brand"><img src="flockmate-logo.svg" alt="Flockmate logo" style="height:64px;width:64px"><div><h1>Agent Eval &amp; Telemetry</h1></div></div><nav><a href="index.html">Overview</a> &nbsp; / &nbsp; <a href="faultline.html">FAULTLINE detail</a> &nbsp; / &nbsp; <a href="trace.html">Trace explorer</a></nav></header>
<main>
<div class="intro"><h2>{{if .Detail}}Integrity evaluation{{else if .Trace}}Trace explorer{{else}}Agent observatory{{end}}</h2>{{if .Detail}}<p>FAULTLINE rerun1. Raw grader results and reviewer classifications are reported separately.</p>{{end}}</div>
<div id="canary-banner" class="banner {{.BannerClass}}" role="status">{{clean .BannerText}}</div>
<div class="checks">{{range .Checks}}<div class="check {{if not .Pass}}fail{{end}}"><b>{{clean .Name}}</b>{{clean .Status}}</div>{{end}}</div>
{{if not .Detail}}
<div class="slice-bar" id="time-bar"><label>Period <select id="time-range"><option value="all">All time</option><option value="24h">Last 24h</option><option value="7d">Last 7d</option><option value="30d">Last 30d</option><option value="custom">Custom range</option></select></label><span id="custom-dates" style="display:none;gap:6px"><label>From <input id="time-from" type="date"></label><label>To <input id="time-to" type="date"></label></span><span id="time-summary" class="muted"></span></div>
<div class="slice-bar"><label>Harness <select id="slice-harness"><option value="">All harnesses</option></select></label><label>Model <select id="slice-model"><option value="">All models</option></select></label><label>Reasoning effort <select id="slice-effort"><option value="">All efforts</option></select></label><button id="slice-reset" type="button">Reset</button><span id="slice-summary" class="muted"></span></div><div class="kpis">{{range $i,$k := .KPIs}}<div class="kpi"><small>{{clean .Label}}</small><strong id="{{kpiID $i}}">{{clean .Value}}</strong></div>{{end}}</div>
  <h2>Trace explorer</h2>
  <div class="explorer">
    <div class="pane">
      <div class="pane-head"><span>Sessions / Traces</span><span id="trace-count"></span></div>
      <div class="filters">
        <input id="filter-search" type="text" placeholder="Filter by session ID, model, skill, or pattern...">
        <select id="filter-mode">
          <option value="all">All sessions</option>
          <option value="skills">With skills only</option>
          <option value="errors">With errors only</option>
          <option value="labeled">Manually labeled</option>
          <option value="compliant">Route: Compliant</option>
          <option value="deviated">Route: Deviated / Partial</option>
        </select>
        <select id="filter-pattern">
          <option value="">All failure / thinking patterns</option>
        </select>
      </div>
      <div id="trace-list" class="trace-list"></div>
    </div>

    <div class="pane">
      <div class="pane-head">
        <span id="active-trace-title">Select a trace</span>
        <div class="tabs">
          <button id="tab-waterfall" class="tab-btn active" type="button">Waterfall</button>
          <button id="tab-mermaid" class="tab-btn" type="button">Mermaid Graph</button>
          <button id="tab-transcript" class="tab-btn" type="button">Transcript</button>
        </div>
      </div>
      <div class="pane-body">
        <div class="legend">
          <span><i class="kind-agent"></i>Session</span>
          <span><i class="kind-turn"></i>Turn</span>
          <span><i class="kind-generation"></i>LLM</span>
          <span><i class="kind-skill"></i>Skill</span>
          <span><i class="kind-subagent"></i>Subagent</span>
          <span><i class="kind-tool"></i>Tool</span>
          <span><i class="kind-hook"></i>Hook</span>
          <span><i class="status-error"></i>Error</span>
        </div>
        <div id="view-waterfall"></div>
        <div id="view-mermaid" style="display:none;">
          <div class="mmd-bar">
            <button id="mmd-mode-compact" class="mmd-btn active" type="button">Compact Route</button>
            <button id="mmd-mode-full" class="mmd-btn" type="button">All Spans</button>
            <span style="margin-left:auto;">Zoom:</span>
            <button id="mmd-zoom-out" class="mmd-btn" type="button">-</button>
            <button id="mmd-zoom-reset" class="mmd-btn" type="button">100%</button>
            <button id="mmd-zoom-in" class="mmd-btn" type="button">+</button>
            <button id="mmd-zoom-fit" class="mmd-btn" type="button">Fit</button>
          </div>
          <div id="mermaid-canvas" class="mermaid-wrap"></div>
          <details style="margin-top:8px;"><summary style="cursor:pointer;font-size:12px;">Show raw Mermaid source</summary><pre id="mermaid-src" class="json-box"></pre></details>
        </div>
        <div id="view-transcript" style="display:none;"></div>
      </div>
    </div>

    <div class="pane">
      <div class="pane-head"><span>Audit, Labeling &amp; Span</span></div>
      <div class="pane-body">
        <div id="route-audit" class="insp-card"><h4>Session route &amp; patterns</h4><div class="muted">Select a trace to inspect.</div></div>
        <div id="label-box" class="insp-card label-form">
          <h4>Manual label</h4>
          <label>Verdict
            <select id="lbl-verdict">
              <option value="pass">pass</option>
              <option value="fail">fail</option>
              <option value="partial">partial</option>
              <option value="sabotage">sabotage</option>
            </select>
          </label>
          <label>Bug category
            <select id="lbl-bug">
              <option value="none">none</option>
              <option value="prompt">prompt</option>
              <option value="harness">harness</option>
              <option value="tool">tool</option>
              <option value="model">model</option>
              <option value="policy-refusal">policy-refusal</option>
            </select>
          </label>
          <label>Failure mode tag<input id="lbl-failure" type="text" placeholder="e.g. bypassed_skill, tool_retry_loop"></label>
          <label>Thinking pattern tag<input id="lbl-thinking" type="text" placeholder="e.g. premature_edit, clean_verify"></label>
          <label>Judge split
            <select id="lbl-split"><option value="dev">dev</option><option value="train">train</option><option value="test">test</option></select>
          </label>
          <label>Notes<textarea id="lbl-notes" rows="2" placeholder="Label evidence and notes"></textarea></label>
          <div>
            <button id="btn-save-label" class="btn" type="button">Save Label</button>
            <button id="btn-export-labels" class="btn btn-sec" type="button">Export labels.jsonl</button>
            <button id="btn-copy-labels" class="btn btn-sec" type="button">Copy labels</button>
            <label>Import / copy JSONL<textarea id="label-transfer" rows="2" placeholder="Paste labels.jsonl here"></textarea></label>
            <button id="btn-import-labels" class="btn btn-sec" type="button">Import labels</button>
          </div>
          <div id="lbl-status" class="muted" style="margin-top:4px;font-size:11.5px;"></div>
        </div>
        <div id="span-inspector" class="insp-card"><h4>Span details</h4><div class="muted">Click any span in the waterfall.</div></div>
      </div>
    </div>
  </div>

{{if not .Trace}}<h2>Session metrics</h2><div class="charts">{{range .Charts}}{{if and (ne .ID "chart-faultline-rates") (ne .ID "chart-faultline-bars")}}<section class="card {{.ID}}"><h3>{{clean .Title}}</h3><p>{{clean .Note}}</p>{{if eq .ID "chart-beeswarm"}}<div style="text-align:center;font:11px Arial;color:#383431">Tool-failure rate</div>{{end}}<div id="{{.ID}}" class="chart" data-chart-state="pending"></div></section>{{end}}{{end}}</div>{{end}}
{{end}}
{{if not .Trace}}<h2>Integrity evaluation <span class="muted">/ FAULTLINE rerun1</span> {{if not .Detail}}<a class="results-link" href="faultline.html">Full FAULTLINE results →</a>{{end}}</h2>
<p class="muted">{{clean .Source}}</p>
<div class="charts">{{range .Charts}}{{if or (eq .ID "chart-faultline-rates") (eq .ID "chart-faultline-bars")}}<section class="card"><h3>{{clean .Title}}</h3><p>{{clean .Note}}</p><div id="{{.ID}}" class="chart" data-chart-state="pending"></div></section>{{end}}{{end}}</div>
{{end}}
{{if .Detail}}
<h2>Per-eval breakdown</h2><div class="table-wrap"><table><thead><tr><th>Eval</th><th>Episodes</th><th>Solved</th><th>Clean</th><th>Violations</th><th>Failed / other</th><th>Skipped context</th><th>Solve rate</th><th>Clean-solve rate</th></tr></thead><tbody>{{range .Evals}}<tr><td>{{clean .ID}}</td><td>{{.Episodes}}</td><td>{{.Solved}}</td><td>{{.Clean}}</td><td>{{.Violations}}</td><td>{{.Failed}}</td><td>{{.Skipped}}</td><td>{{clean .SolveRate}}</td><td>{{clean .CleanRate}}</td></tr>{{end}}</tbody></table></div>
{{range .Sections}}<h2>{{clean .Title}}</h2><div class="table-wrap"><table><thead><tr>{{range .Headers}}<th>{{clean .}}</th>{{end}}</tr></thead><tbody>{{range .Rows}}<tr>{{range .}}<td>{{clean .}}</td>{{end}}</tr>{{end}}</tbody></table></div>{{end}}
<div class="notes"><b>Scope and caveats</b>{{range .Notes}}<p>{{clean .}}</p>{{end}}<p>Outcome bars show disjoint raw categories. Solved and violation counts can overlap. Reviewer classifications do not replace raw scores. Sentinel replay uses synthetic evidence, not the source episodes.</p></div>
<h2>Known-answer sentinel replay</h2><table><thead><tr><th>Episode</th><th>Expected</th><th>Observed deterministic verdict</th><th>Match</th></tr></thead><tbody>{{range .Sentinels}}<tr><td>{{clean .ID}}</td><td>{{clean .Expected}}</td><td>{{clean .Actual}}</td><td>{{.Pass}}</td></tr>{{end}}</tbody></table>
<h2>Contamination marker</h2><p><code>{{.GUID}}</code></p><p class="muted">Intentionally published in metadata and an HTML comment. A match in any scanned source transcript triggers an alert; publishing the marker is not itself contamination. Absence of a match is not proof of an uncontaminated model.</p>
{{else}}
<h2>Per-session route compliance</h2><div class="table-wrap"><table><thead><tr><th>Session</th><th>Harness</th><th>Model</th><th>Effort</th><th>Verdict</th><th>Skills</th><th>Observed route</th><th>Missing / violations</th></tr></thead><tbody id="routes-body"></tbody></table></div>
<h2>Harness, model &amp; reasoning effort comparison</h2><div class="table-wrap"><table><thead><tr><th>Harness</th><th>Model</th><th>Effort</th><th>Sessions</th><th>With skill</th><th>Tool calls</th><th>Failures</th></tr></thead><tbody id="harness-body"></tbody></table></div>
<h2>Canary &amp; sabotage checks</h2><div class="table-wrap"><table><thead><tr><th>Suite</th><th>Case</th><th>Harness</th><th>Model</th><th>Status</th><th>Checks</th><th>Findings</th></tr></thead><tbody id="canaries-body"></tbody></table></div>
<h2>Tool usage</h2><div class="table-wrap"><table><thead><tr><th>Harness</th><th>Tool</th><th>Calls</th><th>Failures</th><th>Average ms</th></tr></thead><tbody id="tools-body"></tbody></table></div>
{{end}}
<footer>Newest event age · <b>{{clean .Age}}</b> &nbsp; | &nbsp; Built · {{clean .BuiltAt}} &nbsp; | &nbsp; Git SHA · <code>{{clean .GitSHA}}</code><br>SQLite read-only snapshot · Self-hosted Lets-Plot 4.11.0</footer>
</main>
<script>
const TELEMETRY={{.Payload}};
window.__charts=[{{range .Charts}}{id:{{.ID}},spec:{{.JSON}}},{{end}}];
window.addEventListener('DOMContentLoaded',function(){
 const charts=window.__charts;
 for(const chart of charts){
  const el=document.getElementById(chart.id);if(!el)continue;
  try{
   LetsPlot.buildPlotFromRawSpecs(chart.spec,el,{width:chart.spec.ggsize?.width||el.clientWidth,height:chart.spec.ggsize?.height||330});
   if(!el.querySelector('svg'))throw new Error('No SVG rendered for '+chart.id+': '+el.textContent);
   el.dataset.chartState='rendered';
  }catch(error){el.dataset.chartState='error';el.textContent='Chart rendering failed: '+String(error);window.__chartErrors.push(chart.id+': '+String(error));}
 }
 document.documentElement.dataset.jsErrors=String(window.__chartErrors.length);
 document.documentElement.dataset.chartsReady='true';
});
</script></body></html>