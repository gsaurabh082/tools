const datasetForm = document.getElementById('dataset-form');
const conditionsHost = document.getElementById('dataset-tag-conditions');
const matchCount = document.getElementById('dataset-match-count');
const message = document.getElementById('dataset-message');
const examples = document.getElementById('dataset-examples');
const previewButton = document.getElementById('preview-dataset');
const createButton = document.getElementById('create-dataset');
const parentInput = document.getElementById('output-parent');
const outputName = document.getElementById('output-name');
let conditions = [];
let suggestionTimer;
let previewCriteriaKey = null;
let previewMatched = 0;

function criteriaValue() {
  return {
    q: document.getElementById('dataset-query').value.trim(),
    modality: document.getElementById('dataset-modality').value.trim(),
    date_from: document.getElementById('dataset-date-from').value || null,
    date_to: document.getElementById('dataset-date-to').value || null,
    tag_filters: conditions
      .filter(row => row.tag.trim())
      .map(row => ({ tag: row.tag.trim(), operator: row.operator, value: row.value.trim() || null })),
  };
}

function criteriaKey() { return JSON.stringify(criteriaValue()); }

function destinationPath() {
  const rawParent = parentInput.value.trim();
  const separator = rawParent.includes('\\') ? '\\' : '/';
  const parent = rawParent.replace(/[\\/]+$/, '') || separator;
  const name = outputName.value.trim();
  if (!parent || !name) return '';
  return `${parent}${parent === separator ? '' : separator}${name}`;
}

