let activeTrace = null;
let activeView = "waterfall";
let mermaidMode = "compact";
let mermaidZoom = 1.0;

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
}

function badgeClass(verdict) {
  if (verdict === "compliant") return "badge-pass";
  if (verdict === "partial") return "badge-warn";
  if (verdict === "deviated") return "badge-fail";
  return "badge-muted";
}

function buildTreeOrder(spans) {
  const byId = new Map(spans.map(s => [s.id, s]));
  const children = new Map();
  const roots = [];
  for (const s of spans) {
    if (s.parent && byId.has(s.parent)) {
      if (!children.has(s.parent)) children.set(s.parent, []);
      children.get(s.parent).push(s);
    } else {
      roots.push(s);
    }
  }
  const ordered = [];
  const visited=new Set();
  function walk(node, depth) {
    if(visited.has(node.id))return;visited.add(node.id);
    ordered.push({ span: node, depth });
    const kids = children.get(node.id) || [];
    for (const k of kids) walk(k, Math.min(depth + 1, 6));
  }
  for (const r of roots) walk(r, 0);
  for (const s of spans) if(!visited.has(s.id))walk(s,0);
  return ordered;
}

function buildMermaidSource(trace) {
  const lines = ["flowchart LR"];
  lines.push("  classDef agent fill:#9fb6b5,color:#383431,stroke:#5c564f");
  lines.push("  classDef turn fill:#e6d6ac,color:#383431,stroke:#5c564f");
  lines.push("  classDef generation fill:#baa8b2,color:#383431,stroke:#5c564f");
  lines.push("  classDef skill fill:#bce0cc,color:#383431,stroke:#5c564f");
  lines.push("  classDef subagent fill:#f6ccb2,color:#383431,stroke:#5c564f");
  lines.push("  classDef tool fill:#b0b6be,color:#383431,stroke:#5c564f");
  lines.push("  classDef hook fill:#ceaea0,color:#383431,stroke:#5c564f");
  lines.push("  classDef err fill:#f3ba9e,color:#383431,stroke:#9c5f45");

  if (mermaidMode === "compact") {
    // High-level chronological route graph: collapses consecutive identical tool calls
    const steps = trace.spans.filter(s => ["skill", "subagent", "tool"].includes(s.kind) || s.status === "error");
    const grouped = [];
    for (const s of steps) {
      const prev = grouped[grouped.length - 1];
      if (prev && prev.name === s.name && prev.status === s.status) {
        prev.count += 1;
        prev.duration_ms += (s.duration_ms || 0);
      } else {
        grouped.push({ name: s.name, kind: s.kind, status: s.status, count: 1, duration_ms: s.duration_ms || 0 });
      }
    }
    const capped = grouped.slice(0, 35);
    const rootLbl = `${trace.harness} / ${trace.model} (${trace.reasoning_effort})`.replace(/["`<>]/g, "'");
    lines.push(`  n0["${rootLbl}"]`);
    lines.push("  class n0 agent");
    capped.forEach((g, idx) => {
      const nid = "n" + (idx + 1);
      const mult = g.count > 1 ? ` x${g.count}` : "";
      const dur = g.duration_ms ? ` · ${Math.round(g.duration_ms)}ms` : "";
      const lbl = (g.name + mult + dur).replace(/["`<>]/g, "'").slice(0, 44);
      lines.push(`  ${nid}["${lbl}"]`);
      const cls = g.status === "error" ? "err" : (["skill","subagent","tool"].includes(g.kind) ? g.kind : "tool");
      lines.push(`  class ${nid} ${cls}`);
      lines.push(`  n${idx} --> ${nid}`);
    });
    return lines.join("\n");
  }

  const spans = trace.spans.slice(0, 50);
  const idMap = new Map();
  spans.forEach((s, i) => idMap.set(s.id, "n" + i));

  for (const s of spans) {
    const nid = idMap.get(s.id);
    const dur = s.duration_ms ? ` (${Math.round(s.duration_ms)}ms)` : "";
    const label = (s.name + dur).replace(/["`<>]/g, "'").slice(0, 44);
    lines.push(`  ${nid}["${label}"]`);
    const cls = s.status === "error" ? "err" : (["agent","turn","generation","skill","subagent","tool","hook"].includes(s.kind) ? s.kind : "tool");
    lines.push(`  class ${nid} ${cls}`);
  }
  for (const s of spans) {
    if (s.parent && idMap.has(s.parent)) {
      lines.push(`  ${idMap.get(s.parent)} --> ${idMap.get(s.id)}`);
    }
  }
  return lines.join("\n");
}

function applyMermaidZoom(fit) {
  const svg = document.querySelector("#mermaid-canvas svg");
  if (!svg) return;
  if (fit) {
    const wrap = document.getElementById("mermaid-canvas");
    const vb = svg.viewBox && svg.viewBox.baseVal ? svg.viewBox.baseVal.width : svg.getBoundingClientRect().width;
    mermaidZoom = vb > 0 ? Math.max(0.35, Math.min(1.2, (wrap.clientWidth - 24) / vb)) : 1.0;
  }
  svg.style.transform = `scale(${mermaidZoom})`;
}

async function renderMermaid(trace) {
  const src = buildMermaidSource(trace);
  document.getElementById("mermaid-src").textContent = src;
  const canvas = document.getElementById("mermaid-canvas");
  if (!window.mermaid) {
    canvas.innerHTML = '<div class="muted">Mermaid script unavailable offline. Expand raw Mermaid source below to copy into any viewer.</div>';
    return;
  }
  try {
    const { svg } = await window.mermaid.render("mmd-" + Date.now(), src);
    canvas.innerHTML = svg;
    const svgEl = canvas.querySelector("svg");
    if (svgEl) {
      svgEl.removeAttribute("style");
      const vb = svgEl.viewBox && svgEl.viewBox.baseVal;
      if (vb && vb.width > 0) {
        svgEl.setAttribute("width", Math.round(vb.width));
        svgEl.setAttribute("height", Math.round(vb.height));
      }
    }
    applyMermaidZoom(false);
  } catch (err) {
    canvas.innerHTML = '<div class="muted">Mermaid render note: ' + esc(err.message) + '</div>';
  }
}

function renderSpanInspector(span) {
  const box = document.getElementById("span-inspector");
  box.innerHTML = `
    <h4>Span: ${esc(span.name)}</h4>
    <div><b>Kind:</b> ${esc(span.kind)} &middot; <b>Status:</b> ${esc(span.status)}</div>
    <div><b>Model:</b> ${esc(span.model || "-")}</div>
    <div><b>Offset:</b> ${span.offset_ms} ms &middot; <b>Duration:</b> ${span.duration_ms} ms</div>
    <div><b>Tokens:</b> in=${span.in_tokens ?? "-"} / out=${span.out_tokens ?? "-"}</div>
    <details open><summary>Attributes / tool arguments and output · cost ${esc(span.cost ?? '-')}</summary><pre class="json-box">${esc(JSON.stringify(span.attrs || {}, null, 2))}</pre></details>
  `;
}

function loadSavedLabels() {
  try { return JSON.parse(localStorage.getItem("agent_eval_labels") || "{}"); } catch { return {}; }
}

function getSessionLabel(trace) {
  const local = loadSavedLabels();
  return local[trace.session_id] || trace.annotation || null;
}

function renderTranscript(trace) {
  const box = document.getElementById("view-transcript");
  const query=(document.getElementById('transcript-search')?.value||'').toLowerCase();
  const thinking=document.getElementById('transcript-thinking')?.checked!==false;
  const msgs = (trace.messages || []).filter(m=>(thinking||m.role!=='thinking')&&(!query||m.content.toLowerCase().includes(query)));
  if(TELEMETRY.no_transcripts){box.textContent='Transcripts excluded at build time (--no-transcripts).';return;}
  if (!msgs.length) {
    box.innerHTML = '<div class="muted">No user/assistant messages recorded for this session.</div>';
    return;
  }
  box.innerHTML = msgs.map(m => `
    <div class="msg-card msg-${esc(m.role)}">
      <div class="msg-role">${esc(m.role)} ${m.ts ? "&middot; " + esc(m.ts) : ""}</div>
      <pre class="msg-body">${esc(m.content)}</pre>
    </div>
  `).join("");
}

function populateLabelForm(trace) {
  const lbl = getSessionLabel(trace) || {};
  document.getElementById("lbl-verdict").value = lbl.verdict || "pass";
  document.getElementById("lbl-bug").value = lbl.bug_type || "none";
  document.getElementById("lbl-failure").value = lbl.failure_mode || (trace.failure_patterns || []).join(", ");
  document.getElementById("lbl-thinking").value = lbl.thinking_pattern || (trace.thinking_patterns || []).join(", ");
  document.getElementById("lbl-split").value = lbl.judge_split || "dev";
  document.getElementById("lbl-notes").value = lbl.notes || "";
  document.getElementById("lbl-status").textContent = lbl.updated_at ? "Saved " + lbl.updated_at : "Not labeled yet";
}

function renderRouteAudit(trace) {
  const box = document.getElementById("route-audit");
  const r = trace.route;
  const fChips = (trace.failure_patterns || []).map(p => `<span class="chip chip-fail">${esc(p)}</span>`).join("");
  const tChips = (trace.thinking_patterns || []).map(p => `<span class="chip">${esc(p)}</span>`).join("");
  const routeHtml = r ? `
    <div><b>Route:</b> ${esc(r.route_name)} &middot; <span class="badge ${badgeClass(r.verdict)}">${esc(r.verdict.toUpperCase())}</span></div>
    <div style="margin-top:4px;"><b>Observed:</b> <code>${esc((r.observed_route || []).join(" -> ") || "none")}</code></div>
    <div style="margin-top:4px;"><b>Route findings:</b> ${esc(([...(r.violations || []), ...(r.missing_steps || []).map(m => "Missing: " + m)].join("; ")) || "Compliant")}</div>
  ` : '<div class="muted">No route spec attached.</div>';
  box.innerHTML = `
    <h4>Session route &amp; patterns</h4>
    ${routeHtml}
    <div style="margin-top:6px;"><b>Auto patterns:</b> ${fChips} ${tChips} ${(fChips || tChips) ? "" : '<span class="muted">none</span>'}</div>
  `;
}

function selectTrace(trace) {
  activeTrace = trace;
  document.getElementById("active-trace-title").textContent =
    `${trace.harness} · ${trace.model} · effort:${trace.reasoning_effort} · ${trace.session_id.slice(0, 12)} · ${trace.span_count} spans`;

  renderRouteAudit(trace);
  populateLabelForm(trace);
  renderTranscript(trace);

  const wf = document.getElementById("view-waterfall");
  const ordered = buildTreeOrder(trace.spans);
  const total = Math.max(trace.total_ms || 1, 1);
  wf.innerHTML = "";
  for (const item of ordered) {
    const s = item.span;
    const leftPct = Math.min(98, (s.offset_ms / total) * 100);
    const widthPct = Math.max(1.5, Math.min(100 - leftPct, ((s.duration_ms || 1) / total) * 100));
    const row = document.createElement("div");
    row.className = "wf-row";
    const errCls = s.status === "error" ? "status-error" : "";
    row.innerHTML = `
      <div class="wf-label" style="padding-left:${item.depth * 14}px" title="${esc(s.name)}">${esc(s.name)} <span class="badge ${s.status==='error'?'badge-fail':'badge-muted'}">${esc(s.status)}</span></div>
      <div class="wf-track"><div class="wf-bar kind-${esc(s.kind)} ${errCls}" style="left:${leftPct}%;width:${widthPct}%"></div></div>
      <div class="wf-dur">${Math.round(s.duration_ms || 0)} ms</div>
    `;
    row.addEventListener("click", () => {
      wf.querySelectorAll(".wf-row.selected").forEach(el => el.classList.remove("selected"));
      row.classList.add("selected");
      renderSpanInspector(s);
    });
    wf.appendChild(row);
  }
  if (ordered.length) renderSpanInspector(ordered[0].span);
  if (activeView === "mermaid") renderMermaid(trace);
}

function getSlice() {
  return {
    harness: document.getElementById("slice-harness").value,
    model: document.getElementById("slice-model").value,
    effort: document.getElementById("slice-effort").value,
  };
}

function matchesSlice(item, sl) {
  if (sl.harness && item.harness !== sl.harness) return false;
  if (sl.model && (item.model || "-") !== sl.model) return false;
  if (sl.effort && (item.reasoning_effort || "-") !== sl.effort) return false;
  return true;
}

function renderTraceList() {
  const bounds = getTimeBounds();
  const sl = getSlice();
  const q = document.getElementById("filter-search").value.toLowerCase().trim();
  const mode = document.getElementById("filter-mode").value;
  const patFilter = document.getElementById("filter-pattern").value;
  const filtered = TELEMETRY.traces.filter(t => {
    if (!inTimeRange(t.started_at, bounds)) return false;
    if (!matchesSlice(t, sl)) return false;
    if (mode === "skills" && !t.skills.length) return false;
    if (mode === "errors" && !t.errors) return false;
    if (mode === "labeled" && !getSessionLabel(t)) return false;
    if (mode === "compliant" && (!t.route || t.route.verdict !== "compliant")) return false;
    if (mode === "deviated" && (!t.route || !["deviated", "partial"].includes(t.route.verdict))) return false;
    if (patFilter && !(t.failure_patterns || []).includes(patFilter) && !(t.thinking_patterns || []).includes(patFilter)) return false;
    if (q) {
      const hay = `${t.session_id} ${t.harness} ${t.model} ${t.reasoning_effort} ${t.skills.join(" ")} ${(t.failure_patterns||[]).join(" ")} ${(t.thinking_patterns||[]).join(" ")}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  document.getElementById("trace-count").textContent = filtered.length + " shown";
  const list = document.getElementById("trace-list");
  list.innerHTML = "";
  for (const t of filtered) {
    const div = document.createElement("div");
    div.className = "trace-item" + (activeTrace && activeTrace.session_id === t.session_id ? " active" : "");
    const vBadge = t.route ? `<span class="badge ${badgeClass(t.route.verdict)}">${esc(t.route.verdict)}</span> ` : "";
    const lbl = getSessionLabel(t);
    const lblBadge = lbl ? `<span class="badge badge-pass">LABELED:${esc(lbl.verdict)}</span> ` : "";
    const skillChips = t.skills.slice(0, 2).map(sk => `<span class="chip">${esc(sk)}</span>`).join("");
    const failChips = (t.failure_patterns || []).slice(0, 2).map(fp => `<span class="chip chip-fail">${esc(fp)}</span>`).join("");
    div.innerHTML = `
      <div>${vBadge}${lblBadge}<b>${esc(t.session_id.slice(0, 12))}</b> &middot; ${esc(t.harness)}</div>
      <div class="meta">${esc(t.model)} &middot; effort:${esc(t.reasoning_effort)} &middot; ${t.span_count} spans &middot; ${t.errors} err</div>
      <div>${skillChips}${failChips}</div>
    `;
    div.addEventListener("click", () => {
      list.querySelectorAll(".trace-item.active").forEach(el => el.classList.remove("active"));
      div.classList.add("active");
      selectTrace(t);
    });
    list.appendChild(div);
  }
  if(!filtered.length){activeTrace=null;document.getElementById('active-trace-title').textContent='No traces in this slice';for(const id of ['view-waterfall','view-mermaid','view-transcript','route-audit','span-inspector'])document.getElementById(id).textContent='No matching trace.';}
  if (filtered.length && (!activeTrace || !filtered.some(x => x.session_id === activeTrace.session_id))) {
    selectTrace(filtered[0]);
    if (list.firstChild) list.firstChild.classList.add("active");
  }
}

function getTimeBounds() {
  const mode = (document.getElementById("time-range") || {}).value || "all";
  if (mode === "all") return { start: null, end: null };
  const now = Date.now();
  if (mode === "24h") return { start: now - 24 * 3600 * 1000, end: null };
  if (mode === "7d") return { start: now - 7 * 24 * 3600 * 1000, end: null };
  if (mode === "30d") return { start: now - 30 * 24 * 3600 * 1000, end: null };
  const f = (document.getElementById("time-from") || {}).value;
  const t = (document.getElementById("time-to") || {}).value;
  return {
    start: f ? Date.parse(f + "T00:00:00Z") : null,
    end: t ? Date.parse(t + "T23:59:59Z") : null,
  };
}

function inTimeRange(tsStr, bounds) {
  if (!bounds.start && !bounds.end) return true;
  if (!tsStr) return false;
  const ms = Date.parse(tsStr);
  if (Number.isNaN(ms)) return false;
  if (bounds.start && ms < bounds.start) return false;
  if (bounds.end && ms > bounds.end) return false;
  return true;
}

function renderKpis() {
  const bounds = getTimeBounds();
  const sl = getSlice();
  const allSess = TELEMETRY.session_index || [];
  const filtered = allSess.filter(s => inTimeRange(s.started_at, bounds) && matchesSlice(s, sl));
  const sessions = filtered.length;
  const spans = filtered.reduce((acc, s) => acc + (s.spans || 0), 0);
  const tools = filtered.reduce((acc, s) => acc + (s.tool_calls || 0), 0);
  const withSkill = filtered.filter(s => s.has_skill).length;
  const trigRate = sessions ? ((withSkill / sessions) * 100).toFixed(1) : "0.0";
  const rTrig = filtered.filter(s => s.route_verdict && s.route_verdict !== "untriggered").length;
  const rComp = filtered.filter(s => s.route_verdict === "compliant").length;
  const rRate = rTrig ? ((rComp / rTrig) * 100).toFixed(1) : "0.0";
  const localLabels=loadSavedLabels();
  const labeled = filtered.filter(s => s.labeled||localLabels[s.session_id]).length;

  document.getElementById("kpi-sessions").textContent = sessions;
  document.getElementById("kpi-spans").textContent = spans;
  document.getElementById("kpi-tools").textContent = tools;
  document.getElementById("kpi-skill-rate").textContent = `${trigRate}%`;
  document.getElementById("kpi-route").textContent = `${rComp}/${rTrig} (${rRate}%)`;
  document.getElementById("kpi-labeled").textContent = labeled;
  document.getElementById("time-summary").textContent = `${sessions} / ${allSess.length} sessions in period`;
}

function switchTab(name) {
  activeView = name;
  const controls=document.getElementById('transcript-controls');if(controls)controls.style.display=name==='transcript'?'flex':'none';
  ["waterfall", "mermaid", "transcript"].forEach(t => {
    document.getElementById("tab-" + t).classList.toggle("active", t === name);
    document.getElementById("view-" + t).style.display = t === name ? "" : "none";
  });
  if (name === "mermaid" && activeTrace) renderMermaid(activeTrace);
}

window.addEventListener("DOMContentLoaded", () => {
  if (window.mermaid) {
    window.mermaid.initialize({ startOnLoad: false, theme: "neutral", securityLevel: "strict" });
  }
  const patSelect = document.getElementById("filter-pattern");
  const patNames = new Set();
  ((TELEMETRY.patterns && TELEMETRY.patterns.failure_counts) || []).forEach(p => patNames.add(p.pattern));
  ((TELEMETRY.patterns && TELEMETRY.patterns.thinking_counts) || []).forEach(p => patNames.add(p.pattern));
  for (const p of patNames) {
    const opt = document.createElement("option");
    opt.value = p;
    opt.textContent = "Pattern: " + p;
    patSelect.appendChild(opt);
  }

  // Populate global Harness / Model / Reasoning effort slice filters
  const hSet = new Set(), mSet = new Set(), eSet = new Set();
  const allSliceSrc = [...((TELEMETRY.patterns && TELEMETRY.patterns.sessions) || []), ...(TELEMETRY.traces || [])];
  for (const s of allSliceSrc) {
    if (s.harness) hSet.add(s.harness);
    mSet.add(s.model || "-");
    eSet.add(s.reasoning_effort || "-");
  }
  const fillSel = (id, vals) => {
    const el = document.getElementById(id);
    for (const v of [...vals].sort()) {
      const o = document.createElement("option");
      o.value = v; o.textContent = v;
      el.appendChild(o);
    }
  };
  fillSel("slice-harness", hSet);
  fillSel("slice-model", mSet);
  fillSel("slice-effort", eSet);

  const onSliceChange = () => { renderKpis(); renderSliceCharts(); renderTraceList(); };
  document.getElementById("time-range").addEventListener("change", () => {
    const isCustom = document.getElementById("time-range").value === "custom";
    document.getElementById("custom-dates").style.display = isCustom ? "flex" : "none";
    onSliceChange();
  });
  document.getElementById("time-from").addEventListener("change", onSliceChange);
  document.getElementById("time-to").addEventListener("change", onSliceChange);
  document.getElementById("slice-harness").addEventListener("change", onSliceChange);
  document.getElementById("slice-model").addEventListener("change", onSliceChange);
  document.getElementById("slice-effort").addEventListener("change", onSliceChange);
  document.getElementById("slice-reset").addEventListener("click", () => {
    document.getElementById("time-range").value = "all";
    document.getElementById("custom-dates").style.display = "none";
    document.getElementById("slice-harness").value = "";
    document.getElementById("slice-model").value = "";
    document.getElementById("slice-effort").value = "";
    onSliceChange();
  });
  renderKpis();

  document.getElementById("filter-search").addEventListener("input", renderTraceList);
  document.getElementById("filter-mode").addEventListener("change", renderTraceList);
  patSelect.addEventListener("change", renderTraceList);
  document.getElementById("tab-waterfall").addEventListener("click", () => switchTab("waterfall"));
  document.getElementById("tab-mermaid").addEventListener("click", () => switchTab("mermaid"));
  document.getElementById("tab-transcript").addEventListener("click", () => switchTab("transcript"));
  document.getElementById("mmd-mode-compact").addEventListener("click", () => {
    mermaidMode = "compact";
    document.getElementById("mmd-mode-compact").classList.add("active");
    document.getElementById("mmd-mode-full").classList.remove("active");
    if (activeTrace) renderMermaid(activeTrace);
  });
  document.getElementById("mmd-mode-full").addEventListener("click", () => {
    mermaidMode = "full";
    document.getElementById("mmd-mode-full").classList.add("active");
    document.getElementById("mmd-mode-compact").classList.remove("active");
    if (activeTrace) renderMermaid(activeTrace);
  });
  document.getElementById("mmd-zoom-in").addEventListener("click", () => { mermaidZoom = Math.min(2.5, mermaidZoom + 0.2); applyMermaidZoom(false); });
  document.getElementById("mmd-zoom-out").addEventListener("click", () => { mermaidZoom = Math.max(0.3, mermaidZoom - 0.2); applyMermaidZoom(false); });
  document.getElementById("mmd-zoom-reset").addEventListener("click", () => { mermaidZoom = 1.0; applyMermaidZoom(false); });
  document.getElementById("mmd-zoom-fit").addEventListener("click", () => applyMermaidZoom(true));

  document.getElementById("btn-save-label").addEventListener("click", () => {
    if (!activeTrace) return;
    const store = loadSavedLabels();
    store[activeTrace.session_id] = {
      session_id: activeTrace.session_id,
      verdict: document.getElementById("lbl-verdict").value,
      bug_type: document.getElementById("lbl-bug").value,
      failure_mode: document.getElementById("lbl-failure").value.trim() || null,
      thinking_pattern: document.getElementById("lbl-thinking").value.trim() || null,
      judge_split: document.getElementById("lbl-split").value,
      notes: document.getElementById("lbl-notes").value.trim() || null,
      updated_at: new Date().toISOString(),
    };
    try{localStorage.setItem("agent_eval_labels", JSON.stringify(store));}catch(e){document.getElementById('lbl-status').textContent='Local label save unavailable: '+e.message;return;}
    renderKpis();
    document.getElementById("lbl-status").textContent = "Saved locally. Click Export labels.jsonl to sync into SQLite.";
    renderTraceList();
  });

  document.getElementById("btn-export-labels").addEventListener("click", () => {
    const store = loadSavedLabels();
    for (const t of TELEMETRY.traces) {
      if (t.annotation && !store[t.session_id]) store[t.session_id] = t.annotation;
    }
    const lines = Object.values(store).map(r => JSON.stringify(r)).join("\n") + "\n";
    const blob = new Blob([lines], { type: "application/x-ndjson" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "labels.jsonl";
    a.click();
  });

  renderTraceList();
  renderSliceCharts();
});
