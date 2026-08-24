"use strict";

/* =========================================================
   Learning Report Automation - Frontend

   Plain vanilla JS, no build step, no framework - a hash-
   routed single page app calling the FastAPI backend (lr/api)
   directly with fetch(). Kept intentionally simple: this is a
   testing/admin surface over the API, not a polished consumer
   product.
   ========================================================= */

const TOKEN_KEY = "lr_token";
const TOKEN_EMAIL_KEY = "lr_email";

let state = {
  token: localStorage.getItem(TOKEN_KEY) || null,
  email: localStorage.getItem(TOKEN_EMAIL_KEY) || null,
};

// ---------------------------------------------------------
// API helper
// ---------------------------------------------------------

async function api(path, options = {}) {
  const headers = Object.assign(
    { "Content-Type": "application/json" },
    options.headers || {}
  );

  if (state.token) {
    headers["Authorization"] = `Bearer ${state.token}`;
  }

  if (options.body instanceof FormData) {
    delete headers["Content-Type"]; // browser sets multipart boundary
  }

  const response = await fetch(path, { ...options, headers });

  if (response.status === 401) {
    logout("Your session expired - please sign in again.");
    throw new Error("Not authenticated");
  }

  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      detail = body.detail || JSON.stringify(body);
    } catch (_) {}
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }

  const contentType = response.headers.get("content-type") || "";

  if (contentType.includes("application/json")) {
    return response.json();
  }

  return response;
}

async function apiDownload(path, filename) {
  const headers = {};
  if (state.token) headers["Authorization"] = `Bearer ${state.token}`;

  const response = await fetch(path, { headers });

  if (!response.ok) {
    throw new Error("Download failed");
  }

  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

// ---------------------------------------------------------
// Auth
// ---------------------------------------------------------

function showLogin() {
  document.getElementById("login-screen").hidden = false;
  document.getElementById("app-shell").hidden = true;
}

function showApp() {
  document.getElementById("login-screen").hidden = true;
  document.getElementById("app-shell").hidden = false;
  document.getElementById("sidebar-user-email").textContent = state.email || "";
}

async function login(email, password) {
  const response = await fetch("/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });

  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail || "Login failed");
  }

  const body = await response.json();

  state.token = body.access_token;
  state.email = body.email;
  localStorage.setItem(TOKEN_KEY, state.token);
  localStorage.setItem(TOKEN_EMAIL_KEY, state.email);

  showApp();
  navigate("dashboard");
}

function logout(message) {
  state.token = null;
  state.email = null;
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(TOKEN_EMAIL_KEY);
  showLogin();
  if (message) toast(message, "danger");
}

document.getElementById("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();

  const errorBox = document.getElementById("login-error");
  const submitBtn = document.getElementById("login-submit");
  errorBox.hidden = true;
  submitBtn.disabled = true;
  submitBtn.textContent = "Signing in…";

  try {
    await login(
      document.getElementById("login-email").value.trim(),
      document.getElementById("login-password").value
    );
  } catch (err) {
    errorBox.textContent = err.message;
    errorBox.hidden = false;
  } finally {
    submitBtn.disabled = false;
    submitBtn.textContent = "Sign in";
  }
});

document.getElementById("logout-btn").addEventListener("click", async () => {
  try { await api("/auth/logout", { method: "POST" }); } catch (_) {}
  logout();
});

// ---------------------------------------------------------
// Small UI helpers
// ---------------------------------------------------------

