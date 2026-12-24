const yearNode = document.querySelector("#year");
if (yearNode) yearNode.textContent = new Date().getFullYear();

let csrfToken = "";

async function request(path, options = {}) {
  const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
  if (csrfToken) headers["X-CSRF-Token"] = csrfToken;
  const response = await fetch(path, {
    ...options,
    headers,
    credentials: "same-origin",
  });
  let payload = {};
  try {
    payload = await response.json();
  } catch {
    throw new Error("The server returned an unexpected response.");
  }
  if (!response.ok) throw new Error(payload.error || "Something went wrong.");
  return payload;
}

function showMessage(node, text, isError = false) {
  if (!node) return;
  node.textContent = text;
  node.classList.toggle("error-message", isError);
  node.classList.toggle("success-message", !isError && Boolean(text));
}

function formValues(form) {
  return Object.fromEntries(new FormData(form).entries());
}

function addOption(select, value, label) {
  const option = document.createElement("option");
  option.value = value;
  option.textContent = label;
  select.append(option);
}

async function loadTests(className, select, placeholder = "Select test") {
  select.replaceChildren();
  addOption(select, "", placeholder);
  select.disabled = true;
  if (!className) return;
  try {
    const data = await request(`/api/tests?class=${encodeURIComponent(className)}`, {
      headers: {},
    });
    for (const test of data.tests) {
      const dateLabel = test.held_on
        ? ` · ${new Date(`${test.held_on}T00:00:00`).toLocaleDateString("en-IN")}`
        : "";
      addOption(select, test.id, `${test.title}${dateLabel}`);
    }
    select.disabled = data.tests.length === 0;
    if (!data.tests.length) addOption(select, "", "No tests published yet");
  } catch (error) {
    select.disabled = true;
    addOption(select, "", "Could not load tests");
  }
}

const lookupForm = document.querySelector("#lookup-form");
if (lookupForm) {
  const classSelect = document.querySelector("#lookup-class");
  const testSelect = document.querySelector("#lookup-test");
  const message = document.querySelector("#lookup-message");
  const resultPanel = document.querySelector("#result-panel");

  classSelect.addEventListener("change", () => {
    resultPanel.hidden = true;
    showMessage(message, "");
    loadTests(classSelect.value, testSelect, "Choose a test");
  });
  lookupForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    resultPanel.hidden = true;
    showMessage(message, "Checking your details…");
    try {
      const data = await request("/api/lookup", {
        method: "POST",
        body: JSON.stringify(formValues(lookupForm)),
      });
      showMessage(message, "");
      renderResult(resultPanel, data.result);
      resultPanel.hidden = false;
    } catch (error) {
      showMessage(message, error.message, true);
    }
  });

  async function openDirectResultLink() {
    const params = new URLSearchParams(window.location.search);
    if (!params.has("class") || !params.has("roll") || !params.has("dob") || !params.has("test")) return;
    classSelect.value = params.get("class");
    document.querySelector("#lookup-roll").value = params.get("roll");
    document.querySelector("#lookup-dob").value = params.get("dob");
    await loadTests(classSelect.value, testSelect, "Choose a test");
    testSelect.value = params.get("test");
    if (testSelect.value) lookupForm.requestSubmit();
  }
  openDirectResultLink();
}

function renderResult(container, result) {
  container.replaceChildren();
  const title = document.createElement("div");
  title.className = "result-topline";
  const heading = document.createElement("div");
  const label = document.createElement("span");
  label.className = "result-kicker";
  label.textContent = "RESULT FOUND";
  const name = document.createElement("h3");
  name.textContent = result.name;
  heading.append(label, name);
  const badge = document.createElement("span");
  badge.className = "class-badge";
  badge.textContent = `Class ${result.class}`;
  title.append(heading, badge);
  const details = document.createElement("p");
  details.className = "result-test-name";
  details.textContent = `${result.title} · Roll no. ${result.roll}`;
  const scoreRow = document.createElement("div");
  scoreRow.className = "score-row";
  const score = document.createElement("strong");
  score.textContent = `${formatMarks(result.marks)} / ${formatMarks(result.max_marks)}`;
  const percent = document.createElement("span");
  percent.textContent = `${((result.marks / result.max_marks) * 100).toFixed(1)}%`;
  scoreRow.append(score, percent);
  const meter = document.createElement("div");
  meter.className = "score-meter";
  const fill = document.createElement("span");
  fill.style.width = `${Math.max(0, Math.min(100, (result.marks / result.max_marks) * 100))}%`;
  meter.append(fill);
  container.append(title, details, scoreRow, meter);
  if (result.pages && result.pages.length) {
    const pagesHeading = document.createElement("h4");
    pagesHeading.className = "copy-heading";
    pagesHeading.textContent = "Your answer-copy pages";
    container.append(pagesHeading);
    const gallery = document.createElement("div");
    gallery.className = "answer-page-gallery";
    for (const page of result.pages) {
      const link = document.createElement("a");
      link.href = page.url;
      link.target = "_blank";
      link.rel = "noopener";
      link.className = "answer-page";
      const image = document.createElement("img");
      image.src = page.url;
      image.alt = `Answer-copy page ${page.page}`;
      image.loading = "lazy";
      const label = document.createElement("span");
      label.textContent = `Page ${page.page}`;
      link.append(image, label);
      gallery.append(link);
    }
    container.append(gallery);
  }
}

