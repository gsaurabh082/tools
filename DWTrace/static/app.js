import { renderDocuments } from './algorithm-documents.js';
const $ = id => document.getElementById(id);
const esc = value => String(value ?? '—').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const state = {translators:[], current:null, snapshot:null, graph:null, mappings:[], tags:null, page:0, tagPage:0, profile:null, profiles:[], action:'', generation:0, tagGeneration:0, profilePage:0, dbGeneration:0, algorithms:[], algorithmKey:null, algorithmData:null, algorithmPage:0, algorithmRequest:0};
let toastTimer;
function toast(message) {$('toast').textContent=message; $('toast').hidden=false; clearTimeout(toastTimer); toastTimer=setTimeout(()=>$('toast').hidden=true,7000);}
async function api(url, options={}) {
  const epoch=state.dbGeneration;
  const scoped=/^\/api\/(studies|messages|anonymization|assistant|database\/status)/.test(url)||url.endsWith('/drift');
  const timeout=url==='/api/database/status'||url==='/api/database/config'?8000:url.startsWith('/api/assistant')?960000:url.startsWith('/api/llm/')?200000:60000;
  const controller=new AbortController();
  const timer=setTimeout(()=>controller.abort(),timeout);
  try {
    const response=await fetch(url,{...options,signal:controller.signal});
    const data=await response.json();
    if(scoped&&epoch!==state.dbGeneration)throw new Error('Database connection changed. Repeat the request.');
    if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:'Request could not be completed.');
    return data;
  }catch(error){
    if(error.name==='AbortError')throw new Error('Request timed out. Check the connection settings and try again.');
    throw error;
  }finally{clearTimeout(timer);}
}
async function task(button, fn) {if(button) button.disabled=true; try {return await fn();} catch(error){toast(error.message);} finally{if(button)button.disabled=false;}}
function modal(title, html) {$('modal-title').textContent=title; $('modal-content').innerHTML=html; if(!$('modal').open)$('modal').showModal();}
$('close-modal').onclick=()=>$('modal').close();
$('modal').addEventListener('click',e=>{if(e.target===$('modal'))$('modal').close();});
function evidenceButtons(ids=[]) {return ids.filter(Boolean).map(id=>`<button class="evidence-link dev-only" data-evidence="${esc(id)}">↗ ${esc(id.startsWith('element:')?'Mapping rule '+id.slice(8):id.replaceAll('-',' '))}</button>`).join('');}
document.addEventListener('click',e=>{const b=e.target.closest('[data-evidence]');if(b)task(b,async()=>{if(b.nextElementSibling?.classList.contains('code-evidence')){b.nextElementSibling.remove();return;}const r=await api('/api/evidence/'+encodeURIComponent(b.dataset.evidence));const block=document.createElement('details');block.className='code-evidence dev-only';block.open=true;block.innerHTML=`<summary>${esc(r.title)} · ${esc(r.path)}:${r.line}</summary><pre>${esc(r.excerpt)}</pre><p class="small">${esc(r.note||r.kind)}</p>`;b.after(block);});});
function table(headers, rows) {return `<div class="table-wrap"><table><thead><tr>${headers.map(h=>`<th>${esc(h)}</th>`).join('')}</tr></thead><tbody>${rows.join('')||`<tr><td colspan="${headers.length}" class="empty">No matching records.</td></tr>`}</tbody></table></div>`;}
function simpleTable(records) {if(!records?.length)return '<div class="empty">No persisted rows found. Execution status remains unknown.</div>';const keys=Object.keys(records[0]);return table(keys,records.map(r=>`<tr>${keys.map(k=>`<td>${esc(r[k])}</td>`).join('')}</tr>`));}
function paginate(id,total,page,onChange) {const count=Math.max(1,Math.ceil(total/60));$(id).innerHTML=`<span>${total.toLocaleString()} rows · Page ${page+1} of ${count}</span><button data-page="-1" ${page===0?'disabled':''}>← Previous</button><button data-page="1" ${page+1>=count?'disabled':''}>Next →</button>`;$(id).querySelectorAll('button').forEach(b=>b.onclick=()=>onChange(page+Number(b.dataset.page)));}
function activateTab(tab) {document.body.dataset.activeTab=tab;document.querySelectorAll('[data-tab]').forEach(b=>b.classList.toggle('active',b.dataset.tab===tab));document.querySelectorAll('.nav-item').forEach(b=>b.classList.remove('active'));document.querySelector(`.nav-item[data-nav-tab="${tab}"]`)?.classList.add('active');document.querySelectorAll('.panel').forEach(p=>p.hidden=p.id!=='panel-'+tab);if(tab==='algorithms'&&!state.algorithms.length)task(null,loadAlgorithms);if(tab==='dbassist'){task(null,loadLlmSettings);task(null,loadMcp);}if(tab==='usage')task(null,loadUsage);if(tab==='ranking')task(null,loadRanking);if(tab==='overview-db')task(null,loadOverview);if(['ingestion','worklists','evidence'].includes(tab))renderInvestigationScreens();window.dwInvestigation?.navigate(tab);}
document.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>activateTab(b.dataset.tab));
document.querySelectorAll('[data-nav-tab]').forEach(button=>button.addEventListener('click',()=>{
  activateTab(button.dataset.navTab);
  document.querySelectorAll('.nav-item').forEach(item=>item.classList.remove('active'));
  if(button.classList.contains('nav-item'))button.classList.add('active');
  const anchor=button.dataset.navAnchor&&$(button.dataset.navAnchor);
  (anchor||document.querySelector('.details')).scrollIntoView({behavior:'smooth',block:'start'});
}));
document.querySelectorAll('[data-nav-action="recent"]').forEach(button=>button.addEventListener('click',()=>$('recent-button').click()));
document.querySelectorAll('[data-nav-action="drift"]').forEach(button=>button.addEventListener('click',()=>$('drift-button').click()));
document.querySelectorAll('[data-mode]').forEach(button=>button.addEventListener('click',()=>{
  document.querySelectorAll('[data-mode]').forEach(item=>item.classList.toggle('active',item===button));
  setInvestigationMode(button.dataset.mode);
}));
try{document.body.dataset.theme=localStorage.getItem('dwtrace-theme')||'light';}catch{}
$('theme-toggle').onclick=()=>{const theme=document.body.dataset.theme==='dark'?'light':'dark';document.body.dataset.theme=theme;try{localStorage.setItem('dwtrace-theme',theme);}catch{}};
$('dashboard-coverage').onclick=()=>$('coverage-button').click();
async function loadOverview(){
  const [health,modality,usage,connections,algorithms]=await Promise.all([
    api('/api/health'),
    window.dwInvestigation?Promise.resolve({rows:[]}):api('/api/reports/modality-ranking?limit=20').catch(()=>({rows:[]})),
    api('/api/tag-usage?offset=0').catch(()=>({rows:[],total:0})),
    api('/api/database/connections').catch(()=>[]),
    api('/api/algorithm-catalog').catch(()=>[]),
  ]);
  state.dashboard={health,modality,usage,algorithms};
  renderInvestigation();
  task(null,loadContextStudies);
  const dbSelect=$('overview-databases'),previous=[...dbSelect.selectedOptions].map(o=>o.value);
  dbSelect.innerHTML=connections.map(c=>`<option value="${esc(c.name)}" ${previous.includes(c.name)?'selected':''}>${esc(c.database)} · ${esc(c.host)} · ${c.password_configured?'saved password':'password not saved'}</option>`).join('');
  const studies=modality.rows.reduce((sum,row)=>sum+Number(row.STUDY_COUNT||0),0);
  $('overview-stats').innerHTML=`
    <article class="kpi-card"><div class="kpi-top"><span class="kpi-icon blue">DB</span><span class="evidence-badge verified">Database</span></div><strong>${studies?studies.toLocaleString():'—'}</strong><span>Studies in report scope</span><small>${modality.rows.length?modality.rows.length+' modalities observed':'Database report unavailable'}</small></article>
    <article class="kpi-card"><div class="kpi-top"><span class="kpi-icon teal">TR</span><span class="evidence-badge configured">Configured</span></div><strong>${health.translators.toLocaleString()}</strong><span>Translator definitions</span><small>${health.mapping_rules.toLocaleString()} extraction rules indexed</small></article>
    <article class="kpi-card"><div class="kpi-top"><span class="kpi-icon violet">TG</span><span class="evidence-badge configured">Source</span></div><strong>${usage.total.toLocaleString()}</strong><span>Tag-to-field links</span><small>${health.dictionary_paths.toLocaleString()} dictionary paths</small></article>
    <article class="kpi-card"><div class="kpi-top"><span class="kpi-icon amber">AL</span><span class="evidence-badge configured">Source</span></div><strong>${algorithms.length.toLocaleString()}</strong><span>Algorithm families</span><small>Inputs and dependencies inventoried</small></article>
    <article class="kpi-card risk"><div class="kpi-top"><span class="kpi-icon red">!</span><span class="evidence-badge unknown">Gap</span></div><strong>Not collected</strong><span>Runtime trace coverage</span><small>Exact consumption and branch events unknown</small></article>`;
  $('overview-catalog-stats').innerHTML=`<div class="result-card"><strong>${health.translators.toLocaleString()}</strong><small>translators indexed</small></div><div class="result-card"><strong>${health.mapping_rules.toLocaleString()}</strong><small>mapping rules in source</small></div><div class="result-card"><strong>${health.source_evidence.toLocaleString()}</strong><small>source evidence records</small></div><div class="result-card"><strong>${usage.total.toLocaleString()}</strong><small>indexed tag / field rows</small></div>`;
  const maxStudies=Math.max(...modality.rows.map(row=>Number(row.STUDY_COUNT||0)),1);
  $('overview-modality').innerHTML=modality.rows.length?`<div class="chart-total"><strong>${studies.toLocaleString()}</strong><span>studies represented</span></div><div class="modality-bars">${modality.rows.slice(0,7).map(row=>`<button type="button" data-modality-filter="${esc(row.MODALITY)}"><span>${esc(row.MODALITY||'Unknown')}</span><i><b style="width:${Math.max(4,Number(row.STUDY_COUNT||0)/maxStudies*100)}%"></b></i><strong>${Number(row.STUDY_COUNT||0).toLocaleString()}</strong></button>`).join('')}</div>`:'<div class="empty">Connect a database to see bounded study activity. Ingestion object events are not available in the current schema.</div>';
  $('overview-modality').querySelectorAll('[data-modality-filter]').forEach(button=>button.onclick=()=>{$('modality').value=button.dataset.modalityFilter;$('modality').dispatchEvent(new Event('change'));activateTab('study');});
  $('translator-health').innerHTML=`<div class="donut" style="--value:100"><div><strong>${health.translators.toLocaleString()}</strong><span>indexed</span></div></div><div class="health-facts"><div><span>Mapping rules</span><strong>${health.mapping_rules.toLocaleString()}</strong></div><div><span>Selected scope</span><strong>${esc(state.current?.CODE||'Loading')}</strong></div><div><span>Observed selection frequency</span><strong class="unknown-text">Unknown</strong></div></div>`;
  $('algorithm-health').innerHTML=`<div class="algorithm-meter"><span style="--meter:100%"></span></div><div class="health-facts"><div><span>Families discovered</span><strong>${algorithms.length}</strong></div><div><span>Direct/source evidence</span><strong>${health.source_evidence.toLocaleString()}</strong></div><div><span>Confirmed runtime executions</span><strong class="unknown-text">Unknown</strong></div></div>`;
  const preview=[...new Map(usage.rows.map(row=>[row.path+'|'+row.name,row])).values()].slice(0,10);
  $('overview-usage-preview').innerHTML=table(['Tag / path','Mapped field','Destination','Downstream references'],preview.map(r=>`<tr><td><code>${esc(r.path||'Derived field')}</code></td><td><strong>${esc(r.name)}</strong><br><small>${esc(r.owner)}</small></td><td>${r.targets.slice(0,2).map(esc).join('<br>')||'Not indexed'}</td><td>${r.computations.slice(0,2).map(a=>`<div>${esc(a.label)}<br><small>${esc(a.confidence)}</small></div>`).join('')||'Not established'}${r.computations.length>2?`<small>+ ${r.computations.length-2} references in dependency explorer</small>`:''}</td></tr>`))+`<p class="small">Sample of indexed mapping paths. Open the dependency explorer for all ${usage.total.toLocaleString()} links and their evidence.</p>`;
  renderInvestigation();
}
$('overview-open-usage').onclick=()=>activateTab('usage');
$('sidebar-overview').onclick=()=>{activateTab('overview-db');$('panel-overview-db').scrollIntoView({behavior:'smooth',block:'start'});};
$('overview-compare-databases').onclick=()=>task($('overview-compare-databases'),async()=>{
  const connections=[...$('overview-databases').selectedOptions].map(o=>o.value);
  if(!connections.length)throw new Error('Select at least one saved database.');
  const data=await api('/api/database/multi-overview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({connections})});
  $('overview-multi-db').innerHTML=table(['Database','Studies','Modality breakdown / status'],data.databases.map(db=>`<tr><td><strong>${esc(db.database||db.name)}</strong><br><small>${esc(db.host||'')}</small></td><td>${db.study_count??'—'}</td><td>${db.error?`<span class="pill gray">${esc(db.error)}</span>`:(db.modalities||[]).map(m=>`${esc(m.MODALITY)}: ${m.STUDY_COUNT} studies${m.TOTAL_DOSE_MSV!=null?' · '+Number(m.TOTAL_DOSE_MSV).toFixed(1)+' mSv':''}`).join('<br>')}</td></tr>`));
});

function renderTranslators() {const q=$('translator-search').value.toLowerCase(),modality=$('modality').value;const filtered=state.translators.filter(t=>(!modality||t.modality===modality)&&[t.code,t.manufacturer,t.model,t.description].join(' ').toLowerCase().includes(q));$('translator-count').textContent=filtered.length;$('translators').innerHTML=filtered.map(t=>`<button class="translator-item ${state.current?.ID===t.id?'active':''}" data-id="${t.id}"><strong>${esc(t.code)}</strong><small>${esc(t.modality||'BASE')} · ${esc(t.datatype)} · ${t.own_mappings} own rules</small></button>`).join('');$('translators').querySelectorAll('button').forEach(b=>b.onclick=()=>task(b,()=>selectTranslator(Number(b.dataset.id))));}
$('translator-search').oninput=renderTranslators;$('modality').onchange=renderTranslators;
async function selectTranslator(id) {const generation=++state.generation;const [data,graph]=await Promise.all([api('/api/translators/'+id),api('/api/translators/'+id+'/graph')]);if(generation!==state.generation)return;state.current=data.translator;state.mappings=data.mappings;state.page=0;$('mapping-search').value='';$('metric-effective').textContent=data.mappings.length;$('metric-inherited').textContent=data.mappings.filter(m=>m.inherited).length;$('mapping-count').textContent=data.mappings.length;$('graph-title').textContent=data.translator.CODE;renderTranslators();renderMappings();drawGraph(graph);inspectNode(graph.nodes.find(n=>n.id==='translator')||graph.nodes[0]);if(state.algorithmKey&&$('algorithm-scope').value==='selected')await loadAlgorithm(state.algorithmKey);if(!$('panel-usage').hidden){usagePage=0;await loadUsage();}}

function rawFor(m) {if(!state.tags||!m.path)return '';if(m.formula)return 'Formula not replayed';if(m.reference||m.control||m.relative_path==='Y')return 'Scoped rule; inspect raw message';let values=[];if(m.kind==='SR concept')values=state.tags.concepts.filter(c=>c.path===m.path||c.path.endsWith('/'+m.path)).map(c=>c.value);else if(/^[0-9a-fA-F]{8}(\/[0-9a-fA-F]{8})*$/.test(m.path))values=state.tags.tags.filter(t=>t.path.replace(/\[\d+\]/g,'').toUpperCase()===m.path.toUpperCase()).map(t=>t.value);else return 'Path syntax not resolved';return values.length?values.slice(0,5).join(' · ')+(values.length>5?` (+${values.length-5} more)`:''):'No matching value in this message';}
function renderMappings() {const q=$('mapping-search').value.toLowerCase();const rows=state.mappings.filter(m=>[m.name,m.path,m.formula,m.owner].join(' ').toLowerCase().includes(q));const hasRaw=!!state.tags;const headers=['Output field','DICOM tag / SR path','Transformation','Defined by',...(hasRaw?['Stored source value']:[]),...($('audience').value==='developer'?['Code evidence']:[])];$('mapping-table').innerHTML=table(headers,rows.slice(state.page*60,state.page*60+60).map(m=>`<tr><td><button data-field="${esc(m.name)}">${esc(m.name)} ↗</button><br><small>${esc(m.kind)}</small></td><td><code>${esc(m.path||'Derived from fields')}</code>${m.vr?` <span class="pill gray">${esc(m.vr)}</span>`:''}</td><td class="cell-formula">${$('audience').value==='customer'?(m.formula?'Derived value':'Direct extraction'):esc(m.formula||'Direct extraction')}${m.reference?`<br><small class="dev-only">Reference element ${m.reference}; level ${esc(m.reference_level)}</small>`:''}</td><td><small>${esc(m.owner)}</small><br><span class="pill ${m.inherited?'purple':''}">${m.inherited?'Inherited':'Own mapping'}</span></td>${hasRaw?`<td>${esc(rawFor(m))}</td>`:''}${$('audience').value==='developer'?`<td>${evidenceButtons([m.evidence_id,...(m.target_mapping?.evidence_ids||[])])}</td>`:''}</tr>`));$('mapping-table').querySelectorAll('[data-field]').forEach(b=>b.onclick=()=>task(b,()=>focusField(b.dataset.field)));paginate('mapping-pages',rows.length,state.page,p=>{state.page=p;renderMappings();});}
$('mapping-search').oninput=()=>{state.page=0;renderMappings();};
async function focusField(field) {const id=state.current.ID;const graph=await api('/api/translators/'+id+'/graph?field='+encodeURIComponent(field));if(state.current.ID!==id)return;drawGraph(graph);inspectNode(graph.nodes.find(n=>n.label===field));$('graph-title').textContent=field+' · '+state.current.CODE;}
$('overview-button').onclick=()=>task($('overview-button'),async()=>{if(state.current){const graph=await api('/api/translators/'+state.current.ID+'/graph');drawGraph(graph);$('graph-title').textContent=state.current.CODE;inspectNode(graph.nodes.find(n=>n.id==='translator'));}});

const palette={input:'#56a9d5',translator:'#49cfb4',parent:'#6ea6b8',field:'#6faccf',model:'#8aa4cf',algorithm:'#b6a1ef',output:'#67ceb2',privacy:'#d7b77a',tag:'#62cbb9',gap:'#8394a9',storage:'#e0a35f'};
function overlayStudy(sourceGraph) {
  const graph=structuredClone(sourceGraph), d=state.snapshot;
  if(!d)return graph;
  if(!d.translator_codes.includes(state.current?.CODE)) {
    graph.note='Source view: this translator was not recorded in the selected study snapshot. No execution overlay is applied.';
    return graph;
  }
  graph.note=`Study ${d.study.ID}: recorded translator + persisted result observations. Connections still describe configured/source dependencies.`;
  const organ=(d.results.organ_dose||[]).filter(r=>r.METHOD==='DUKE_JAVA'&&r.ABSORBED_DOSE_IN_MGY!==null);
  const water=(d.results.ct_series||[]).filter(r=>r.WE_DIAMETER_TG_220!==null||r.WE_DIAMETER_FROM_DEVICE!==null);
  const skin=(d.results.xa_study||[]).filter(r=>r.PEAK_SKIN_DOSE!==null);
  for(const node of graph.nodes) {
    if(node.id==='translator') {node.subtitle='Recorded for selected study';node.observation='Translator code is present in the study or message snapshot. Historical rule version is unknown.';}
    if(node.id==='model') {node.subtitle=`Study ${d.study.ID} · ${d.series.length} series`;node.observation='Study and series records exist in the database. Open Study evidence for their stored fields.';}
    if(node.id.startsWith('duke')) {node.observation=organ.length?`${organ.length} organ result rows are stored with method DUKE_JAVA. The complete event path is not recorded here.`:'No populated DUKE_JAVA result rows found in this snapshot. Execution remains unconfirmed.';if(node.kind==='output')node.subtitle=organ.length?`${organ.length} persisted result rows`:'No result evidence';}
    if(node.id.startsWith('water')) {node.observation=water.length?`${water.length} series have stored water equivalent diameter values. The specific calculation route remains unconfirmed.`:'No water equivalent diameter values found in this snapshot. Execution remains unconfirmed.';if(node.kind==='output')node.subtitle=water.length?`${water.length} stored diameter values`:'No result evidence';}
    if(node.id.startsWith('skin')) {node.observation=skin.length?'A peak skin dose is stored. This alone does not prove how the complete skin dose map was generated.':'No peak skin dose value found in this snapshot. Execution remains unconfirmed.';}
  }
  return graph;
}
let originalView, view, drag;
function applyView(){$('graph').setAttribute('viewBox',`${view.x} ${view.y} ${view.w} ${view.h}`);}
function wrap(text,max=24){const words=String(text).replaceAll('_','_ ').split(/\s+/);const lines=[''];for(const word of words){let w=word;while(w.length>max){if(lines.at(-1))lines.push('');lines[lines.length-1]=w.slice(0,max);lines.push('');w=w.slice(max);}if((lines.at(-1)+' '+w).trim().length>max)lines.push(w);else lines[lines.length-1]=(lines.at(-1)+' '+w).trim();}return lines.filter(Boolean).slice(0,3);}
function drawGraph(graph) {graph=overlayStudy(graph);state.graph=graph;const lanes=new Map();for(const n of graph.nodes){if(!lanes.has(n.lane))lanes.set(n.lane,[]);lanes.get(n.lane).push(n);}const maxRows=Math.max(...[...lanes.values()].map(a=>a.length),1),height=Math.max(380,maxRows*126+95),width=(Math.max(...lanes.keys())+1)*230+40;const positions=new Map();for(const [lane,nodes]of lanes)nodes.forEach((n,i)=>positions.set(n.id,{x:lane*230+25,y:60+(height-110-nodes.length*116)/2+i*116}));const edges=graph.edges.map(e=>{const a=positions.get(e.source),b=positions.get(e.target);if(!a||!b)return '';let path;if(b.x>a.x)path=`M${a.x+180},${a.y+43} C${a.x+205},${a.y+43} ${b.x-25},${b.y+43} ${b.x},${b.y+43}`;else path=`M${a.x+180},${a.y+43} C${a.x+220},${a.y+43} ${b.x+220},${b.y+43} ${b.x+180},${b.y+43}`;return `<path class="edge" d="${path}" stroke="${e.kind==='configured'?'#43bba9':'#728baa'}" ${e.kind!=='configured'?'stroke-dasharray="5 5"':''} marker-end="url(#arrow)"><title>${esc(e.label)} · ${esc(e.kind)}</title></path>`;}).join('');const labels=graph.mode==='overview'?['SOURCE','TRANSLATE','MAP FIELDS','INTEGRATE','COMPUTE','OUTPUT']:['SOURCE TAG','DEPENDENCIES','SELECTED FIELD','MODEL FIELDS','DOWNSTREAM'];$('graph').innerHTML=`<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#7894aa"/></marker></defs>${[...lanes.keys()].map(l=>`<text class="stage-label" x="${l*230+25}" y="31">${labels[l]||'DEPENDENCY'}</text>`).join('')}${edges}${graph.nodes.map(n=>{const p=positions.get(n.id),color=palette[n.kind]||'#91b1c6',lines=wrap(n.label);return `<g class="node" tabindex="0" role="button" aria-label="${esc(n.label)}" data-node="${esc(n.id)}" transform="translate(${p.x},${p.y})"><title>${esc(n.label)}</title><rect width="180" height="86" rx="9" fill="#192b40" stroke="${color}" stroke-opacity=".65"/><circle cx="14" cy="17" r="3" fill="${color}"/><text x="25" y="20" fill="${color}" font-size="8" letter-spacing="1">${esc(n.kind.toUpperCase())}</text>${lines.map((line,i)=>`<text x="13" y="${39+i*13}" fill="#dce8f3" font-family="Segoe UI, sans-serif" font-size="12">${esc(line)}</text>`).join('')}${n.subtitle&&lines.length<3?`<text x="13" y="74" fill="#819bb1" font-size="8">${esc(n.subtitle).slice(0,52)}</text>`:''}</g>`;}).join('')}`;originalView={x:0,y:0,w:width,h:height};view={...originalView};applyView();$('graph-note').textContent=graph.note;$('graph').querySelectorAll('[data-node]').forEach(el=>{const select=()=>{inspectNode(graph.nodes.find(n=>n.id===el.dataset.node));$('graph').querySelectorAll('.node').forEach(n=>n.classList.toggle('selected',n===el));};el.onclick=select;el.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();select();}};});}
$('fit-button').onclick=()=>{if(originalView){view={...originalView};applyView();}};
$('graph').addEventListener('wheel',e=>{if(!view)return;e.preventDefault();const factor=e.deltaY>0?1.12:0.89;const rect=$('graph').getBoundingClientRect(),rx=(e.clientX-rect.left)/rect.width,ry=(e.clientY-rect.top)/rect.height;const w=Math.min(originalView.w*3,Math.max(originalView.w*.15,view.w*factor)),h=view.h*w/view.w;view={x:view.x+(view.w-w)*rx,y:view.y+(view.h-h)*ry,w,h};applyView();},{passive:false});
$('graph').onpointerdown=e=>{if(e.target.closest('.node')||!view)return;drag={x:e.clientX,y:e.clientY,view:{...view}};$('graph').setPointerCapture(e.pointerId);};
$('graph').onpointermove=e=>{if(!drag)return;const rect=$('graph').getBoundingClientRect();view.x=drag.view.x-(e.clientX-drag.x)*view.w/rect.width;view.y=drag.view.y-(e.clientY-drag.y)*view.h/rect.height;applyView();};
$('graph').onpointerup=()=>drag=null;$('graph').onpointercancel=()=>drag=null;
function inspectNode(node){if(!node)return;state.inspectedNode=node;const m=node.mapping;const list=values=>`<ul>${values.map(v=>`<li>${esc(v)}</li>`).join('')}</ul>`;$('inspector').innerHTML=`<div class="eyebrow">${esc(node.kind)} · INSPECTOR</div><h3>${esc(node.label)}</h3><p>${esc(node.description||'Source-defined mapping')}</p>${m?`<label>Source path</label><code>${esc(m.path||'Formula-derived')}</code><label>Transformation</label><code>${$('audience').value==='customer'?(m.formula?'Derived value':'Direct extraction'):esc(m.formula||'Direct extraction')}</code><label>Defined by</label><p>${esc(m.owner)} · ${m.inherited?'Inherited':'Own mapping'}</p><label class="dev-only">Extraction controls</label><p class="dev-only">VR ${esc(m.vr)} · cumulative ${m.cumulated?'yes':'no'} · repeated ${m.repeated?'yes':'no'}<br>Reference ${esc(m.reference)} · control ${esc(m.control)} · relative ${esc(m.relative_path)}</p>`:''}${m?.target_mapping?'<label>Model targets</label>'+list(m.target_mapping.targets)+evidenceButtons(m.target_mapping.evidence_ids):''}${node.observation?'<label>Study observation</label><p>'+esc(node.observation)+'</p>':''}${node.inputs?'<label>Mapped / source inputs</label>'+list(node.inputs):''}${node.derived_inputs?'<label>Additional dependencies</label>'+list(node.derived_inputs):''}${node.conditions?'<label>Conditions</label>'+list(node.conditions):''}${node.events?'<label>Trigger events</label>'+list(node.events):''}${node.outputs?'<label>Outputs</label>'+list(node.outputs):''}<label class="dev-only">Source evidence · expand code</label>${evidenceButtons(node.evidence)}${!node.evidence?.length?'<p>Detailed source linkage is not yet indexed for this node.</p>':''}`;}

