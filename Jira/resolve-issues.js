/*
 * Bulk "Resolve Issue" for the 4 epics, filling the fields the workflow requires.
 *
 * Fields (discovered from the Resolve transition screen):
 *   resolution        (system)  -> "Fixed"      (required)
 *   customfield_10401 "Resolution"   text       (validator: must be non-empty)
 *   customfield_10402 "Verification" text       (validator: must be non-empty)
 *
 * USAGE (DevTools console on any jira-dose page, signed in):
 *   await resolveIssues({ dryRun: true })                 // list what would be touched
 *   await resolveIssues({ keys: ['SD-19083'] })           // test one issue
 *   await resolveIssues()                                 // everything in the 4 epics
 *   await resolveIssues({ onlyKeys: [...failedKeys] })    // retry a subset
 *
 * Rules built in:
 *   - Skips issues already Resolved / Verification Ready / Obsolete / Closed-by-choice.
 *   - Skips EXCLUDE keys (the 3 that were Obsolete).
 *   - Never overwrites existing non-empty Resolution/Verification text.
 *   - Uses the "Resolve Issue" transition id looked up per issue; logs failures and continues.
 *
 * !! The placeholder text is deliberately explicit that it is a bulk placeholder.
 *    This is a regulated (medical device) project: don't word it as if verification happened.
 */
async function resolveIssues({
  epics = ['SD-18775', 'SD-18776', 'SD-18777', 'SD-18779'],
  keys = null,
  onlyKeys = null,
  exclude = ['SD-18835', 'SD-18818', 'SD-18935'],
  skipStatuses = ['Resolved', 'Verification Ready', 'Obsolete', 'In Verification', 'Verified'],
  resolutionName = 'Fixed',
  resolutionText = 'Bulk-resolved: work completed under this epic. (placeholder - bulk update)',
  verificationText = 'Placeholder - bulk update. Formal verification to be confirmed by verifier.',
  dryRun = false,
  delayMs = 250,
} = {}) {
  const J = { credentials: 'include' };
  const api = async (p) => (await fetch(p, J)).json();
  const sleep = (ms) => new Promise(r => setTimeout(r, ms));

  // 1. Collect issues
  let issues = [];
  if (keys) {
    for (const k of keys) issues.push(await api(`/rest/api/2/issue/${k}?fields=status,issuetype,customfield_10401,customfield_10402`));
  } else {
    for (const e of epics) {
      const jql = encodeURIComponent(`"Epic Link" = ${e}`);
      const r = await api(`/rest/api/2/search?jql=${jql}&fields=status,issuetype,customfield_10401,customfield_10402&maxResults=500`);
      issues.push(...r.issues);
    }
  }
  if (onlyKeys) issues = issues.filter(i => onlyKeys.includes(i.key));
  const todo = issues.filter(i => !exclude.includes(i.key) && !skipStatuses.includes(i.fields.status.name));
  console.log(`[resolve] ${issues.length} issues, ${todo.length} to resolve, ${issues.length - todo.length} skipped`);
  if (dryRun) return todo.map(i => `${i.key} (${i.fields.status.name})`);

  // 2. Resolve one by one
  const ok = [], failed = [];
  for (const i of todo) {
    try {
      const t = await api(`/rest/api/2/issue/${i.key}/transitions?expand=transitions.fields`);
      const tr = t.transitions.find(x => /^resolve issue$/i.test(x.name)) || t.transitions.find(x => /resolve/i.test(x.name));
      if (!tr) throw new Error('no Resolve transition from ' + i.fields.status.name);

      const fields = { resolution: { name: resolutionName } };
      const f = i.fields;
      fields.customfield_10401 = (f.customfield_10401 && f.customfield_10401.trim()) ? f.customfield_10401 : resolutionText;
      fields.customfield_10402 = (f.customfield_10402 && f.customfield_10402.trim()) ? f.customfield_10402 : verificationText;

      const res = await fetch(`/rest/api/2/issue/${i.key}/transitions`, {
        method: 'POST', credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ transition: { id: tr.id }, fields }),
      });
      if (!res.ok) {
        const body = await res.text();
        throw new Error(`HTTP ${res.status} ${body.slice(0, 250)}`);
      }
      ok.push(i.key);
      console.log(`[resolve] ${i.key}: OK`);
    } catch (e) {
      failed.push({ key: i.key, error: e.message });
      console.warn(`[resolve] ${i.key}: FAILED ${e.message}`);
    }
    await sleep(delayMs);
  }
  console.log(`[resolve] done: ${ok.length} ok, ${failed.length} failed`);
  console.table(failed);
  return { ok, failed, failedKeys: failed.map(x => x.key) };
}
