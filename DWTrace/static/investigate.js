// Investigate tab: findings, why-missing, tag impact, study compare, setup check, exports. Self-contained; talks to /api/investigate.
const root = document.getElementById('panel-investigate');
const $ = (s, r = root) => r.querySelector(s);
const esc = v => String(v ?? '—').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const state = { mode: 'study', ref: null, result: null, filter: 'all', search: '', showAll: false };
const FILTERS = [['all', 'All tags'], ['observed', 'Observed at runtime'], ['configured', 'Has a rule'], ['norule', 'No rule'], ['unknown', 'Runtime unknown']];
const SEVERITY = { attention: 'Attention', info: 'Note', ok: 'OK' };
const EVIDENCE_CLASS = { 'Observed at runtime': 'observed', 'No read event recorded': 'configured', Unknown: 'unknown' };

async function api(url) {
  const response = await fetch(url);
  let data;
  try { data = await response.json(); } catch { data = {}; }
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'The request could not be completed.');
  return data;
}
const chip = (text, cls = '') => `<span class="iv-chip ${cls}">${esc(text)}</span>`;
function table(headers, rows, empty = 'Nothing to show.') {
  return `<div class="table-wrap"><table><thead><tr>${headers.map(h => `<th>${esc(h)}</th>`).join('')}</tr></thead><tbody>${rows.join('') ||
    `<tr><td colspan="${headers.length}" class="empty">${esc(empty)}</td></tr>`}</tbody></table></div>`;
}
function busy(el, text = 'Working…') { el.innerHTML = `<div class="iv-note" role="status">${esc(text)}</div>`; }
function fail(el, error) { el.innerHTML = `<div class="iv-card attention" role="alert"><b>Could not complete that</b><br>${esc(error.message)}</div>`; }

// ---------------------------------------------------------------------------------------------- shell
root.innerHTML = `
  <div class="iv-head">
    <div><div class="eyebrow">GUIDED INVESTIGATION</div><h2>Find out what happened to a study</h2>
      <p>Start with what to look at first, ask why something is missing, compare two studies, check the reach of a tag, or check your setup.</p></div>
    <div class="iv-modes" role="group" aria-label="Investigation mode">
      <button type="button" data-mode="study" aria-pressed="true">Study</button>
      <button type="button" data-mode="impact" aria-pressed="false">Tag impact</button>
      <button type="button" data-mode="compare" aria-pressed="false">Compare</button>
      <button type="button" data-mode="setup" aria-pressed="false">Setup check</button>
    </div>
  </div>
  <div id="iv-body"></div>
  <details class="iv-legend"><summary>What the evidence labels mean</summary>
    <div class="iv-legend-grid">
      <div>${chip('Configured', 'configured')}<p>A rule or source code says it should be read.</p></div>
      <div>${chip('Stored', 'stored')}<p>The value or state is in a database row or payload.</p></div>
      <div>${chip('Observed at runtime', 'observed')}<p>The running code read it; recorded by the agent.</p></div>
      <div>${chip('Unknown', 'unknown')}<p>No evidence either way. Never shown as zero.</p></div>
    </div></details>`;
const body = $('#iv-body');
root.querySelectorAll('[data-mode]').forEach(b => b.onclick = () => setMode(b.dataset.mode));

function setMode(mode) {
  state.mode = mode;
  root.querySelectorAll('[data-mode]').forEach(b => b.setAttribute('aria-pressed', b.dataset.mode === mode));
  ({ study: renderStudyShell, impact: renderImpactShell, compare: renderCompareShell, setup: renderSetup })[mode]();
}

