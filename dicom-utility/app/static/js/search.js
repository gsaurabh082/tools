const form = document.getElementById('search-form');
const queryInput = document.getElementById('q');
const results = document.getElementById('results');
const count = document.getElementById('result-count');
const advancedPanel = document.getElementById('advanced-panel');
const advancedGo = document.getElementById('advanced-go');
const addTagFilter = document.getElementById('add-tag-filter');
const tagInput = document.getElementById('tag');
const operatorInput = document.getElementById('operator');
const valueInput = document.getElementById('value');
const tagSuggestions = document.getElementById('tag-suggestions');
const tagFilterList = document.getElementById('tag-filter-list');
const errorsOnly = document.getElementById('errors_only');
const duplicateSop = document.getElementById('duplicate_sop');
const pageSizeInput = document.getElementById('page-size');
const pageStatus = document.getElementById('page-status');
const previousPage = document.getElementById('previous-page');
const nextPage = document.getElementById('next-page');
const selectVisible = document.getElementById('select-visible');
const selectionCount = document.getElementById('selection-count');
const bulkEditForm = document.getElementById('bulk-edit-form');
const bulkApply = document.getElementById('bulk-apply');
const bulkValue = document.getElementById('bulk-value');
const presetSelect = document.getElementById('search-preset');
const presetDescription = document.getElementById('preset-description');

const presets = {
  'ct-dose': {
    description: 'CT studies that contain CTDIvol.', tag: 'CTDIvol', operator: 'exists', modality: 'CT',
    filters: [{ tag: 'CTDIvol', operator: 'exists' }],
  },
  'pixel-pipeline': {
    description: 'Files with image dimensions and stored pixel interpretation.',
    tag: 'Rows', operator: 'exists',
    filters: ['Rows', 'Columns', 'PhotometricInterpretation'].map(tag => ({ tag, operator: 'exists' })),
  },
  'series-qa': {
    description: 'Files with study, series, and instance identifiers for hierarchy checks.',
    tag: 'StudyInstanceUID', operator: 'exists',
    filters: ['StudyInstanceUID', 'SeriesInstanceUID', 'InstanceNumber'].map(tag => ({ tag, operator: 'exists' })),
  },
  'mr-protocol': {
    description: 'MR studies with timing and field-strength metadata.',
    tag: 'RepetitionTime', operator: 'exists', modality: 'MR',
    filters: ['RepetitionTime', 'EchoTime', 'MagneticFieldStrength'].map(tag => ({ tag, operator: 'exists' })),
  },
  'vendor-triage': {
    description: 'Files with manufacturer, model, and station identifiers.',
    tag: 'Manufacturer', operator: 'exists',
    filters: ['Manufacturer', 'ManufacturerModelName', 'StationName'].map(tag => ({ tag, operator: 'exists' })),
  },
  'recent-studies': { description: 'Studies acquired in the last 30 days.', recentDays: 30 },
  'recent-ct': { description: 'CT studies acquired in the last 30 days.', recentDays: 30, modality: 'CT' },
  'parse-errors': { description: 'Find files the indexer could not parse.', errorsOnly: true },
  'missing-accession': {
    description: 'Find files missing Accession Number.', tag: 'AccessionNumber', operator: 'missing',
    filters: [{ tag: 'AccessionNumber', operator: 'missing' }],
  },
  'duplicate-sop': { description: 'Find repeated SOP Instance UIDs.', duplicateSop: true },
};

let tagFilters = [];
let availableTagDetails = [];
let suggestionTimer;
let currentSearch = { mode: 'basic', criteria: { q: '' } };
let selectedIds = new Set();
let visibleIds = [];
let currentPage = 1;
let currentTotal = 0;

function dateOffset(days) {
  const date = new Date();
  date.setDate(date.getDate() + days);
  const localDate = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
  return localDate.toISOString().slice(0, 10);
}

function currentPageSize() {
  return Number(pageSizeInput.value) || 50;
}

function updateExportLinks() {
  const params = new URLSearchParams({ q: queryInput.value });
  document.getElementById('export-csv').href = '/api/search/export.csv?' + params;
  document.getElementById('export-json').href = '/api/search/export.json?' + params;
}

function updateSelection() {
  const selected = selectedIds.size;
  selectionCount.textContent = `${selected} selected`;
  bulkApply.disabled = selected === 0;
  selectVisible.checked = visibleIds.length > 0 && visibleIds.every(id => selectedIds.has(id));
  selectVisible.indeterminate = selected > 0 && !selectVisible.checked;
  results.querySelectorAll('.result-select').forEach(input => {
    input.checked = selectedIds.has(Number(input.dataset.id));
  });
}

