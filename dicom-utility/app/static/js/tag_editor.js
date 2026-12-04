const tagEditor = document.querySelector('.tag-editor');

if (tagEditor) {
  const form = tagEditor.querySelector('.dicom-tag-edit-form');
  const operationInput = tagEditor.querySelector('.tag-edit-operation');
  const identifierInput = tagEditor.querySelector('.tag-edit-identifier');
  const suggestions = tagEditor.querySelector('#tag-edit-suggestions');
  const vrInput = tagEditor.querySelector('.tag-edit-vr');
  const valueInput = tagEditor.querySelector('.tag-edit-value');
  const submitButton = tagEditor.querySelector('.tag-edit-submit');
  const restoreButton = tagEditor.querySelector('.tag-edit-restore');
  let tagDetails = [];
  let suggestionTimer;

  function selectionIds() {
    if (tagEditor.dataset.scope === 'single') return [Number(tagEditor.dataset.fileId)];
    return [...document.querySelectorAll('.result-select:checked')].map(input => Number(input.dataset.id));
  }

  function selectedTag() {
    return identifierInput.value.trim().split(' — ')[0].trim();
  }

  function syncEditor() {
    const remove = operationInput.value === 'remove';
    valueInput.disabled = remove;
    valueInput.required = !remove;
    valueInput.placeholder = remove ? 'Not needed for remove' : 'Use \\ between multiple values';
    submitButton.textContent = remove ? 'Remove tag from source' : 'Apply tag edit to source';
    submitButton.disabled = tagEditor.dataset.scope !== 'single' && selectionIds().length === 0;
  }

  async function loadTagSuggestions() {
    try {
      const data = await api('/api/tags/catalog?' + new URLSearchParams({ q: identifierInput.value.trim(), limit: 100 }));
      tagDetails = data.items;
      suggestions.innerHTML = tagDetails.map(item =>
        `<option value="${escapeAttr(item.keyword || item.tag)}" label="${escapeAttr(`${item.tag} — ${item.name} [${item.vr}]`)}"></option>`
      ).join('');
    } catch (error) {
      // Catalog suggestions are optional; the server still validates the tag.
    }
  }

  function resolveSelectedTag() {
    const value = selectedTag().toLowerCase();
    const details = tagDetails.find(item =>
      (item.keyword || '').toLowerCase() === value || item.tag.toLowerCase() === value
    );
    vrInput.value = details?.vr || '';
    valueInput.placeholder = operationInput.value === 'remove'
      ? 'Not needed for remove'
      : details ? `Value for ${details.keyword || details.tag} (${details.vr})` : 'Use \\ between multiple values';
  }

  async function submitEdit(event) {
    event.preventDefault();
    const fileIds = selectionIds();
    const operation = operationInput.value;
    const tag = selectedTag();
    const value = valueInput.value.trim();
    if (!fileIds.length) {
      toast('Select at least one valid result first', true);
      return;
    }
    if (fileIds.length > 100) {
      toast('Edit up to 100 DICOM files per batch', true);
      return;
    }
    if (!tag) {
      toast('Choose a standard DICOM tag first', true);
      return;
    }
    if (operation !== 'remove' && !value) {
      toast('Enter a tag value', true);
      return;
    }
    const action = operation === 'remove' ? 'remove' : operation === 'add' ? 'add' : operation === 'update' ? 'update' : 'set';
    if (!window.confirm(`${action[0].toUpperCase()}${action.slice(1)} ${tag} in ${fileIds.length} source DICOM file${fileIds.length === 1 ? '' : 's'}? A verified original backup will be created first.`)) return;

    submitButton.disabled = true;
    try {
      const result = await api('/api/dicom/tags/edit', {
        method: 'POST',
        body: JSON.stringify({ file_ids: fileIds, operation, tag, value: operation === 'remove' ? null : value, vr: vrInput.value || null }),
      });
      sessionStorage.setItem('last_dicom_edit_backup', result.backup_id);
      restoreButton.hidden = false;
      const pastTense = { add: 'Added', update: 'Updated', set: 'Set', remove: 'Removed' }[operation];
      toast(`${pastTense} ${result.keyword} in ${result.updated} source file${result.updated === 1 ? '' : 's'}. Backup created.`);
      if (tagEditor.dataset.scope === 'single') {
        window.setTimeout(() => window.location.reload(), 500);
      } else {
        window.dispatchEvent(new Event('dicom-tags-updated'));
      }
    } catch (error) {
      toast(error.message, true);
    } finally {
      syncEditor();
    }
  }

  async function restoreLastEdit() {
    const backupId = sessionStorage.getItem('last_dicom_edit_backup');
    if (!backupId) {
      restoreButton.hidden = true;
      return;
    }
    if (!window.confirm('Restore the original source DICOM file(s) from the last edit backup?')) return;
    restoreButton.disabled = true;
    try {
      const result = await api(`/api/dicom/tags/restore/${encodeURIComponent(backupId)}`, { method: 'POST' });
      sessionStorage.removeItem('last_dicom_edit_backup');
      restoreButton.hidden = true;
      toast(`Restored ${result.restored} source file${result.restored === 1 ? '' : 's'} and refreshed the index.`);
      if (tagEditor.dataset.scope === 'single') window.setTimeout(() => window.location.reload(), 500);
      else window.dispatchEvent(new Event('dicom-tags-updated'));
    } catch (error) {
      toast(error.message, true);
    } finally {
      restoreButton.disabled = false;
    }
  }

  identifierInput.oninput = () => {
    clearTimeout(suggestionTimer);
    suggestionTimer = setTimeout(loadTagSuggestions, 160);
  };
  identifierInput.onfocus = loadTagSuggestions;
  identifierInput.onchange = resolveSelectedTag;
  operationInput.onchange = syncEditor;
  document.addEventListener('change', event => {
    if (event.target.matches('.result-select, #select-visible')) syncEditor();
  });
  form.onsubmit = submitEdit;
  restoreButton.onclick = restoreLastEdit;
  restoreButton.hidden = !sessionStorage.getItem('last_dicom_edit_backup');
  syncEditor();
}
