const form = document.querySelector("#story-form");
const tokenInput = document.querySelector("#token");
const authType = document.querySelector("#auth-type");
const apiMode = document.querySelector("#api-mode");
const usernameField = document.querySelector("#username-field");
const createButton = document.querySelector("#create-button");
const formError = document.querySelector("#form-error");

function updateAuthFields() {
  usernameField.hidden = authType.value === "bearer" ||
    (authType.value === "auto" && apiMode.value === "server");
}

async function loadConfiguration() {
  try {
    const response = await fetch("/api/config");
    const config = await response.json();
    const saved = config.saved_credentials || {};
    document.querySelector("#base-url").value =
      localStorage.getItem("jira-report-base-url") || config.base_url || saved.base_url || "";
    apiMode.value = localStorage.getItem("jira-report-api-mode") || config.api_mode || "auto";
    authType.value = localStorage.getItem("jira-report-auth-type") || saved.auth_type || "auto";
    document.querySelector("#username").value =
      localStorage.getItem("jira-report-username") || saved.username || "";
    document.querySelector("#project-key").value = localStorage.getItem("jira-story-project-key") || "";
    if (saved.available) tokenInput.placeholder = "Saved token will be used — enter only to replace it";
    updateAuthFields();
  } catch {
    formError.textContent = "The local report service is not ready. Refresh this page.";
    formError.hidden = false;
  }
}

authType.addEventListener("change", updateAuthFields);
apiMode.addEventListener("change", updateAuthFields);

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  formError.hidden = true;
  const projectKey = document.querySelector("#project-key").value.trim().toUpperCase();
  const summary = document.querySelector("#summary").value.trim();
  if (!confirm(`Create story "${summary}" in project ${projectKey}? This cannot be undone from here.`)) return;

  const baseUrl = document.querySelector("#base-url").value.trim();
  const username = document.querySelector("#username").value.trim();
  localStorage.setItem("jira-report-base-url", baseUrl);
  localStorage.setItem("jira-report-api-mode", apiMode.value);
  localStorage.setItem("jira-report-auth-type", authType.value);
  localStorage.setItem("jira-report-username", username);
  localStorage.setItem("jira-story-project-key", projectKey);

  const payload = {
    base_url: baseUrl,
    api_mode: apiMode.value,
    auth_type: authType.value,
    username,
    token: tokenInput.value,
    save_token: document.querySelector("#save-token").checked,
    project_key: projectKey,
    summary,
    description: document.querySelector("#description").value.trim(),
    assignee: document.querySelector("#assignee").value.trim(),
    fix_version: document.querySelector("#fix-version").value.trim(),
  };

  createButton.disabled = true;
  createButton.classList.add("loading");
  try {
    const response = await fetch("/api/create-story", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Jira-Friday-Action": "create-story" },
      body: JSON.stringify(payload),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Story creation failed.");
    tokenInput.value = "";
    document.querySelector("#empty-state").hidden = true;
    document.querySelector("#created-details").textContent =
      `Assigned to ${payload.assignee}; reporter is the current Jira user; fix version ${payload.fix_version}.`;
    const link = document.querySelector("#created-link");
    link.href = data.issue_url;
    link.textContent = data.issue_key;
    document.querySelector("#created-state").hidden = false;
  } catch (error) {
    formError.textContent = error.message || "Story creation failed.";
    formError.hidden = false;
  } finally {
    createButton.disabled = false;
    createButton.classList.remove("loading");
  }
});

loadConfiguration();