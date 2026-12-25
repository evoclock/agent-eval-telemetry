function drawSpec(id,spec,height=330){
 const el=document.getElementById(id);if(!el)return;
 el.replaceChildren();
 try{LetsPlot.buildPlotFromRawSpecs(spec,el,{width:el.clientWidth,height});if(!el.querySelector('svg'))throw new Error(el.textContent);el.dataset.chartState='rendered';}
 catch(e){window.__chartErrors.push(id+': '+String(e));el.textContent='Chart rendering failed: '+String(e);el.dataset.chartState='error';}
 document.documentElement.dataset.jsErrors=String(window.__chartErrors.length);
}
function barSpec(points,position='stack'){
 const keys=[...new Set(points.map(p=>p.group))];
 const colors={Failure:'#f3ba9e',Thinking:'#baa8b2',compliant:'#bce0cc',partial:'#e6d6ac',deviated:'#f3ba9e',untriggered:'#b0b6be','Skill calls':'#baa8b2',Calls:'#a8b6ac',Failures:'#f3ba9e'};
 const labels=[...new Set(points.map(p=>p.label))];
 return {kind:'plot',data:{label:points.map(p=>p.label),full_label:points.map(p=>p.label),count:points.map(p=>p.count),group:points.map(p=>p.group)},mapping:{x:'label',y:'count',fill:'group'},layers:[{geom:'bar',stat:'identity',position,color:'#383431',size:.3,tooltips:{lines:['@full_label','@group','@count']}}],coord:{name:'flip'},scales:[{aesthetic:'fill',limits:keys,values:keys.map(k=>colors[k]||'#b0b6be'),name:''},{aesthetic:'x',breaks:labels,labels:labels.map(l=>{const i=l.lastIndexOf(' · ');if(i>=0){let model=l.slice(0,i).split('/').pop().replace(/-\d{8}$/,'');if(model.length>22)model=model.slice(0,21)+'…';return model.length>18?model.slice(0,17)+'…':model;}return l.length>34?l.slice(0,32)+'…':l;}),name:''},{aesthetic:'y',name:'Count'}],theme:{name:'minimal',text:{family:'Arial',color:'#383431',size:11},plot_background:{fill:'#fffdfa',color:'#fffdfa'},panel_background:{fill:'#fffdfa',color:'#fffdfa'},panel_grid_major:{color:'#e3deda',size:.5,linetype:'solid'},panel_grid_minor:{blank:true},legend_position:'top',legend_direction:'horizontal',plot_margin:[8,16,8,12]}};
}
function renderSliceCharts(){
 const bounds=getTimeBounds(),sl=getSlice();
 const sessions=TELEMETRY.session_index.filter(s=>inTimeRange(s.started_at,bounds)&&matchesSlice(s,sl));
 const ids=new Set(sessions.map(s=>s.session_id));
 const patSessions=TELEMETRY.patterns.sessions.filter(s=>ids.has(s.session_id));
 document.getElementById('slice-summary').textContent=patSessions.length+' analyzed sessions in slice';
 const counts=new Map();
 for(const s of patSessions)for(const [field,group]of [['failure_patterns','Failure'],['thinking_patterns','Thinking']])for(const label of s[field]||[]){const k=group+'\0'+label;counts.set(k,(counts.get(k)||0)+1);}
 const patterns=[...counts].map(([k,count])=>({label:k.split('\0')[1],group:k.split('\0')[0],count})).sort((a,b)=>a.count-b.count);
 const routeMap=new Map();for(const r of TELEMETRY.routes.filter(s=>ids.has(s.session_id))){const label=r.model+' · '+r.reasoning_effort,k=label+'\0'+r.verdict;routeMap.set(k,(routeMap.get(k)||0)+1);}
 const routes=[...routeMap].map(([k,count])=>({label:k.split('\0')[0],group:k.split('\0')[1],count}));
 const aggregate=(rows,field)=>{const m=new Map();for(const r of rows){if(!ids.has(r.session_id))continue;const k=r[field];if(!m.has(k))m.set(k,{label:k,calls:0,failures:0,total_ms:0});const v=m.get(k);v.calls+=r.calls;v.failures+=r.failures||0;v.total_ms+=(r.avg_ms||0)*r.calls;}return [...m.values()].sort((a,b)=>b.calls-a.calls||a.label.localeCompare(b.label));};
 const skills=aggregate(TELEMETRY.daily_skills,'skill_name'),tools=aggregate(TELEMETRY.daily_tools,'tool_name');
 for(const[id,points,pos]of [['chart-patterns',patterns,'stack'],['chart-routes',routes,'stack'],['chart-skills',skills.slice(0,12).reverse().map(s=>({label:s.label,group:'Skill calls',count:s.calls})),'stack'],['chart-tools',tools.slice(0,12).flatMap(t=>[{label:t.label,group:'Calls',count:t.calls},{label:t.label,group:'Failures',count:t.failures}]),'dodge']]){
  if(document.getElementById(id)){if(points.length)drawSpec(id,barSpec(points,pos));else{document.getElementById(id).textContent='No observations in this slice.';document.getElementById(id).dataset.chartState='empty';}}
 }
 const table=(id,rows)=>{const el=document.getElementById(id);if(el)el.innerHTML=rows.length?rows.map(row=>'<tr>'+row.map((c,i)=>'<td>'+((id==='routes-body'||id==='canaries-body')&&i===4?'<span class="badge '+(c==='pass'?'badge-pass':c==='fail'?'badge-fail':badgeClass(c))+'">'+esc(c)+'</span>':esc(c))+'</td>').join('')+'</tr>').join(''):'<tr><td>No rows in this slice.</td></tr>';};
 table('routes-body',TELEMETRY.routes.filter(r=>ids.has(r.session_id)).slice(0,50).map(r=>[r.session_id,r.harness,r.model,r.reasoning_effort,r.verdict,r.skills_used.join(', '),r.observed_route.join(' → '),[...r.missing_steps,...r.violations].join('; ')]));
 const buckets=new Map();for(const s of sessions){const k=[s.harness,s.model,s.reasoning_effort].join('\0');if(!buckets.has(k))buckets.set(k,[s.harness,s.model,s.reasoning_effort,0,0,0,0]);const r=buckets.get(k);r[3]++;r[4]+=Number(s.has_skill);r[5]+=s.tool_calls;r[6]+=s.failed_tools;}
 table('harness-body',[...buckets.values()].sort((a,b)=>b[3]-a[3]));
 const toolBuckets=new Map();for(const r of TELEMETRY.daily_tools){if(!ids.has(r.session_id))continue;const key=r.harness+'\0'+r.tool_name;if(!toolBuckets.has(key))toolBuckets.set(key,{harness:r.harness,name:r.tool_name,calls:0,failures:0,total:0,samples:0});const t=toolBuckets.get(key);t.calls+=r.calls;t.failures+=r.failures;t.total+=(r.avg_ms||0)*(r.duration_samples||0);t.samples+=r.duration_samples||0;}
 table('tools-body',[...toolBuckets.values()].sort((a,b)=>b.calls-a.calls).slice(0,25).map(t=>[t.harness,t.name,t.calls,t.failures,t.samples?(t.total/t.samples).toFixed(1):'-']));
 const canaries=TELEMETRY.canaries.filter(c=>inTimeRange(c.ran_at,bounds)&&(!sl.harness||c.harness===sl.harness)&&(!sl.model||c.model===sl.model));
 const passed=canaries.filter(c=>c.status==='pass').length;document.getElementById('kpi-canary').textContent=passed+'/'+canaries.length+' ('+(canaries.length?100*passed/canaries.length:0).toFixed(1)+'%)';
 table('canaries-body',canaries.slice(0,50).map(c=>[c.suite_name,c.case_id,c.harness,c.model,c.status,c.checks_passed+'/'+c.checks_total,c.findings_json]));
 // Filtering preserves the generator's deterministic point packing.
 const chart=window.__charts?.find(c=>c.id==='chart-beeswarm');
 if(chart&&document.getElementById(chart.id)){
  const spec=JSON.parse(JSON.stringify(chart.spec)),data=spec.data;
  const idx=data.session_id.map((id,i)=>ids.has(id)?i:-1).filter(i=>i>=0);
  for(const k of Object.keys(data))data[k]=idx.map(i=>data[k][i]);
  const summaryModels=chart.spec.layers[0].data.model;
  const summaryRows=chart.spec.layers[0].data.row;
  const summary={lo:[],hi:[],median:[],row:[]};
  summaryModels.forEach((model,i)=>{const x=sessions.filter(s=>s.model===model).map(s=>Math.log10(s.tool_calls+1)).sort((a,b)=>a-b);if(!x.length)return;summary.lo.push(x[Math.floor((x.length-1)/4)]);summary.hi.push(x[Math.floor(3*(x.length-1)/4)]);summary.median.push(x[Math.floor((x.length-1)/2)]);summary.row.push(summaryRows[i]);});
  spec.layers[0].data={lo:summary.lo,hi:summary.hi,row:summary.row};spec.layers[1].data={median:summary.median,row:summary.row};
  const h=spec.ggsize?.height||600;drawSpec(chart.id,spec,h);
 }
}
function exportLabelLines(){const store=loadSavedLabels();for(const t of TELEMETRY.traces)if(t.annotation&&!store[t.session_id])store[t.session_id]=t.annotation;return Object.values(store).map(x=>JSON.stringify(x)).join('\n')+'\n';}
window.addEventListener('DOMContentLoaded',()=>{
 const params=new URLSearchParams(location.search),sid=params.get('session');
 if(sid){const t=TELEMETRY.traces.find(t=>t.session_id===sid);if(t)selectTrace(t);}
 const tab=params.get('tab');if(['waterfall','mermaid','transcript'].includes(tab))switchTab(tab);
 if(tab==='labelling')document.getElementById('label-box').classList.add('highlight');
 const target=document.getElementById('view-transcript');
 const controls=document.createElement('div');controls.className='mmd-bar';controls.id='transcript-controls';controls.style.display=activeView==='transcript'?'flex':'none';controls.innerHTML='<input id="transcript-search" placeholder="Search transcript"><label><input type="checkbox" id="transcript-thinking" checked> Show thinking</label>';
 target.before(controls);const rerender=()=>{if(activeTrace)renderTranscript(activeTrace);};controls.addEventListener('input',rerender);
 document.getElementById('btn-copy-labels').onclick=async()=>{const el=document.getElementById('label-transfer');el.value=exportLabelLines();el.select();document.getElementById('lbl-status').textContent='JSONL ready to copy below.';};
 document.getElementById('btn-import-labels').onclick=()=>{
  try{const lines=document.getElementById('label-transfer').value.split(/\r?\n/).filter(x=>x.trim());const store=loadSavedLabels();for(const line of lines){const x=JSON.parse(line);if(!x||typeof x.session_id!=='string'||!['pass','fail','partial','sabotage'].includes(x.verdict))throw new Error('Invalid label record');const allowed=['session_id','verdict','bug_type','failure_mode','thinking_pattern','judge_split','notes','updated_at'];store[x.session_id]=Object.fromEntries(allowed.filter(k=>typeof x[k]==='string'||x[k]===null).map(k=>[k,x[k]]));}localStorage.setItem('agent_eval_labels',JSON.stringify(store));if(activeTrace)populateLabelForm(activeTrace);renderTraceList();renderKpis();document.getElementById('lbl-status').textContent='Imported '+lines.length+' labels locally.';}catch(e){document.getElementById('lbl-status').textContent='Import rejected: '+e.message;}
 };
 const canvas=document.getElementById('mermaid-canvas');let drag=null;
 canvas.addEventListener('pointerdown',e=>{drag={x:e.clientX,y:e.clientY,left:canvas.scrollLeft,top:canvas.scrollTop};canvas.setPointerCapture(e.pointerId);});
 canvas.addEventListener('pointermove',e=>{if(drag){canvas.scrollLeft=drag.left+drag.x-e.clientX;canvas.scrollTop=drag.top+drag.y-e.clientY;}});canvas.addEventListener('pointerup',()=>drag=null);
});