function render(data) {
  currentPage = data.page || 1;
  currentTotal = data.total || 0;
  const pageSize = data.page_size || currentPageSize();
  const pages = Math.max(1, Math.ceil(currentTotal / pageSize));
  count.textContent = `${currentTotal} matching file${currentTotal === 1 ? '' : 's'}`;
  pageStatus.textContent = `Page ${currentPage} of ${pages}`;
  previousPage.disabled = currentPage <= 1;
  nextPage.disabled = currentPage >= pages;
  selectedIds.clear();
  visibleIds = data.items.filter(item => !item.parse_error).map(item => item.id);
  results.innerHTML = data.items.map(item => `
    <tr>
      <td class="select-column">${item.parse_error ? '' : `<input class="result-select" type="checkbox" data-id="${item.id}" aria-label="Select ${escapeAttr(item.file_name)}">`}</td>
      <td><a class="result-open" href="/files/${item.id}">${escapeHtml(item.file_name)}</a></td>
      <td>${escapeHtml(item.patient_id)}</td>
      <td>${escapeHtml(item.study_date)}</td>
      <td>${escapeHtml(item.study_description)}</td>
      <td>${escapeHtml(item.modality)}</td>
      <td>${escapeHtml(item.series_description)}</td>
      <td>${item.parse_error ? '<span class="error">Parse error</span>' : 'Indexed'}</td>
    </tr>`).join('') || '<tr><td colspan="8">No matching files.</td></tr>';
  results.querySelectorAll('.result-select').forEach(input => {
    input.addEventListener('change', () => {
      const id = Number(input.dataset.id);
      if (input.checked) selectedIds.add(id);
      else selectedIds.delete(id);
      updateSelection();
    });
  });
  selectVisible.checked = false;
  selectVisible.indeterminate = false;
  updateSelection();
  updateExportLinks();
}

function canonicalTag() {
  return tagInput.value.trim().split(' — ')[0].trim();
}

function renderFilters() {
  tagFilterList.innerHTML = tagFilters.map((filter, index) => `
    <span class="tag-filter-chip"><b>${escapeHtml(filter.tag)}</b> ${escapeHtml(filter.operator.replace('_', ' '))}${filter.value ? ` “${escapeHtml(filter.value)}”` : ''}
      <button type="button" aria-label="Remove ${escapeAttr(filter.tag)}" data-remove="${index}">×</button>
    </span>`).join('');
  tagFilterList.querySelectorAll('[data-remove]').forEach(button => {
    button.onclick = () => {
      tagFilters.splice(Number(button.dataset.remove), 1);
      renderFilters();
    };
  });
}

function addCurrentFilter() {
  const tag = canonicalTag();
  const operator = operatorInput.value;
  const value = valueInput.value.trim();
  if (!tag) {
    toast('Choose a tag first', true);
    return false;
  }
  if (['contains', 'equals', 'starts_with'].includes(operator) && !value) {
    toast('Enter a value for this match type', true);
    return false;
  }
  if (!tagFilters.some(filter => filter.tag === tag && filter.operator === operator && filter.value === (value || null))) {
    tagFilters.push({ tag, operator, value: value || null });
  }
  tagInput.value = '';
  valueInput.value = '';
  operatorInput.value = 'exists';
  renderFilters();
  return true;
}

async function loadSuggestions() {
  try {
    const query = tagInput.value.trim();
    const data = await api('/api/tags/catalog?' + new URLSearchParams({ q: query, limit: 80 }));
    availableTagDetails = data.items;
    tagSuggestions.innerHTML = data.items.map(item =>
      `<option value="${escapeAttr(item.keyword || item.tag)}" label="${escapeAttr(`${item.tag} — ${item.name} [${item.vr}] [${item.category}]`)}"></option>`
    ).join('');
  } catch (error) {
    // Suggestions must not interrupt a search.
  }
}

async function fetchCurrentPage(page) {
  selectedIds.clear();
  if (currentSearch.mode === 'basic') {
    const params = new URLSearchParams({
      q: currentSearch.criteria.q,
      page: String(page),
      page_size: String(currentPageSize()),
    });
    render(await api('/api/search?' + params));
    history.replaceState({}, '', `/search?q=${encodeURIComponent(currentSearch.criteria.q)}`);
    return;
  }
  const payload = { ...currentSearch.criteria, page, page_size: currentPageSize() };
  render(await api('/api/search/advanced', { method: 'POST', body: JSON.stringify(payload) }));
  history.replaceState({}, '', `/search?q=${encodeURIComponent(queryInput.value)}&advanced=1`);
}

async function basicSearch(page = 1) {
  currentSearch = { mode: 'basic', criteria: { q: queryInput.value } };
  try {
    await fetchCurrentPage(page);
  } catch (error) {
    toast(error.message, true);
  }
}

async function advancedSearch(page = 1) {
  const currentTag = canonicalTag();
  const operator = operatorInput.value;
  const currentValue = valueInput.value.trim();
  if (currentTag && ['contains', 'equals', 'starts_with'].includes(operator) && !currentValue) {
    toast('Enter a value for this match type', true);
    return;
  }
  const filters = [...tagFilters];
  if (currentTag && !filters.some(filter => filter.tag === currentTag && filter.operator === operator && filter.value === (currentValue || null))) {
    filters.push({ tag: currentTag, operator, value: currentValue || null });
  }
  currentSearch = {
    mode: 'advanced',
    criteria: {
      q: queryInput.value,
      tag_filters: filters,
      modality: document.getElementById('modality').value,
      date_from: document.getElementById('date_from').value,
      date_to: document.getElementById('date_to').value,
      errors_only: errorsOnly.checked,
      duplicate_sop: duplicateSop.checked,
    },
  };
  try {
    await fetchCurrentPage(page);
  } catch (error) {
    toast(error.message, true);
  }
}

