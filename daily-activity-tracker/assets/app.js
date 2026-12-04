(() => {
  if (location.protocol === 'file:') {
    let previous = [];
    try {
      const stored = JSON.parse(localStorage.getItem('daybook.activities.v1') || '[]');
      if (Array.isArray(stored)) previous = stored;
    } catch { /* local file storage may be unavailable in this browser */ }
    document.body.innerHTML = `
      <main style="max-width:620px;margin:12vh auto;padding:32px;font:15px system-ui;color:#202433;background:#fff;border:1px solid #e5e7eb;border-radius:14px;box-shadow:0 12px 40px #20243312">
        <div style="font-size:11px;letter-spacing:1px;color:#6958d9;font-weight:700">DAYBOOK DATA TRANSFER</div>
        <h1 style="font-size:24px;margin:9px 0">Open the tracker from DEV Hub</h1>
        <p style="line-height:1.6;color:#626978">Activities are now saved in SQLite by the tracker service. This file view can export any records saved by the earlier browser-only version.</p>
        <p style="color:#626978">${previous.length} previous ${previous.length === 1 ? 'activity is' : 'activities are'} available in this browser.</p>
        ${previous.length ? '<button id="downloadLegacy" style="border:0;border-radius:8px;padding:11px 15px;background:#292d3b;color:white;font:600 13px system-ui;cursor:pointer">Download previous activities</button><p style="font-size:12px;color:#777d8b">Then open the tracker from DEV Hub and choose Import.</p>' : '<p style="font-size:12px;color:#777d8b">No browser-only activities were found. Start DEV Hub and open its Daily Activity Tracker tile.</p>'}
      </main>`;
    const downloadButton = document.getElementById('downloadLegacy');
    if (downloadButton) downloadButton.addEventListener('click', () => {
      const blob = new Blob([JSON.stringify({ exportedAt: new Date().toISOString(), activities: previous }, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a'); link.href = url; link.download = `daybook-activities-${new Date().toISOString().slice(0, 10)}.json`; link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
    return;
  }

  const LEGACY_STORAGE_KEY = 'daybook.activities.v1';
  const MIGRATION_KEY = 'daybook.sqlite-migrated.v1';
  const form = document.getElementById('activityForm');
  const list = document.getElementById('activityList');
  const emptyState = document.getElementById('emptyState');
  const toast = document.getElementById('toast');
  const categoryIcons = { Jira: 'J', Wiki: 'W', Team: 'T', Meeting: 'M', Development: 'D', Support: 'S', Other: '•' };
  let activities = [];
  let editingId = null;
  let toastTimer;

  function localDate(date = new Date()) {
    const year = date.getFullYear();
    const month = String(date.getMonth() + 1).padStart(2, '0');
    const day = String(date.getDate()).padStart(2, '0');
    return `${year}-${month}-${day}`;
  }
  async function apiRequest(path, options = {}) {
    const response = await fetch(path, { headers: { 'Content-Type': 'application/json' }, ...options });
    if (!response.ok) {
      const payload = await response.json().catch(() => ({}));
      const detail = Array.isArray(payload.detail) ? 'Please check the activity fields.' : payload.detail;
      throw new Error(detail || `Request failed (${response.status})`);
    }
    return response.status === 204 ? null : response.json();
  }
  async function loadActivities() {
    try {
      activities = await apiRequest('/api/activities');
      try {
        if (!localStorage.getItem(MIGRATION_KEY)) {
          const legacy = JSON.parse(localStorage.getItem(LEGACY_STORAGE_KEY) || '[]');
          const supported = new Set(['Jira', 'Wiki', 'Team', 'Meeting', 'Development', 'Support', 'Other']);
          const transferable = Array.isArray(legacy) ? legacy.filter(item =>
            item && typeof item.title === 'string' && typeof item.date === 'string' && supported.has(item.category)
          ).map(item => ({
            id: item.id,
            title: item.title, category: item.category, date: item.date,
            duration: Number(item.duration) || 0, reference: item.reference || '',
            people: item.people || '', details: item.details || '',
          })) : [];
          if (transferable.length) {
            await apiRequest('/api/activities/import', { method: 'POST', body: JSON.stringify({ activities: transferable }) });
            localStorage.removeItem(LEGACY_STORAGE_KEY);
            showToast(`Moved ${transferable.length} saved ${transferable.length === 1 ? 'activity' : 'activities'} to SQLite.`);
            activities = await apiRequest('/api/activities');
          }
          localStorage.setItem(MIGRATION_KEY, '1');
        }
      } catch (migrationError) {
        showToast(`Could not migrate old browser data: ${migrationError.message}`);
      }
      render();
    } catch (error) {
      render();
      showToast(`Could not load activities: ${error.message}`);
    }
  }
  function showToast(message) {
    toast.textContent = message;
    toast.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toast.classList.remove('show'), 2400);
  }
  function mondayOf(date) {
    const copy = new Date(date.getFullYear(), date.getMonth(), date.getDate());
    const offset = (copy.getDay() + 6) % 7;
    copy.setDate(copy.getDate() - offset);
    return localDate(copy);
  }
  function formatDate(value) {
    const [year, month, day] = value.split('-').map(Number);
    return new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric', year: year !== new Date().getFullYear() ? 'numeric' : undefined }).format(new Date(year, month - 1, day));
  }
  function safeLink(value) {
    if (!value) return null;
    try {
      const url = new URL(value.startsWith('http://') || value.startsWith('https://') ? value : `https://${value}`);
      return ['http:', 'https:'].includes(url.protocol) ? url.href : null;
    } catch { return null; }
  }
  function updateStats() {
    const today = localDate();
    const monday = mondayOf(new Date());
    const thisWeek = activities.filter(item => item.date >= monday && item.date <= today);
    const minutes = thisWeek.reduce((sum, item) => sum + (Number(item.duration) || 0), 0);
    document.getElementById('todayCount').textContent = activities.filter(item => item.date === today).length;
    document.getElementById('weekCount').textContent = thisWeek.length;
    document.getElementById('weekTime').innerHTML = `${Math.floor(minutes / 60)}<span class="value-unit">h</span>${minutes % 60 ? `<span class="minute-unit"> ${minutes % 60}m</span>` : ''}`;
  }
  function render() {
    updateStats();
    const query = document.getElementById('search').value.trim().toLowerCase();
    const category = document.getElementById('filterCategory').value;
    const date = document.getElementById('filterDate').value;
    const visible = activities.filter(item => {
      const searchable = [item.title, item.category, item.details, item.people, item.reference].join(' ').toLowerCase();
      return (!query || searchable.includes(query)) && (!category || item.category === category) && (!date || item.date === date);
    }).sort((a, b) => b.date.localeCompare(a.date) || (b.updatedAt || b.createdAt || '').localeCompare(a.updatedAt || a.createdAt || ''));
    document.getElementById('resultCount').textContent = visible.length;
    list.replaceChildren();
    emptyState.hidden = visible.length > 0;
    visible.forEach(item => list.appendChild(makeCard(item)));
  }
  function makeCard(item) {
    const card = document.createElement('article');
    card.className = 'activity-card';
    const mark = document.createElement('div');
    mark.className = `activity-mark ${(item.category || 'Other').toLowerCase()}`;
    mark.textContent = categoryIcons[item.category] || '•';
    const main = document.createElement('div'); main.className = 'activity-main';
    const top = document.createElement('div'); top.className = 'activity-top';
    const title = document.createElement('div'); title.className = 'activity-title'; title.textContent = item.title;
    const tools = document.createElement('div'); tools.className = 'activity-tools';
    const edit = document.createElement('button'); edit.className = 'icon-button'; edit.type = 'button'; edit.title = 'Edit activity'; edit.setAttribute('aria-label', `Edit ${item.title}`); edit.textContent = '✎'; edit.addEventListener('click', () => startEdit(item.id));
    const remove = document.createElement('button'); remove.className = 'icon-button'; remove.type = 'button'; remove.title = 'Delete activity'; remove.setAttribute('aria-label', `Delete ${item.title}`); remove.textContent = '×'; remove.addEventListener('click', () => deleteActivity(item.id));
    tools.append(edit, remove);
    const when = document.createElement('time'); when.className = 'activity-date'; when.dateTime = item.date; when.textContent = formatDate(item.date);
    top.append(title, tools, when);
    const meta = document.createElement('div'); meta.className = 'activity-meta';
    const pill = document.createElement('span'); pill.className = 'category-pill'; pill.textContent = item.category || 'Other'; meta.appendChild(pill);
    if (Number(item.duration) > 0) { const duration = document.createElement('span'); duration.className = 'meta-text'; duration.textContent = `${item.duration} min`; meta.appendChild(duration); }
    if (item.people) { const people = document.createElement('span'); people.className = 'meta-text'; people.textContent = `· ${item.people}`; meta.appendChild(people); }
    main.append(top, meta);
    if (item.details) { const details = document.createElement('p'); details.className = 'activity-details'; details.textContent = item.details; main.appendChild(details); }
    const url = safeLink(item.reference);
    if (url) { const link = document.createElement('a'); link.className = 'activity-link'; link.href = url; link.target = '_blank'; link.rel = 'noopener noreferrer'; link.textContent = `↗ ${item.reference}`; main.appendChild(link); }
    else if (item.reference) { const ref = document.createElement('span'); ref.className = 'activity-link'; ref.textContent = `Ref: ${item.reference}`; main.appendChild(ref); }
    card.append(mark, main);
    return card;
  }
  function resetForm() {
    form.reset();
    document.getElementById('date').value = localDate();
    editingId = null;
    document.getElementById('formHeading').textContent = 'Add an activity';
    document.getElementById('saveButton').innerHTML = 'Save activity <span>→</span>';
    document.getElementById('cancelEdit').hidden = true;
  }
  function startEdit(id) {
    const item = activities.find(entry => entry.id === id);
    if (!item) return;
    editingId = id;
    for (const field of ['title', 'category', 'date', 'duration', 'reference', 'people', 'details']) form.elements[field].value = item[field] || '';
    document.getElementById('formHeading').textContent = 'Edit activity';
    document.getElementById('saveButton').innerHTML = 'Update activity <span>→</span>';
    document.getElementById('cancelEdit').hidden = false;
    document.getElementById('title').focus();
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }
  async function deleteActivity(id) {
    const item = activities.find(entry => entry.id === id);
    if (!item || !window.confirm(`Delete “${item.title}” from your activity log?`)) return;
    try {
      await apiRequest(`/api/activities/${encodeURIComponent(id)}`, { method: 'DELETE' });
      activities = activities.filter(entry => entry.id !== id);
      render(); showToast('Activity deleted.');
      if (editingId === id) resetForm();
    } catch (error) { showToast(`Could not delete activity: ${error.message}`); }
  }

  form.addEventListener('submit', async event => {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(form).entries());
    data.duration = Number(data.duration) || 0;
    try {
      await apiRequest(editingId ? `/api/activities/${encodeURIComponent(editingId)}` : '/api/activities', {
        method: editingId ? 'PUT' : 'POST', body: JSON.stringify(data),
      });
      const updated = Boolean(editingId);
      resetForm();
      await loadActivities();
      showToast(updated ? 'Activity updated.' : 'Activity saved.');
    } catch (error) {
      showToast(`Could not save activity: ${error.message}`);
    }
  });
  document.getElementById('cancelEdit').addEventListener('click', resetForm);
  ['search', 'filterCategory', 'filterDate'].forEach(id => document.getElementById(id).addEventListener(id === 'search' ? 'input' : 'change', render));
  document.getElementById('clearFilters').addEventListener('click', () => {
    document.getElementById('search').value = '';
    document.getElementById('filterCategory').value = '';
    document.getElementById('filterDate').value = '';
    render();
  });
  document.getElementById('exportButton').addEventListener('click', async () => {
    try {
      const data = await apiRequest('/api/activities/export');
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
      const link = document.createElement('a'); link.href = URL.createObjectURL(blob); link.download = `daybook-activities-${localDate()}.json`; link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
      showToast('Activity data exported.');
    } catch (error) { showToast(`Could not export activities: ${error.message}`); }
  });
  document.getElementById('importButton').addEventListener('click', () => document.getElementById('importFile').click());
  document.getElementById('importFile').addEventListener('change', async event => {
    const file = event.target.files[0]; if (!file) return;
    try {
      const parsed = JSON.parse(await file.text());
      const incoming = Array.isArray(parsed) ? parsed : parsed.activities;
      if (!Array.isArray(incoming)) throw new Error('This file does not contain an activity list.');
      const result = await apiRequest('/api/activities/import', { method: 'POST', body: JSON.stringify({ activities: incoming }) });
      await loadActivities();
      showToast(`Imported ${result.imported} ${result.imported === 1 ? 'activity' : 'activities'}.`);
    } catch (error) { showToast(`Import failed: ${error.message}`); }
    event.target.value = '';
  });

  document.getElementById('date').value = localDate();
  loadActivities();
})();
