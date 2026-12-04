async function api(url, options = {}) {
  const request = { ...options, headers: { 'Content-Type': 'application/json', ...(options.headers || {}) } };
  const response = await fetch(url, request);
  if (!response.ok) {
    let data = {};
    try { data = await response.json(); } catch {}
    throw new Error(data.detail || `${response.status} ${response.statusText}`);
  }
  return response.headers.get('content-type')?.includes('application/json') ? response.json() : response;
}

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, character => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[character]));
}
function escapeAttr(value) { return escapeHtml(value); }

function toast(message, error = false) {
  const element = document.getElementById('toast');
  element.textContent = message;
  element.className = error ? 'toast-error' : '';
  element.style.display = 'block';
  setTimeout(() => { element.style.display = 'none'; }, 4500);
}

async function copyText(text) {
  try { await navigator.clipboard.writeText(text); toast('Copied'); }
  catch { toast('Copy failed', true); }
}

const currentPath = window.location.pathname;
document.querySelectorAll('header nav a').forEach(link => {
  if (link.pathname === currentPath) {
    link.classList.add('active');
    link.setAttribute('aria-current', 'page');
  }
});
