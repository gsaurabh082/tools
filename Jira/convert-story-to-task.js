/*
 * Convert Jira issues from Story -> Task by driving the Move Issue wizard.
 *
 * USAGE
 *  1. Sign in to Jira in the browser, open any jira-dose page (so cookies/same-origin apply).
 *  2. Open DevTools console (or run via the Claude browser javascript tool) and paste this file.
 *  3. Dry run first:   await convertStoriesToTasks({ epic: 'SD-18775', dryRun: true })
 *     Single test:     await convertStoriesToTasks({ keys: ['SD-18780'] })
 *     Whole epic:      await convertStoriesToTasks({ epic: 'SD-18775' })
 *
 * Notes
 *  - Only issues whose current type is "Story" are touched.
 *  - Every wizard step is submitted with Jira's default values (status/field mappings
 *    default to "keep as is"). Each step is logged so you can audit it.
 *  - Stops on the first failure (stopOnError: true) so a bad run can't cascade.
 */
async function convertStoriesToTasks({
  epic = null,
  keys = null,
  fromType = 'Story',
  toTypeId = '3',          // 3 = Task
  dryRun = false,
  stopOnError = true,
  targetStatus = null,     // e.g. 'Verification Ready' - moves each issue there after conversion
} = {}) {
  const log = (...a) => console.log('[story->task]', ...a);
  const api = async (p) => (await fetch(p, { credentials: 'include' })).json();

  // 1. Resolve issues
  let issues;
  if (keys) {
    issues = await Promise.all(keys.map(k => api(`/rest/api/2/issue/${k}?fields=issuetype,status,summary`)));
  } else {
    const jql = encodeURIComponent(`"Epic Link" = ${epic} ORDER BY key`);
    issues = (await api(`/rest/api/2/search?jql=${jql}&fields=issuetype,status,summary&maxResults=200`)).issues;
  }
  const todo = issues.filter(i => i.fields.issuetype.name === fromType);
  log(`${issues.length} issues found, ${todo.length} are ${fromType}:`, todo.map(i => i.key).join(', '));
  if (dryRun) return todo.map(i => i.key);

  // 2. Helpers to walk the wizard
  const post = async (url, params) => {
    const r = await fetch(url, {
      method: 'POST', credentials: 'include',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: new URLSearchParams(params).toString(),
    });
    return { url: r.url, html: await r.text() };
  };
  const nextForm = (html, baseUrl) => {
    const doc = new DOMParser().parseFromString(html, 'text/html');
    const form = [...doc.querySelectorAll('form')].find(f => /Move|Bulk/i.test(f.getAttribute('action') || ''));
    if (!form) return { doc };
    const params = {};
    let submitName = null;
    for (const el of form.elements) {
      if (!el.name) continue;
      if (el.type === 'submit') { if (!submitName && /next|confirm|move/i.test(el.value)) { submitName = el.name; params[el.name] = el.value; } continue; }
      if (el.type === 'button' || el.type === 'reset') continue;
      if ((el.type === 'checkbox' || el.type === 'radio') && !el.checked) continue;
      if (el.tagName === 'SELECT') {
        const o = el.selectedOptions[0] || el.options[0];
        if (o) params[el.name] = o.value;
        continue;
      }
      params[el.name] = el.value;
    }
    return { doc, action: new URL(form.getAttribute('action'), baseUrl).href, params };
  };

  const results = [];
  for (const issue of todo) {
    try {
      log(`${issue.key}: starting (status ${issue.fields.status.name})`);
      const token = (await (await fetch(`/secure/MoveIssue!default.jspa?id=${issue.id}`, { credentials: 'include' })).text())
        .match(/name="atl_token"[^>]*value="([^"]+)"/)?.[1];
      if (!token) throw new Error('no atl_token (not signed in or no permission)');

      let res = await post('/secure/MoveIssue.jspa', { pid: '10000', issuetype: toTypeId, id: issue.id, atl_token: token, 'Next >>': 'Next >>' });
      for (let step = 1; step <= 6; step++) {
        const f = nextForm(res.html, res.url);
        if (!f.action) break;                                  // no more wizard forms
        const err = f.doc.querySelector('.error, .aui-message-error');
        if (err && /error|cannot|not allowed/i.test(err.textContent)) throw new Error(err.textContent.trim().slice(0, 200));
        log(`${issue.key}: step ${step} -> ${f.action.split('/').pop()}`);
        res = await post(f.action, f.params);
      }
      const after = await api(`/rest/api/2/issue/${issue.key}?fields=issuetype,status`);
      const ok = after.fields.issuetype.id === toTypeId;
      log(`${issue.key}: ${ok ? 'OK' : 'FAILED'} -> ${after.fields.issuetype.name} / ${after.fields.status.name}`);
      if (ok && targetStatus && after.fields.status.name !== targetStatus) {
        // Walk transitions (max 6 hops) until the target status is reached.
        for (let hop = 0; hop < 6; hop++) {
          const cur = (await api(`/rest/api/2/issue/${issue.key}?fields=status`)).fields.status.name;
          if (cur === targetStatus) break;
          const ts = (await api(`/rest/api/2/issue/${issue.key}/transitions`)).transitions;
          const direct = ts.find(t => t.to.name === targetStatus);
          const t = direct || ts.find(t => !/obsolete|rework|reopen|back to/i.test(t.name));
          if (!t) { log(`${issue.key}: no path to "${targetStatus}" from "${cur}". Options: ${ts.map(x => x.name + '->' + x.to.name).join(', ')}`); break; }
          log(`${issue.key}: transition "${t.name}" (${cur} -> ${t.to.name})`);
          await fetch(`/rest/api/2/issue/${issue.key}/transitions`, {
            method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ transition: { id: t.id } }),
          });
        }
        const fin = (await api(`/rest/api/2/issue/${issue.key}?fields=status`)).fields.status.name;
        log(`${issue.key}: final status ${fin}`);
      }
      results.push({ key: issue.key, ok, type: after.fields.issuetype.name, status: after.fields.status.name });
      if (!ok && stopOnError) break;
    } catch (e) {
      log(`${issue.key}: ERROR ${e.message}`);
      results.push({ key: issue.key, ok: false, error: e.message });
      if (stopOnError) break;
    }
  }
  console.table(results);
  return results;
}
