package site

import (
	"embed"
	"html/template"
)

//go:embed explorer.html explorer.css explorer.js slice.js
var browser embed.FS

func browserFile(name string) string {
	b, err := browser.ReadFile(name)
	if err != nil {
		panic(err)
	}
	return string(b)
}

var explorerHTML = browserFile("explorer.html")
var explorerCSS = template.CSS(browserFile("explorer.css") + `
.badge{white-space:nowrap}.table-wrap{max-height:520px;overflow:auto}.pane{max-height:880px}.explorer{grid-template-columns:240px minmax(0,1fr) 300px;min-height:760px}.pane-body{min-width:0}.mermaid-wrap{cursor:grab}.highlight{outline:3px solid #76536b}.chart{overflow:auto}.chart-beeswarm{grid-column:1/-1}.chart-beeswarm .chart{min-width:1120px}.chart-beeswarm.card{overflow:auto}.wf-row.status-error{border-left:3px solid #e77843}.msg-body{max-height:480px;overflow:auto}@media(max-width:1100px){.explorer{grid-template-columns:1fr}}
`)

const sliceControls = `<div class="slice-bar" id="time-bar"><label>Period <select id="time-range"><option value="all">All time</option><option value="24h">Last 24h</option><option value="7d">Last 7d</option><option value="30d">Last 30d</option><option value="custom">Custom range</option></select></label><span id="custom-dates" style="display:none;gap:6px"><label>From <input id="time-from" type="date"></label><label>To <input id="time-to" type="date"></label></span><span id="time-summary" class="muted"></span></div>
<div class="slice-bar"><label>Harness <select id="slice-harness"><option value="">All harnesses</option></select></label><label>Model <select id="slice-model"><option value="">All models</option></select></label><label>Reasoning effort <select id="slice-effort"><option value="">All efforts</option></select></label><button id="slice-reset" type="button">Reset</button><span id="slice-summary" class="muted"></span></div>`
const liveTables = `<h2>Per-session route compliance</h2><div class="table-wrap"><table><thead><tr><th>Session</th><th>Harness</th><th>Model</th><th>Effort</th><th>Verdict</th><th>Skills</th><th>Observed route</th><th>Missing / violations</th></tr></thead><tbody id="routes-body"></tbody></table></div>
<h2>Harness, model &amp; reasoning effort comparison</h2><div class="table-wrap"><table><thead><tr><th>Harness</th><th>Model</th><th>Effort</th><th>Sessions</th><th>With skill</th><th>Tool calls</th><th>Failures</th></tr></thead><tbody id="harness-body"></tbody></table></div>
<h2>Canary &amp; sabotage checks</h2><div class="table-wrap"><table><thead><tr><th>Suite</th><th>Case</th><th>Harness</th><th>Model</th><th>Status</th><th>Checks</th><th>Findings</th></tr></thead><tbody id="canaries-body"></tbody></table></div>
<h2>Tool usage</h2><div class="table-wrap"><table><thead><tr><th>Harness</th><th>Tool</th><th>Calls</th><th>Failures</th><th>Average ms</th></tr></thead><tbody id="tools-body"></tbody></table></div>`
