(() => {
  "use strict";

  const state = {
    chains: [],
    runs: [],
    config: null,
    localProjects: [],  // from /api/local-projects, used by the project/branch picker
    editingChain: null, // { id|null, name, steps: [...] } while the modal is open
    openLogs: new Set(), // step-log element ids currently expanded, survives the 4s poll re-render
  };

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

  async function api(method, path, body, extraHeaders) {
    const response = await fetch(path, {
      method,
      headers: {
        "Content-Type": "application/json",
        ...(extraHeaders || {}),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    let payload = null;
    try {
      payload = await response.json();
    } catch (_) {
      payload = null;
    }
    if (!response.ok) {
      const detail = (payload && payload.detail) || `Request failed (${response.status})`;
      throw new Error(detail);
    }
    return payload;
  }

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[ch]));
  }

  function timeAgo(iso) {
    if (!iso) return "";
    const diffMs = Date.now() - new Date(iso).getTime();
    const mins = Math.round(diffMs / 60000);
    if (mins < 1) return "just now";
    if (mins < 60) return `${mins}m ago`;
    const hours = Math.round(mins / 60);
    if (hours < 24) return `${hours}h ago`;
    return `${Math.round(hours / 24)}d ago`;
  }

  // ---------------------------------------------------------------- Nav

  function switchView(view) {
    state.view = view;
    $$(".nav-item").forEach((btn) => btn.classList.toggle("active", btn.dataset.view === view));
    $$(".view").forEach((section) => section.classList.toggle("hidden", section.id !== `view-${view}`));
    $("#view-title").textContent = { chains: "Chains", runs: "Runs", merges: "Merge tracker", settings: "Settings" }[view];
    const onChains = view === "chains";
    $("#new-chain-btn").classList.toggle("hidden", !onChains);
    $("#templates-btn").style.display = onChains ? "" : "none";
  }

  $$(".nav-item").forEach((btn) => btn.addEventListener("click", () => {
    switchView(btn.dataset.view);
    if (btn.dataset.view === "merges") loadMergeTracker();
  }));

  // ---------------------------------------------------------------- Merge tracker
  // Read-only. Fetched on demand (tab open / Refresh), not on the 4s runs poll,
  // because every refresh makes live GitLab API calls.

  const HEALTH_BADGE = {
    merged: ["badge-completed", "Merged"],
    ready: ["badge-running", "Ready"],
    pending: ["badge-paused_for_merge", "Pending"],
    blocked: ["badge-paused_failed", "Blocked"],
    error: ["badge-paused_failed", "Error"],
    closed: ["badge-cancelled", "Closed"],
  };

  function mergeFilterMatches(item, filter) {
    if (filter === "merged") return item.health === "merged";
    if (filter === "open") return item.health !== "merged" && item.health !== "closed";
    if (filter === "blocked") return item.health === "blocked" || item.health === "error";
    return true;
  }

  function renderMergeRollup() {
    const root = $("#merges-list");
    const groups = state.mergeRollup || [];
    if (!groups.length) {
      root.innerHTML = '<p class="hint">No merge requests to show. Link MRs to chain steps to track them here.</p>';
      return;
    }
    root.innerHTML = groups.map((g) => {
      const [cls, label] = g.complete ? HEALTH_BADGE.merged
        : g.blocked ? HEALTH_BADGE.blocked : HEALTH_BADGE.pending;
      const pct = g.total ? Math.round((g.merged / g.total) * 100) : 0;
      const projects = (g.projects || []).map((p) =>
        `<li>${escapeHtml(p.project_path)}: ${escapeHtml(p.merged)}/${escapeHtml(p.total)} merged</li>`).join("");
      return `<div class="card">
        <span class="badge ${cls}">${g.complete ? "Complete" : label}</span>
        <h3>${escapeHtml(g.target_branch)}</h3>
        <div class="card-meta">${escapeHtml(g.merged)}/${escapeHtml(g.total)} merged (${pct}%)
          · ${escapeHtml(g.pending)} pending · ${escapeHtml(g.blocked)} blocked/error</div>
        <ul class="hint">${projects}</ul>
      </div>`;
    }).join("");
  }

  function renderMergeTracker() {
    if ($("#merges-mode").value === "release") {
      renderMergeRollup();
      return;
    }
    const filter = $("#merges-filter").value;
    const items = (state.mergeTracker || []).filter((item) => mergeFilterMatches(item, filter));
    const root = $("#merges-list");
    if (!items.length) {
      root.innerHTML = '<p class="hint">No merge requests to show. Link MRs to chain steps to track them here.</p>';
      return;
    }
    root.innerHTML = items.map((item) => {
      const [cls, label] = HEALTH_BADGE[item.health] || HEALTH_BADGE.pending;
      const usedBy = (item.used_by || []).map((u) => `${escapeHtml(u.chain)} › ${escapeHtml(u.step)}`).join("<br>");
      const target = item.on_target_branch === true ? " (on target branch)"
        : item.on_target_branch === false ? " (NOT on target branch yet)" : "";
      const details = item.error
        ? `<span class="hint error">${escapeHtml(item.error)}</span>`
        : `<span class="hint">${escapeHtml(item.source_branch || "?")} → ${escapeHtml(item.target_branch || "?")}${escapeHtml(target)}
            · merge status: ${escapeHtml(item.merge_status || "unknown")}
            · pipeline: ${escapeHtml(item.pipeline_status || "none")}
            ${item.has_conflicts ? " · <strong>conflicts</strong>" : ""}
            ${item.merged_at ? " · merged " + escapeHtml(timeAgo(item.merged_at)) : ""}</span>`;
      const link = /^https?:\/\//.test(item.web_url || item.mr_url || "") ? (item.web_url || item.mr_url) : "";
      return `<div class="card">
        <span class="badge ${cls}">${label}</span>
        <h3>${link ? `<a href="${escapeHtml(link)}" target="_blank" rel="noopener">` : ""}${escapeHtml(item.title || `${item.project_path} !${item.iid}`)}${link ? "</a>" : ""}</h3>
        <div class="card-meta">${escapeHtml(item.project_path)} !${escapeHtml(item.iid)}</div>
        ${details}
        <div class="card-meta" style="margin-top:8px">Used by:<br>${usedBy}</div>
      </div>`;
    }).join("");
  }

  const MERGE_LIVE_INTERVAL_MS = 30000;

  async function loadMergeTracker() {
    // One request at a time: a slow GitLab response must not stack up polls.
    if (state.mergeLoading) return;
    state.mergeLoading = true;
    try {
      await loadMergeTrackerOnce();
    } finally {
      state.mergeLoading = false;
    }
  }

  async function loadMergeTrackerOnce() {
    const statusEl = $("#merges-status");
    statusEl.className = "hint";
    statusEl.textContent = "Loading from GitLab...";
    try {
      const data = await api("GET", "/api/merge-tracker");
      state.mergeTracker = data.items || [];
      state.mergeRollup = data.rollup || [];
      statusEl.textContent = data.note || `Updated ${new Date().toLocaleTimeString()}`;
      renderMergeTracker();
    } catch (err) {
      statusEl.className = "hint error";
      statusEl.textContent = err.message;
    }
  }

  $("#merges-refresh-btn").addEventListener("click", loadMergeTracker);

  // Live mode: poll only while this tab is the open view AND the browser tab is
  // visible, so an idle dashboard makes zero GitLab calls.
  setInterval(() => {
    if (state.view === "merges" && $("#merges-live").checked && !document.hidden) {
      loadMergeTracker();
    }
  }, MERGE_LIVE_INTERVAL_MS);
  $("#merges-filter").addEventListener("change", renderMergeTracker);
  $("#merges-mode").addEventListener("change", () => {
    // The status filter only applies to the list view.
    $("#merges-filter").style.display = $("#merges-mode").value === "list" ? "" : "none";
    renderMergeTracker();
  });

  // ---------------------------------------------------------------- Config / status

  async function loadConfig() {
    state.config = await api("GET", "/api/config");
    const c = state.config;
    $("#jenkins-dot").classList.toggle("live", c.jenkins_authenticated === true);
    $("#jenkins-dot").classList.toggle("configured", c.jenkins_configured && c.jenkins_authenticated !== true);
    $("#jenkins-dot").classList.toggle("error", c.jenkins_authenticated === false && c.jenkins_configured);
    $("#jenkins-status-text").textContent = c.jenkins_authenticated === true
      ? `Jenkins: ${c.jenkins_user}`
      : c.jenkins_configured ? "Jenkins credentials saved (not tested)" : "Jenkins login required (Settings)";
    $("#gitlab-dot").classList.toggle("live", c.gitlab_authenticated === true);
    $("#gitlab-dot").classList.toggle("configured", c.gitlab_configured && c.gitlab_authenticated !== true);
    $("#gitlab-dot").classList.toggle("error", c.gitlab_authenticated === false && c.gitlab_configured);
    $("#gitlab-status-text").textContent = c.gitlab_authenticated === true
      ? `GitLab: ${c.gitlab_username}`
      : c.gitlab_configured ? "GitLab token saved (not tested)" : "GitLab not configured";

    $("#cfg-jenkins-user").value = c.jenkins_user || "";
    $("#cfg-poll-seconds").value = c.poll_seconds;
    $("#cfg-max-retries").value = c.max_retries;
    $("#cfg-retry-delay").value = c.retry_delay_seconds;
  }

  $("#settings-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const statusEl = $("#settings-status");
    statusEl.textContent = "Saving...";
    statusEl.className = "hint";
    try {
      await api("PUT", "/api/config", {
        jenkins_user: $("#cfg-jenkins-user").value.trim(),
        jenkins_token: $("#cfg-jenkins-token").value,
        gitlab_token: $("#cfg-gitlab-token").value,
        poll_seconds: Number($("#cfg-poll-seconds").value),
        max_retries: Number($("#cfg-max-retries").value),
        retry_delay_seconds: Number($("#cfg-retry-delay").value),
      }, { "X-Jenkins-Chain-Action": "save-config" });
      $("#cfg-jenkins-token").value = "";
      $("#cfg-gitlab-token").value = "";
      statusEl.textContent = "Settings saved. Test each login to confirm access.";
      statusEl.className = "hint ok";
      $("#jenkins-login-test-status").textContent = "";
      $("#jenkins-login-test-status").className = "hint";
      $("#gitlab-login-test-status").textContent = "";
      $("#gitlab-login-test-status").className = "hint";
      await loadConfig();
    } catch (err) {
      statusEl.textContent = err.message;
      statusEl.className = "hint error";
    }
  });

  $("#test-jenkins-login-btn").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    const statusEl = $("#jenkins-login-test-status");
    if (
      $("#cfg-jenkins-token").value.trim()
      || $("#cfg-jenkins-user").value.trim() !== (state.config?.jenkins_user || "")
    ) {
      statusEl.className = "hint";
      statusEl.textContent = "Save the new credentials first, then test the login.";
      return;
    }
    statusEl.className = "hint";
    statusEl.textContent = "Checking Jenkins login…";
    button.disabled = true;
    try {
      const result = await api("GET", "/api/jenkins/test-login");
      statusEl.className = result.authenticated ? "hint ok" : "hint error";
      statusEl.textContent = result.message;
      state.config.jenkins_authenticated = result.authenticated;
      $("#jenkins-dot").classList.toggle("live", result.authenticated);
      $("#jenkins-dot").classList.toggle("configured", !result.authenticated && state.config.jenkins_configured);
      $("#jenkins-dot").classList.toggle("error", !result.authenticated && state.config.jenkins_configured);
      $("#jenkins-status-text").textContent = result.authenticated
        ? `Jenkins: ${result.username}`
        : "Jenkins login failed (Settings)";
    } catch (err) {
      statusEl.className = "hint error";
      statusEl.textContent = err.message;
    } finally {
      button.disabled = false;
    }
  });

  $("#test-gitlab-login-btn").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    const statusEl = $("#gitlab-login-test-status");
    if ($("#cfg-gitlab-token").value.trim()) {
      statusEl.className = "hint";
      statusEl.textContent = "Save the new token first, then test the login.";
      return;
    }
    statusEl.className = "hint";
    statusEl.textContent = "Checking GitLab login…";
    button.disabled = true;
    try {
      const result = await api("GET", "/api/gitlab/test-login");
      statusEl.className = result.authenticated ? "hint ok" : "hint error";
      statusEl.textContent = result.message;
      state.config.gitlab_authenticated = result.authenticated;
      state.config.gitlab_username = result.username || null;
      $("#gitlab-dot").classList.toggle("live", result.authenticated);
      $("#gitlab-dot").classList.toggle("configured", !result.authenticated && state.config.gitlab_configured);
      $("#gitlab-dot").classList.toggle("error", !result.authenticated && state.config.gitlab_configured);
      $("#gitlab-status-text").textContent = result.authenticated
        ? `GitLab: ${result.username}`
        : "GitLab login failed (Settings)";
    } catch (err) {
      statusEl.className = "hint error";
      statusEl.textContent = err.message;
    } finally {
      button.disabled = false;
    }
  });

  // ---------------------------------------------------------------- Chains list

  async function loadChains() {
    const data = await api("GET", "/api/chains");
    state.chains = data.items || [];
    renderChains();
  }

  function renderChains() {
    const root = $("#chains-list");
    if (!state.chains.length) {
      root.innerHTML = `<div class="empty-state">No chains yet. Click "New chain" to link your first Jenkins jobs together.</div>`;
      return;
    }
    root.innerHTML = state.chains.map((chain) => `
      <div class="card" data-chain-id="${chain.id}">
        <h3>${escapeHtml(chain.name)}</h3>
        <div class="card-meta">${chain.steps.length} step${chain.steps.length === 1 ? "" : "s"}</div>
        <div class="step-chip-list">
          ${chain.steps.map((step, index) => `
            <div class="step-chip">
              <span class="step-order">${index + 1}</span>
              <span class="step-chip-name">${escapeHtml(step.name)}</span>
              <span class="mr-badge badge-blue">reuse if running</span>
              ${step.retry_enabled === false ? `<span class="mr-badge badge-amber">no retry</span>` : ""}
              ${step.gitlab ? `<span class="mr-badge">auto-merge</span>` : ""}
            </div>
          `).join("") || `<div class="hint">No steps.</div>`}
        </div>
        <div class="card-actions">
          <button class="button button-small run-chain-btn">Run</button>
          <button class="button button-secondary button-small edit-chain-btn">Edit</button>
          <button class="button button-secondary button-small delete-chain-btn">Delete</button>
        </div>
      </div>
    `).join("");

    $$(".run-chain-btn", root).forEach((btn) => btn.addEventListener("click", (e) => {
      const id = e.target.closest("[data-chain-id]").dataset.chainId;
      openRunModal(state.chains.find((c) => c.id === id));
    }));
    $$(".edit-chain-btn", root).forEach((btn) => btn.addEventListener("click", (e) => {
      const id = e.target.closest("[data-chain-id]").dataset.chainId;
      openChainEditor(state.chains.find((c) => c.id === id));
    }));
    $$(".delete-chain-btn", root).forEach((btn) => btn.addEventListener("click", async (e) => {
      const id = e.target.closest("[data-chain-id]").dataset.chainId;
      const chain = state.chains.find((c) => c.id === id);
      if (!confirm(`Delete chain "${chain.name}"? This does not affect past runs.`)) return;
      await api("DELETE", `/api/chains/${id}`);
      await loadChains();
    }));
  }

  $("#new-chain-btn").addEventListener("click", () => openChainEditor(null));

  // ---------------------------------------------------------------- Chain editor modal

  function _branchFromJobUrl(url) {
    if (!url) return null;
    try {
      const segments = new URL(url).pathname.replace(/\/$/, "").split("/").filter(Boolean);
      if (!segments.length) return null;
      let last = decodeURIComponent(segments[segments.length - 1]);
      if (/%2f/i.test(last)) last = decodeURIComponent(last);
      return last || null;
    } catch (_) { return null; }
  }

  function _newStep(overrides = {}) {
    return {
      name: "", jenkins_job_url: "",
      _mrUrl: "", _mrProjectHint: "", _hasMr: false,
      _buildParamsText: "{}",
      _project: null, _branch: null, _expanded: true,
      retry_enabled: true, max_retries: null, retry_delay_seconds: null,
      wait_for_existing_build: true,
      verify_commit_before_merge: true, wait_for_target_branch_update: true,
      ...overrides,
    };
  }

  function openChainEditor(chain) {
    state.editingChain = chain
      ? {
          id: chain.id, name: chain.name,
          steps: chain.steps.map((s) => _newStep({
            ...s,
            _buildParamsText: JSON.stringify(s.build_params || {}, null, 2),
            _mrUrl: s.gitlab?.mr_url || "",
            _mrProjectHint: s.gitlab?.project_path || "",
            _hasMr: !!(s.gitlab?.mr_url),
            _expanded: false,
          })),
        }
      : { id: null, name: "", steps: [] };
    renderModal(chainEditorHtml(), "modal-chain-editor");
    wireChainEditor();
  }

  function chainEditorHtml() {
    const chain = state.editingChain;
    return `
      <div class="modal-head">
        <div class="chain-editor-heading">
          <span class="editor-eyebrow">PIPELINE DESIGNER</span>
          <h2>${chain.id ? "Edit chain" : "Create a chain"}</h2>
          <p>Set up Jenkins jobs in the order they should run.</p>
        </div>
        <button type="button" id="modal-close" class="editor-close-btn" aria-label="Close editor">&times;</button>
      </div>
      <label class="editor-chain-name-label">
        <span>Chain name</span>
        <input type="text" id="chain-name-input" value="${escapeHtml(chain.name)}"
          placeholder="e.g. DoseWatch release/2026.3.0" />
      </label>
      <div class="chain-editor-scroll">
        <div class="step-list-heading">
          <div>
            <h3>Pipeline sequence</h3>
            <p>Steps run from top to bottom. Use the arrows to change their order.</p>
          </div>
          <span class="step-count-pill" id="chain-step-count"></span>
        </div>
        <div id="step-editor-list"></div>
      </div>
      <div class="editor-footer">
        <button type="button" class="button button-secondary" id="add-step-btn"><span aria-hidden="true">+</span> Add pipeline step</button>
        <div class="form-actions">
          <button type="button" class="button" id="save-chain-btn">Save chain</button>
          <span class="hint" id="chain-editor-status"></span>
        </div>
      </div>
    `;
  }

  // ---- Compact step card with inline expand ----

  function stepCardHtml(step, index, total) {
    const branch = _branchFromJobUrl(step.jenkins_job_url);
    const label = step.name || (branch ? step.jenkins_job_url.split("/job/").filter(Boolean).slice(-2, -1)[0] || "New step" : "New step");
    const badges = [
      step._hasMr ? `<span class="mr-badge">merge</span>` : "",
      `<span class="mr-badge badge-blue">reuse if running</span>`,
      step.retry_enabled === false ? `<span class="mr-badge badge-amber">no retry</span>` : "",
    ].filter(Boolean).join("");

    const projects = state.localProjects || [];
    const projectOpts = [`<option value="">— pick project —</option>`,
      ...projects.map((p) => `<option value="${escapeHtml(p.name)}"${step._project === p.name ? " selected" : ""}>${escapeHtml(p.name)}</option>`)
    ].join("");
    const selProject = projects.find((p) => p.name === step._project);
    const branchOpts = selProject
      ? [`<option value="">— branch —</option>`,
          ...selProject.branches.map((b) => `<option value="${escapeHtml(b)}"${step._branch === b ? " selected" : ""}>${escapeHtml(b)}</option>`)
        ].join("")
      : `<option value="">— branch —</option>`;

    return `
      <div class="step-card${step._expanded ? " expanded" : ""}" data-index="${index}">
        <div class="step-card-bar">
          <span class="step-num">${index + 1}</span>
          <div class="step-card-info">
            <span class="step-card-label">${escapeHtml(label)}</span>
            ${branch ? `<span class="step-card-sub">${escapeHtml(branch)}</span>` : ""}
          </div>
          <div class="step-card-badges">${badges}</div>
          <div class="step-card-btns">
            <button type="button" class="icon-btn move-up-btn" ${index === 0 ? "disabled" : ""} title="Move up">&uarr;</button>
            <button type="button" class="icon-btn move-down-btn" ${index === total - 1 ? "disabled" : ""} title="Move down">&darr;</button>
            <button type="button" class="icon-btn step-expand-btn" title="Configure">&#9881;</button>
            <button type="button" class="icon-btn remove-step-btn" title="Remove">&times;</button>
          </div>
        </div>

        <div class="step-expand-body${step._expanded ? "" : " hidden"}">
          <div class="step-form-grid">
          <div class="step-section">
            <div class="step-section-heading">
              <span class="section-icon" aria-hidden="true">01</span>
              <div><div class="step-section-title">Jenkins job</div><div class="step-section-help">Choose the job this step will run.</div></div>
            </div>
            ${projects.length ? `
              <div class="step-picker-row">
                <select class="step-project-select">${projectOpts}</select>
                <select class="step-branch-select"${!selProject ? " disabled" : ""}>${branchOpts}</select>
              </div>
            ` : ""}
            <input type="text" class="step-url-input"
              value="${escapeHtml(step.jenkins_job_url || "")}"
              placeholder="https://jenkins-dose.apps.ge-healthcare.net/job/DoseWatch/job/<job>/job/<branch>/" />
            <div class="step-search-bar">
              <input type="text" class="step-job-search-input" placeholder="search jobs by name…" />
              <button type="button" class="button button-secondary button-small search-job-btn">Search</button>
              <button type="button" class="button button-secondary button-small check-job-btn">Check</button>
            </div>
            <div class="search-results job-search-results hidden"></div>
            <span class="hint check-job-result"></span>
            <label class="step-label-field">
              Step label (auto-filled on Check)
              <input type="text" class="step-name-input" value="${escapeHtml(step.name || "")}" placeholder="e.g. dosewatch-all" />
            </label>
          </div>

          <div class="step-section">
            <div class="step-section-heading">
              <span class="section-icon section-icon-merge" aria-hidden="true">02</span>
              <div><div class="step-section-title">GitLab merge</div><div class="step-section-help">Optional: merge an MR after this build succeeds.</div></div>
            </div>
            <label class="inline-checkbox step-mr-toggle">
              <input type="checkbox" class="step-has-mr-input"${step._hasMr ? " checked" : ""} />
              <span>Merge a GitLab MR after this job succeeds</span>
            </label>
            <div class="step-mr-body${step._hasMr ? "" : " hidden"}">
              <input type="text" class="step-mr-input"
                value="${escapeHtml(step._mrUrl || "")}"
                placeholder="https://gitlab.apps.ge-healthcare.net/…/-/merge_requests/123" />
              <div class="step-search-bar">
                <input type="text" class="step-mr-project-input"
                  value="${escapeHtml(step._mrProjectHint || "")}"
                  placeholder="GitLab project path, e.g. pia_restricted/Installer/DoseWatch-Deliverables" />
                <input type="text" class="step-mr-search-input" placeholder="search open MRs…" />
                <button type="button" class="button button-secondary button-small search-mr-btn">Search</button>
                <button type="button" class="button button-secondary button-small check-mr-btn">Check</button>
              </div>
              <div class="search-results mr-search-results hidden"></div>
              <span class="hint check-mr-result"></span>
            </div>
          </div>
          </div>

          <details class="step-advanced">
            <summary>Advanced options</summary>
            <div class="step-advanced-body">
              <label class="step-build-params-label">Jenkins build parameters (JSON)
                <textarea class="step-build-params-input" rows="3" spellcheck="false"
                  placeholder='{"BRANCH":"release/2026.2.0"}'>${escapeHtml(step._buildParamsText ?? JSON.stringify(step.build_params || {}, null, 2))}</textarea>
                <small>Parameters are sent when a fresh build starts. Use non-secret values; secrets belong in Jenkins credentials.</small>
              </label>
              <div class="reuse-info"><strong>Reuse a running build by default</strong><span>This step attaches to an active build of the same Jenkins job. To force fresh builds, choose that option when starting the chain.</span></div>
              <div class="retry-box">
                <label class="inline-checkbox">
                  <input type="checkbox" class="step-retry-enabled-input"${step.retry_enabled === false ? "" : " checked"} />
                  <span>Retry automatically on failure</span>
                </label>
                <div class="grid-2">
                  <label>Max retries <input type="number" class="step-max-retries-input" min="0" max="20"
                    placeholder="default" value="${step.max_retries ?? ""}"${step.retry_enabled === false ? " disabled" : ""} /></label>
                  <label>Retry delay (s) <input type="number" class="step-retry-delay-input" min="5" max="3600"
                    placeholder="default" value="${step.retry_delay_seconds ?? ""}"${step.retry_enabled === false ? " disabled" : ""} /></label>
                </div>
              </div>
              <label class="inline-checkbox">
                <input type="checkbox" class="step-verify-commit-input"${step.verify_commit_before_merge === false ? "" : " checked"} />
                <span>Verify exact tested commit before merging</span>
              </label>
              <label class="inline-checkbox">
                <input type="checkbox" class="step-wait-target-input"${step.wait_for_target_branch_update === false ? "" : " checked"} />
                <span>Wait for target branch to reflect merge before next step</span>
              </label>
            </div>
          </details>

        </div>
      </div>
    `;
  }

  function renderStepEditors() {
    const chain = state.editingChain;
    const root = $("#step-editor-list");
    const count = $("#chain-step-count");
    if (count) count.textContent = `${chain.steps.length} ${chain.steps.length === 1 ? "step" : "steps"}`;
    root.innerHTML = chain.steps.length
      ? chain.steps.map((step, i) => stepCardHtml(step, i, chain.steps.length)).join("")
      : `<div class="editor-empty-state"><span class="empty-step-mark" aria-hidden="true">+</span><strong>No pipeline steps yet</strong><span>Add a Jenkins job to start building your chain.</span></div>`;
    wireStepRows();
  }

  function parseOptionalInt(value) {
    const trimmed = String(value ?? "").trim();
    return trimmed === "" ? null : Number(trimmed);
  }

  function syncStepFromInputs(card) {
    const index = Number(card.dataset.index);
    const step = state.editingChain.steps[index];
    step.name = $(".step-name-input", card)?.value || "";
    step.jenkins_job_url = $(".step-url-input", card)?.value || "";
    step._project = $(".step-project-select", card)?.value || null;
    step._branch = $(".step-branch-select", card)?.value || null;
    const hasMr = !!$(".step-has-mr-input", card)?.checked;
    step._hasMr = hasMr;
    step._mrUrl = hasMr ? ($(".step-mr-input", card)?.value || "") : "";
    step._mrProjectHint = $(".step-mr-project-input", card)?.value || "";
    step._buildParamsText = $(".step-build-params-input", card)?.value || "{}";
    step.wait_for_existing_build = true;
    step.retry_enabled = $(".step-retry-enabled-input", card)?.checked !== false;
    step.max_retries = parseOptionalInt($(".step-max-retries-input", card)?.value);
    step.retry_delay_seconds = parseOptionalInt($(".step-retry-delay-input", card)?.value);
    step.verify_commit_before_merge = $(".step-verify-commit-input", card)?.checked !== false;
    step.wait_for_target_branch_update = $(".step-wait-target-input", card)?.checked !== false;
    step._expanded = !$(".step-expand-body", card)?.classList.contains("hidden");
  }

  function _applyProjectBranch(card, project, branch, index) {
    const step = state.editingChain.steps[index];
    const origin = (state.config?.jenkins_default_origin || "").replace(/\/$/, "");
    if (origin && project.jenkins_folder && project.jenkins_job_name && branch) {
      const enc = encodeURIComponent(encodeURIComponent(branch));
      const url = `${origin}/job/${project.jenkins_folder}/job/${project.jenkins_job_name}/job/${enc}/`;
      step.jenkins_job_url = url;
      const ui = $(".step-url-input", card);
      if (ui) ui.value = url;
    }
    if (project.gitlab_project_path) {
      step._mrProjectHint = project.gitlab_project_path;
      const ui = $(".step-mr-project-input", card);
      if (ui) ui.value = project.gitlab_project_path;
    }
    if (!step.name.trim()) {
      const label = project.jenkins_job_name || project.name;
      step.name = label;
      const ui = $(".step-name-input", card);
      if (ui) ui.value = label;
    }
  }

  function wireStepRows() {
    $$(".step-card").forEach((card) => {
      // Expand / collapse
      $(".step-expand-btn", card).addEventListener("click", () => {
        syncStepFromInputs(card);
        const body = $(".step-expand-body", card);
        const expand = body.classList.toggle("hidden");
        card.classList.toggle("expanded", !expand);
      });

      // Reorder
      $(".move-up-btn", card).addEventListener("click", () => {
        syncStepFromInputs(card);
        const i = Number(card.dataset.index), s = state.editingChain.steps;
        [s[i - 1], s[i]] = [s[i], s[i - 1]];
        renderStepEditors();
      });
      $(".move-down-btn", card).addEventListener("click", () => {
        syncStepFromInputs(card);
        const i = Number(card.dataset.index), s = state.editingChain.steps;
        [s[i + 1], s[i]] = [s[i], s[i + 1]];
        renderStepEditors();
      });
      $(".remove-step-btn", card).addEventListener("click", () => {
        state.editingChain.steps.splice(Number(card.dataset.index), 1);
        renderStepEditors();
      });

      // Project / branch pickers
      const projectSel = $(".step-project-select", card);
      const branchSel = $(".step-branch-select", card);
      if (projectSel) {
        projectSel.addEventListener("change", () => {
          const proj = state.localProjects.find((p) => p.name === projectSel.value);
          const index = Number(card.dataset.index);
          state.editingChain.steps[index]._project = projectSel.value || null;
          state.editingChain.steps[index]._branch = null;
          if (branchSel) {
            if (proj) {
              branchSel.disabled = false;
              branchSel.innerHTML = `<option value="">— branch —</option>` +
                proj.branches.map((b) => `<option value="${escapeHtml(b)}">${escapeHtml(b)}</option>`).join("");
              if (proj.current_branch) {
                branchSel.value = proj.current_branch;
                state.editingChain.steps[index]._branch = proj.current_branch;
                _applyProjectBranch(card, proj, proj.current_branch, index);
              }
            } else {
              branchSel.disabled = true;
              branchSel.innerHTML = `<option value="">— branch —</option>`;
            }
          }
        });
      }
      if (branchSel) {
        branchSel.addEventListener("change", () => {
          const index = Number(card.dataset.index);
          const proj = state.localProjects.find((p) => p.name === projectSel?.value);
          state.editingChain.steps[index]._branch = branchSel.value || null;
          if (proj && branchSel.value) _applyProjectBranch(card, proj, branchSel.value, index);
        });
      }

      // MR toggle
      $(".step-has-mr-input", card)?.addEventListener("change", (e) => {
        $(".step-mr-body", card).classList.toggle("hidden", !e.target.checked);
      });

      // Retry toggle
      $(".step-retry-enabled-input", card)?.addEventListener("change", (e) => {
        $(".step-max-retries-input", card).disabled = !e.target.checked;
        $(".step-retry-delay-input", card).disabled = !e.target.checked;
      });

      // Sync on any input/change
      $$("input, select, textarea", card).forEach((el) => {
        el.addEventListener("input", () => syncStepFromInputs(card));
        el.addEventListener("change", () => syncStepFromInputs(card));
      });

      // Check job
      $(".check-job-btn", card)?.addEventListener("click", async () => {
        syncStepFromInputs(card);
        const i = Number(card.dataset.index);
        const resultEl = $(".check-job-result", card);
        resultEl.className = "hint"; resultEl.textContent = "Checking…";
        try {
          const info = await api("POST", "/api/jenkins/check", { job_url: state.editingChain.steps[i].jenkins_job_url });
          resultEl.className = "hint ok";
          resultEl.textContent = `✓ ${info.name}${info.last_build_number ? ` · last #${info.last_build_number}` : ""}`;
          const nameEl = $(".step-name-input", card);
          if (nameEl && !nameEl.value.trim()) {
            nameEl.value = info.name || "";
            syncStepFromInputs(card);
            renderStepEditors();
          }
        } catch (err) { resultEl.className = "hint error"; resultEl.textContent = err.message; }
      });

      // Search jobs
      $(".search-job-btn", card)?.addEventListener("click", async () => {
        const query = $(".step-job-search-input", card).value.trim();
        const el = $(".job-search-results", card);
        if (!query) { el.classList.add("hidden"); return; }
        el.classList.remove("hidden");
        el.innerHTML = `<div class="search-result-empty">Searching…</div>`;
        try {
          const { items } = await api("POST", "/api/jenkins/search-jobs", { query });
          el.innerHTML = items.length
            ? items.map((it) => `<button type="button" class="search-result-item" data-url="${escapeHtml(it.url)}">${escapeHtml(it.name)}</button>`).join("")
            : `<div class="search-result-empty">No matching jobs.</div>`;
          $$(".search-result-item", el).forEach((btn) => btn.addEventListener("click", () => {
            $(".step-url-input", card).value = btn.dataset.url;
            syncStepFromInputs(card); el.classList.add("hidden"); renderStepEditors();
          }));
        } catch (err) { el.innerHTML = `<div class="search-result-empty">${escapeHtml(err.message)}</div>`; }
      });

      // Check MR
      $(".check-mr-btn", card)?.addEventListener("click", async () => {
        syncStepFromInputs(card);
        const i = Number(card.dataset.index);
        const resultEl = $(".check-mr-result", card);
        const mrUrl = state.editingChain.steps[i]._mrUrl;
        if (!mrUrl?.trim()) { resultEl.className = "hint error"; resultEl.textContent = "Paste an MR URL first."; return; }
        resultEl.className = "hint"; resultEl.textContent = "Checking…";
        try {
          const mr = await api("POST", "/api/gitlab/check-mr", { mr_url: mrUrl });
          resultEl.className = "hint ok";
          resultEl.textContent = `✓ ${mr.title} [${mr.state}] ${mr.source_branch} → ${mr.target_branch}`;
        } catch (err) { resultEl.className = "hint error"; resultEl.textContent = err.message; }
      });

      // Search MRs
      $(".search-mr-btn", card)?.addEventListener("click", async () => {
        syncStepFromInputs(card);
        const i = Number(card.dataset.index);
        const projectPath = state.editingChain.steps[i]._mrProjectHint?.trim();
        const query = $(".step-mr-search-input", card)?.value?.trim() || "";
        const el = $(".mr-search-results", card);
        if (!projectPath) {
          el.classList.remove("hidden");
          el.innerHTML = `<div class="search-result-empty">Enter GitLab project path first.</div>`;
          return;
        }
        el.classList.remove("hidden");
        el.innerHTML = `<div class="search-result-empty">Searching…</div>`;
        try {
          const { items } = await api("POST", "/api/gitlab/search-mrs", { project_path: projectPath, query });
          el.innerHTML = items.length
            ? items.map((mr) => `<button type="button" class="search-result-item" data-url="${escapeHtml(mr.web_url)}">!${mr.iid} ${escapeHtml(mr.title)} <span class="search-result-sub">${escapeHtml(mr.source_branch)} &rarr; ${escapeHtml(mr.target_branch)}</span></button>`).join("")
            : `<div class="search-result-empty">No open MRs found.</div>`;
          $$(".search-result-item", el).forEach((btn) => btn.addEventListener("click", () => {
            $(".step-mr-input", card).value = btn.dataset.url;
            syncStepFromInputs(card); el.classList.add("hidden");
          }));
        } catch (err) { el.innerHTML = `<div class="search-result-empty">${escapeHtml(err.message)}</div>`; }
      });
    });
  }

  function wireChainEditor() {
    $("#modal-close").addEventListener("click", closeModal);
    $("#add-step-btn").addEventListener("click", () => {
      state.editingChain.steps.push(_newStep());
      renderStepEditors();
      // Scroll the new card into view
      const cards = $$(".step-card");
      cards[cards.length - 1]?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
    $("#save-chain-btn").addEventListener("click", saveChain);
    renderStepEditors();
  }

  async function saveChain() {
    const chain = state.editingChain;
    const statusEl = $("#chain-editor-status");
    chain.name = $("#chain-name-input").value.trim();
    if (!chain.name) {
      statusEl.className = "hint error";
      statusEl.textContent = "Give the chain a name.";
      return;
    }
    if (!chain.steps.length) {
      statusEl.className = "hint error";
      statusEl.textContent = "Add at least one Jenkins job.";
      return;
    }
    const parsedParams = [];
    for (const step of chain.steps) {
      try {
        const value = JSON.parse(step._buildParamsText ?? JSON.stringify(step.build_params || {}));
        if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("must be a JSON object");
        const entries = Object.entries(value);
        if (entries.some(([key, item]) => !key || !["string", "number", "boolean"].includes(typeof item))) {
          throw new Error("parameter names and scalar values are required");
        }
        parsedParams.push(Object.fromEntries(entries.map(([key, item]) => [key, String(item)])));
      } catch (err) {
        statusEl.className = "hint error";
        statusEl.textContent = `Invalid build parameters for "${step.name || "step"}": ${err.message}.`;
        return;
      }
    }
    const payload = {
      name: chain.name,
      steps: chain.steps.map((step, index) => ({
        name: step.name.trim() || "Untitled step",
        jenkins_job_url: step.jenkins_job_url.trim(),
        gitlab_mr_url: (step._mrUrl || "").trim(),
        build_params: parsedParams[index],
        retry_enabled: step.retry_enabled !== false,
        max_retries: step.max_retries ?? null,
        retry_delay_seconds: step.retry_delay_seconds ?? null,
        wait_for_existing_build: true,
        verify_commit_before_merge: step.verify_commit_before_merge !== false,
        wait_for_target_branch_update: step.wait_for_target_branch_update !== false,
      })),
    };
    for (const step of payload.steps) {
      if (!step.jenkins_job_url) {
        statusEl.className = "hint error";
        statusEl.textContent = `"${step.name}" is missing a Jenkins job URL.`;
        return;
      }
    }
    statusEl.className = "hint";
    statusEl.textContent = "Saving...";
    try {
      if (chain.id) {
        await api("PUT", `/api/chains/${chain.id}`, payload);
      } else {
        await api("POST", "/api/chains", payload);
      }
      closeModal();
      await loadChains();
    } catch (err) {
      statusEl.className = "hint error";
      statusEl.textContent = err.message;
    }
  }

  // ---------------------------------------------------------------- Run modal

  function openRunModal(chain) {
    const hasMerge = chain.steps.some((s) => s.gitlab);
    renderModal(`
      <div class="modal-head">
        <h2>Run "${escapeHtml(chain.name)}"</h2>
        <button type="button" id="modal-close">&times;</button>
      </div>
      <p class="hint run-intro">This chain has ${chain.steps.length} step${chain.steps.length === 1 ? "" : "s"}. By default, each step reuses a currently running build for the same Jenkins job.</p>
      <div class="run-build-choice">
        <label class="inline-checkbox">
          <input type="checkbox" id="force-new-build-checkbox" />
          <span><strong>Start new builds for this run</strong><small>Use this when you need fresh Jenkins executions instead of reusing running builds.</small></span>
        </label>
      </div>
      ${hasMerge ? `
        <div class="checkbox-row">
          <input type="checkbox" id="auto-merge-checkbox" />
          <label for="auto-merge-checkbox">
            Allow this run to automatically merge the linked GitLab merge request(s) once their Jenkins job succeeds.
            If unchecked, the run pauses at each merge step for you to confirm in the Runs tab.
          </label>
        </div>
      ` : ""}
      <div class="form-actions">
        <button type="button" class="button" id="start-run-btn">Start run</button>
        <span class="hint" id="run-modal-status"></span>
      </div>
    `);
    $("#modal-close").addEventListener("click", closeModal);
    $("#start-run-btn").addEventListener("click", async () => {
      const autoMerge = hasMerge ? $("#auto-merge-checkbox").checked : false;
      const forceNewBuild = $("#force-new-build-checkbox").checked;
      const statusEl = $("#run-modal-status");
      statusEl.textContent = "Starting...";
      try {
        await api("POST", `/api/chains/${chain.id}/run`, {
          auto_merge_confirmed: autoMerge,
          force_new_build: forceNewBuild,
        });
        closeModal();
        switchView("runs");
        await loadRuns();
      } catch (err) {
        statusEl.className = "hint error";
        statusEl.textContent = err.message;
      }
    });
  }

  // ---------------------------------------------------------------- Runs

  const STATUS_LABEL = {
    idle: "Idle", queued: "Queued in Jenkins", running: "Building",
    success: "Succeeded", failed: "Failed", merging: "Merging MR",
    merged: "Merged", merge_failed: "Merge failed",
    waiting_merge_confirm: "Waiting on merge confirmation", skipped: "Skipped",
  };
  const RUN_STATUS_LABEL = {
    running: "Running", completed: "Completed", cancelled: "Cancelled",
    paused_failed: "Paused - failed", paused_for_merge: "Paused - needs merge confirm",
  };

  async function loadRuns() {
    const data = await api("GET", "/api/runs");
    state.runs = data.items || [];
    const activeCount = state.runs.filter((r) => r.status === "running" || r.status === "paused_failed" || r.status === "paused_for_merge").length;
    const countEl = $("#active-run-count");
    countEl.textContent = activeCount;
    countEl.classList.toggle("hidden", activeCount === 0);
    renderRuns();
  }

  function stepUrl(step) {
    if (step.build_url) return `${step.build_url}console`;
    if (step.queue_url) return step.queue_url;
    return null;
  }

  function formatLogTime(iso) {
    try {
      return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    } catch (_) {
      return iso;
    }
  }

  function runCardHtml(run) {
    const stepsHtml = run.steps.map((step) => {
      const link = stepUrl(step);
      const log = step.log || [];
      const logId = `log-${run.id}-${step.step_id}`;
      return `
        <div class="step-row">
          <span class="step-dot ${step.status}"></span>
          <div>
            <div class="step-name">${escapeHtml(step.name)}</div>
            <div class="step-sub">
              ${STATUS_LABEL[step.status] || step.status}
              ${step.build_number ? ` &middot; build #${step.build_number}` : ""}
              ${step.git_branch ? ` &middot; ${escapeHtml(step.git_branch)}${step.git_commit ? ` @ ${escapeHtml(step.git_commit.slice(0, 10))}` : ""}` : ""}
              ${step.attempt > 1 ? ` &middot; attempt ${step.attempt}` : ""}
              ${step.retry_enabled === false ? ` &middot; no auto-retry` : ""}
              ${run.force_new_build ? ` &middot; fresh build requested` : ` &middot; reuse running builds`}
              ${link ? ` &middot; <a class="step-link" href="${link}" target="_blank" rel="noopener">console</a>` : ""}
              ${step.gitlab ? ` &middot; <a class="step-link" href="${escapeHtml(step.gitlab.mr_url)}" target="_blank" rel="noopener">MR !${step.gitlab.mr_iid}</a>` : ""}
              ${log.length ? ` &middot; <button type="button" class="step-link log-toggle-btn" data-target="${logId}">view log (${log.length})</button>` : ""}
            </div>
            ${step.error ? `<div class="step-error">${escapeHtml(step.error)}</div>` : ""}
            ${log.length ? `
              <div class="step-log ${state.openLogs.has(logId) ? "" : "hidden"}" id="${logId}">
                ${log.map((entry) => `
                  <div class="step-log-row">
                    <span class="step-log-time">${formatLogTime(entry.at)}</span>
                    <span class="step-log-msg">${escapeHtml(entry.message)}</span>
                  </div>
                `).join("")}
              </div>
            ` : ""}
          </div>
          <div></div>
        </div>
      `;
    }).join("");

    let actions = "";
    if (run.status === "paused_failed") {
      const step = run.steps[run.current_step_index];
      const label = step && step.status === "merge_failed" ? "Skip merge" : "Skip step";
      actions = `
        <button class="button button-small retrigger-btn">Retrigger</button>
        <button class="button button-secondary button-small skip-btn">${label}</button>
      `;
    } else if (run.status === "paused_for_merge") {
      actions = `
        <button class="button button-amber button-small merge-continue-btn">Merge &amp; continue</button>
        <button class="button button-secondary button-small skip-btn">Skip merge</button>
      `;
    } else if (run.status === "running") {
      actions = `<button class="button button-danger button-small cancel-btn">Cancel</button>`;
    }

    return `
      <div class="run-card" data-run-id="${run.id}">
        <div class="run-card-head">
          <div>
            <h3>${escapeHtml(run.chain_name)}</h3>
            <div class="card-meta">Started ${timeAgo(run.started_at)} &middot; step ${Math.min(run.current_step_index + 1, run.steps.length)} of ${run.steps.length}</div>
          </div>
          <div style="display:flex; align-items:center; gap:10px;">
            <span class="badge badge-${run.status}">${RUN_STATUS_LABEL[run.status] || run.status}</span>
          </div>
        </div>
        <div class="step-list" style="margin-top:10px;">${stepsHtml}</div>
        <div class="card-actions">${actions}</div>
      </div>
    `;
  }

  function renderRuns() {
    const root = $("#runs-list");
    if (!state.runs.length) {
      root.innerHTML = `<div class="empty-state">No runs yet. Start one from the Chains tab.</div>`;
      return;
    }
    root.innerHTML = state.runs.map(runCardHtml).join("");

    $$(".log-toggle-btn", root).forEach((btn) => btn.addEventListener("click", (e) => {
      const id = e.currentTarget.dataset.target;
      const el = document.getElementById(id);
      if (!el) return;
      if (el.classList.contains("hidden")) {
        el.classList.remove("hidden");
        state.openLogs.add(id);
      } else {
        el.classList.add("hidden");
        state.openLogs.delete(id);
      }
    }));
    $$(".retrigger-btn", root).forEach((btn) => btn.addEventListener("click", async (e) => {
      const id = e.target.closest("[data-run-id]").dataset.runId;
      await api("POST", `/api/runs/${id}/retrigger`);
      await loadRuns();
    }));
    $$(".merge-continue-btn", root).forEach((btn) => btn.addEventListener("click", async (e) => {
      const id = e.target.closest("[data-run-id]").dataset.runId;
      if (!confirm("Merge the linked merge request now and continue the chain?")) return;
      try {
        await api("POST", `/api/runs/${id}/confirm-merge`, undefined, { "X-Jenkins-Chain-Action": "confirm-merge" });
      } catch (err) {
        alert(err.message);
      }
      await loadRuns();
    }));
    $$(".skip-btn", root).forEach((btn) => btn.addEventListener("click", async (e) => {
      const id = e.target.closest("[data-run-id]").dataset.runId;
      if (!confirm("Skip this step and continue to the next one in the chain?")) return;
      await api("POST", `/api/runs/${id}/skip-merge`);
      await loadRuns();
    }));
    $$(".cancel-btn", root).forEach((btn) => btn.addEventListener("click", async (e) => {
      const id = e.target.closest("[data-run-id]").dataset.runId;
      if (!confirm("Cancel this run?")) return;
      await api("POST", `/api/runs/${id}/cancel`);
      await loadRuns();
    }));
  }

  // ---------------------------------------------------------------- Modal helper

  function renderModal(innerHtml, modalClass = "") {
    $("#modal-root").innerHTML = `<div class="modal-backdrop" id="modal-backdrop"><div class="modal ${modalClass}">${innerHtml}</div></div>`;
    $("#modal-backdrop").addEventListener("click", (e) => {
      if (e.target.id === "modal-backdrop") closeModal();
    });
  }

  function closeModal() {
    $("#modal-root").innerHTML = "";
    state.editingChain = null;
  }

  // ---------------------------------------------------------------- Templates

  let _templates = [];

  async function ensureTemplates() {
    if (_templates.length) return _templates;
    const data = await api("GET", "/api/templates");
    _templates = data.items || [];
    return _templates;
  }

  function openTemplatePickerModal() {
    renderModal(`
      <div class="modal-head">
        <h2>Templates &amp; Auto-detect</h2>
        <button type="button" id="modal-close">&times;</button>
      </div>

      <div class="tmpl-section-head">
        <span class="tmpl-section-title">Auto-detected chains</span>
        <button type="button" class="button button-secondary button-small" id="tmpl-scan-btn">Scan Jenkins &amp; GitLab</button>
      </div>
      <div id="tmpl-suggestions-inner">
        <div class="search-result-empty" style="margin-bottom:8px;">Click "Scan Jenkins &amp; GitLab" to detect live release branches and open MRs, then auto-generate ready-to-run chains.</div>
      </div>

      <div class="tmpl-section-head" style="margin-top:20px;">
        <span class="tmpl-section-title">Pattern templates</span>
      </div>
      <div id="template-list-inner"><div class="search-result-empty">Loading...</div></div>
    `);
    $("#modal-close").addEventListener("click", closeModal);

    // Static templates
    ensureTemplates().then((templates) => {
      const inner = $("#template-list-inner");
      if (!inner) return;
      if (!templates.length) {
        inner.innerHTML = `<div class="search-result-empty">No templates available.</div>`;
        return;
      }
      inner.innerHTML = templates.map((t) => `
        <div class="template-card" data-template-id="${escapeHtml(t.id)}">
          <div class="template-name">${escapeHtml(t.name)}</div>
          <div class="template-desc">${escapeHtml(t.description)}</div>
          <button type="button" class="button button-small template-select-btn" style="margin-top:10px;">Fill fields &amp; open in editor &rarr;</button>
        </div>
      `).join("");
      $$(".template-select-btn", inner).forEach((btn) => {
        btn.addEventListener("click", () => {
          const id = btn.closest("[data-template-id]").dataset.templateId;
          const tmpl = _templates.find((t) => t.id === id);
          if (tmpl) openTemplateFieldsModal(tmpl);
        });
      });
    }).catch((err) => {
      const inner = $("#template-list-inner");
      if (inner) inner.innerHTML = `<div class="search-result-empty">${escapeHtml(err.message)}</div>`;
    });

    // Auto-scan button
    $("#tmpl-scan-btn").addEventListener("click", async () => {
      const suggestEl = $("#tmpl-suggestions-inner");
      const btn = $("#tmpl-scan-btn");
      if (!suggestEl) return;
      btn.disabled = true;
      btn.textContent = "Scanning...";
      suggestEl.innerHTML = `<div class="search-result-empty">Scanning Jenkins and GitLab&hellip;</div>`;
      try {
        const { suggestions, scanned_jobs, note } = await api("GET", "/api/templates/suggest");
        btn.textContent = `Scan Jenkins & GitLab (${scanned_jobs} jobs found)`;
        if (note && !suggestions.length) {
          suggestEl.innerHTML = `<div class="search-result-empty">${escapeHtml(note)}</div>`;
          return;
        }
        if (!suggestions.length) {
          suggestEl.innerHTML = `<div class="search-result-empty">No multi-job patterns detected yet. Either no release branches are active in multiple pipelines, or Jenkins is still building.</div>`;
          return;
        }

        // Author filter bar
        const authors = [...new Set(suggestions.map((s) => s.author_username).filter(Boolean))].sort();
        const authorDatalist = authors.map((a) => `<option value="${escapeHtml(a)}">`).join("");
        suggestEl.innerHTML = `
          <div class="suggest-filter-row">
            <input type="text" id="suggest-author-filter" list="suggest-author-list"
              placeholder="Filter by author name&hellip;" style="flex:1;padding:7px 10px;border:1px solid #dde3e1;border-radius:8px;font-size:12px;" />
            <datalist id="suggest-author-list">${authorDatalist}</datalist>
            <span class="hint" id="suggest-count">${suggestions.length} chain${suggestions.length === 1 ? "" : "s"}</span>
          </div>
          <div id="suggest-cards"></div>
        `;

        function renderSuggestionCards(filter) {
          const lower = (filter || "").toLowerCase().trim();
          const visible = lower
            ? suggestions.filter((s) =>
                (s.author_username || "").toLowerCase().includes(lower)
              )
            : suggestions;
          const countEl = $("#suggest-count");
          if (countEl) countEl.textContent = `${visible.length} of ${suggestions.length} chain${suggestions.length === 1 ? "" : "s"}`;
          const cardsEl = $("#suggest-cards");
          if (!cardsEl) return;
          if (!visible.length) {
            cardsEl.innerHTML = `<div class="search-result-empty">No chains match that author.</div>`;
            return;
          }
          cardsEl.innerHTML = visible.map((s) => {
            const relTime = s.updated_at ? timeAgo(s.updated_at) : null;
            const authorLine = s.author_username
              ? `<span class="suggest-author">${escapeHtml(s.author_username)}${relTime ? ` &middot; ${relTime}` : ""}</span>`
              : (relTime ? `<span class="suggest-author">${relTime}</span>` : "");
            return `
              <div class="template-card suggest-card" data-suggest-id="${escapeHtml(s.id)}">
                <div class="suggest-card-head">
                  <div class="template-name">${escapeHtml(s.name.split("  •  ")[1] || s.name)}</div>
                  ${authorLine}
                </div>
                <div class="suggest-tags">${(s.tags || []).slice(0, 3).map((tag) => `<span class="mr-badge badge-blue">${escapeHtml(tag)}</span>`).join(" ")}</div>
                <div class="suggest-steps">${s.steps.map((step, i) =>
                  `<span class="suggest-step"><span class="step-order">${i + 1}</span>${escapeHtml(step.name)}${step.gitlab_mr_url ? ` <span class="mr-badge">merge</span>` : ""}</span>`
                ).join(`<span class="suggest-arrow">&rarr;</span>`)}</div>
                <button type="button" class="button button-small suggest-use-btn" style="margin-top:10px;">Open in editor &rarr;</button>
              </div>
            `;
          }).join("");
          $$(".suggest-use-btn", cardsEl).forEach((btn) => {
            btn.addEventListener("click", () => {
              const id = btn.closest("[data-suggest-id]").dataset.suggestId;
              const s = suggestions.find((x) => x.id === id);
              if (!s) return;
              closeModal();
              state.editingChain = {
                id: null,
                name: s.name.split("  •  ")[0] || s.name,
                steps: s.steps.map((step, i) => _newStep({
                  name: step.name || "",
                  jenkins_job_url: step.jenkins_job_url || "",
                  _mrUrl: step.gitlab_mr_url || "",
                  _hasMr: !!(step.gitlab_mr_url),
                  _expanded: i === 0,
                })),
              };
              renderModal(chainEditorHtml(), "modal-chain-editor");
              wireChainEditor();
            });
          });
        }

        renderSuggestionCards("");
        $("#suggest-author-filter").addEventListener("input", (e) => renderSuggestionCards(e.target.value));
      } catch (err) {
        suggestEl.innerHTML = `<div class="search-result-empty">${escapeHtml(err.message)}</div>`;
      } finally {
        btn.disabled = false;
        if (btn.textContent === "Scanning...") btn.textContent = "Scan Jenkins & GitLab";
      }
    });
  }

  function openTemplateFieldsModal(tmpl) {
    const fieldsHtml = tmpl.fields.map((f) => `
      <label style="display:block;margin-bottom:12px;font-size:12px;font-weight:600;color:var(--muted);">
        ${escapeHtml(f.label)}${f.required === false ? " <span style='font-weight:400;'>(optional)</span>" : ""}
        <input type="text" class="tmpl-field-input" data-key="${escapeHtml(f.key)}"
          placeholder="${escapeHtml(f.placeholder || "")}"
          style="display:block;width:100%;margin-top:5px;padding:9px 11px;border:1px solid #dde3e1;border-radius:8px;" />
      </label>
    `).join("");
    renderModal(`
      <div class="modal-head">
        <h2>${escapeHtml(tmpl.name)}</h2>
        <button type="button" id="modal-close">&times;</button>
      </div>
      <p class="hint" style="margin-bottom:16px;">${escapeHtml(tmpl.description)}</p>
      <label style="display:block;font-size:12px;color:var(--muted);font-weight:600;margin-bottom:14px;">
        Chain name
        <input type="text" id="tmpl-chain-name" value="${escapeHtml(tmpl.name)}"
          style="display:block;width:100%;margin-top:5px;padding:9px 11px;border:1px solid #dde3e1;border-radius:8px;" />
      </label>
      ${fieldsHtml}
      <div class="form-actions" style="margin-top:20px;">
        <button type="button" class="button button-secondary" id="tmpl-back-btn">&larr; Back</button>
        <button type="button" class="button" id="tmpl-open-btn">Open in editor</button>
        <span class="hint" id="tmpl-status"></span>
      </div>
    `);
    $("#modal-close").addEventListener("click", closeModal);
    $("#tmpl-back-btn").addEventListener("click", openTemplatePickerModal);
    $("#tmpl-open-btn").addEventListener("click", async () => {
      const statusEl = $("#tmpl-status");
      statusEl.className = "hint";
      statusEl.textContent = "Building...";
      const fields = {};
      $$(".tmpl-field-input").forEach((input) => {
        fields[input.dataset.key] = input.value.trim();
      });
      const chainName = $("#tmpl-chain-name").value.trim() || tmpl.name;
      try {
        const { steps } = await api("POST", `/api/templates/${tmpl.id}/build`, { fields });
        closeModal();
        state.editingChain = {
          id: null, name: chainName,
          steps: steps.map((s, i) => _newStep({
            name: s.name || "", jenkins_job_url: s.jenkins_job_url || "",
            _mrUrl: s.gitlab_mr_url || "", _hasMr: !!(s.gitlab_mr_url),
            _expanded: i === 0,
          })),
        };
        renderModal(chainEditorHtml(), "modal-chain-editor");
        wireChainEditor();
      } catch (err) {
        statusEl.className = "hint error";
        statusEl.textContent = err.message;
      }
    });
  }

  $("#templates-btn").addEventListener("click", openTemplatePickerModal);

  // ---------------------------------------------------------------- Boot

  async function loadLocalProjects() {
    try {
      const data = await api("GET", "/api/local-projects");
      state.localProjects = data.items || [];
    } catch (_) {
      state.localProjects = [];
    }
  }

  async function refreshAll() {
    $("#refresh-time").textContent = `Updated ${new Date().toLocaleTimeString()}`;
    await Promise.all([loadConfig(), loadChains(), loadRuns()]);
  }

  loadLocalProjects().catch(() => {});
  refreshAll().catch((err) => console.error(err));
  setInterval(() => loadRuns().catch((err) => console.error(err)), 4000);
})();