async function searchStudies(query='',kind='auto'){const records=await api('/api/studies?q='+encodeURIComponent(query)+'&kind='+kind);if(query&&records.length===1)return loadStudy(records[0].ID);modal(query?'Matching studies':'Recent studies',`<p>Open one study to inspect its trace, or select up to 10 studies to compare persisted processing and result observations.</p>${table(['Compare','Database ID','DICOM Study ID','Modality','Translator',''],records.map(r=>`<tr><td><input type="checkbox" data-compare-study="${r.ID}" aria-label="Include study ${r.ID} in comparison"></td><td>${r.ID}</td><td>${esc(r.STUDY_ID)}</td><td>${esc(r.MODALITY)}</td><td>${esc(r.TRANSLATOR_CODE)}</td><td><button data-study="${r.ID}">Open trace →</button></td></tr>`))}<div class="connection-actions"><button id="compare-studies" type="button" class="primary">Compare selected studies</button></div><div id="study-compare-feedback" class="connection-feedback"></div>`);$('modal-content').querySelectorAll('[data-study]').forEach(b=>b.onclick=()=>task(b,async()=>{await loadStudy(Number(b.dataset.study));$('modal').close();}));$('compare-studies').onclick=()=>task($('compare-studies'),async()=>{const ids=[...$('modal-content').querySelectorAll('[data-compare-study]:checked')].map(x=>Number(x.dataset.compareStudy));if(ids.length<2||ids.length>10)throw new Error('Select 2 to 10 studies to compare.');const snapshots=await Promise.all(ids.map(id=>api('/api/studies/'+id)));$('study-compare-content').innerHTML=`<div class="section-title">Multi-study comparison · persisted observations</div><div class="notice">This compares stored message/result snapshots. It does not prove which source tags or formulas executed historically; open each study trace and inspect its stored DICOM messages for tag-level evidence.</div>${table(['Study','Modality','Study date','Translator codes recorded','Messages','Series','Stored result families','Total effective dose (mSv)'],snapshots.map(d=>`<tr><td>${d.study.ID}<br><small>${esc(d.study.STUDY_ID)}</small></td><td>${esc(d.study.MODALITY)}</td><td>${esc(d.study.STUDY_DATE)}</td><td>${esc(d.translator_codes.join(', ')||'None recorded')}</td><td>${d.messages.length}</td><td>${d.series.length}</td><td>${esc(Object.keys(d.results).filter(k=>(d.results[k]||[]).length).join(', ')||'No result rows in snapshot')}</td><td>${esc(d.study.TOTAL_EFFECTIVE_DOSE_IN_MSV)}</td></tr>`))}`;$('modal').close();activateTab('study');$('study-compare-content').scrollIntoView({behavior:'smooth',block:'start'});});}
$('study-form').onsubmit=e=>{e.preventDefault();task(e.submitter,()=>searchStudies($('study-query').value.trim(),$('study-kind').value));};$('recent-button').onclick=()=>task($('recent-button'),()=>searchStudies());
async function loadStudy(id){const snapshot=await api('/api/studies/'+id);state.snapshot=snapshot;window.dwStudy={id:snapshot.study.ID,uid:snapshot.study.STUDY_INSTANCE_UID};document.dispatchEvent(new CustomEvent('dwtrace:study',{detail:window.dwStudy}));state.tagGeneration++;state.tags=null;state.tagPage=0;const s=snapshot.study;$('db-status').textContent='● Database connected · read-only';$('db-status').classList.remove('warn');populateStudyIdentifier(s);const choices=snapshot.translator_codes.map(code=>({code,item:state.translators.find(t=>t.code===code)}));const primary=choices.find(c=>c.code===snapshot.primary_translator_code&&c.item)||choices.find(c=>c.item);$('study-banner').hidden=false;$('study-banner').innerHTML=`<span class="dot"></span><strong>Study ${s.ID} · ${esc(s.MODALITY)}</strong><small>${snapshot.messages.length} messages · ${snapshot.series.length} series · persisted snapshot</small><select id="study-translator" aria-label="Translator recorded for study">${choices.map(c=>`<option value="${c.item?.id??''}" ${c===primary?'selected':''} ${!c.item?'disabled':''}>${esc(c.code)}${c.code===snapshot.primary_translator_code?' · primary':''}${!c.item?' (not in local source)':''}</option>`).join('')}</select><button id="clear-study" class="quiet">Clear</button>`;$('study-translator').onchange=e=>{if(e.target.value)task(e.target,()=>selectTranslator(Number(e.target.value)));};$('clear-study').onclick=clearStudy;$('message-select').innerHTML=snapshot.messages.map(m=>`<option value="${m.ID}">#${m.ID} · ${esc(m.MESSAGE_TYPE)} · ${esc(m.TRANSLATOR_CODE||'No translator')}</option>`).join('')||'<option value="">No stored messages</option>';$('tag-table').innerHTML='<div class="empty">Choose a message and inspect its stored DICOM tags.</div>';$('tag-pages').innerHTML='';renderStudy();if(primary)await selectTranslator(primary.item.id);else{renderMappings();toast('Recorded translators are absent from the local source catalogue. Current graph remains a source view.');}}
function clearStudy(){clearTimeout(studySuggestionTimer);studySuggestionRequest++;$('study-suggestions').innerHTML='';state.snapshot=null;state.tagGeneration++;state.tags=null;$('study-banner').hidden=true;$('study-query').value='';$('study-content').innerHTML='<div class="empty">Trace a study to inspect persisted evidence.</div>';$('message-select').innerHTML='<option value="">Select a study first</option>';$('tag-table').innerHTML='<div class="empty">Choose a study first.</div>';$('tag-pages').innerHTML='';renderMappings();$('overview-button').click();}
function renderStudy(){const d=state.snapshot,s=d.study;const organ=d.results.organ_dose||[],water=d.results.ct_series||[];const duke=organ.filter(r=>r.METHOD==='DUKE_JAVA'&&r.ABSORBED_DOSE_IN_MGY!==null).length;const we=water.filter(r=>r.WE_DIAMETER_TG_220!==null||r.WE_DIAMETER_FROM_DEVICE!==null).length;$('study-content').innerHTML=`<div class="panel-toolbar"><div><h3>Study ${s.ID} · ${esc(s.MODALITY)}</h3><p>Study Instance UID: ${esc(s.STUDY_INSTANCE_UID)}</p></div><span class="pill">Persisted snapshot</span></div><div class="result-grid"><div class="result-card"><strong>${d.messages.length}</strong><small>recorded DICOM messages</small></div><div class="result-card"><strong>${duke||'Unconfirmed'}</strong><small>Duke organ result rows</small></div><div class="result-card"><strong>${we||'Unconfirmed'}</strong><small>series with stored WE diameter</small></div></div><div class="notice">${d.limitations.map(esc).join('<br>')}${d.truncated?'<br>Result limit reached; this snapshot is incomplete.':''}</div><div class="section-title">Processing evidence</div>${simpleTable(d.messages)}<div class="section-title">Study fields</div>${simpleTable([s])}${Object.entries(d.results).map(([name,rows])=>`<div class="section-title">${esc(name.replaceAll('_',' '))} · stored values</div>${simpleTable(rows)}`).join('')}<div class="section-title">Series</div>${simpleTable(d.series)}`;}
$('load-tags').onclick=()=>task($('load-tags'),async()=>{const generation=++state.tagGeneration;const id=$('message-select').value;if(!id)throw new Error('Select a study with a stored DICOM message first.');const message=state.snapshot?.messages.find(m=>String(m.ID)===id);const byMessage=message?.TRANSLATOR_CODE?state.translators.find(t=>t.code===message.TRANSLATOR_CODE):null;const translatorId=byMessage?.id??state.current?.ID;const scope=translatorId?'&translator_id='+translatorId:'';const tags=await api('/api/messages/'+id+'/tags?reveal='+$('reveal-tags').checked+scope);if($('message-select').value!==id||generation!==state.tagGeneration)return;state.tags=tags;state.tagPage=0;renderTags();renderMappings();toast(translatorId?'Stored source values are shown alongside each tag\'s mapped field and downstream computation use.':'Stored source values are now also shown alongside the mapping table.');});
$('message-select').onchange=()=>{state.tagGeneration++;state.tags=null;state.tagPage=0;$('tag-table').innerHTML='<div class="empty">Click Inspect tags to load this message.</div>';$('tag-pages').innerHTML='';renderMappings();};
$('reveal-tags').onchange=()=>{state.tagGeneration++;state.tags=null;$('tag-table').innerHTML='<div class="empty">Click Inspect tags to reload with the selected visibility.</div>';$('tag-pages').innerHTML='';renderMappings();};
function tagUsageCell(t){if(t.mapped_field===undefined)return '';const computations=(t.computations||[]).map(c=>`<span class="branch-pill">${esc(c.label)}${c.matched_via?.length?' · '+esc(c.matched_via.join(', ')):''}</span>`).join('');if(t.mapped_field)return `<td><strong>${esc(t.mapped_field)}</strong>${computations?'<br>'+computations:'<br><small class="dev-only">No computation reference found</small>'}</td>`;if(computations)return `<td><small>Not mapped to a field</small><br>${computations}</td>`;return '<td><span class="pill gray">Not mapped · no computation reference</span></td>';}
function renderTags(){if(!state.tags)return;const q=$('tag-search').value.toLowerCase();const rows=state.tags.tags.filter(t=>[t.tag,t.name,t.path].join(' ').toLowerCase().includes(q));const scoped=state.tags.tags.some(t=>t.mapped_field!==undefined);$('tag-table').className='';$('tag-table').innerHTML=`<div class="notice">${esc(state.tags.note)} ${state.tags.truncated?'Inspection limit reached; not all tags are shown.':''}${scoped?' Usage reflects the selected message\'s translator only.':''}</div>`+table(['Tag','Attribute','VR','Sequence path','Value',...(scoped?['Mapped field / used by']:[])],rows.slice(state.tagPage*60,state.tagPage*60+60).map(t=>`<tr><td><code>(${t.tag.slice(0,4)},${t.tag.slice(4)})</code></td><td>${esc(t.name)}</td><td>${esc(t.vr)}</td><td><code>${esc(t.path)}</code></td><td>${esc(t.value)}</td>${scoped?tagUsageCell(t):''}</tr>`));paginate('tag-pages',rows.length,state.tagPage,p=>{state.tagPage=p;renderTags();});}
$('tag-search').oninput=()=>{state.tagPage=0;renderTags();};