function loadPreset() {
  const preset = presets[presetSelect.value];
  if (!preset) {
    toast('Choose a search preset first', true);
    return;
  }
  const primaryFilter = preset.filters?.[0] || {};
  queryInput.value = preset.query || '';
  tagInput.value = preset.tag || primaryFilter.tag || '';
  operatorInput.value = preset.operator || primaryFilter.operator || 'exists';
  valueInput.value = preset.value || primaryFilter.value || '';
  document.getElementById('modality').value = preset.modality || '';
  document.getElementById('date_from').value = preset.dateFrom || (preset.recentDays ? dateOffset(-preset.recentDays) : '');
  document.getElementById('date_to').value = preset.dateTo || (preset.recentDays ? dateOffset(0) : '');
  errorsOnly.checked = Boolean(preset.errorsOnly);
  duplicateSop.checked = Boolean(preset.duplicateSop);
  tagFilters = (preset.filters || []).map(filter => ({ ...filter, value: filter.value || null }));
  renderFilters();
  advancedPanel.open = true;
  presetDescription.textContent = preset.description;
  toast('Search details filled. Review them, then run the search.');
}

async function submitBulkEdit(event) {
  event.preventDefault();
  if (!selectedIds.size) {
    toast('Select at least one valid result', true);
    return;
  }
  const value = bulkValue.value.trim();
  if (!value) {
    toast('Enter a replacement value', true);
    return;
  }
  const selectedCount = selectedIds.size;
  if (!window.confirm(`Update ${selectedCount} indexed result${selectedCount === 1 ? '' : 's'}? Original DICOM files will not be changed.`)) return;
  bulkApply.disabled = true;
  try {
    const response = await api('/api/search/results/bulk-metadata', {
      method: 'POST',
      body: JSON.stringify({
        file_ids: [...selectedIds],
        field: document.getElementById('bulk-field').value,
        value,
      }),
    });
    toast(`Updated ${response.updated} indexed result${response.updated === 1 ? '' : 's'}.`);
    await fetchCurrentPage(currentPage);
  } catch (error) {
    toast(error.message, true);
    updateSelection();
  }
}

form.onsubmit = event => {
  event.preventDefault();
  basicSearch();
};
advancedGo.onclick = () => advancedSearch();
addTagFilter.onclick = addCurrentFilter;
tagInput.oninput = () => {
  clearTimeout(suggestionTimer);
  suggestionTimer = setTimeout(loadSuggestions, 160);
};
tagInput.onfocus = loadSuggestions;
tagInput.onchange = () => {
  const selectedTag = canonicalTag().toLowerCase();
  const details = availableTagDetails.find(item =>
    (item.keyword || '').toLowerCase() === selectedTag || item.tag.toLowerCase() === selectedTag
  );
  if (!valueInput.value.trim()) operatorInput.value = 'exists';
  valueInput.placeholder = details ? `Value for ${details.keyword || details.tag} (${details.vr}); optional for exists` : 'Value to match; optional for exists/missing';
};
valueInput.oninput = () => {
  if (valueInput.value.trim() && ['exists', 'missing'].includes(operatorInput.value)) operatorInput.value = 'contains';
  else if (!valueInput.value.trim() && operatorInput.value === 'contains') operatorInput.value = 'exists';
};
presetSelect.onchange = () => {
  presetDescription.textContent = presets[presetSelect.value]?.description || 'Presets fill the query builder; review or adjust criteria before running.';
};
document.getElementById('load-preset').onclick = loadPreset;
selectVisible.onchange = () => {
  for (const id of visibleIds) {
    if (selectVisible.checked) selectedIds.add(id);
    else selectedIds.delete(id);
  }
  updateSelection();
};
bulkEditForm.onsubmit = submitBulkEdit;
previousPage.onclick = () => fetchCurrentPage(Math.max(1, currentPage - 1)).catch(error => toast(error.message, true));
nextPage.onclick = () => fetchCurrentPage(currentPage + 1).catch(error => toast(error.message, true));
pageSizeInput.onchange = () => fetchCurrentPage(1).catch(error => toast(error.message, true));
window.addEventListener('dicom-tags-updated', () => {
  fetchCurrentPage(currentPage).catch(error => toast(error.message, true));
});

const params = new URLSearchParams(location.search);
queryInput.value = params.get('q') || '';
if (params.has('tag')) {
  tagInput.value = params.get('tag');
  operatorInput.value = params.get('operator') || 'exists';
  valueInput.value = params.get('value') || '';
  if (valueInput.value && operatorInput.value === 'exists') operatorInput.value = 'contains';
  document.getElementById('modality').value = params.get('modality') || '';
  document.getElementById('date_from').value = params.get('date_from') || '';
  document.getElementById('date_to').value = params.get('date_to') || '';
  advancedPanel.open = true;
  if (params.get('run') === '1') advancedSearch();
} else {
  basicSearch();
}