// ---------------------------------------------------------------------------------------------- study mode
function renderStudyShell() {
  body.innerHTML = `
    <form class="iv-form" id="iv-form">
      <label class="sr-only" for="iv-ref">Study database ID</label>
      <input id="iv-ref" inputmode="numeric" placeholder="Study database ID, e.g. 105" maxlength="20" value="${esc(state.ref && state.ref !== 'demo' ? state.ref : '')}">
      <button class="primary" type="submit">Investigate</button>
      <button type="button" id="iv-selected" title="Use the study selected elsewhere in DWTrace">Use selected study</button>
      <button type="button" id="iv-demo" title="A synthetic study that needs no database">Try the demo study</button>
    </form>
    <div id="iv-result"></div>`;
  $('#iv-form').onsubmit = e => { e.preventDefault(); const v = $('#iv-ref').value.trim(); if (v) investigate(v); };
  $('#iv-demo').onclick = () => investigate('demo');
  $('#iv-selected').onclick = () => {
    if (window.dwStudy) { $('#iv-ref').value = window.dwStudy.id; investigate(String(window.dwStudy.id)); }
    else $('#iv-result').innerHTML = '<div class="iv-note">No study is selected yet. Pick one with “Find study” at the top, or try the demo study.</div>';
  };
  if (state.result) renderResult(); else $('#iv-result').innerHTML = intro();
}
const intro = () => `<div class="iv-intro iv-card"><b>New here?</b> Press <b>Try the demo study</b>. It is synthetic, needs no database, and uses a real translator from your dictionary,
  so you can try every feature: findings, “why is this missing”, exports and more.</div>`;

async function investigate(ref) {
  state.ref = ref; state.result = null; state.filter = 'all'; state.search = ''; state.showAll = false;
  const out = $('#iv-result');
  busy(out, ref === 'demo' ? 'Building the demo study…' : 'Tracing the study: reading up to 25 stored messages…');
  try {
    state.result = await api(`/api/investigate/${encodeURIComponent(ref)}/trace`);
    history.replaceState(null, '', `#investigate/${encodeURIComponent(ref)}`);
    renderResult();
  } catch (error) { fail(out, error); }
}

function tiles(r) {
  const states = r.ingestion?.states || {};
  const observed = (r.runtime?.tags_observed ?? 0);
  const attention = (r.findings || []).filter(f => f.severity === 'attention').length;
  const items = [[r.messages_inspected + (r.truncated ? ` of ${r.messages_total}` : ''), 'messages inspected'], [states['Confirmed accepted'] ?? 0, 'accepted'],
    [states['Confirmed discarded'] ?? 0, 'discarded'], [r.tags.length, 'stored tags'], [observed, 'tags read at runtime'], [r.expected_but_absent.length, 'rules with no tag'],
    [attention, 'items need attention']];
  return `<div class="iv-tiles">${items.map(([n, l]) => `<div class="iv-tile"><b>${esc(n)}</b>${esc(l)}</div>`).join('')}</div>`;
}