$('load-privacy').onclick=()=>task($('load-privacy'),async()=>{const data=await api('/api/anonymization');state.profiles=data.profiles;state.profile=data.profiles.find(p=>p.configured_for.length)||data.profiles[0];state.action='';state.profilePage=0;renderPrivacy();});
function renderPrivacy(){if(!state.profile){$('privacy-content').innerHTML='<div class="empty">No DICOM anonymization templates found.</div>';return;}$('privacy-content').className='';const profile=state.profile;const counts={};profile.rules.forEach(r=>counts[r.rule]=(counts[r.rule]||0)+1);const rows=profile.rules.filter(r=>!state.action||r.rule===state.action);$('privacy-content').innerHTML=`<div class="profile-controls"><select id="profile-select" aria-label="Anonymization profile">${state.profiles.map(p=>`<option value="${p.id}" ${p.id===profile.id?'selected':''}>${esc(p.code)}${p.configured_for.length?' · configured':''}</option>`).join('')}</select><span class="pill ${profile.configured_for.length?'':'gray'}">${profile.configured_for.length?'Configured template':'Available template'}</span></div><div class="profile-stats"><button data-action="">All (${profile.rules.length})</button>${Object.entries(counts).map(([code,count])=>`<button data-action="${esc(code)}">${esc({K:'Keep',X:'Remove',D:'Replace',Z:'Empty / dummy',C:'Clean',U:'Replace UID'}[code]||code)} · ${count}</button>`).join('')}</div><div class="notice">These are configured profile actions, not an observed before / after comparison. Export request, facility, SOP class and runtime settings determine applicability. ${profile.configured_for.length?'Configured facility keys: '+profile.configured_for.map(esc).join(', '):''}</div><div class="citations">${evidenceButtons(['export','deid-profile','deid-rules'])}</div>${table(['Tag','Attribute','Action','Prefix','Percent'],rows.slice(state.profilePage*60,state.profilePage*60+60).map(r=>`<tr><td><code>${esc(r.tag)}</code></td><td>${esc(r.name)}</td><td><span class="pill ${r.rule==='K'?'':'purple'}">${esc(r.rule)} · ${esc(r.action)}</span></td><td>${esc(r.prefix||'—')}</td><td>${esc(r.percent||'—')}</td></tr>`))}<div id="privacy-pages" class="pagination"></div>`;paginate('privacy-pages',rows.length,state.profilePage,p=>{state.profilePage=p;renderPrivacy();});$('profile-select').onchange=e=>{state.profile=state.profiles.find(p=>p.id===Number(e.target.value));state.action='';state.profilePage=0;renderPrivacy();};$('privacy-content').querySelectorAll('[data-action]').forEach(b=>b.onclick=()=>{state.action=b.dataset.action;state.profilePage=0;renderPrivacy();});}
$('drift-button').onclick=()=>task($('drift-button'),async()=>{if(!state.current)return;const code=state.current.CODE;const data=await api('/api/translators/'+state.current.ID+'/drift');modal('Deployed configuration · '+code,`<p>${esc(data.note)}</p><div class="notice">${data.deployed_found?`${data.compared} effective mappings compared · ${data.differences.length} differences`:'Translator absent from the deployed database.'}</div>${simpleTable(data.differences)}`);});

$('assistant-form').onsubmit=e=>{e.preventDefault();task(e.submitter,async()=>{$('assistant-answer').innerHTML='<p>Finding source evidence…</p>';try{const r=await api('/api/assistant',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question:$('question').value,translator_id:state.current?.ID,use_llm:$('use-llm').checked,profile:$('audience').value,include_database:$('include-database').checked,study_id:state.snapshot?.study.ID})});$('assistant-answer').innerHTML=`<span class="pill purple">${esc(r.mode)}</span><div class="answer-text">${esc(r.answer)}</div><div class="citations">${evidenceButtons(r.citations.map(c=>c.id))}</div>${renderToolAudit(r.tool_calls||[])}`;}catch(error){$('assistant-answer').innerHTML='';throw error;}});};
document.querySelectorAll('[data-question]').forEach(b=>b.onclick=()=>{$('question').value=b.dataset.question;$('assistant-form').requestSubmit();});
$('coverage-button').onclick=()=>modal('What the evidence can establish',`<h3>Configured mappings</h3><p>Every parsed translator rule comes from the local Dictionaries SQL. Parent inheritance, direct tag paths, SR paths, formulas, reference elements and controls are available. Source annotations also identify destination model properties. Deployed comparison checks current database rules against this snapshot.</p><h3>Persisted observations</h3><p>Study and series records, DICOM messages and calculation result tables are read from DoseWatch in a read-only transaction. Stored DICOM bytes can show available tag values. They do not reveal values that were discarded before storage.</p><h3>Curated calculation coverage</h3><p>Duke organ dose, water equivalent / SSDE and skin dose map entry points have code evidence. Dotted edges show documented dependencies or overview relationships. Full method-by-method lineage, all algorithms, historical configuration and event timing require further indexing and runtime instrumentation.</p><h3>Anonymization</h3><p>Profiles describe configured export actions. Before / after payloads or runtime events are needed to prove which tags were removed in a particular execution.</p><h3>LLM integration</h3><p>Local evidence search works immediately. Configure a model in the Database assistant tab for tool-assisted explanations with citations. Enable database tools to query the connected schema. The tool contracts are available at <a href="/api/tools" target="_blank">/api/tools</a>.</p>`);