function formatMarks(value) {
  return Number.isInteger(Number(value)) ? String(Number(value)) : Number(value).toFixed(2).replace(/0+$/, "").replace(/\.$/, "");
}

const loginForm = document.querySelector("#login-form");
if (loginForm) {
  const loginSection = document.querySelector("#login-section");
  const dashboard = document.querySelector("#dashboard");
  const logoutButton = document.querySelector("#logout-button");
  const loginMessage = document.querySelector("#login-message");

  function showDashboard(authenticated) {
    loginSection.hidden = authenticated;
    dashboard.hidden = !authenticated;
    logoutButton.hidden = !authenticated;
    if (authenticated) {
      refreshDirectory();
      refreshAdminTests();
    }
  }

  async function checkSession() {
    try {
      const data = await request("/api/me", { headers: {} });
      csrfToken = data.csrf;
      showDashboard(data.authenticated);
    } catch {
      showDashboard(false);
    }
  }

  loginForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    showMessage(loginMessage, "Signing in…");
    try {
      const data = await request("/api/login", {
        method: "POST",
        body: JSON.stringify({ password: document.querySelector("#admin-password").value }),
      });
      csrfToken = data.csrf;
      loginForm.reset();
      showMessage(loginMessage, "");
      showDashboard(true);
    } catch (error) {
      showMessage(loginMessage, error.message, true);
    }
  });

  logoutButton.addEventListener("click", async () => {
    try {
      await request("/api/logout", { method: "POST", body: "{}" });
      csrfToken = "";
      showDashboard(false);
      showMessage(loginMessage, "You have signed out.");
    } catch (error) {
      window.alert(error.message);
    }
  });

  document.querySelector("#student-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const message = document.querySelector("#student-message");
    try {
      await request("/api/students", { method: "POST", body: JSON.stringify(formValues(form)) });
      showMessage(message, "Student added.");
      form.reset();
      await refreshDirectory();
    } catch (error) {
      showMessage(message, error.message, true);
    }
  });

  document.querySelector("#test-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const message = document.querySelector("#test-message");
    try {
      await request("/api/tests", { method: "POST", body: JSON.stringify(formValues(form)) });
      showMessage(message, "Test created.");
      form.reset();
      await refreshAdminTests();
    } catch (error) {
      showMessage(message, error.message, true);
    }
  });

  document.querySelector("#result-class").addEventListener("change", refreshAdminTests);
  document.querySelector("#pages-class").addEventListener("change", async () => {
    await loadTests(
      document.querySelector("#pages-class").value,
      document.querySelector("#pages-test"),
      "Select test"
    );
  });
  document.querySelector("#result-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const message = document.querySelector("#result-message");
    try {
      await request("/api/results", {
        method: "POST",
        body: JSON.stringify(formValues(event.currentTarget)),
      });
      showMessage(message, "Result saved. You can update it by saving again.");
      event.currentTarget.elements.marks.focus();
    } catch (error) {
      showMessage(message, error.message, true);
    }
  });

  document.querySelector("#pages-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const message = document.querySelector("#pages-message");
    const files = document.querySelector("#pages-files").files;
    if (!files.length) {
      showMessage(message, "Select at least one answer-copy image.", true);
      return;
    }
    if (files.length > 20) {
      showMessage(message, "Upload up to 20 pages at a time.", true);
      return;
    }
    const body = new FormData();
    body.append("class", document.querySelector("#pages-class").value);
    body.append("test_id", document.querySelector("#pages-test").value);
    body.append("roll", document.querySelector("#pages-roll").value);
    for (const file of files) body.append("files", file);
    showMessage(message, "Uploading pages…");
    try {
      const response = await fetch("/api/result-pages", {
        method: "POST",
        credentials: "same-origin",
        headers: { "X-CSRF-Token": csrfToken },
        body,
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || "Upload failed.");
      showMessage(message, `${payload.uploaded} answer-copy page(s) uploaded.`);
      form.reset();
    } catch (error) {
      showMessage(message, error.message, true);
    }
  });

  document.querySelector("#directory-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    await refreshDirectory();
  });

  async function refreshAdminTests() {
    const className = document.querySelector("#result-class").value;
    await loadTests(className, document.querySelector("#result-test"), "Select a test");
    await loadTests(
      document.querySelector("#pages-class").value,
      document.querySelector("#pages-test"),
      "Select test"
    );
  }

  async function refreshDirectory() {
    const target = document.querySelector("#directory-results");
    const search = document.querySelector("#directory-query").value.trim();
    try {
      const data = await request(`/api/students?q=${encodeURIComponent(search)}`, { headers: {} });
      target.replaceChildren();
      if (!data.students.length) {
        const empty = document.createElement("p");
        empty.className = "muted";
        empty.textContent = "No students found.";
        target.append(empty);
        return;
      }
      const table = document.createElement("table");
      table.className = "directory-table";
      const head = document.createElement("thead");
      head.innerHTML = "<tr><th>Student</th><th>Class</th><th>Roll number</th></tr>";
      const body = document.createElement("tbody");
      for (const student of data.students) {
        const row = document.createElement("tr");
        for (const value of [student.name, `Class ${student.class}`, student.roll]) {
          const cell = document.createElement("td");
          cell.textContent = value;
          row.append(cell);
        }
        body.append(row);
      }
      table.append(head, body);
      target.append(table);
    } catch (error) {
      target.textContent = error.message;
    }
  }

  checkSession();
}