function renderResult() {
  const r = state.result, out = $('#iv-result'), ref = encodeURIComponent(state.ref);
  const exportLink = (label, fmt, aud) => `<a class="iv-btn" href="/api/investigate/${ref}/export?format=${fmt}&audience=${aud}" download>${esc(label)}</a>`;
  out.innerHTML = `
    ${r.demo ? `<div class="iv-card demo" role="note"><b>Demo data.</b> ${esc(r.demo_note)}</div>` : ''}
    <div class="iv-bar"><div><b>${r.demo ? 'Demo study' : 'Study ' + esc(r.study_id)}</b>
      ${chip(r.runtime?.status === 'Observed' ? 'Runtime evidence present' : 'No runtime evidence', r.runtime?.status === 'Observed' ? 'observed' : 'unknown')}</div>
      <div class="iv-actions">${exportLink('CSV', 'csv', 'technical')}${exportLink('Markdown for a ticket', 'md', 'technical')}${exportLink('Report (technical)', 'html', 'technical')}
      ${exportLink('Report (customer)', 'html', 'customer')}${exportLink('JSON', 'json', 'technical')}
      <button type="button" class="iv-btn" id="iv-share">Copy link</button></div></div>
    <h3 class="iv-h">What to look at first</h3>
    <div class="iv-findings">${r.findings.map(f => `<div class="iv-card ${esc(f.severity)}"><div>${chip(SEVERITY[f.severity], f.severity)} <b>${esc(f.area)}</b></div>
      <div class="iv-title">${esc(f.title)}</div><div>${esc(f.detail)}</div>${f.next_step ? `<div class="iv-next"><b>Next:</b> ${esc(f.next_step)}</div>` : ''}</div>`).join('')}</div>
    ${tiles(r)}
    <h3 class="iv-h">Ask: why is something missing?</h3>
    <form class="iv-form" id="iv-why-form"><label class="sr-only" for="iv-why">Tag or field</label>
      <input id="iv-why" placeholder="A tag such as (0018,0060) or a field name such as kvp" maxlength="200">
      <button class="primary" type="submit">Diagnose</button></form>
    <div id="iv-why-out" aria-live="polite"></div>
    <h3 class="iv-h">Tags in the stored payloads</h3>
    <div class="iv-filters" role="group" aria-label="Filter tags">${FILTERS.map(([k, l]) => `<button type="button" data-filter="${k}" aria-pressed="${k === state.filter}">${esc(l)}</button>`).join('')}
      <input id="iv-search" type="search" placeholder="Filter by tag, attribute or field…" aria-label="Filter tags" value="${esc(state.search)}"></div>
    <div id="iv-tags"></div>
    <details class="iv-more"><summary>Messages: ingestion outcome and translator selection (${r.messages.length})</summary>${messagesTable(r)}</details>
    <details class="iv-more"><summary>Configured rules whose tag was not found (${r.expected_but_absent.length})</summary>${table(['Field', 'Tag / path', 'Rule owner', 'Absent in messages'],
      r.expected_but_absent.map(e => `<tr><td>${esc(e.field)}</td><td><code>${esc(e.path)}</code></td><td>${esc(e.owner)}${e.inherited ? ' (inherited)' : ''}</td><td>${e.absent_in.map(i => '#' + i).join(', ')}</td></tr>`))}</details>
    <details class="iv-more"><summary>Observed ingestion decisions (${r.runtime_ingestion?.events?.length ?? 0})</summary>${decisions(r)}</details>
    <details class="iv-more"><summary>Limits of this view</summary><ul>${(r.limitations || []).map(l => `<li>${esc(l)}</li>`).join('')}</ul></details>`;
  $('#iv-share').onclick = async () => {
    const link = `${location.origin}${location.pathname}#investigate/${ref}`;
    try { await navigator.clipboard.writeText(link); $('#iv-share').textContent = 'Link copied'; } catch { $('#iv-share').textContent = link; }
  };
  $('#iv-why-form').onsubmit = e => { e.preventDefault(); const q = $('#iv-why').value.trim(); if (q.length > 1) why(q); };
  out.querySelectorAll('[data-filter]').forEach(b => b.onclick = () => { state.filter = b.dataset.filter; out.querySelectorAll('[data-filter]').forEach(x => x.setAttribute('aria-pressed', x === b)); renderTags(); });
  $('#iv-search').oninput = e => { state.search = e.target.value.toLowerCase(); renderTags(); };
  renderTags();
}

function matchesFilter(t) {
  const label = t.runtime?.label;
  const byFilter = { all: true, observed: label === 'Observed at runtime', configured: t.rules.length > 0, norule: t.rules.length === 0, unknown: label === 'Unknown' }[state.filter];
  const haystack = [t.key, t.name, ...t.rules.map(x => x.field)].join(' ').toLowerCase();
  return byFilter && (!state.search || haystack.includes(state.search));
}
function runtimeCell(rt) {
  if (!rt) return '—';
  if (rt.label === 'Observed at runtime') return `${chip('Observed', 'observed')}<br><small>${rt.reads} read${rt.reads === 1 ? '' : 's'}: ${rt.found} found, ${rt.empty} empty</small>`;
  return `${chip(rt.label, EVIDENCE_CLASS[rt.label] || 'unknown')}`;
}
function renderTags() {
  const r = state.result, out = $('#iv-tags');
  const rows = r.tags.filter(matchesFilter);
  const shown = state.showAll ? rows : rows.slice(0, 60);
  out.innerHTML = table(['Tag', 'Attribute', 'Rules (field · role)', 'Calculations', 'Declared storage', 'Runtime', ''],
    shown.map(t => `<tr><td><code>${esc(t.key)}</code></td><td>${esc(t.name)}</td>
      <td>${t.rules.map(x => `<span class="iv-pill">${esc(x.field)} · ${esc(x.role)}</span>`).join(' ') || chip('No rule', 'unknown')}</td>
      <td>${esc(t.computations.join(', ') || '—')}</td><td>${esc(t.storage.join(', ') || '—')}</td><td>${runtimeCell(t.runtime)}</td>
      <td><button type="button" class="iv-link" data-why="${esc(t.key)}">Why?</button></td></tr>`), 'No tags match this filter.')
    + (rows.length > shown.length ? `<button type="button" class="iv-btn" id="iv-all">Show all ${rows.length} tags</button>` : `<p class="iv-note">${rows.length} tag(s) shown.</p>`);
  out.querySelectorAll('[data-why]').forEach(b => b.onclick = () => { $('#iv-why').value = b.dataset.why; why(b.dataset.why); $('#iv-why').scrollIntoView({ block: 'center' }); });
  const all = $('#iv-all'); if (all) all.onclick = () => { state.showAll = true; renderTags(); };
}
function messagesTable(r) {
  return table(['Message', 'Ingestion outcome', 'Translator', 'Selection (configured)', 'Tags'], r.messages.map(m => `<tr><td>#${esc(m.id)}</td>
    <td>${chip(m.ingestion.state, m.ingestion.state === 'Confirmed accepted' ? 'stored' : m.ingestion.state === 'Confirmed discarded' ? 'attention' : 'unknown')}<br><small>${esc(m.ingestion.reason)}</small></td>
    <td>${esc(m.translator_code)}${m.translator_resolved ? '' : ' ' + chip('not in dictionary', 'unknown')}</td>
    <td><b>${esc(m.selection.status)}</b><br><small>${esc(m.selection.recorded_agreement || m.selection.reason)}</small></td><td>${m.error ? esc(m.error) : esc(m.tags)}</td></tr>`));
}
function decisions(r) {
  const g = r.runtime_ingestion;
  if (!g || g.status !== 'Observed') return `<div class="iv-note">${esc(g?.reason || 'No ingestion events.')}</div>`;
  return table(['Component', 'Decision', 'Reason', 'Counts', 'Note'], g.events.map(e => `<tr><td>${esc(e.component)}</td><td><b>${esc(e.decision)}</b></td><td>${esc(e.reason)}</td>
    <td>${esc(e.counts ? Object.entries(e.counts).map(([k, v]) => k + ': ' + v).join(', ') : '—')}</td><td>${e.pre_commit ? 'recorded before commit; a rollback can undo it' : ''}</td></tr>`));
}