function escapeHtml(value) {
  if (value === null || value === undefined) return "";
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function formatDate(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleString(undefined, {
    year: "numeric", month: "short", day: "numeric",
    hour: "2-digit", minute: "2-digit",
  });
}

function toast(message, kind) {
  const el = document.getElementById("toast");
  el.textContent = message;
  el.className = "toast" + (kind ? ` toast-${kind}` : "");
  el.hidden = false;
  clearTimeout(el._timer);
  el._timer = setTimeout(() => { el.hidden = true; }, 3500);
}

function statusBadge(status) {
  const map = {
    Present: "success", success: "success", completed: "success",
    Absent: "neutral", skipped: "neutral",
    Ignored: "neutral",
    Review: "warning", "Needs Review": "warning", running: "warning",
    failed: "danger", completed_with_errors: "danger",
  };
  const kind = map[status] || "neutral";
  return `<span class="badge badge-${kind}">${escapeHtml(status)}</span>`;
}

function openModal(title, bodyHtml) {
  document.getElementById("modal-title").textContent = title;
  document.getElementById("modal-body").innerHTML = bodyHtml;
  document.getElementById("modal-backdrop").hidden = false;
}

function closeModal() {
  document.getElementById("modal-backdrop").hidden = true;
  document.getElementById("modal-body").innerHTML = "";
}

document.getElementById("modal-close").addEventListener("click", closeModal);
document.getElementById("modal-backdrop").addEventListener("click", (e) => {
  if (e.target.id === "modal-backdrop") closeModal();
});

function paginationBar(page, pageSize, total, onChange) {
  const totalPages = Math.max(Math.ceil(total / pageSize), 1);
  const bar = document.createElement("div");
  bar.className = "pagination";
  bar.innerHTML = `
    <div>${total} result${total === 1 ? "" : "s"} — page ${page} of ${totalPages}</div>
    <div class="pagination-controls">
      <button class="btn btn-secondary btn-sm" id="pg-prev" ${page <= 1 ? "disabled" : ""}>Previous</button>
      <button class="btn btn-secondary btn-sm" id="pg-next" ${page >= totalPages ? "disabled" : ""}>Next</button>
    </div>`;
  bar.querySelector("#pg-prev").addEventListener("click", () => onChange(page - 1));
  bar.querySelector("#pg-next").addEventListener("click", () => onChange(page + 1));
  return bar;
}

// ---------------------------------------------------------
// Router
// ---------------------------------------------------------

const VIEW_TITLES = {
  dashboard: "Dashboard",
  participants: "Participants",
  companies: "Companies",
  reconciliation: "Reconciliation",
  upload: "Upload",
  reports: "Reports",
};

const VIEWS = {
  dashboard: renderDashboard,
  participants: renderParticipants,
  companies: renderCompanies,
  reconciliation: renderReconciliation,
  upload: renderUpload,
  reports: renderReports,
};

function navigate(view) {
  window.location.hash = `#/${view}`;
}

async function handleRoute() {
  const hash = window.location.hash.replace(/^#\/?/, "") || "dashboard";
  const view = VIEWS[hash] ? hash : "dashboard";

  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.view === view);
  });
  document.getElementById("view-title").textContent = VIEW_TITLES[view];

  const container = document.getElementById("view-content");
  container.innerHTML = `<div class="loading-state">Loading…</div>`;

  try {
    await VIEWS[view](container);
  } catch (err) {
    container.innerHTML = `<div class="empty-state">Couldn't load this view: ${escapeHtml(err.message)}</div>`;
  }
}

window.addEventListener("hashchange", handleRoute);

document.getElementById("nav").addEventListener("click", (e) => {
  const btn = e.target.closest(".nav-item");
  if (btn) navigate(btn.dataset.view);
});

// =========================================================
// Dashboard
// =========================================================

