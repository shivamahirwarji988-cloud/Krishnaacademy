let csrf = "";
let selectedSlug = "";
const STORAGE_KEY = "krishna-cloud-demo-projects-v1";
const ACTIVITY_KEY = "krishna-cloud-demo-activity-v1";

async function api(path, options = {}) {
  const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
  if (csrf) headers["X-CSRF-Token"] = csrf;
  const response = await fetch(path, { ...options, headers, credentials: "same-origin" });
  let payload;
  try { payload = await response.json(); } catch { throw new Error("The server returned an unexpected response."); }
  if (!response.ok) throw new Error(payload.error || "Request failed.");
  return payload;
}

function message(node, text, error = false) {
  node.textContent = text;
  node.classList.toggle("error", error);
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function getProjects() {
  try {
    const data = JSON.parse(localStorage.getItem(STORAGE_KEY) || "[]");
    return Array.isArray(data) ? data : [];
  } catch {
    return [];
  }
}

function saveProjects(projects) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(projects));
}

function recordActivity(text) {
  const activity = JSON.parse(localStorage.getItem(ACTIVITY_KEY) || "[]");
  activity.unshift({ text, time: new Date().toLocaleString() });
  localStorage.setItem(ACTIVITY_KEY, JSON.stringify(activity.slice(0, 20)));
}

function renderActivity() {
  const node = document.querySelector("#activity-list");
  const entries = JSON.parse(localStorage.getItem(ACTIVITY_KEY) || "[]");
  node.replaceChildren();
  if (!entries.length) {
    node.append(element("p", "", "Your demo project activity will appear here."));
    return;
  }
  for (const entry of entries.slice(0, 5)) {
    const row = element("div", "activity-row");
    row.append(element("span", "activity-dot", "•"), element("span", "activity-text", entry.text), element("time", "", entry.time));
    node.append(row);
  }
}

function updateProject(slug, update) {
  const projects = getProjects();
  const index = projects.findIndex(project => project.slug === slug);
  if (index < 0) throw new Error("This demo project no longer exists.");
  projects[index] = { ...projects[index], ...update };
  saveProjects(projects);
  return projects[index];
}

const login = document.querySelector("#login");
const dashboard = document.querySelector("#dashboard");
const loginForm = document.querySelector("#login-form");
const loginMessage = document.querySelector("#login-message");
const appsNode = document.querySelector("#apps");
const createDialog = document.querySelector("#create-dialog");
const detailDialog = document.querySelector("#detail-dialog");
const detailContent = document.querySelector("#detail-content");

async function loadApps() {
  const projects = getProjects();
  renderActivity();
  document.querySelector("#project-count").textContent = projects.length;
  appsNode.replaceChildren();
  if (!projects.length) {
    const empty = element("div", "empty");
    empty.append(element("div", "empty-icon", "◇"), element("h2", "", "Your workspace is ready"), element("p", "", "Add a sample project to explore the dashboard. This demo won't deploy or host it."));
    const button = element("button", "primary", "＋ Add demo project");
    button.addEventListener("click", () => createDialog.showModal());
    empty.append(button);
    appsNode.append(empty);
    return;
  }
  for (const project of projects) {
    const card = element("article", "app-card");
    const symbol = element("span", "app-symbol", project.name.slice(0, 1).toUpperCase());
    const info = element("div", "app-info");
    info.append(element("h2", "", project.name));
    info.append(element("p", "repo", `${project.repository.replace("https://github.com/", "")} · ${project.branch}`));
    const status = element("span", "status status-demo", project.status || "not deployed");
    const actions = element("div", "app-actions");
    const unavailable = element("button", "small-button", "Open ↗");
    unavailable.disabled = true;
    unavailable.title = "Apps are not hosted in this dashboard prototype.";
    const manage = element("button", "small-button", "Manage");
    manage.addEventListener("click", () => showDetails(project.slug));
    actions.append(unavailable, manage);
    card.append(symbol, info, status, actions);
    appsNode.append(card);
  }
}