async function why(q) {
  const out = $('#iv-why-out');
  busy(out, 'Diagnosing…');
  try {
    const d = await api(`/api/investigate/${encodeURIComponent(state.ref)}/why?q=${encodeURIComponent(q)}`);
    if (!d.matches.length) { out.innerHTML = `<div class="iv-card info"><b>${esc(d.conclusion)}</b><br>${esc(d.next_step)}</div>`; return; }
    out.innerHTML = d.matches.map(m => `<div class="iv-card why"><div class="iv-title"><code>${esc(m.path)}</code> ${esc(m.names.join(', '))}</div>
      <ol class="iv-steps">${m.steps.map(s => `<li><span>${esc(s.question)}</span><b>${esc(s.answer)}</b>${chip(s.evidence, ({ Configured: 'configured', Stored: 'stored', 'Observed at runtime': 'observed' })[s.evidence] || 'unknown')}
        <small>${esc(s.detail)}</small></li>`).join('')}</ol>
      <div class="iv-verdict"><b>${esc(m.conclusion)}</b>${m.next_step ? `<br>Next: ${esc(m.next_step)}` : ''}</div></div>`).join('');
  } catch (error) { fail(out, error); }
}

// ---------------------------------------------------------------------------------------------- tag impact
function renderImpactShell() {
  body.innerHTML = `<p>If you change a rule or a tag, what does it reach? Search a DICOM tag or a field name across <b>all</b> translators.</p>
    <form class="iv-form" id="iv-impact-form"><label class="sr-only" for="iv-impact">Tag or field</label>
      <input id="iv-impact" placeholder="(0018,0060) or kvp" maxlength="200"><button class="primary" type="submit">Show impact</button></form>
    <div id="iv-impact-out"></div>`;
  $('#iv-impact-form').onsubmit = async e => {
    e.preventDefault();
    const q = $('#iv-impact').value.trim(), out = $('#iv-impact-out');
    if (q.length < 2) return;
    busy(out, 'Searching all translators…');
    try { renderImpact(await api(`/api/investigate/impact?q=${encodeURIComponent(q)}`)); } catch (error) { fail(out, error); }
  };
}
function renderImpact(d) {
  const rt = d.runtime;
  $('#iv-impact-out').innerHTML = `<div class="iv-tiles">${[[d.rules, 'rules'], [d.fields.length, 'fields'], [d.affected_translators, 'translators reach it'], [d.algorithms.length, 'calculation families'],
      [d.storage.length, 'storage columns']].map(([n, l]) => `<div class="iv-tile"><b>${esc(n)}</b>${esc(l)}</div>`).join('')}</div>
    <div class="iv-note">${esc(d.note)}</div>
    ${d.rules === 0 ? '<div class="iv-card info">No translator rule matches this query. Check the spelling or try the tag in the (gggg,eeee) form.</div>' : ''}
    <h3 class="iv-h">By modality and vendor</h3><p>${Object.entries(d.by_modality).map(([k, v]) => `${chip(k + ': ' + v, 'configured')}`).join(' ') || '—'}</p>
    <p>${Object.entries(d.by_vendor).map(([k, v]) => `${chip(k + ': ' + v)}`).join(' ') || ''}</p>
    <h3 class="iv-h">Runtime reads</h3>${rt ? `<div class="iv-card">${chip('Observed at runtime', 'observed')} ${rt.reads} reads in ${rt.studies} studies: ${rt.found} found, ${rt.empty} empty (${esc(rt.elements.join(', '))})</div>`
      : `<div class="iv-note">${esc(d.evidence.runtime)}</div>`}
    <h3 class="iv-h">Calculations that reference it</h3><p>${d.algorithms.map(a => chip(a, 'configured')).join(' ') || '—'}</p>
    <h3 class="iv-h">Declared storage columns</h3><p>${d.storage.map(a => chip(a, 'stored')).join(' ') || '—'}</p>
    <details class="iv-more"><summary>Fields (${d.fields.length})</summary><p>${d.fields.map(f => `<code>${esc(f)}</code>`).join(', ') || '—'}</p></details>
    <details class="iv-more"><summary>Translators that reach it (${d.affected_translators}${d.translators.length < d.affected_translators ? ', first ' + d.translators.length : ''})</summary>
      ${table(['Translator', 'Modality', 'Manufacturer', 'Model'], d.translators.map(t => `<tr><td>${esc(t.code)}</td><td>${esc(t.modality)}</td><td>${esc(t.manufacturer)}</td><td>${esc(t.model)}</td></tr>`))}</details>
    <details class="iv-more"><summary>Log statements that mention it (${d.log_statements.length})</summary>
      ${table(['Level', 'Class', 'Line', 'Message'], d.log_statements.map(l => `<tr><td>${esc(l.level)}</td><td>${esc(l.class)}</td><td>${esc(l.line)}</td><td>${esc(l.message)}</td></tr>`), 'None found (the log index may still be building).')}</details>`;
}