function destinationError() {
  const name = outputName.value.trim();
  if (!parentInput.value.trim()) return 'Choose an existing parent folder for the new dataset.';
  if (!name) return 'Enter a name for the new dataset folder.';
  if (/[<>:"/\\|?*\x00-\x1f]/.test(name) || /[. ]$/.test(name) || name === '.' || name === '..') {
    return 'Use a folder name without reserved path characters or a trailing dot or space.';
  }
  return '';
}

function refreshCreateButton() {
  createButton.disabled = !previewCriteriaKey
    || previewCriteriaKey !== criteriaKey()
    || previewMatched < 1
    || previewMatched > 20000
    || Boolean(destinationError());
}

function invalidatePreview() {
  previewCriteriaKey = null;
  previewMatched = 0;
  matchCount.textContent = 'Preview required';
  matchCount.className = 'match-count';
  message.textContent = 'Filters changed. Preview the new selection before creating the copy.';
  examples.replaceChildren();
  refreshCreateButton();
}

function renderConditions() {
  conditionsHost.innerHTML = conditions.map((condition, index) => `
    <div class="dataset-tag-row" data-condition="${index}">
      <label>Tag<input class="condition-tag" list="dataset-tag-suggestions" value="${escapeAttr(condition.tag)}" placeholder="CTDIvol or 0018,9345" maxlength="128"></label>
      <label>Match<select class="condition-operator">
        ${[['exists','exists'],['missing','missing'],['contains','contains'],['equals','equals'],['starts_with','starts with']].map(([value,label])=>`<option value="${value}" ${condition.operator===value?'selected':''}>${label}</option>`).join('')}
      </select></label>
      <label class="condition-value-label">Value<input class="condition-value" value="${escapeAttr(condition.value)}" placeholder="Value to match"></label>
      <button type="button" class="secondary condition-remove" aria-label="Remove tag condition">Remove</button>
    </div>`).join('');
  conditionsHost.querySelectorAll('.dataset-tag-row').forEach(row => {
    const index = Number(row.dataset.condition);
    const tag = row.querySelector('.condition-tag');
    const operator = row.querySelector('.condition-operator');
    const value = row.querySelector('.condition-value');
    const update = () => {
      conditions[index] = { tag: tag.value, operator: operator.value, value: value.value };
      value.disabled = ['exists', 'missing'].includes(operator.value);
      invalidatePreview();
    };
    tag.addEventListener('input', () => {
      clearTimeout(suggestionTimer);
      suggestionTimer = setTimeout(loadTagSuggestions, 180);
      update();
    });
    operator.addEventListener('change', update);
    value.addEventListener('input', update);
    value.disabled = ['exists', 'missing'].includes(operator.value);
    row.querySelector('.condition-remove').onclick = () => {
      conditions.splice(index, 1);
      renderConditions();
      invalidatePreview();
    };
  });
}

async function loadTagSuggestions() {
  try {
    const input = document.activeElement;
    const query = input?.classList?.contains('condition-tag') ? input.value.trim() : '';
    const data = await api('/api/tags/catalog?' + new URLSearchParams({ q: query, limit: 80 }));
    document.getElementById('dataset-tag-suggestions').innerHTML = data.items
      .map(item => `<option value="${escapeAttr(item.keyword || item.tag)}" label="${escapeAttr(`${item.tag} — ${item.name} [${item.vr}]`)}"></option>`)
      .join('');
  } catch { /* Suggestions are optional; manual tag entry still works. */ }
}

async function chooseParent() {
  const button = document.getElementById('browse-output');
  button.disabled = true;
  try {
    const result = await api('/api/system/select-output-parent', { method: 'POST' });
    if (result.path) {
      parentInput.value = result.path;
      refreshCreateButton();
    }
  } catch (error) {
    toast(error.message, true);
  } finally {
    button.disabled = false;
  }
}

async function previewDataset() {
  const criteria = criteriaValue();
  const requestedKey = JSON.stringify(criteria);
  const missingValue = criteria.tag_filters.some(filter =>
    ['contains', 'equals', 'starts_with'].includes(filter.operator) && !filter.value,
  );
  if (missingValue) {
    toast('Enter a value for every contains, equals, or starts with tag condition.', true);
    return;
  }
  if (!criteria.q && !criteria.modality && !criteria.date_from && !criteria.date_to && !criteria.tag_filters.length) {
    toast('Add at least one query or tag condition first.', true);
    return;
  }
  previewButton.disabled = true;
  matchCount.textContent = 'Checking…';
  message.textContent = 'Matching your filters against the local index.';
  try {
    const result = await api('/api/datasets/prepare/preview', {
      method: 'POST',
      body: JSON.stringify({ criteria }),
    });
    if (criteriaKey() !== requestedKey) {
      invalidatePreview();
      return;
    }
    previewCriteriaKey = JSON.stringify(criteria);
    previewMatched = result.matched;
    matchCount.textContent = `${Number(result.matched).toLocaleString()} matching file${result.matched === 1 ? '' : 's'}`;
    matchCount.className = `match-count ${result.matched > result.maximum_files ? 'match-limit' : result.matched ? 'match-ready' : 'match-empty'}`;
    message.textContent = result.matched > result.maximum_files
      ? `The current selection is over the ${Number(result.maximum_files).toLocaleString()} file limit. Add filters to narrow it.`
      : result.matched
        ? 'Review the sample, choose a new output folder, then create the copy.'
        : 'No valid, indexed DICOM files match. Adjust the filters and preview again.';
    examples.innerHTML = result.examples.map(item => `
      <div class="dataset-example"><span>${escapeHtml(item.file_name)}</span><small>${escapeHtml(item.modality || 'Modality not set')} · ${escapeHtml(item.study_date || 'Date not set')}</small></div>`).join('');
    refreshCreateButton();
  } catch (error) {
    matchCount.textContent = 'Preview failed';
    message.textContent = error.message;
    previewCriteriaKey = null;
    refreshCreateButton();
  } finally {
    previewButton.disabled = false;
  }
}

async function createDataset(event) {
  event.preventDefault();
  const folderError = destinationError();
  if (folderError) { toast(folderError, true); return; }
  if (previewCriteriaKey !== criteriaKey()) { toast('Preview the current filters before creating a copy.', true); return; }
  if (!window.confirm(`Create a new copy of ${previewMatched.toLocaleString()} DICOM files in “${outputName.value.trim()}”? Source files will remain unchanged.`)) return;
  createButton.disabled = true;
  previewButton.disabled = true;
  message.textContent = 'Copying files and verifying each copy against its indexed hash…';
  try {
    const result = await api('/api/datasets/prepare', {
      method: 'POST',
      body: JSON.stringify({ destination_path: destinationPath(), criteria: criteriaValue() }),
    });
    message.textContent = `Created “${result.folder_name}” with ${Number(result.copied).toLocaleString()} files. Source files were not changed.`;
    matchCount.textContent = 'Copy complete';
    matchCount.className = 'match-count match-ready';
    toast(`Dataset copy created: ${result.folder_name}`);
    previewCriteriaKey = null;
  } catch (error) {
    message.textContent = error.message;
    toast(error.message, true);
    refreshCreateButton();
  } finally {
    previewButton.disabled = false;
  }
}

document.getElementById('add-dataset-tag').onclick = () => {
  conditions.push({ tag: '', operator: 'exists', value: '' });
  renderConditions();
  invalidatePreview();
  conditionsHost.lastElementChild?.querySelector('.condition-tag')?.focus();
};
document.getElementById('browse-output').onclick = chooseParent;
previewButton.onclick = previewDataset;
datasetForm.onsubmit = createDataset;
datasetForm.addEventListener('input', event => {
  if (event.target.matches('#dataset-query, #dataset-modality, #dataset-date-from, #dataset-date-to')) invalidatePreview();
});
datasetForm.addEventListener('change', event => {
  if (event.target.matches('#dataset-query, #dataset-modality, #dataset-date-from, #dataset-date-to')) invalidatePreview();
});
parentInput.addEventListener('input', refreshCreateButton);
outputName.addEventListener('input', refreshCreateButton);