async function init(){checkDatabaseStatus();task(null,loadOverview);await task(null,async()=>{const [health,translators]=await Promise.all([api('/api/health'),api('/api/translators')]);state.translators=translators;$('metric-translators').textContent=health.translators.toLocaleString();$('metric-rules').textContent=health.mapping_rules.toLocaleString();$('assistant-mode').textContent=health.assistant.mode;$('use-llm').disabled=!health.assistant.enabled;$('use-llm').title=health.assistant.enabled?'Use the configured model':'Configure a model in the Database assistant tab';renderTranslators();if(health.warnings.length)toast(health.warnings.join(' '));if(translators.length)await selectTranslator(translators.find(t=>t.code==='SR_997_CT_GENERIC')?.id??translators[0].id);});}
async function checkDatabaseStatus(){
  if(window.dwInvestigation){window.dwInvestigation.renderScope();return;}
  const epoch=state.dbGeneration;
  task(null,async()=>{const config=await api('/api/database/config');if(epoch===state.dbGeneration)$('database-settings').querySelector('strong').textContent=config.database||'Select database';});
  $('db-status').textContent='Checking database…';
  try{await api('/api/database/status');if(epoch!==state.dbGeneration)return;$('db-status').textContent='● Database connected · read-only';$('db-status').classList.remove('warn');$('db-status').title='';}
  catch(error){if(epoch!==state.dbGeneration)return;$('db-status').textContent=error.message.includes('timed out')?'Database check timed out':'Database unavailable';$('db-status').classList.add('warn');$('db-status').title=error.message+' Open Database connection to configure or retry.';}
  finally{window.dwInvestigation?.renderScope();}
}
// Connection details stay in server memory; the password is never returned by the API.
$('database-settings').onclick=()=>task($('database-settings'),async()=>{
  modal('Database connection','<p>Loading saved connection settings…</p>');
  let config,recent;
  try{[config,recent]=await Promise.all([api('/api/database/config'),api('/api/database/connections')]);}catch(error){modal('Database connection',`<p>${esc(error.message)}</p><p>Close this dialog and select Database connection to retry.</p>`);return;}
  if(!$('modal').open)return;
  renderDatabaseModal(config,recent);
});
function onDatabaseConnected(database){
  state.dbGeneration++;$('assistant-answer').innerHTML='';clearStudy();state.profiles=[];state.profile=null;
  $('privacy-content').className='empty';$('privacy-content').textContent='Load configured profiles from the newly connected database.';
  $('db-status').textContent='● '+database+' · read-only';$('db-status').classList.remove('warn');
  $('modal').close();toast('Database connected. Choose Recent studies or enter a study identifier.');
}
function renderDatabaseModal(config,recent){
  modal('Database connection',`<p>Connect a DoseWatch database to trace its studies. Settings apply to this running app.</p>
    ${recent.length?`<div class="recent-connections"><label class="user-pop-label">Recent connections</label>${recent.map(c=>`
      <div class="recent-connection">
        <div><strong>${esc(c.user)}@${esc(c.host)}</strong><small>${esc(c.database)} · ${c.password_configured?'password saved':'password not saved'}</small></div>
        <div class="recent-connection-actions">
          ${c.password_configured?`<button type="button" data-use="${esc(c.name)}" class="primary">Connect</button>`:`<button type="button" data-fill="${esc(c.name)}">Fill in</button>`}
          <button type="button" data-forget="${esc(c.name)}" title="Remove from recent connections">×</button>
        </div>
      </div>`).join('')}</div>`:''}
    <form id="connection-form" class="connection-form" autocomplete="off">
      <label>Host<input name="host" required maxlength="255" value="${esc(config.host)}" placeholder="Database host or IP"></label>
      <label>Port<input name="port" type="number" required min="1" max="65535" value="${config.port}"></label>
      <label class="wide">Database / schema<input name="database" required maxlength="128" value="${esc(config.database)}"></label>
      <label class="wide">Username<input name="user" required maxlength="128" value="${esc(config.user)}"></label>
      <label class="wide">Password<input name="password" type="password" autocomplete="new-password" placeholder="${config.password_configured?'Leave blank to keep password for the same host / user':'Database password'}"></label>
      <label class="wide checkbox"><span><input name="remember_password" type="checkbox" style="width:auto"> Remember password on this machine, for quick reconnect</span></label>
      <div id="connection-feedback" class="connection-feedback">Connections are read-only. Test verifies that the DoseWatch study tables are accessible.</div>
      <div class="connection-actions"><button type="submit" data-action="test">Test connection</button><button type="submit" data-action="connect" class="primary">Connect & use</button></div>
    </form>`);
  const content=$('modal-content');
  content.querySelectorAll('[data-fill]').forEach(b=>b.onclick=()=>{
    const entry=recent.find(c=>c.name===b.dataset.fill);if(!entry)return;
    const form=$('connection-form');form.host.value=entry.host;form.port.value=entry.port;form.database.value=entry.database;form.user.value=entry.user;form.password.value='';form.password.focus();
  });
  content.querySelectorAll('[data-use]').forEach(b=>b.onclick=()=>task(b,async()=>{
    const feedback=$('connection-feedback');feedback.classList.remove('error');feedback.textContent='Connecting…';
    try{
      const entry=recent.find(c=>c.name===b.dataset.use);
      await api('/api/database/connections/'+encodeURIComponent(b.dataset.use)+'/use',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({})});
      onDatabaseConnected(entry?.database||'database');
    }catch(error){feedback.classList.add('error');feedback.textContent=error.message;}
  }));
  content.querySelectorAll('[data-forget]').forEach(b=>b.onclick=()=>task(b,async()=>{
    const updated=await api('/api/database/connections/'+encodeURIComponent(b.dataset.forget),{method:'DELETE'});
    renderDatabaseModal(config,updated);
  }));
  $('connection-form').onsubmit=async event=>{
    event.preventDefault();
    const form=event.currentTarget, fields=new FormData(form), action=event.submitter?.dataset.action||'test';
    const payload={host:fields.get('host').trim(),port:Number(fields.get('port')),database:fields.get('database').trim(),user:fields.get('user').trim(),password:fields.get('password')||null,remember_password:form.elements.remember_password.checked};
    const feedback=$('connection-feedback');feedback.classList.remove('error');feedback.textContent='Checking connection and study schema…';
    form.querySelectorAll('button').forEach(b=>b.disabled=true);
    try {
      await api('/api/database/'+action,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
      form.elements.password.value='';
      if(action==='test'){feedback.textContent='Connection verified. Choose Connect & use to trace this database.';return;}
      onDatabaseConnected(payload.database);
    } catch(error) {feedback.classList.add('error');feedback.textContent=error.message;}
    finally {form.querySelectorAll('button').forEach(b=>b.disabled=false);}
  };
}