function showDetails(slug) {
  const project = getProjects().find(item => item.slug === slug);
  if (!project) return;
  selectedSlug = slug;
  detailContent.replaceChildren();
  const head = element("div", "dialog-heading");
  const title = element("div");
  title.append(element("div", "eyebrow", "PROJECT SETTINGS"), element("h2", "", project.name));
  const close = element("button", "close", "×");
  close.addEventListener("click", () => detailDialog.close());
  head.append(title, close);
  detailContent.append(head);

  const summary = element("div", "detail-summary");
  summary.append(element("div", "detail-label", "Repository"), element("p", "", project.repository), element("div", "detail-label", "Branch · container port"), element("p", "", `${project.branch} · ${project.container_port}`), element("div", "detail-label", "Hosted URL"), element("p", "", "Not available — this is a UI-only prototype."));
  detailContent.append(summary);

  detailContent.append(element("div", "section-title", "Environment variables"));
  const warning = element("p", "demo-warning", "Demo values only. These are stored in this browser and are not encrypted. Never enter real passwords, API keys or secrets.");
  detailContent.append(warning);
  const form = element("form", "env-form");
  form.innerHTML = "<label>KEY</label><label>VALUE</label><span></span>";
  let envRows = [];
  function addEnvRow(key = "", value = "") {
    const keyInput = document.createElement("input");
    keyInput.placeholder = "API_KEY";
    keyInput.value = key;
    keyInput.autocomplete = "off";
    const valueInput = document.createElement("input");
    valueInput.placeholder = "Demo value";
    valueInput.value = value;
    valueInput.type = "password";
    valueInput.autocomplete = "new-password";
    const remove = element("button", "remove-row", "×");
    remove.type = "button";
    const row = { keyInput, valueInput, remove };
    remove.addEventListener("click", () => {
      envRows = envRows.filter(item => item !== row);
      keyInput.remove();
      valueInput.remove();
      remove.remove();
    });
    form.append(keyInput, valueInput, remove);
    envRows.push(row);
  }
  const envMessage = element("p", "message");
  const envButtons = element("div", "inline-actions");
  const addButton = element("button", "secondary", "＋ Add variable");
  addButton.type = "button";
  addButton.addEventListener("click", () => addEnvRow());
  const saveButton = element("button", "primary", "Save demo variables");
  saveButton.type = "submit";
  envButtons.append(addButton, saveButton);
  form.append(envButtons, envMessage);
  for (const [key, value] of Object.entries(project.variables || {})) addEnvRow(key, value);
  if (!envRows.length) addEnvRow();
  form.addEventListener("submit", event => {
    event.preventDefault();
    const variables = {};
    for (const row of envRows) {
      const key = row.keyInput.value.trim();
      const value = row.valueInput.value;
      if (key) variables[key] = value;
    }
    if (Object.keys(variables).length > 100) return message(envMessage, "Add up to 100 demo variables.", true);
    try {
      updateProject(selectedSlug, { variables });
      message(envMessage, "Saved in this browser. No deployed app receives these values.");
    } catch (error) { message(envMessage, error.message, true); }
  });
  detailContent.append(form);

  const deployRow = element("div", "deploy-row");
  const deployButton = element("button", "primary", "Run demo deploy");
  const stopButton = element("button", "secondary", "Clear demo status");
  deployRow.append(deployButton, stopButton);
  detailContent.append(deployRow);
  const deployMessage = element("p", "message");
  detailContent.append(deployMessage);
  deployButton.addEventListener("click", () => simulateDeploy(slug, deployButton, deployMessage, logs));
  stopButton.addEventListener("click", async () => {
    updateProject(slug, { status: "stopped (demo)", logs: ["Demo status cleared. No app was running."] });
    recordActivity(`${project.name}: demo status cleared`);
    await loadApps();
    renderLogs();
    message(deployMessage, "Demo status cleared. No server app was stopped.");
  });

  detailContent.append(element("div", "section-title", "Build & runtime logs"));
  const logs = element("pre", "logs", "");
  const logFooter = element("p", "log-footer", "Simulated output only — no GitHub connection or build commands.");
  detailContent.append(logs, logFooter);
  function renderLogs() {
    const latest = getProjects().find(item => item.slug === selectedSlug);
    logs.textContent = (latest?.logs || ["No demo deployment yet."]).join("\n");
    logs.scrollTop = logs.scrollHeight;
  }
  renderLogs();
  detailDialog.showModal();
}