// ---------------------------------------------------------------------------------------------- compare
function renderCompareShell() {
  body.innerHTML = `<p>Why did one study work and another not? Compare two studies by database ID, or compare against the demo study.</p>
    <form class="iv-form" id="iv-compare-form"><label class="sr-only" for="iv-a">Study A</label><input id="iv-a" placeholder="Study A ID" maxlength="20" value="${esc(window.dwStudy?.id ?? '')}">
      <label class="sr-only" for="iv-b">Study B</label><input id="iv-b" placeholder="Study B ID" maxlength="20"><button class="primary" type="submit">Compare</button></form>
    <div id="iv-compare-out"></div>`;
  $('#iv-compare-form').onsubmit = async e => {
    e.preventDefault();
    const a = $('#iv-a').value.trim(), b = $('#iv-b').value.trim(), out = $('#iv-compare-out');
    if (!a || !b) return;
    busy(out, 'Tracing both studies…');
    try { renderCompare(await api(`/api/investigate/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`)); } catch (error) { fail(out, error); }
  };
}
function renderCompare(d) {
  const meta = m => `<div class="iv-card"><b>${esc(m.label)}</b><br>${m.messages} messages · ${m.tags} stored tags · translators: ${esc(m.translators.join(', ') || '—')}<br>${chip('Runtime: ' + (m.runtime || 'Unknown'), m.runtime === 'Observed' ? 'observed' : 'unknown')} ${m.attention} item(s) need attention</div>`;
  $('#iv-compare-out').innerHTML = `<div class="iv-cols">${meta(d.a)}${meta(d.b)}</div>
    <h3 class="iv-h">What differs</h3><ul>${d.summary.map(s => `<li>${esc(s)}</li>`).join('')}</ul>
    <details class="iv-more" ${d.only_a.length ? 'open' : ''}><summary>Tags only in ${esc(d.a.label)} (${d.only_a.length})</summary>${tagList(d.only_a)}</details>
    <details class="iv-more" ${d.only_b.length ? 'open' : ''}><summary>Tags only in ${esc(d.b.label)} (${d.only_b.length})</summary>${tagList(d.only_b)}</details>
    <details class="iv-more"><summary>Shared tags handled by different rules (${d.rule_differences.length})</summary>${table(['Tag', d.a.label, d.b.label],
      d.rule_differences.map(x => `<tr><td><code>${esc(x.key)}</code> ${esc(x.name)}</td><td>${esc(x[d.a.label].join(', ') || '—')}</td><td>${esc(x[d.b.label].join(', ') || '—')}</td></tr>`))}</details>
    <details class="iv-more"><summary>Shared tags with different runtime evidence (${d.runtime_differences.length})</summary>${table(['Tag', d.a.label, d.b.label],
      d.runtime_differences.map(x => `<tr><td><code>${esc(x.key)}</code> ${esc(x.name)}</td><td>${esc(x[d.a.label])}</td><td>${esc(x[d.b.label])}</td></tr>`))}</details>
    <details class="iv-more"><summary>Configured rules absent from the payload: only for one study (${d.absent_only_a.length + d.absent_only_b.length})</summary>
      <p><b>${esc(d.a.label)}:</b> ${esc(d.absent_only_a.join(', ') || '—')}</p><p><b>${esc(d.b.label)}:</b> ${esc(d.absent_only_b.join(', ') || '—')}</p></details>`;
}
const tagList = rows => table(['Tag', 'Attribute', 'Rules'], rows.map(t => `<tr><td><code>${esc(t.key)}</code></td><td>${esc(t.name)}</td><td>${esc(t.rules.join(', ') || '—')}</td></tr>`), 'None.');