async function loadAlgorithms(){
  state.algorithms=await api('/api/algorithm-catalog');
  $('algorithm-count').textContent=state.algorithms.length+' source families';renderAlgorithmList();
  if(state.algorithms.length)await loadAlgorithm(state.algorithmKey||state.algorithms[0].id);
}
function renderAlgorithmList(){
  const q=$('algorithm-search').value.toLowerCase();
  $('algorithm-list').innerHTML=state.algorithms.filter(a=>a.label.toLowerCase().includes(q)).map(a=>`<button class="algorithm-item ${a.id===state.algorithmKey?'active':''}" data-algorithm="${esc(a.id)}">${esc(a.label)}<small>${a.files} source files · ${a.direct_tags} direct tags<br>${a.candidate_fields} candidate fields${a.curated?' · curated entry point':''}</small></button>`).join('');
  $('algorithm-list').querySelectorAll('[data-algorithm]').forEach(b=>b.onclick=()=>task(b,()=>loadAlgorithm(b.dataset.algorithm)));
}
async function loadAlgorithm(key){
  const request=++state.algorithmRequest;state.algorithmKey=key;renderAlgorithmList();
  const scope=$('algorithm-scope').value==='selected'&&state.current?'?translator_id='+state.current.ID:'';
  $('algorithm-detail').className='';$('algorithm-detail').innerHTML='<p>Loading source references and tag mappings…</p>';
  const data=await api('/api/algorithm-catalog/'+encodeURIComponent(key)+scope);
  if(request!==state.algorithmRequest)return;
  state.algorithmData=data;state.algorithmPage=0;renderAlgorithm();
}
function renderAlgorithm(){
  const a=state.algorithmData;if(!a)return;
  let documentPanel=$('algorithm-document-panel');if(!documentPanel){documentPanel=document.createElement('div');documentPanel.id='algorithm-document-panel';$('algorithm-detail').parentElement.append(documentPanel);}documentPanel.innerHTML=renderDocuments(a.documents||[]);
  if(algorithmView==='network'){$('algorithm-detail').hidden=true;$('algorithm-network').hidden=false;const nq=$('algorithm-tag-search').value.toLowerCase();const {nodes,edges}=algorithmNetworkData(a,nq);algorithmNetwork.render(nodes,edges);return;}
  $('algorithm-network').hidden=true;$('algorithm-detail').hidden=false;
  if($('audience').value==='customer'){renderCustomerAlgorithm(a);return;}
  const q=$('algorithm-tag-search').value.toLowerCase();
  const tags=a.direct_tags.filter(t=>[t.keyword,t.tag].join(' ').toLowerCase().includes(q));
  const mappings=a.mappings.filter(m=>[m.name,m.path,m.formula,m.owner].join(' ').toLowerCase().includes(q));
  const refs=ids=>`<div class="algorithm-ref">${evidenceButtons(ids.slice(0,2))}${ids.length>2?`<details><summary>${ids.length-2} more references</summary>${evidenceButtons(ids.slice(2))}</details>`:''}</div>`;
  const curated=a.curated;
  $('algorithm-detail').innerHTML=`<h3 class="algorithm-detail-title">${esc(a.label)}</h3><p class="algorithm-description">${esc(curated?.description||'Source inventory for this calculation family. Inspect the referenced code to establish method-specific usage.')}</p>
    <div class="algorithm-overview"><div class="result-card"><strong>${a.files.length}</strong><small>source files indexed</small></div><div class="result-card"><strong>${a.direct_tags.length}</strong><small>direct named tag references</small></div><div class="result-card"><strong>${a.inputs.length}</strong><small>curated / candidate fields</small></div></div>
    <div class="notice">${esc(a.coverage)}<br>Mapping scope: ${a.translator_id===null?'all defining translators (inheritance not expanded)':esc(state.current?.CODE)+' · effective inherited rules'}.</div>
    ${curated?`<div class="section-title">Curated prerequisites and triggers</div><p class="algorithm-description">${curated.conditions.map(esc).join(' · ')}</p><div class="algorithm-inputs">${curated.events.map(e=>`<span class="pill purple">${esc(e)}</span>`).join('')}</div><p class="algorithm-description">Additional data: ${curated.derived_inputs.map(esc).join(' · ')}</p><div class="citations">${evidenceButtons(curated.evidence)}</div>`:''}
    <div class="section-title">Direct DICOM references in source · ${tags.length}</div>
    ${table(['Tag','Keyword','Role in source','Evidence'],tags.map(t=>`<tr><td><code>${t.tag?'('+t.tag.slice(0,4)+','+t.tag.slice(4)+')':'Unresolved keyword'}</code></td><td>${esc(t.keyword)}</td><td>${esc(t.roles.join('; '))}</td><td>${refs(t.evidence)}</td></tr>`))}
    <div class="section-title">Translator fields and DICOM / SR paths · ${mappings.length}</div>
    ${table(['Field / linkage','Tag path / formula','Translator','Developer evidence'],mappings.slice(state.algorithmPage*60,state.algorithmPage*60+60).map(m=>`<tr><td><strong>${esc(m.name)}</strong><br><small>${esc(m.confidence)}</small></td><td><code>${esc(m.path||'Formula-derived / no direct tag')}</code>${m.formula?`<div class="cell-formula dev-only">${esc(m.formula)}</div>`:''}</td><td>${m.translator_id!==undefined?`<button data-alg-translator="${m.translator_id}" data-alg-field="${esc(m.name)}">${esc(m.owner)} ↗</button>`:esc(m.owner)}</td><td>${evidenceButtons([m.evidence_id])}${refs(m.read_evidence)}</td></tr>`))}<div id="algorithm-pages" class="pagination"></div>
    <details class="algorithm-sources dev-only"><summary>All model getter references (${a.model_reads.length})</summary><p class="small">These include helper and configuration reads. A getter name alone does not prove a DICOM dependency.</p><div class="algorithm-reads">${table(['Getter','Evidence'],a.model_reads.map(r=>`<tr><td><code>${esc(r.getter)}()</code></td><td>${refs(r.evidence)}</td></tr>`))}</div></details>
    <details class="algorithm-sources dev-only"><summary>Source files (${a.files.length}) and referenced events</summary><p class="small">Event references are not automatically treated as execution triggers: ${esc(a.event_references.join(', ')||'None detected')}.</p>${a.files.map(f=>`<div>${evidenceButtons([f.evidence])}<div class="algorithm-source-path">${esc(f.path)}</div></div>`).join('')}</details>`;
  paginate('algorithm-pages',mappings.length,state.algorithmPage,p=>{state.algorithmPage=p;renderAlgorithm();});
  $('algorithm-detail').querySelectorAll('[data-alg-translator]').forEach(b=>b.onclick=()=>task(b,async()=>{await selectTranslator(Number(b.dataset.algTranslator));await focusField(b.dataset.algField);activateTab('mappings');}));
}
$('algorithm-search').oninput=renderAlgorithmList;
$('algorithm-tag-search').oninput=()=>{state.algorithmPage=0;renderAlgorithm();};
$('algorithm-scope').onchange=()=>{if(state.algorithmKey)task($('algorithm-scope'),()=>loadAlgorithm(state.algorithmKey));};
let studySuggestionTimer, studySuggestionRequest=0;
function populateStudyIdentifier(study){
  const kind=$('study-kind').value;
  $('study-query').value=String(kind==='uid'?study.STUDY_INSTANCE_UID||'':kind==='study_id'?study.STUDY_ID||'':study.ID);
}
async function suggestStudies(){
  if(window.dwInvestigation){window.dwInvestigation.suggest();return;}
  const request=++studySuggestionRequest, q=$('study-query').value.trim(),kind=$('study-kind').value;
  try {
    const records=await api('/api/studies/suggestions?q='+encodeURIComponent(q)+'&kind='+kind);
    if(request!==studySuggestionRequest||q!==$('study-query').value.trim()||kind!==$('study-kind').value)return;
    $('study-suggestions').innerHTML=records.map(s=>{
      const value=kind==='uid'?s.STUDY_INSTANCE_UID:kind==='study_id'?s.STUDY_ID:(!q||/^\d+$/.test(q))?String(s.ID):q.includes('.')?s.STUDY_INSTANCE_UID:s.STUDY_ID;
      return value?`<option value="${esc(value)}">DB ${s.ID} · ${esc(s.MODALITY)} · Study ID ${esc(s.STUDY_ID)} · UID ${esc(s.STUDY_INSTANCE_UID)}</option>`:'';
    }).join('');
  }catch(error){if(request===studySuggestionRequest)$('study-suggestions').innerHTML='';}
}
$('study-query').addEventListener('focus',suggestStudies);
$('study-query').addEventListener('input',()=>{clearTimeout(studySuggestionTimer);studySuggestionRequest++;$('study-suggestions').innerHTML='';studySuggestionTimer=setTimeout(suggestStudies,300);});
$('study-kind').addEventListener('change',()=>{studySuggestionRequest++;$('study-suggestions').innerHTML='';if(state.snapshot)populateStudyIdentifier(state.snapshot.study);suggestStudies();});
$('prepare-customer-answers').onclick=()=>task($('prepare-customer-answers'),async()=>{
  const params=new URLSearchParams();
  if(state.current)params.set('translator_id',state.current.ID);
  if(state.snapshot)params.set('study_id',state.snapshot.study.ID);
  const result=await api('/api/customer/answers?'+params.toString());
  $('customer-answers').innerHTML=`<div class="result-grid">${result.answers.map(item=>`<article class="result-card"><h4>${esc(item.question)}</h4><p>${esc(item.answer)}</p><small>${esc(item.basis)}</small></article>`).join('')}</div>`;
});
function syncLlmStatus(status){
  $('assistant-mode').textContent=status.mode;
  $('use-llm').disabled=!status.enabled;
  $('use-llm').title=status.enabled?'Use the configured model':'Configure a model in the Database assistant tab';
  if(!status.enabled)$('use-llm').checked=false;
  $('llm-state').textContent=status.enabled?'Enabled · '+status.model:'Local evidence search';
}
async function loadLlmSettings(){
  const settings=await api('/api/llm/config');
  $('llm-url').value=settings.base_url||'http://127.0.0.1:1234/v1';
  $('llm-server').value=[...$('llm-server').options].some(option=>option.value===settings.base_url)?settings.base_url:'custom';
  $('llm-mode').value=settings.mode||'tools';
  $('llm-model').value=settings.model||'';$('llm-timeout').value=settings.timeout;
  $('llm-key').value='';syncLlmStatus(settings.status);
}
$('llm-server').onchange=event=>{if(event.target.value!=='custom')$('llm-url').value=event.target.value;};
$('llm-discover').onclick=async()=>{
  const feedback=$('llm-feedback');feedback.classList.remove('error');feedback.textContent='Checking common local model-server ports…';
  $('llm-discover').disabled=true;$('llm-discovered').innerHTML='';
  try{
    const result=await api('/api/llm/discover');
    if(!result.servers.length){feedback.textContent='No compatible local servers responded. Choose a server or enter its API base URL.';return;}
    $('llm-discovered').innerHTML=result.servers.map(server=>`<div class="discovered-server"><strong>${esc(server.name)}</strong> · ${esc(server.base_url)} · ${server.models.length} model${server.models.length===1?'':'s'}<div class="discovered-models">${server.models.map(model=>`<button type="button" class="discovered-model" data-base-url="${esc(server.base_url)}" data-model="${esc(model)}">${esc(model)}</button>`).join('')||'<span class="small">No models reported by this server.</span>'}</div></div>`).join('');
    $('llm-discovered').querySelectorAll('.discovered-model').forEach(button=>button.onclick=()=>{
      $('llm-server').value=[...$('llm-server').options].some(option=>option.value===button.dataset.baseUrl)?button.dataset.baseUrl:'custom';
      $('llm-url').value=button.dataset.baseUrl;$('llm-model').value=button.dataset.model;
      feedback.textContent=`Selected ${button.dataset.model} on ${button.dataset.baseUrl}. Test the model, then Save & enable.`;
    });
    feedback.textContent=`Found ${result.servers.length} local server${result.servers.length===1?'':'s'}: ${result.servers.map(item=>item.name).join(', ')}. Choose a model above, or edit the endpoint manually.`;
  }catch(error){feedback.classList.add('error');feedback.textContent=error.message;}
  finally{$('llm-discover').disabled=false;}
};
$('llm-form').onsubmit=async event=>{
  event.preventDefault();const form=event.currentTarget, action=event.submitter.dataset.llmAction;
  const feedback=$('llm-feedback');feedback.classList.remove('error');feedback.textContent=action==='models'?'Loading available models…':action==='test'?'Testing the selected model…':'Enabling the selected model…';
  const payload={base_url:$('llm-url').value.trim(),model:$('llm-model').value.trim(),api_key:$('llm-key').value||null,timeout:Number($('llm-timeout').value),remember:$('llm-remember').checked,mode:$('llm-mode').value};
  form.querySelectorAll('button').forEach(b=>b.disabled=true);
  try{
    const result=await api('/api/llm/'+action,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    if(action==='models'){
      $('llm-models').innerHTML=result.models.map(m=>`<option value="${esc(m)}"></option>`).join('');
      if(!$('llm-model').value&&result.models.length)$('llm-model').value=result.models[0];
      feedback.textContent=result.models.length+' models found. Select a model, then Save & enable.';
    }else if(action==='test')feedback.textContent='The model returned a response. Save & enable to use it.';
    else{syncLlmStatus(result.status);$('llm-key').value='';feedback.textContent='LLM enabled. '+(payload.remember?'Endpoint and model saved locally.':'Settings apply to this running app.')+' API keys remain in memory.';}
  }catch(error){feedback.classList.add('error');feedback.textContent=error.message;}
  finally{form.querySelectorAll('button').forEach(b=>b.disabled=false);}
};
$('llm-disable').onclick=()=>task($('llm-disable'),async()=>{const result=await api('/api/llm/disable',{method:'POST'});syncLlmStatus(result.status);$('llm-feedback').textContent='LLM disabled. Local evidence search remains available.';});

$('dbassist-questions').querySelectorAll('[data-question]').forEach(b=>b.onclick=()=>{$('dbassist-question').value=b.dataset.question;$('dbassist-form').requestSubmit();});
$('dbassist-form').onsubmit=e=>{e.preventDefault();task(e.submitter,async()=>{
  $('dbassist-answer').innerHTML='<p>Asking the configured model…</p>';
  try{
    const r=await api('/api/assistant',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({
      question:$('dbassist-question').value,translator_id:state.current?.ID,use_llm:true,profile:$('audience').value,
      include_database:true,study_id:state.snapshot?.study.ID,reveal_identifiers:$('dbassist-reveal').checked})});
    $('dbassist-answer').innerHTML=`<span class="pill purple">${esc(r.mode)}</span><div class="answer-text">${esc(r.answer)}</div><div class="citations">${evidenceButtons(r.citations.map(c=>c.id))}</div>${renderToolAudit(r.tool_calls||[])}`;
  }catch(error){$('dbassist-answer').innerHTML='';throw error;}
});};
const REPORT_COLUMNS={
  'dose-leaderboard':{headers:['Patient','Studies','Total dose (mSv)','Max study dose (mSv)'],row:row=>`<tr><td>${esc(row.PATIENT_LABEL)}</td><td>${row.STUDY_COUNT}</td><td>${Number(row.TOTAL_DOSE_MSV).toFixed(2)}</td><td>${Number(row.MAX_STUDY_DOSE_MSV).toFixed(2)}</td></tr>`},
  'modality-ranking':{headers:['Modality','Studies','Total dose (mSv)'],row:row=>`<tr><td>${esc(row.MODALITY)}</td><td>${row.STUDY_COUNT}</td><td>${row.TOTAL_DOSE_MSV!=null?Number(row.TOTAL_DOSE_MSV).toFixed(2):'—'}</td></tr>`},
  'high-dose-studies':{headers:['Patient','Study','Modality','Date','Dose (mSv)'],row:row=>`<tr><td>${esc(row.PATIENT_LABEL)}</td><td>${esc(row.STUDY_ID||row.ID)}</td><td>${esc(row.MODALITY||'—')}</td><td>${esc(row.STUDY_DATE||'—')}</td><td>${Number(row.TOTAL_EFFECTIVE_DOSE_IN_MSV).toFixed(2)}</td></tr>`},
};
document.querySelectorAll('.report-run').forEach(button=>button.onclick=()=>task(button,async()=>{
  const report=button.dataset.report;
  const params=new URLSearchParams({limit:'10',reveal:String($('report-reveal').checked)});
  if(report==='high-dose-studies'){params.set('limit','20');const minDose=$('report-min-dose').value;if(minDose)params.set('min_dose',minDose);}
  const data=await api('/api/reports/'+report+'?'+params.toString());
  const columns=REPORT_COLUMNS[report];
  $('report-content').innerHTML=table(columns.headers,data.rows.map(columns.row));
}));


let usagePage=0, usageRequest=0, usageTimer, rankingRows=[], rankingPage=0, usageView='list', algorithmView='list', rankingView='list';