async function simulateDeploy(slug, button, statusNode, logsNode) {
  const project = getProjects().find(item => item.slug === slug);
  if (!project) return message(statusNode, "This demo project no longer exists.", true);
  button.disabled = true;
  const logs = [
    "Amex Cloud · interactive dashboard prototype",
    "Queued demo deployment…",
    `Repository: ${project.repository} · branch ${project.branch}`,
    "GitHub connection: not configured in this prototype.",
    "Build output: simulated; no commands were executed.",
  ];
  try {
    updateProject(slug, { status: "building (demo)", logs });
    recordActivity(`${project.name}: simulated deployment started`);
    logsNode.textContent = logs.join("\n");
    await loadApps();
    await new Promise(resolve => window.setTimeout(resolve, 1200));
    logs.push("Demo complete. No image was built and no application was started.");
    updateProject(slug, { status: "complete (demo)", logs });
    recordActivity(`${project.name}: demo deployment completed`);
    logsNode.textContent = logs.join("\n");
    message(statusNode, "Demo finished. Nothing was deployed or hosted.");
    await loadApps();
  } catch (error) {
    message(statusNode, error.message, true);
  } finally {
    button.disabled = false;
  }
}

async function checkSession() {
  try {
    const data = await api("/api/me");
    csrf = data.csrf;
    login.hidden = data.authenticated;
    dashboard.hidden = !data.authenticated;
    document.querySelector("#logout").hidden = !data.authenticated;
    if (data.authenticated) await loadApps();
  } catch (error) {
    login.hidden = false;
    dashboard.hidden = true;
    message(loginMessage, error.message, true);
  }
}

loginForm.addEventListener("submit", async event => {
  event.preventDefault();
  try {
    const data = await api("/api/login", { method: "POST", body: JSON.stringify({ password: document.querySelector("#password").value }) });
    csrf = data.csrf;
    loginForm.reset();
    await checkSession();
  } catch (error) { message(loginMessage, error.message, true); }
});

document.querySelector("#logout").addEventListener("click", async () => {
  try { await api("/api/logout", { method: "POST", body: "{}" }); csrf = ""; await checkSession(); }
  catch (error) { message(loginMessage, error.message, true); }
});
document.querySelector("#new-app").addEventListener("click", () => createDialog.showModal());
document.querySelector("#refresh").addEventListener("click", () => loadApps().catch(error => window.alert(error.message)));
document.querySelectorAll("[data-close]").forEach(button => button.addEventListener("click", () => createDialog.close()));
document.querySelector("#create-form").addEventListener("submit", async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const fields = Object.fromEntries(new FormData(form).entries());
  const repo = fields.repository.trim();
  let repoUrl;
  try { repoUrl = new URL(repo); }
  catch { return message(document.querySelector("#create-message"), "Enter a valid GitHub repository URL.", true); }
  if (repoUrl.protocol !== "https:" || repoUrl.hostname !== "github.com" || !/^\/[^/]+\/[^/]+\/?$/.test(repoUrl.pathname)) {
    return message(document.querySelector("#create-message"), "Enter a public GitHub URL like https://github.com/owner/repository.", true);
  }
  const name = fields.name.trim();
  const slug = name.toLowerCase().replace(/[^a-z0-9-]+/g, "-").replace(/^-|-$/g, "").slice(0, 40);
  if (!slug) return message(document.querySelector("#create-message"), "Choose a name with letters or numbers.", true);
  const projects = getProjects();
  if (projects.some(project => project.slug === slug)) return message(document.querySelector("#create-message"), "A demo project with that name already exists.", true);
  const branch = fields.branch.trim();
  if (!/^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$/.test(branch) || branch.includes("..") || branch.endsWith("/") || branch.includes("//")) {
    return message(document.querySelector("#create-message"), "Enter a valid branch name.", true);
  }
  const port = Number(fields.container_port);
  if (!Number.isInteger(port) || port < 1 || port > 65535) return message(document.querySelector("#create-message"), "Container port must be between 1 and 65535.", true);
  projects.push({ slug, name, repository: `https://github.com${repoUrl.pathname.replace(/\/$/, "")}`, branch, container_port: port, status: "not deployed", variables: {}, logs: [] });
  try {
    saveProjects(projects);
    recordActivity(`${name}: demo project added`);
    createDialog.close();
    form.reset();
    document.querySelector("#branch").value = "main";
    document.querySelector("#container-port").value = "8080";
    await loadApps();
  } catch { message(document.querySelector("#create-message"), "Could not save this demo project in browser storage.", true); }
});
checkSession();