async function renderDashboard(container) {
  const [participants, companies, technologies, pending, pendingPreview, batches] = await Promise.all([
    api("/participants?page=1&page_size=1"),
    api("/companies?page=1&page_size=1"),
    api("/technologies"),
    api("/reconciliation/pending?page=1&page_size=1&classification=Needs%20Review"),
    api("/reconciliation/pending?page=1&page_size=5&classification=Needs%20Review"),
    api("/batch/runs?page=1&page_size=6"),
  ]);

  container.innerHTML = `
    <div class="stat-grid">
      <div class="stat-card" style="--stat-accent: var(--accent)">
        <div class="stat-value">${participants.total}</div>
        <div class="stat-label">Active participants</div>
      </div>
      <div class="stat-card" style="--stat-accent: #7c3aed">
        <div class="stat-value">${companies.total}</div>
        <div class="stat-label">Companies</div>
      </div>
      <div class="stat-card" style="--stat-accent: #0891b2">
        <div class="stat-value">${technologies.length}</div>
        <div class="stat-label">Technologies</div>
      </div>
      <div class="stat-card" style="--stat-accent: ${pending.total > 0 ? "var(--warning)" : "var(--success)"}">
        <div class="stat-value">${pending.total}</div>
        <div class="stat-label">Pending review</div>
      </div>
    </div>

    <div class="dashboard-grid">
      <div class="card">
        <div class="card-header">
          <div class="card-title">Recent batch runs</div>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Folder</th><th>Status</th><th>Started</th><th>Completed</th></tr></thead>
            <tbody>
              ${batches.items.map((b) => `
                <tr>
                  <td class="cell-muted" style="max-width: 320px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">${escapeHtml(b.folder_path)}</td>
                  <td>${statusBadge(b.status)}</td>
                  <td class="cell-muted">${formatDate(b.started_at)}</td>
                  <td class="cell-muted">${formatDate(b.completed_at)}</td>
                </tr>`).join("") || `<tr><td colspan="4" class="empty-state">No batch runs yet</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div class="card-title">Needs review</div>
          <button class="card-link" id="dash-view-all-pending">View all</button>
        </div>
        <div class="panel-list">
          ${pendingPreview.items.map((p) => `
            <div class="panel-row">
              <div class="panel-row-main">
                <div class="panel-row-title">${escapeHtml(p.raw_name || p.raw_email)}</div>
                <div class="panel-row-sub">${escapeHtml(p.technology_name)} — ${escapeHtml(p.month)} ${escapeHtml(p.year)}</div>
              </div>
              ${statusBadge("Review")}
            </div>
          `).join("") || `<div class="empty-state">Nothing pending review</div>`}
        </div>
      </div>
    </div>
  `;

  document.getElementById("dash-view-all-pending").addEventListener("click", () => navigate("reconciliation"));
}

// =========================================================
// Participants
// =========================================================

let participantsState = { page: 1, pageSize: 20, search: "", isActive: "true", isSpoc: "" };

async function renderParticipants(container) {
  const companies = await api("/companies?page=1&page_size=100");

  container.innerHTML = `
    <div class="toolbar">
      <input type="search" class="search-input" id="p-search" placeholder="Search name or email…" value="${escapeHtml(participantsState.search)}" />
      <select id="p-active">
        <option value="true">Active</option>
        <option value="false">Inactive</option>
        <option value="">All</option>
      </select>
      <select id="p-spoc">
        <option value="">All participants</option>
        <option value="true">SPOC only</option>
        <option value="false">Excluding SPOC</option>
      </select>
      <div class="spacer"></div>
      <button class="btn btn-primary" id="p-new">New participant</button>
    </div>
    <div class="card" id="p-table-card"></div>
  `;

  document.getElementById("p-active").value = participantsState.isActive;
  document.getElementById("p-spoc").value = participantsState.isSpoc;

  document.getElementById("p-search").addEventListener("input", debounce((e) => {
    participantsState.search = e.target.value;
    participantsState.page = 1;
    loadParticipantsTable();
  }, 350));
  document.getElementById("p-active").addEventListener("change", (e) => {
    participantsState.isActive = e.target.value;
    participantsState.page = 1;
    loadParticipantsTable();
  });
  document.getElementById("p-spoc").addEventListener("change", (e) => {
    participantsState.isSpoc = e.target.value;
    participantsState.page = 1;
    loadParticipantsTable();
  });
  document.getElementById("p-new").addEventListener("click", () => openCreateParticipantModal(companies.items));

  await loadParticipantsTable(companies.items);
}

function debounce(fn, ms) {
  let t;
  return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
}

async function loadParticipantsTable(companyList) {
  const card = document.getElementById("p-table-card");
  if (!card) return;
  card.innerHTML = `<div class="loading-state">Loading…</div>`;

  const params = new URLSearchParams({
    page: participantsState.page,
    page_size: participantsState.pageSize,
  });
  if (participantsState.search) params.set("search", participantsState.search);
  if (participantsState.isActive) params.set("is_active", participantsState.isActive);
  if (participantsState.isSpoc) params.set("is_spoc", participantsState.isSpoc);

  const data = await api(`/participants?${params}`);

  const table = document.createElement("div");
  table.innerHTML = `
    <div class="table-wrap">
      <table>
        <thead><tr><th>Name</th><th>Email</th><th>Company</th><th>Phase</th><th>Status</th></tr></thead>
        <tbody>
          ${data.items.map((p) => `
            <tr class="clickable" data-id="${p.id}">
              <td>${escapeHtml(p.name)}${p.is_spoc ? ' <span class="badge badge-neutral">SPOC</span>' : ""}</td>
              <td class="cell-muted">${escapeHtml(p.email)}</td>
              <td>${escapeHtml(p.company_name)}</td>
              <td class="cell-muted">${escapeHtml(p.program_phase || "—")}</td>
              <td>${p.is_active ? statusBadge("Present") : statusBadge("failed")} ${p.is_active ? "" : ""}</td>
            </tr>`).join("") || `<tr><td colspan="5" class="empty-state">No participants match these filters</td></tr>`}
        </tbody>
      </table>
    </div>
  `;
  table.querySelectorAll("tbody tr[data-id]").forEach((row) => {
    row.addEventListener("click", () => openParticipantDetail(parseInt(row.dataset.id, 10)));
  });

  card.innerHTML = "";
  card.appendChild(table);
  card.appendChild(paginationBar(data.page, data.page_size, data.total, (newPage) => {
    participantsState.page = newPage;
    loadParticipantsTable();
  }));
}

async function openParticipantDetail(id) {
  const [participant, attendance, audit] = await Promise.all([
    api(`/participants/${id}`),
    api(`/participants/${id}/attendance?page=1&page_size=10`),
    api(`/participants/${id}/audit-log?page=1&page_size=10`),
  ]);

  const body = `
    <div class="kv-list">
      <div class="kv-row"><span class="kv-key">Email</span><span>${escapeHtml(participant.email)}</span></div>
      <div class="kv-row"><span class="kv-key">Company</span><span>${escapeHtml(participant.company_name)}</span></div>
      <div class="kv-row"><span class="kv-key">Program phase</span><span>${escapeHtml(participant.program_phase || "—")}</span></div>
      <div class="kv-row"><span class="kv-key">SPOC</span><span>${participant.is_spoc ? "Yes" : "No"}</span></div>
      <div class="kv-row"><span class="kv-key">Status</span><span>${participant.is_active ? "Active" : "Inactive"}</span></div>
    </div>

    <div class="section-title">Recent attendance</div>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Technology</th><th>Cycle</th><th>Minutes</th><th>Status</th></tr></thead>
        <tbody>
          ${attendance.items.map((a) => `
            <tr>
              <td>${escapeHtml(a.technology_name)}</td>
              <td class="cell-muted">${escapeHtml(a.month)} ${escapeHtml(a.year)}</td>
              <td class="cell-mono">${a.reported_minutes}</td>
              <td>${statusBadge(a.status)}</td>
            </tr>`).join("") || `<tr><td colspan="4" class="empty-state">No attendance yet</td></tr>`}
        </tbody>
      </table>
    </div>

    <div class="section-title">Change history</div>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Field</th><th>Change</th><th>When</th></tr></thead>
        <tbody>
          ${audit.items.map((a) => `
            <tr>
              <td>${escapeHtml(a.field)}</td>
              <td class="cell-muted">${escapeHtml(a.old_value || "—")} → ${escapeHtml(a.new_value || "—")}</td>
              <td class="cell-muted">${formatDate(a.changed_at)}</td>
            </tr>`).join("") || `<tr><td colspan="3" class="empty-state">No history</td></tr>`}
        </tbody>
      </table>
    </div>

    <div class="form-actions">
      <button class="btn ${participant.is_active ? "btn-danger" : "btn-secondary"}" id="toggle-active-btn">
        ${participant.is_active ? "Deactivate" : "Reactivate"}
      </button>
    </div>
  `;

  openModal(participant.name, body);

  document.getElementById("toggle-active-btn").addEventListener("click", async () => {
    try {
      const action = participant.is_active ? "deactivate" : "reactivate";
      await api(`/participants/${id}/${action}?changed_by=${encodeURIComponent(state.email)}`, { method: "POST" });
      toast(`${participant.name} ${action}d`, "success");
      closeModal();
      loadParticipantsTable();
    } catch (err) {
      toast(err.message, "danger");
    }
  });
}

async function openCreateParticipantModal(companyList) {
  const body = `
    <form id="create-participant-form" class="form-grid">
      <label class="field"><span class="field-label">Name</span><input type="text" id="cp-name" required /></label>
      <label class="field"><span class="field-label">Email</span><input type="email" id="cp-email" required /></label>
      <label class="field">
        <span class="field-label">Company</span>
        <select id="cp-company" required>
          ${companyList.map((c) => `<option value="${c.id}">${escapeHtml(c.name)}</option>`).join("")}
        </select>
      </label>
      <label class="field" style="flex-direction: row; align-items: center; gap: 8px;">
        <input type="checkbox" id="cp-spoc" style="width: auto;" />
        <span class="field-label">SPOC (excluded from attendance tallies)</span>
      </label>
      <div id="cp-error" class="form-error" hidden></div>
      <div class="form-actions">
        <button type="button" class="btn btn-secondary" id="cp-cancel">Cancel</button>
        <button type="submit" class="btn btn-primary">Create participant</button>
      </div>
    </form>
  `;

  openModal("New participant", body);
  document.getElementById("cp-cancel").addEventListener("click", closeModal);

  document.getElementById("create-participant-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errorBox = document.getElementById("cp-error");
    errorBox.hidden = true;

    try {
      await api("/participants", {
        method: "POST",
        body: JSON.stringify({
          name: document.getElementById("cp-name").value.trim(),
          email: document.getElementById("cp-email").value.trim(),
          company_id: parseInt(document.getElementById("cp-company").value, 10),
          is_spoc: document.getElementById("cp-spoc").checked,
          changed_by: state.email,
        }),
      });
      toast("Participant created", "success");
      closeModal();
      loadParticipantsTable();
    } catch (err) {
      errorBox.textContent = err.message;
      errorBox.hidden = false;
    }
  });
}

// =========================================================
// Companies
// =========================================================

let companiesState = { page: 1, pageSize: 20 };

async function renderCompanies(container) {
  container.innerHTML = `<div class="card" id="c-table-card"></div>`;
  await loadCompaniesTable();
}

async function loadCompaniesTable() {
  const card = document.getElementById("c-table-card");
  const data = await api(`/companies?page=${companiesState.page}&page_size=${companiesState.pageSize}`);

  const table = document.createElement("div");
  table.innerHTML = `
    <div class="table-wrap">
      <table>
        <thead><tr><th>Company</th><th>Worksheet</th><th>Participants</th><th>Status</th></tr></thead>
        <tbody>
          ${data.items.map((c) => `
            <tr class="clickable" data-id="${c.id}">
              <td>${escapeHtml(c.name)}</td>
              <td class="cell-muted">${escapeHtml(c.worksheet_name)}</td>
              <td class="cell-mono">${c.participant_count}</td>
              <td>${c.active ? statusBadge("Present") : statusBadge("failed")}</td>
            </tr>`).join("")}
        </tbody>
      </table>
    </div>
  `;
  table.querySelectorAll("tbody tr[data-id]").forEach((row) => {
    row.addEventListener("click", () => openCompanyDetail(parseInt(row.dataset.id, 10)));
  });

  card.innerHTML = "";
  card.appendChild(table);
  card.appendChild(paginationBar(data.page, data.page_size, data.total, (newPage) => {
    companiesState.page = newPage;
    loadCompaniesTable();
  }));
}

async function openCompanyDetail(id) {
  const [company, attendance] = await Promise.all([
    api(`/companies/${id}`),
    api(`/companies/${id}/attendance?page=1&page_size=15`),
  ]);

  const body = `
    <div class="kv-list">
      <div class="kv-row"><span class="kv-key">Worksheet name</span><span>${escapeHtml(company.worksheet_name)}</span></div>
      <div class="kv-row"><span class="kv-key">Active participants</span><span>${company.participant_count}</span></div>
    </div>

    <div class="section-title">Recent attendance</div>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Participant</th><th>Technology</th><th>Cycle</th><th>Minutes</th><th>Status</th></tr></thead>
        <tbody>
          ${attendance.items.map((a) => `
            <tr>
              <td>${escapeHtml(a.participant_name)}</td>
              <td>${escapeHtml(a.technology_name)}</td>
              <td class="cell-muted">${escapeHtml(a.month)} ${escapeHtml(a.year)}</td>
              <td class="cell-mono">${a.reported_minutes}</td>
              <td>${statusBadge(a.status)}</td>
            </tr>`).join("") || `<tr><td colspan="5" class="empty-state">No attendance yet</td></tr>`}
        </tbody>
      </table>
    </div>
  `;

  openModal(company.name, body);
}

// =========================================================
// Reconciliation
// =========================================================

let pendingState = { page: 1, pageSize: 20, classification: "", hasSuggestion: "" };

async function renderReconciliation(container) {
  container.innerHTML = `
    <div class="toolbar">
      <select id="r-classification">
        <option value="">All classifications</option>
        <option value="Needs Review">Needs Review</option>
        <option value="Ignored">Ignored</option>
      </select>
      <select id="r-suggestion">
        <option value="">All</option>
        <option value="true">Has a suggested match</option>
        <option value="false">No suggestion</option>
      </select>
    </div>
    <div class="card" id="r-table-card"></div>
  `;

  document.getElementById("r-classification").value = pendingState.classification;
  document.getElementById("r-suggestion").value = pendingState.hasSuggestion;

  document.getElementById("r-classification").addEventListener("change", (e) => {
    pendingState.classification = e.target.value;
    pendingState.page = 1;
    loadPendingTable();
  });
  document.getElementById("r-suggestion").addEventListener("change", (e) => {
    pendingState.hasSuggestion = e.target.value;
    pendingState.page = 1;
    loadPendingTable();
  });

  await loadPendingTable();
}

async function loadPendingTable() {
  const card = document.getElementById("r-table-card");
  card.innerHTML = `<div class="loading-state">Loading…</div>`;

  const params = new URLSearchParams({ page: pendingState.page, page_size: pendingState.pageSize });
  if (pendingState.classification) params.set("classification", pendingState.classification);
  if (pendingState.hasSuggestion) params.set("has_suggestion", pendingState.hasSuggestion);

  const data = await api(`/reconciliation/pending?${params}`);

  const table = document.createElement("div");
  table.innerHTML = `
    <div class="table-wrap">
      <table>
        <thead><tr><th>Attendee</th><th>Technology / Cycle</th><th>Classification</th><th>Suggested match</th><th></th></tr></thead>
        <tbody>
          ${data.items.map((row) => `
            <tr>
              <td>${escapeHtml(row.raw_name || row.raw_email)}<br /><span class="cell-muted">${escapeHtml(row.raw_email)}</span></td>
              <td class="cell-muted">${escapeHtml(row.technology_name)} — ${escapeHtml(row.month)} ${escapeHtml(row.year)}</td>
              <td>${row.classification === "Ignored" ? statusBadge("Ignored") : statusBadge("Needs Review")}</td>
              <td>
                ${row.suggested_participant_name
                  ? `${escapeHtml(row.suggested_participant_name)}<br /><span class="cell-muted">${escapeHtml(row.suggested_participant_email)} · ${row.suggested_confidence}% confidence</span>`
                  : '<span class="cell-muted">No candidate</span>'}
              </td>
              <td>
                ${row.suggested_participant_id
                  ? `<button class="btn btn-primary btn-sm" data-approve="${row.id}" data-email="${escapeHtml(row.raw_email)}" data-pid="${row.suggested_participant_id}">Approve</button>`
                  : ""}
              </td>
            </tr>`).join("") || `<tr><td colspan="5" class="empty-state">Nothing pending review</td></tr>`}
        </tbody>
      </table>
    </div>
  `;

  table.querySelectorAll("[data-approve]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      try {
        await api("/reconciliation/mappings/approve", {
          method: "POST",
          body: JSON.stringify({
            zoom_email: btn.dataset.email,
            registered_participant_id: parseInt(btn.dataset.pid, 10),
            approved_by: state.email,
          }),
        });
        toast("Mapping approved", "success");
        loadPendingTable();
      } catch (err) {
        toast(err.message, "danger");
        btn.disabled = false;
      }
    });
  });

  card.innerHTML = "";
  card.appendChild(table);
  card.appendChild(paginationBar(data.page, data.page_size, data.total, (newPage) => {
    pendingState.page = newPage;
    loadPendingTable();
  }));
}

// =========================================================
// Upload
// =========================================================

async function renderUpload(container) {
  container.innerHTML = `
    <div class="card">
      <div class="card-body">
        <div class="dropzone" id="dropzone">
          <div class="dropzone-title">Drop Zoom or LMS files here</div>
          <div>or click to browse — .csv / .xlsx, one or many at once</div>
          <input type="file" id="file-input" multiple accept=".csv,.xlsx" hidden />
        </div>
        <div class="file-list" id="upload-results"></div>
      </div>
    </div>
  `;

  const dropzone = document.getElementById("dropzone");
  const fileInput = document.getElementById("file-input");

  dropzone.addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", () => handleFiles(fileInput.files));

  ["dragenter", "dragover"].forEach((evt) =>
    dropzone.addEventListener(evt, (e) => { e.preventDefault(); dropzone.classList.add("dragover"); })
  );
  ["dragleave", "drop"].forEach((evt) =>
    dropzone.addEventListener(evt, (e) => { e.preventDefault(); dropzone.classList.remove("dragover"); })
  );
  dropzone.addEventListener("drop", (e) => handleFiles(e.dataTransfer.files));
}

async function handleFiles(fileList) {
  const files = Array.from(fileList || []);
  if (files.length === 0) return;

  const resultsEl = document.getElementById("upload-results");
  resultsEl.innerHTML = `<div class="loading-state">Processing ${files.length} file${files.length === 1 ? "" : "s"}…</div>`;

  const formData = new FormData();
  files.forEach((f) => formData.append("files", f));

  try {
    const data = await api("/batch/files/process-batch", { method: "POST", body: formData });

    resultsEl.innerHTML = data.results.map((r) => `
      <div class="file-row">
        <span>${escapeHtml(r.file)}</span>
        <span>${statusBadge(r.status)} ${r.detail ? `<span class="cell-muted">${escapeHtml(r.detail)}</span>` : ""}</span>
      </div>
    `).join("");

    toast(`${data.succeeded} succeeded, ${data.needs_attention} need attention`, data.needs_attention ? "danger" : "success");
  } catch (err) {
    resultsEl.innerHTML = `<div class="empty-state">${escapeHtml(err.message)}</div>`;
  }
}

// =========================================================
// Reports
// =========================================================

async function renderReports(container) {
  const data = await api("/reporting-cycles?page=1&page_size=50");

  container.innerHTML = `
    <div class="card">
      <div class="table-wrap">
        <table>
          <thead><tr><th>Cohort</th><th>Phase</th><th>Month</th><th>Year</th><th></th></tr></thead>
          <tbody>
            ${data.items.map((c) => `
              <tr>
                <td>${escapeHtml(c.cohort)}</td>
                <td>${escapeHtml(c.phase)}</td>
                <td>${escapeHtml(c.month)}</td>
                <td>${escapeHtml(c.year)}</td>
                <td><button class="btn btn-secondary btn-sm" data-download="${c.id}" data-filename="${escapeHtml(c.output_filename || "")}">Download</button></td>
              </tr>`).join("") || `<tr><td colspan="5" class="empty-state">No reports yet</td></tr>`}
          </tbody>
        </table>
      </div>
    </div>
  `;

  container.querySelectorAll("[data-download]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      const original = btn.textContent;
      btn.textContent = "Downloading…";
      try {
        await apiDownload(`/reporting-cycles/${btn.dataset.download}/download`, btn.dataset.filename || "report.xlsx");
      } catch (err) {
        toast(err.message, "danger");
      } finally {
        btn.disabled = false;
        btn.textContent = original;
      }
    });
  });
}

// ---------------------------------------------------------
// Boot
// ---------------------------------------------------------

(async function boot() {
  if (!state.token) {
    showLogin();
    return;
  }

  try {
    const me = await api("/auth/me");
    state.email = me.email;
    showApp();
    handleRoute();
  } catch (_) {
    showLogin();
  }
})();