// --- Dependency network visualization: shared force layout, island highlighting on click ---
function networkColor(kind){return palette[kind]||'#91b1c6';}
function seededRandom(seed){let s=seed%2147483647;if(s<=0)s+=2147483646;return ()=>{s=s*16807%2147483647;return (s-1)/2147483646;};}
function shortLabel(text,max=22){const s=String(text??'');return s.length>max?s.slice(0,max-1)+'…':s;}
function computeIslands(nodes,edges){
  const parent=new Map(nodes.map(n=>[n.id,n.id]));
  const find=x=>{while(parent.get(x)!==x){parent.set(x,parent.get(parent.get(x)));x=parent.get(x);}return x;};
  edges.forEach(e=>{if(parent.has(e.source)&&parent.has(e.target)){const ra=find(e.source),rb=find(e.target);if(ra!==rb)parent.set(ra,rb);}});
  const roots=new Map();nodes.forEach(n=>{const r=find(n.id);if(!roots.has(r))roots.set(r,roots.size);});
  const islandOf=new Map();nodes.forEach(n=>islandOf.set(n.id,roots.get(find(n.id))));
  return islandOf;
}
function forceLayout(nodes,edges,width,height){
  // Fixed-iteration Fruchterman-Reingold layout: disconnected nodes only repel, so islands naturally separate.
  const rand=seededRandom(nodes.length*7919+edges.length*104729+13);
  const pos=new Map(nodes.map(n=>[n.id,{x:width/2+(rand()-.5)*width*.85,y:height/2+(rand()-.5)*height*.85}]));
  const k=Math.sqrt((width*height)/Math.max(nodes.length,1))*1.3;
  const adjacency=edges.filter(e=>pos.has(e.source)&&pos.has(e.target));
  let temp=width/8;
  for(let iter=0;iter<160;iter++){
    const disp=new Map(nodes.map(n=>[n.id,{x:0,y:0}]));
    for(let i=0;i<nodes.length;i++){
      for(let j=i+1;j<nodes.length;j++){
        const a=nodes[i],b=nodes[j],pa=pos.get(a.id),pb=pos.get(b.id);
        let dx=pa.x-pb.x,dy=pa.y-pb.y,dist=Math.hypot(dx,dy)||.01;
        const force=(k*k)/dist;dx/=dist;dy/=dist;
        const da=disp.get(a.id),db=disp.get(b.id);
        da.x+=dx*force;da.y+=dy*force;db.x-=dx*force;db.y-=dy*force;
      }
    }
    for(const e of adjacency){
      const pa=pos.get(e.source),pb=pos.get(e.target);
      let dx=pa.x-pb.x,dy=pa.y-pb.y,dist=Math.hypot(dx,dy)||.01;
      const force=(dist*dist)/k;dx/=dist;dy/=dist;
      const da=disp.get(e.source),db=disp.get(e.target);
      da.x-=dx*force;da.y-=dy*force;db.x+=dx*force;db.y+=dy*force;
    }
    for(const n of nodes){
      const d=disp.get(n.id),len=Math.hypot(d.x,d.y)||.01,capped=Math.min(len,temp),p=pos.get(n.id);
      p.x+=(d.x/len)*capped;p.y+=(d.y/len)*capped;
      p.x+=(width/2-p.x)*.012;p.y+=(height/2-p.y)*.012;
      p.x=Math.max(30,Math.min(width-30,p.x));p.y=Math.max(30,Math.min(height-30,p.y));
    }
    temp*=.95;
  }
  return pos;
}
function createNetworkView(svgId,infoId,emptyId,onOpen){
  const svg=$(svgId);
  let currentNodes=[],currentEdges=[],islandOf=new Map(),view=null,original=null,drag=null;
  function applyView(){svg.setAttribute('viewBox',`${view.x} ${view.y} ${view.w} ${view.h}`);}
  svg.addEventListener('wheel',e=>{if(!view)return;e.preventDefault();const factor=e.deltaY>0?1.12:.89;const rect=svg.getBoundingClientRect(),rx=(e.clientX-rect.left)/rect.width,ry=(e.clientY-rect.top)/rect.height;const w=Math.min(original.w*4,Math.max(original.w*.15,view.w*factor)),h=view.h*w/view.w;view={x:view.x+(view.w-w)*rx,y:view.y+(view.h-h)*ry,w,h};applyView();},{passive:false});
  svg.onpointerdown=e=>{if(e.target.closest('.mini-node')||!view)return;drag={x:e.clientX,y:e.clientY,view:{...view}};svg.setPointerCapture(e.pointerId);};
  svg.onpointermove=e=>{if(!drag)return;const rect=svg.getBoundingClientRect();view.x=drag.view.x-(e.clientX-drag.x)*view.w/rect.width;view.y=drag.view.y-(e.clientY-drag.y)*view.h/rect.height;applyView();};
  svg.onpointerup=()=>drag=null;svg.onpointercancel=()=>drag=null;
  svg.addEventListener('click',e=>{if(e.target!==svg)return;svg.querySelectorAll('.mini-node,.mini-edge').forEach(el=>el.classList.remove('dim','active'));if($(infoId))$(infoId).hidden=true;});
  function select(id){
    const island=islandOf.get(id);
    svg.querySelectorAll('.mini-node').forEach(el=>{el.classList.toggle('dim',islandOf.get(el.dataset.id)!==island);el.classList.toggle('active',el.dataset.id===id);});
    svg.querySelectorAll('.mini-edge').forEach(el=>el.classList.toggle('dim',islandOf.get(el.dataset.source)!==island));
    const node=currentNodes.find(n=>n.id===id);
    const neighbors=currentEdges.filter(e=>e.source===id||e.target===id).map(e=>{
      const otherId=e.source===id?e.target:e.source,other=currentNodes.find(n=>n.id===otherId);
      return {label:other?.label??otherId,kind:other?.kind??'',relation:e.label||'linked to'};
    });
    if(!$(infoId))return;
    $(infoId).hidden=false;
    const openLabel=onOpen?onOpen(node):null;
    const openButton=openLabel?`<button data-network-open>${esc(openLabel)}</button>`:'';
    $(infoId).innerHTML=`<strong>${esc(node?.label??id)}</strong><span class="pill">${esc(node?.kind??'')}</span>${node?.detail?`<p>${esc(node.detail)}</p>`:''}${openButton}<label>Direct connections (${neighbors.length})</label>${neighbors.length?`<ul>${neighbors.map(n=>`<li>${esc(n.relation)} → <strong>${esc(n.label)}</strong> <small>${esc(n.kind)}</small></li>`).join('')}</ul>`:'<p>No connections indexed; this node is an isolated island.</p>'}`;
    if(onOpen)$(infoId).querySelector('[data-network-open]')?.addEventListener('click',()=>onOpen(node,true));
  }
  function render(nodes,edges){
    if(nodes.length>220){
      const degree=new Map(nodes.map(n=>[n.id,0]));
      edges.forEach(e=>{if(degree.has(e.source))degree.set(e.source,degree.get(e.source)+1);if(degree.has(e.target))degree.set(e.target,degree.get(e.target)+1);});
      nodes=[...nodes].sort((a,b)=>(degree.get(b.id)||0)-(degree.get(a.id)||0)).slice(0,220);
      const keep=new Set(nodes.map(n=>n.id));
      edges=edges.filter(e=>keep.has(e.source)&&keep.has(e.target));
      toast('Showing the 220 most-connected nodes for this view. Narrow the search or scope to see the rest.');
    }
    currentNodes=nodes;currentEdges=edges;
    if($(emptyId))$(emptyId).hidden=!!nodes.length;
    if(!nodes.length){svg.innerHTML='';if($(infoId))$(infoId).hidden=true;return;}
    islandOf=computeIslands(nodes,edges);
    const width=Math.max(720,Math.min(1500,Math.sqrt(nodes.length)*200)),height=Math.max(340,Math.min(1000,Math.sqrt(nodes.length)*150));
    const pos=forceLayout(nodes,edges,width,height);
    original={x:0,y:0,w:width,h:height};view={...original};applyView();
    const edgeMarkup=edges.filter(e=>pos.has(e.source)&&pos.has(e.target)).map(e=>{const a=pos.get(e.source),b=pos.get(e.target);return `<line class="mini-edge" data-source="${esc(e.source)}" data-target="${esc(e.target)}" x1="${a.x.toFixed(1)}" y1="${a.y.toFixed(1)}" x2="${b.x.toFixed(1)}" y2="${b.y.toFixed(1)}"><title>${esc(e.label||'')}</title></line>`;}).join('');
    // A transparent rect spanning the dot and its label keeps the click target usable without overlapping close neighbors.
    const nodeMarkup=nodes.map(n=>{const p=pos.get(n.id),color=networkColor(n.kind);return `<g class="mini-node" tabindex="0" role="button" data-id="${esc(n.id)}" data-kind="${esc(n.kind)}" transform="translate(${p.x.toFixed(1)},${p.y.toFixed(1)})"><rect x="-13" y="-12" width="66" height="24" fill="transparent" pointer-events="all"></rect><circle r="9" fill="${color}" pointer-events="none"></circle><text x="13" y="4" pointer-events="none">${esc(shortLabel(n.label))}</text><title>${esc(n.label)}${n.detail?' · '+esc(n.detail):''}</title></g>`;}).join('');
    svg.innerHTML=edgeMarkup+nodeMarkup;
    svg.querySelectorAll('.mini-node').forEach(el=>{
      el.addEventListener('click',ev=>{ev.stopPropagation();select(el.dataset.id);});
      el.addEventListener('keydown',ev=>{if(ev.key==='Enter'||ev.key===' '){ev.preventDefault();select(el.dataset.id);}});
    });
    if($(infoId))$(infoId).hidden=true;
  }
  return {render};
}
function usageNetworkData(rows){
  const nodes=new Map(),edges=[];
  const addNode=(id,label,kind,detail)=>{if(!nodes.has(id))nodes.set(id,{id,label,kind,detail});};
  (rows||[]).forEach(r=>{
    const fieldId='field:'+r.id;
    addNode(fieldId,r.name,'field',r.formula?'Derived value':'Direct extraction / source reference');
    if(r.path){const tagId='tag:'+r.path;addNode(tagId,r.path,'tag',r.owner?'Defined by '+r.owner:'');edges.push({source:tagId,target:fieldId,label:'maps to'});}
    (r.storage||[]).forEach(b=>{const storeId='storage:'+b.table+'.'+b.column;addNode(storeId,b.table+'.'+b.column,'storage','Declared database column');edges.push({source:fieldId,target:storeId,label:'stored at'});});
    (r.computations||[]).forEach(a=>{const algoId='algo:'+a.id;addNode(algoId,a.label,'algorithm',a.confidence);edges.push({source:fieldId,target:algoId,label:(a.matched_via&&a.matched_via.length)?a.matched_via.join('/'):a.confidence});});
  });
  return {nodes:[...nodes.values()],edges};
}
const usageNetwork=createNetworkView('usage-graph','usage-network-info','usage-network-empty',(node,open)=>{
  if(node?.kind!=='algorithm')return null;
  if(open)task(null,async()=>{state.algorithmKey=node.id.slice('algo:'.length);if(!state.algorithms.length)await loadAlgorithms();activateTab('algorithms');await loadAlgorithm(state.algorithmKey);});
  return 'Open in Algorithm explorer →';
});
function renderUsageView(){
  const rows=state.usageRows||[];
  if(usageView==='network'){$('usage-content').innerHTML='';$('usage-network').hidden=false;const {nodes,edges}=usageNetworkData(rows);usageNetwork.render(nodes,edges);return;}
  $('usage-network').hidden=true;$('usage-content').innerHTML=usageTable(rows);
}
document.querySelectorAll('[data-usage-view]').forEach(b=>b.onclick=()=>{usageView=b.dataset.usageView;document.querySelectorAll('[data-usage-view]').forEach(x=>x.classList.toggle('active',x===b));renderUsageView();});
function algorithmNetworkData(a,query){
  const nodes=new Map(),edges=[];
  const addNode=(id,label,kind,detail)=>{if(!nodes.has(id))nodes.set(id,{id,label,kind,detail});};
  const rootId='algo:root';addNode(rootId,a.label,'algorithm','Selected computation family');
  (a.direct_tags||[]).filter(t=>[t.keyword,t.tag].join(' ').toLowerCase().includes(query)).forEach(t=>{
    const tagId='tag:'+(t.tag||t.keyword);addNode(tagId,t.tag?`(${t.tag.slice(0,4)},${t.tag.slice(4)}) ${t.keyword}`:t.keyword,'tag',t.roles.join(', '));edges.push({source:tagId,target:rootId,label:'direct reference'});
  });
  (a.mappings||[]).filter(m=>[m.name,m.path,m.formula,m.owner].join(' ').toLowerCase().includes(query)).forEach(m=>{
    const fieldId='field:'+m.name+':'+(m.translator_id??'');addNode(fieldId,m.name,'field',m.confidence);edges.push({source:fieldId,target:rootId,label:m.confidence});
    if(m.path){const tagId='tag:'+m.path;addNode(tagId,m.path,'tag','Owner '+m.owner);edges.push({source:tagId,target:fieldId,label:'maps to'});}
  });
  return {nodes:[...nodes.values()],edges};
}
const algorithmNetwork=createNetworkView('algorithm-graph','algorithm-network-info','algorithm-network-empty');
document.querySelectorAll('[data-algorithm-view]').forEach(b=>b.onclick=()=>{algorithmView=b.dataset.algorithmView;document.querySelectorAll('[data-algorithm-view]').forEach(x=>x.classList.toggle('active',x===b));renderAlgorithm();});
document.querySelectorAll('[data-ranking-view]').forEach(b=>b.onclick=()=>{rankingView=b.dataset.rankingView;document.querySelectorAll('[data-ranking-view]').forEach(x=>x.classList.toggle('active',x===b));renderRanking();});

function usageTable(rows){return table(['Tag / source path','Extracted field / step','Model destination / level','Computation or service',...($('audience').value==='developer'?['Code and rule evidence']:[])],rows.map(r=>`<tr><td><code>${esc(r.path||'Derived from other fields')}</code></td><td><strong>${esc(r.name)}</strong><br><small>${esc(r.owner)} · ${r.formula?'Derived value':'Extraction / source reference'}</small><div class="dev-only cell-formula">${esc(r.formula||'')}</div></td><td>${r.targets.length?r.targets.map(esc).join('<br>'):'Destination not indexed'}${r.storage?.length?'<br><strong>Declared columns</strong><br>'+r.storage.map(b=>esc(b.table+'.'+b.column)).join('<br>'):''}<br><small>${esc(r.storage_status)}</small></td><td>${r.computations.length?r.computations.map(a=>`<button data-usage-alg="${esc(a.id)}">${esc(a.label)} ↗</button><small class="usage-confidence">${esc(a.confidence)}${a.roles?' · '+esc(a.roles.join(', ')):''}${a.matched_via?.length?' · matched: '+esc(a.matched_via.join(', ')):''}</small>`).join(''):'Downstream use not yet established'}</td>${$('audience').value==='developer'?`<td>${evidenceButtons(r.evidence.slice(0,4))}${r.evidence.length>4?`<details><summary>${r.evidence.length-4} more source references</summary>${evidenceButtons(r.evidence.slice(4))}</details>`:''}</td>`:''}</tr>`));}
async function loadUsage(){const request=++usageRequest;const scope=$('usage-scope').value==='selected'&&state.current?'&translator_id='+state.current.ID:'';const data=await api('/api/tag-usage?q='+encodeURIComponent($('usage-search').value)+scope+'&offset='+usagePage*60);if(request!==usageRequest)return;state.usageRows=data.rows;renderUsageView();paginate('usage-pages',data.total,usagePage,p=>{usagePage=p;task(null,loadUsage);});}
$('usage-search').oninput=()=>{usagePage=0;usageRequest++;clearTimeout(usageTimer);usageTimer=setTimeout(()=>task(null,loadUsage),250);};
$('usage-scope').onchange=()=>{usagePage=0;task(null,loadUsage);};
document.addEventListener('click',e=>{const b=e.target.closest('[data-usage-alg]');if(b)task(b,async()=>{state.algorithmKey=b.dataset.usageAlg;if(!state.algorithms.length)await loadAlgorithms();activateTab('algorithms');await loadAlgorithm(b.dataset.usageAlg);});});
async function loadRanking(){const data=await api('/api/tag-ranking');rankingRows=data.rows;$('ranking-basis').textContent=data.basis;renderRanking();}
function jumpToTagUsage(tag){$('usage-search').value=tag;$('usage-scope').value='all';usagePage=0;activateTab('usage');}
function renderRankingChart(rows){
  const max=Math.max(1,...rows.map(r=>r.definitions));
  $('ranking-chart').innerHTML=rows.slice(rankingPage*60,rankingPage*60+60).map(r=>`<div class="bar-row"><button class="bar-label" data-rank-tag="${esc(r.tag)}">${esc(r.tag)}</button><div class="bar-track"><div class="bar-fill" style="width:${(r.definitions/max*100).toFixed(1)}%"></div><span class="bar-value">${r.definitions}</span></div><div class="bar-tags">${r.computations.slice(0,4).map(c=>`<span class="pill gray">${esc(c)}</span>`).join('')}${r.computations.length>4?`<span class="pill gray">+${r.computations.length-4}</span>`:''}</div></div>`).join('')||'<div class="empty">No matching records.</div>';
  $('ranking-chart').querySelectorAll('[data-rank-tag]').forEach(b=>b.onclick=()=>jumpToTagUsage(b.dataset.rankTag));
}
function renderRanking(){
  const q=$('ranking-search').value.toLowerCase();const rows=rankingRows.filter(r=>[r.tag,...r.computations].join(' ').toLowerCase().includes(q));
  if(rankingView==='chart'){$('ranking-content').hidden=true;$('ranking-chart').hidden=false;renderRankingChart(rows);paginate('ranking-pages',rows.length,rankingPage,p=>{rankingPage=p;renderRanking();});return;}
  $('ranking-content').hidden=false;$('ranking-chart').hidden=true;
  $('ranking-content').innerHTML=table(['Tag / SR path','Dictionary definitions ↑','Computation / service associations'],rows.slice(rankingPage*60,rankingPage*60+60).map(r=>`<tr><td><button data-rank-tag="${esc(r.tag)}">${esc(r.tag)} ↗</button></td><td>${r.definitions}</td><td>${esc(r.computations.join(', ')||'Not established')}</td></tr>`));
  paginate('ranking-pages',rows.length,rankingPage,p=>{rankingPage=p;renderRanking();});
  $('ranking-content').querySelectorAll('[data-rank-tag]').forEach(b=>b.onclick=()=>jumpToTagUsage(b.dataset.rankTag));
}
$('ranking-search').oninput=()=>{rankingPage=0;renderRanking();};
function renderCustomerAlgorithm(a){const q=$('algorithm-tag-search').value.toLowerCase();const direct=a.direct_tags.filter(t=>[t.tag,t.keyword].join(' ').toLowerCase().includes(q));const mappings=a.mappings.filter(m=>[m.name,m.path].join(' ').toLowerCase().includes(q));$('algorithm-detail').innerHTML=`<h3>${esc(a.label)}</h3><p>${esc(a.curated?.description||'Indexed data dependencies for this computation or service.')}</p><div class="notice">These are source dependencies. Execution for the selected study is unconfirmed unless recorded results establish it. Candidate field matches still need review.</div>${a.curated?`<h4>What it produces</h4><p>${esc(a.curated.outputs.join(' · '))}</p><h4>When it applies</h4><p>${esc(a.curated.conditions.join(' · '))}</p>`:''}<h4>Direct tag references</h4>${table(['Tag','Attribute','How referenced'],direct.map(t=>`<tr><td>${esc(t.tag)}</td><td>${esc(t.keyword)}</td><td>${esc(t.roles.join(', '))}</td></tr>`))}<h4>Inputs and model destinations · ${mappings.length}</h4>${table(['Input tag / path','Field','Model destination','Relationship'],mappings.slice(state.algorithmPage*60,state.algorithmPage*60+60).map(m=>`<tr><td>${esc(m.path||'Derived')}</td><td>${esc(m.name)}</td><td>${esc(m.target_mapping?.targets.join(', ')||'Not indexed')}</td><td>${esc(m.confidence)}</td></tr>`))}<div id="algorithm-pages" class="pagination"></div>`;paginate('algorithm-pages',mappings.length,state.algorithmPage,p=>{state.algorithmPage=p;renderAlgorithm();});}
function renderToolAudit(calls){
  if(!calls.length)return '';
  const entries=calls.map(c=>{
    let content='<p>Source excerpt available in Dev only view.</p>';
    if($('audience').value==='developer')content=`<pre>${esc(JSON.stringify(c.result,null,2))}</pre>`;
    else if(c.tool!=='source_evidence')content=`<p>Retrieved ${esc(c.tool.replaceAll('_',' '))} evidence. Full records are available in Dev only view and the corresponding feature tab.</p>`;
    return `<details><summary>[tool:${c.number}] ${esc(c.tool)} · ${c.error?'Could not complete':'Retrieved'}</summary>${content}</details>`;
  });
  return `<h4>Retrieved evidence · ${calls.length} tool calls</h4>${entries.join('')}`;
}
async function loadMcp(){const data=await api('/api/mcp/config');$('mcp-content').innerHTML=`<label>Streamable HTTP endpoint<input readonly value="${esc(location.origin+data.endpoint)}"></label><label>Authorization token (changes on restart)<input type="password" readonly id="mcp-token" value="${esc(data.token)}"></label><button id="copy-mcp">Copy client configuration</button><p class="small">Protocol compatibility: ${esc(data.protocol)}. Keep the bearer token in your MCP client configuration.</p>${table(['Tool','Purpose'],data.tools.map(t=>`<tr><td>${esc(t.name)}</td><td>${esc(t.description)}</td></tr>`))}`;$('copy-mcp').onclick=()=>task($('copy-mcp'),async()=>{await navigator.clipboard.writeText(JSON.stringify({mcpServers:{dwtrace:{type:'http',url:location.origin+data.endpoint,headers:{Authorization:'Bearer '+data.token}}}},null,2));toast('MCP configuration copied. Client configuration formats may differ.');});}
const prepared=[
 ['Tag inventory','Which tags are consumed by the selected translator, and where are they mapped?'],
 ['Computation inputs','List the computation families and explain their input tags, model destinations and coverage gaps.'],
 ['Study results','For the selected study, which calculation results and processing states are stored? Distinguish stored results from inferred execution.'],
 ['Storage lookup','For the selected study, locate the database tables and fields that store its computation results. Use schema discovery and exact study filters.'],
 ['ObjectiveIQ / noise','Explain ObjectiveIQ noise inputs and outputs using source evidence, and identify what remains unverified.'],
 ['GST & media','What do GST and GE Media do in the study flow? Show their source dependencies and storage evidence where available.'],
 ['Pixel spacing','Where is Pixel Spacing consumed, and which calculations depend on it?'],
 ['Missing results','For the selected study, summarize stored processing states and missing results without assuming a failure.']
];
$('prepared-questions').innerHTML=prepared.map(([title,q])=>`<button data-prepared="${esc(q)}">${esc(title)}</button>`).join('');
$('prepared-questions').querySelectorAll('button').forEach(b=>b.onclick=()=>{$('question').value=b.dataset.prepared;$('question').focus();});
$('audience').onchange=()=>{syncProfileMenu();document.body.dataset.audience=$('audience').value;try{localStorage.setItem('dwtrace-audience',$('audience').value);}catch{}$('assistant-answer').innerHTML='';$('modal').close();renderMappings();renderAlgorithm();if(state.inspectedNode)inspectNode(state.inspectedNode);if(!$('panel-usage').hidden)task(null,loadUsage);};
try{const saved=localStorage.getItem('dwtrace-audience');if(['customer','developer'].includes(saved))$('audience').value=saved;}catch{}
document.body.dataset.audience=$('audience').value;
function syncProfileMenu(){
  const current=$('audience').value,label=current==='developer'?'Dev only':'Customer';
  $('profile-button').title=label+' profile';
  $('profile-button').setAttribute('aria-label','Switch profile. Current profile: '+label);
  document.querySelectorAll('[data-profile]').forEach(button=>button.setAttribute('aria-checked',String(button.dataset.profile===current)));
}
function closeProfileMenu(restoreFocus=false){$('profile-menu').hidden=true;$('profile-button').setAttribute('aria-expanded','false');if(restoreFocus)$('profile-button').focus();}
$('profile-button').onclick=()=>{
  if(!$('profile-menu').hidden){closeProfileMenu();return;}
  $('profile-menu').hidden=false;$('profile-button').setAttribute('aria-expanded','true');
  $('profile-menu').querySelector('[aria-checked="true"]').focus();
};
document.querySelectorAll('[data-profile]').forEach(button=>button.onclick=()=>{
  $('audience').value=button.dataset.profile;$('audience').dispatchEvent(new Event('change'));closeProfileMenu(true);
});
$('profile-menu').onkeydown=event=>{
  const choices=[...$('profile-menu').querySelectorAll('[data-profile]')];
  if(['ArrowDown','ArrowUp','Home','End'].includes(event.key)){
    event.preventDefault();const index=choices.indexOf(document.activeElement);
    const next=event.key==='Home'?0:event.key==='End'?choices.length-1:(index+(event.key==='ArrowDown'?1:-1)+choices.length)%choices.length;
    choices[next].focus();
  }
};
document.addEventListener('keydown',event=>{if(event.key==='Escape'&&!$('profile-menu').hidden){event.preventDefault();closeProfileMenu(true);}});
document.addEventListener('click',event=>{if(!$('profile-switcher').contains(event.target))closeProfileMenu();});
$('profile-switcher').addEventListener('focusout',event=>{if(!$('profile-switcher').contains(event.relatedTarget))closeProfileMenu();});
syncProfileMenu();