// ---------------------------------------------------------------------------------------------- setup check
async function renderSetup() {
  busy(body, 'Checking the setup (includes a short database connection test)…');
  try {
    const d = await api('/api/investigate/diagnostics');
    const cls = { ok: 'stored', warn: 'unknown', fail: 'attention' };
    const opts = d.agent_setup.jvm_options;
    body.innerHTML = `<div class="iv-bar"><div><b>Overall: ${esc({ ok: 'ready', warn: 'usable, with gaps', fail: 'needs attention' }[d.status])}</b></div>
        <div class="iv-actions"><button type="button" class="iv-btn" id="iv-refresh">Run the check again</button><button type="button" class="iv-btn" id="iv-demo2">Try the demo study</button></div></div>
      ${d.checks.map(c => `<div class="iv-card check ${c.status}">${chip({ ok: 'OK', warn: 'Gap', fail: 'Problem' }[c.status], cls[c.status])} <b>${esc(c.title)}</b><br>${esc(c.detail)}${c.fix ? `<div class="iv-next"><b>Fix:</b> ${esc(c.fix)}</div>` : ''}</div>`).join('')}
      <h3 class="iv-h">Attach the runtime agent</h3>
      <p>Add the option to the JVM that runs each component, restart it, then process a study. Use the same salt everywhere.</p>
      ${Object.entries(opts).map(([k, v]) => `<div class="iv-opt"><b>${esc(k)}</b><code>${esc(v)}</code><button type="button" class="iv-btn" data-copy="${esc(v)}">Copy</button></div>`).join('')}
      <details class="iv-more"><summary>Notes</summary><ul>${d.agent_setup.notes.map(n => `<li>${esc(n)}</li>`).join('')}</ul></details>`;
    $('#iv-refresh').onclick = renderSetup;
    $('#iv-demo2').onclick = () => { setMode('study'); investigate('demo'); };
    body.querySelectorAll('[data-copy]').forEach(b => b.onclick = async () => { try { await navigator.clipboard.writeText(b.dataset.copy); b.textContent = 'Copied'; } catch { b.textContent = 'Select and copy manually'; } });
  } catch (error) { fail(body, error); }
}

// ---------------------------------------------------------------------------------------------- start
setMode('study');
function fromHash() {
  const m = location.hash.match(/^#investigate\/(demo|\d+)$/);
  if (!m) return;
  document.querySelector('[data-tab="investigate"]')?.click();
  setMode('study');
  investigate(m[1]);
}
fromHash();
window.addEventListener('hashchange', fromHash);
document.addEventListener('dwtrace:study', () => { /* "Use selected study" reads window.dwStudy on demand */ });