document.querySelectorAll('[data-demo-open]').forEach(button=>button.onclick=()=>activateTab(button.dataset.demoOpen));
if(location.hash==='#demo')activateTab('demo');

// Investigation surface built from the screenshot's layout and live evidence contracts.
const investigationIcons={
  network:'<path d="M12 3v6M5 13h14M5 13v5M19 13v5"/><rect x="9" y="2" width="6" height="6" rx="1"/><rect x="2" y="18" width="6" height="4" rx="1"/><rect x="16" y="18" width="6" height="4" rx="1"/>',
  flow:'<rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/><path d="M6 10v7h8"/>',
  server:'<rect x="3" y="3" width="18" height="7" rx="2"/><rect x="3" y="14" width="18" height="7" rx="2"/><path d="M6 6h1M6 17h1M11 6h7M11 17h7"/>',
  database:'<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 4 16 4 16 0V5M4 12c0 4 16 4 16 0"/>',
  braces:'<path d="M8 3H6v7l-3 2 3 2v7h2M16 3h2v7l3 2-3 2v7h-2"/>',
  zap:'<path d="m13 2-9 12h7l-1 8 10-13h-8z"/>',
  tags:'<path d="M3 4v7l10 10 8-8L11 3H4z"/><circle cx="7" cy="7" r="1"/>',
  boxes:'<path d="m12 2 5 3-5 3-5-3zM7 5v6l5 3 5-3V5M6 11l5 3-5 3-5-3zM1 14v6l5 3 5-3v-6M18 11l5 3-5 3-5-3zM13 14v6l5 3 5-3v-6"/>',
  evidence:'<path d="M6 3h9l4 4v8M15 3v5h4M6 3v18h6"/><circle cx="16" cy="16" r="4"/><path d="m19 19 3 3"/>',
  shield:'<path d="m12 2 8 4v6c0 5-8 10-8 10S4 17 4 12V6zM8 12l3 3 5-6"/>',
  layers:'<path d="m12 2 10 6-10 6L2 8zM2 13l10 6 10-6M2 18l10 5 10-5"/>',
  warning:'<path d="m12 3 10 18H2zM12 9v5M12 17h.01"/>',
};
function uiIcon(key){return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${investigationIcons[key]||investigationIcons.network}</svg>`;}
const navSymbols={OV:'network',ST:'flow',IN:'server',TR:'braces',DB:'database',TG:'tags',AL:'zap',WK:'boxes',EV:'evidence',MS:'flow',MD:'database',CF:'braces',AI:'zap'};
document.querySelectorAll('.nav-item').forEach(b=>{const icon=b.querySelector('.nav-icon');if(icon)icon.innerHTML=uiIcon(navSymbols[icon.textContent.trim()]);b.title=b.textContent.trim();});
state.investigationMode='system';state.selectedStage='translate';
function setInvestigationMode(mode){
  state.investigationMode=mode;
  document.querySelectorAll('[data-mode]').forEach(b=>b.classList.toggle('active',b.dataset.mode===mode));
  activateTab('overview-db');renderInvestigation();
  if(mode==='runtime'&&!state.snapshot)$('recent-button').click();
}
function metric(label,value,sub,tone,icon,evidence){return `<article class="kpi-card"><div class="kpi-top"><span class="kpi-icon ${tone}">${uiIcon(icon)}</span><span class="evidence-badge ${evidence}">${evidence==='verified'?'Verified database':evidence==='configured'?'Configured':'Unknown'}</span></div><strong>${esc(value)}</strong><span>${esc(label)}</span><small>${esc(sub)}</small></article>`;}
function renderInvestigation(){
  const dashboard=state.dashboard;if(!dashboard)return;
  const runtime=state.investigationMode==='runtime',d=runtime?state.snapshot:null;
  const storedGroups=d?Object.entries(d.results).filter(([,rows])=>rows.length):[];
  const studies=dashboard.modality.rows.reduce((sum,r)=>sum+Number(r.STUDY_COUNT||0),0);
  $('overview-stats').innerHTML=d?[
    metric('Retained DICOM messages',d.messages.length,d.truncated?'Snapshot limit reached':d.series.length+' recorded series','blue','layers','verified'),
    metric('Discarded objects','Unknown','No complete intake / discard event log','red','shield','unknown'),
    metric('Configured fields',state.mappings.length,'Recorded translator scope. Actual consumption unknown.','violet','tags','configured'),
    metric('Stored result groups',storedGroups.length,'Stored rows do not prove successful execution','teal','zap','verified'),
    metric('Runtime evidence gaps','Unknown','Exact tag consumption and worklist events unavailable','amber','warning','unknown')
  ].join(''):[
    metric('Studies in report scope',dashboard.modality.rows.length?studies.toLocaleString():'Unknown',dashboard.modality.rows.length+' modality groups returned','blue','layers',dashboard.modality.rows.length?'verified':'unknown'),
    metric('Ingestion decisions','Unknown','Accepted, discarded and duplicate events unavailable','red','shield','unknown'),
    metric('Indexed mapping links',dashboard.usage.total.toLocaleString(),dashboard.health.dictionary_paths.toLocaleString()+' dictionary paths','violet','tags','configured'),
    metric('Computation families',dashboard.algorithms.length,'Source inventory. Execution counts unknown.','teal','zap','configured'),
    metric('Runtime trace coverage','Unknown','Current evidence combines source and stored records','amber','warning','unknown')
  ].join('');
  const title=d?'Recorded study journey':runtime?'Study journey · select a study':'Configured system lineage';
  $('journey-title').textContent=title;
  $('journey-evidence').className='evidence-badge '+(d?'verified':'configured');$('journey-evidence').textContent=d?'Persisted study evidence':'Configured mapping';
  const descriptions={ingest:d?d.messages.length+' retained messages':'Received-object coverage unknown',validate:'Acceptance / discard unconfirmed',store:state.tags&&d?state.tags.tags.length+' inspected attributes':'Retained message inspection',translate:d?d.primary_translator_code||d.study.TRANSLATOR_CODE||'No translator recorded':'Translator rules and model fields',compute:d?storedGroups.length+' stored result groups':dashboard.algorithms.length+' indexed families',consume:'Worklist execution unconfirmed'};
  const symbols={ingest:'server',validate:'shield',store:'database',translate:'braces',compute:'zap',consume:'boxes'};
  document.querySelectorAll('[data-stage]').forEach(button=>{const key=button.dataset.stage;button.classList.toggle('active',key===state.selectedStage);button.querySelector('.step-icon').innerHTML=uiIcon(symbols[key]);button.querySelector('small').textContent=descriptions[key];const status=button.querySelector('.step-state');const verified=d&&['ingest','translate','compute'].includes(key);const configured=['translate','compute'].includes(key);status.className='step-state '+(verified?'verified':configured?'configured':'unknown');status.textContent=verified?'Verified in database':configured?'Configured / source dependency':'Unknown runtime evidence';});
  renderStageDetail();renderAlgorithmRail();window.dwInvestigation?.paintHome();
}
function renderStageDetail(){
  const runtime=state.investigationMode==='runtime',d=runtime?state.snapshot:null;
  const details={
    ingest:['Ingestion','Retained message records establish what is still available. A complete list of originally received or discarded objects requires intake events.',d?`${d.messages.length} messages are retained in this study snapshot. Inspect message type, inserted time and recorded processing stage.`:'Select a study to inspect retained message records.','ingestion'],
    validate:['Validation and filtering','Inspect available message states and source filtering evidence. Accept/discard totals and reasons remain unconfirmed without explicit events.',d?'Processing stages and return codes are available in the study records. Their meaning must come from documented source semantics.':'This view does not infer a successful validation from a retained payload.','ingestion'],
    store:['DICOM storage','Inspect the stored DICOM message, its attributes, sequence paths and values. Extraction rules describe configured usage.',state.tags&&d?`${state.tags.tags.length} attributes are currently inspected. Removed input attributes cannot be recovered from this payload.`:'Choose a retained study message in Stored data and select Inspect tags.','tags'],
    translate:['Translator selection and extraction','Study mode follows the translator codes recorded on the actual study and its messages.',d?'Recorded translators: '+(d.translator_codes.join(', ')||'None recorded'):'System mode explores dictionary definitions. A selection-rule replay and rejected candidates require additional evidence.','mappings'],
    compute:['Computation inputs and results','Algorithm explorer lists direct tags, derived field candidates, prerequisites and code evidence.',d?'Available result groups: '+(Object.entries(d.results).filter(([,rows])=>rows.length).map(([name])=>name.replaceAll('_',' ')).join(', ')||'No rows found'):'Source dependencies show expected inputs. Exact runtime values and skip reasons need recorded execution events.','algorithms'],
    consume:['Worklists and downstream tools','Source inventories cover GST, ObjectiveIQ and GE Media integration. Worklist-population events need service-specific evidence.','No confirmed worklist-consumption event is supplied by the current snapshot.','worklists']
  };
  const item=details[state.selectedStage];if(!item)return;
  $('journey-detail').innerHTML=`<div class="detail-heading"><h4>${esc(item[0])}</h4><span class="evidence-badge ${d?'verified':'configured'}">${d?'Study records + source context':'Source context'}</span></div><p>${esc(item[1])}</p><p>${esc(item[2])}</p><button id="open-stage-evidence">Open ${esc(item[0].toLowerCase())} evidence →</button>`;
  $('open-stage-evidence').onclick=()=>activateTab(item[3]);
}
document.querySelectorAll('[data-stage]').forEach(button=>button.onclick=()=>{state.selectedStage=button.dataset.stage;renderInvestigation();});
let contextRequest=0;
async function loadContextStudies(){
  if(window.dwInvestigation)return;
  const request=++contextRequest,epoch=state.dbGeneration;
  try{const rows=await api('/api/studies');if(request!==contextRequest||epoch!==state.dbGeneration)return;
    $('overview-study-list').innerHTML=rows.slice(0,4).map(s=>`<button class="rail-study ${state.snapshot?.study.ID===s.ID?'active':''}" data-rail-study="${s.ID}"><strong>Study ${s.ID} · ${esc(s.MODALITY)}</strong><small>${esc(s.STUDY_ID||'No DICOM Study ID')}<br>${esc(s.TRANSLATOR_CODE||'No translator recorded')}</small><span class="evidence-badge verified">Database record</span></button>`).join('')||'<p class="small">No recent study rows found.</p>';
    $('overview-study-list').querySelectorAll('[data-rail-study]').forEach(b=>b.onclick=()=>task(b,async()=>{await loadStudy(Number(b.dataset.railStudy));state.investigationMode='runtime';document.querySelectorAll('[data-mode]').forEach(x=>x.classList.toggle('active',x.dataset.mode==='runtime'));renderInvestigation();task(null,loadContextStudies);}));
  }catch(error){if(request===contextRequest)$('overview-study-list').innerHTML=`<p class="small">${esc(error.message)}</p><button id="rail-connect">Configure database</button>`;if($('rail-connect'))$('rail-connect').onclick=()=>$('database-settings').click();}
}
let railKey=null,railData=null,railRequest=0;
async function renderAlgorithmRail(){
  if(!state.dashboard)return;
  const key=state.algorithmKey||state.dashboard.algorithms.find(a=>a.id==='water')?.id||state.dashboard.algorithms[0]?.id;
  if(!key){$('rail-algorithm-content').innerHTML='<p>No indexed algorithm family is available.</p>';return;}
  if(key!==railKey){const request=++railRequest;railKey=key;railData=null;try{const data=await api('/api/algorithm-catalog/'+encodeURIComponent(key));if(request!==railRequest)return;railData=data;}catch(error){$('rail-algorithm-content').innerHTML=`<p>${esc(error.message)}</p>`;return;}}
  if(!railData)return;
  const a=railData,curated=a.curated;
  $('rail-algorithm-content').innerHTML=`<div class="rail-algorithm-head"><small>Calculation lineage · source scope</small><strong>${esc(a.label)}</strong><span class="evidence-badge configured">Execution unconfirmed</span></div><div class="rail-inputs">${(curated?.inputs||a.inputs.slice(0,5).map(i=>i.name)).slice(0,5).map(name=>`<div class="rail-input"><strong>${esc(name)}</strong><p>${esc(curated?'Curated input. Open the algorithm for linked tags and source evidence.':'Candidate field reference. Receiver type needs review.')}</p><span class="evidence-badge ${curated?'source':'inferred'}">${curated?'Source dependency':'Inferred candidate'}</span></div>`).join('')}</div><button id="rail-open-algorithm" class="rail-action">Explore all inputs and formulas</button>`;
  $('rail-open-algorithm').onclick=()=>task($('rail-open-algorithm'),async()=>{if(!state.algorithms.length)await loadAlgorithms();activateTab('algorithms');await loadAlgorithm(key);});
}
$('rail-compare').onclick=()=>$('recent-button').click();
$('rail-algorithm-toggle').onclick=()=>{const content=$('rail-algorithm-content'),open=content.hidden;content.hidden=!open;$('rail-algorithm-toggle').setAttribute('aria-expanded',String(open));};
$('refresh-workspace').onclick=()=>task($('refresh-workspace'),async()=>{checkDatabaseStatus();if(state.snapshot)await loadStudy(state.snapshot.study.ID);await loadOverview();});
function renderInvestigationScreens(){
  const d=state.snapshot;
  $('ingestion-screen').innerHTML=`<div class="screen-intro"><h3>Ingestion investigation</h3><p>Retained messages, processing states and the limits of available intake evidence.</p></div><span class="evidence-badge ${d?'verified':'unknown'}">${d?'Verified database snapshot':'Select a study'}</span>${d?`<div class="screen-states"><div class="screen-state"><strong>${d.messages.length}</strong><small>Retained messages</small></div><div class="screen-state"><strong>Unknown</strong><small>Originally discarded objects</small></div></div>${simpleTable(d.messages)}`:'<p class="notice">Select a study to inspect messages. Source filtering evidence can explain configured decisions, while historical discard events remain unconfirmed.</p>'}<div class="section-title">Filtering source evidence</div>${evidenceButtons(['filter','dicom-parser','sr-parser'])}`;
  const families=state.dashboard?.algorithms.filter(a=>['gst','ge-media','objective-iq'].includes(a.id))||[];
  $('worklists-screen').innerHTML=`<div class="screen-intro"><h3>Worklists and downstream tools</h3><p>Inspect service dependencies and identify the evidence still needed for per-study consumption.</p></div><div class="notice">The current database snapshot does not establish which worklist consumed a result. External service events and correlation IDs are needed.</div>${table(['Service area','Indexed source files','Evidence','Explore'],families.map(a=>`<tr><td>${esc(a.label)}</td><td>${a.files}</td><td><span class="evidence-badge source">Source inventory</span></td><td><button data-service-alg="${esc(a.id)}">Open dependencies</button></td></tr>`))}`;
  $('worklists-screen').querySelectorAll('[data-service-alg]').forEach(b=>b.onclick=()=>task(b,async()=>{if(!state.algorithms.length)await loadAlgorithms();activateTab('algorithms');await loadAlgorithm(b.dataset.serviceAlg);}));
  $('evidence-screen').innerHTML=`<div class="screen-intro"><h3>Evidence explorer</h3><p>Each relationship carries a source and a statement of what it can establish.</p></div>${table(['Evidence level','Meaning'],[['Observed runtime','A captured step or input-consumption event. Not collected by the current snapshot.'],['Verified database','A retained row or payload from the connected database.'],['Configured mapping','A dictionary or model binding that defines expected behavior.'],['Source dependency','A direct or curated reference in indexed source.'],['Inferred candidate','A property-name match whose receiver or transitive flow needs review.'],['Unknown','The available evidence does not establish the relationship.']].map(([level,meaning])=>`<tr><td>${esc(level)}</td><td>${esc(meaning)}</td></tr>`))}<div class="section-title">Selected translator</div><p>${esc(state.current?.CODE||'No source translator selected')}</p>${evidenceButtons(['inheritance','filter','water','duke','skin'])}<p class="small">Switch to Dev only using the profile icon to expand code excerpts.</p>`;
}
const loadStudyBase=loadStudy;
loadStudy=async function(id){await loadStudyBase(id);renderInvestigation();renderInvestigationScreens();};
const clearStudyBase=clearStudy;
clearStudy=function(){clearStudyBase();renderInvestigation();renderInvestigationScreens();};
const loadAlgorithmBase=loadAlgorithm;
loadAlgorithm=async function(key){await loadAlgorithmBase(key);if(state.dashboard)renderAlgorithmRail();window.dwInvestigation?.sourceContext('algorithms');};

import {installEnhancements} from './enhancements.js';
installEnhancements({api,task,modal,toast,esc,table,state,$,activateTab,uiIcon,loadAlgorithm,loadAlgorithms});
init();

function runtimeCell(r){if(!r)return '—';if(r.label==='Observed at runtime')return `<span class="pill">${esc(r.label)}</span><br><small>${r.reads} read${r.reads===1?'':'s'} · ${r.found} found · ${r.empty} empty<br>${esc(r.elements.join(', '))}</small>`;return `<span class="pill gray">${esc(r.label)}</span><br><small>${esc(r.detail)}</small>`;}
function runtimeSection(rt){if(!rt)return '';const head=`<div class="section-title">Runtime evidence · ${esc(rt.status)}</div><div class="notice">${rt.status==='Observed'?`${rt.events} runtime events for this study; ${rt.tags_observed} tags in the payloads were read. Reads are first resolutions per message and carry no values.`:esc(rt.reason)}</div>`;if(rt.status!=='Observed')return head;return head+(rt.attempted_not_in_payload.length?table(['Tag read at runtime but not in retained payloads','Elements','Translators','Reads','Found','Empty'],rt.attempted_not_in_payload.map(e=>`<tr><td><code>${esc(e.tag_path)}</code></td><td>${esc(e.elements.join(', '))}</td><td>${esc(e.translators.join(', '))}</td><td>${e.reads}</td><td>${e.found}</td><td>${e.empty}</td></tr>`)):'');}
function ingestionSection(g){if(!g)return '';return `<div class="section-title">Ingestion outcome (stored processing state)</div><div class="result-grid">${Object.entries(g.states).map(([k,v])=>`<div class="result-card"><strong>${v}</strong><small>${esc(k)}</small></div>`).join('')}</div><div class="notice">${g.limits.map(esc).join('<br>')}<br>${Object.entries(g.not_derivable).map(([k,v])=>esc(k)+': '+esc(v)).join('<br>')}</div>`;}
function ingestionEventsSection(g){if(!g)return '';const head=`<div class="section-title">Observed ingestion decisions · ${esc(g.status)}</div>`;if(g.status!=='Observed')return head+`<div class="notice">${esc(g.reason)}</div>`;return head+table(['Time','Component','Decision','Reason','Calling AET','Counts','Redelivery','Note'],g.events.map(e=>`<tr><td>${esc(e.ts)}</td><td>${esc(e.component)}</td><td><strong>${esc(e.decision)}</strong></td><td>${esc(e.reason)}</td><td>${esc(e.calling_aet)}</td><td>${esc(e.counts?Object.entries(e.counts).map(([k,v])=>k+': '+v).join(', '):'—')}</td><td>${esc(e.redelivery)}</td><td>${e.pre_commit?'<small>recorded before commit; a rollback can undo it</small>':''}</td></tr>`));}
function renderStudyTrace(t){
  const summary=Object.entries(t.summary).map(([k,v])=>`<div class="result-card"><strong>${v}</strong><small>${esc(k)}</small></div>`).join('');
  const rules=r=>r.map(x=>`<span class="branch-pill" title="${esc(x.owner)}${x.inherited?' (inherited)':''}">${esc(x.field)} · ${esc(x.role)}${x.via?' ← '+esc(x.via):''}</span>`).join(' ')||'—';
  $('tag-table').className='';
  $('tag-pages').innerHTML='';
  $('tag-table').innerHTML=`<div class="notice">${esc(t.evidence_level)}. Inspected ${t.messages_inspected} of ${t.messages_total} messages${t.truncated?' (limit reached)':''}.<br>${t.limitations.map(esc).join('<br>')}${t.notes.length?'<br>'+t.notes.map(esc).join('<br>'):''}</div>
  <div class="result-grid">${summary}</div>${ingestionSection(t.ingestion)}${ingestionEventsSection(t.runtime_ingestion)}${runtimeSection(t.runtime)}
  <div class="section-title">Messages</div>${table(['Message','Type','Ingestion outcome','Recorded translator','Selection (configured)','Directives that may add/redirect translators','Stage','Return code','Tags'],t.messages.map(m=>`<tr><td>#${m.id}</td><td>${esc(m.type)}</td><td><span class="pill ${m.ingestion?.state==='Confirmed accepted'?'':'gray'}">${esc(m.ingestion?.state)}</span><br><small>${esc(m.ingestion?.reason)}${m.ingestion?.detail?' · '+esc(m.ingestion.detail):''}</small></td><td>${esc(m.translator_code)}${m.translator_resolved?'':' <span class="pill gray">not in local source</span>'}</td><td><strong>${esc(m.selection?.status)}</strong><br><small>${esc(m.selection?.recorded_agreement||m.selection?.reason)}</small>${m.selection?.candidate_translators?.length?'<br>'+m.selection.candidate_translators.map(c=>`<span class="branch-pill">${esc(c)}</span>`).join(' '):''}</td><td>${(m.directives||[]).map(d=>`<span class="branch-pill" title="${esc(d.formula||d.path||'')}">${esc(d.directive)}</span>`).join(' ')||'—'}</td><td>${esc(m.stage)}</td><td>${esc(m.return_code)}</td><td>${m.error?esc(m.error):m.tags}</td></tr>`))}
  <div class="section-title">Tags in stored payloads → rules → computations → storage</div>${table(['Tag','Attribute','Sample value','Messages','Rules (field · role)','Computations','Declared storage','Log statements (source)','Runtime','Evidence'],t.tags.map(r=>`<tr><td><code>${esc(r.path)}</code></td><td>${esc(r.name)}</td><td>${esc(r.sample)}</td><td>${r.messages.length}</td><td>${rules(r.rules)}</td><td>${r.computations.map(c=>`<span class="branch-pill">${esc(c)}</span>`).join(' ')||'—'}</td><td>${esc(r.storage.join(', ')||'—')}</td><td>${(r.logs||[]).map(l=>`<small title="${esc(l.file)}:${l.line}">${esc(l.level)} · ${esc(l.class)}:${l.line} — ${esc(l.message)}</small>`).join('<br>')||'—'}</td><td>${runtimeCell(r.runtime)}</td><td>${esc(r.status)}</td></tr>`))}
  <div class="section-title">Configured rules whose tag/path was not found in the retained payloads (${t.expected_but_absent.length})</div>${table(['Field','Tag / path','Kind','Rule owner','Absent in messages'],t.expected_but_absent.map(e=>`<tr><td>${esc(e.field)}</td><td><code>${esc(e.path)}</code></td><td>${esc(e.kind)}</td><td>${esc(e.owner)}${e.inherited?' (inherited)':''}</td><td>${e.absent_in.map(i=>'#'+i).join(', ')}</td></tr>`))}`;
}
$('trace-study').onclick=()=>task($('trace-study'),async()=>{
  const id=state.snapshot?.study?.ID;if(!id)throw new Error('Select a study first.');
  const generation=++state.tagGeneration;
  $('tag-table').innerHTML='<div class="empty">Tracing retained messages…</div>';
  const t=await api('/api/studies/'+id+'/trace?reveal='+$('reveal-tags').checked);
  if(generation!==state.tagGeneration)return;
  renderStudyTrace(t);
});
