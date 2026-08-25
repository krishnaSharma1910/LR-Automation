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
const THEME_KEY = "lr.theme";
const ACCENT_KEY = "lr.accent";

let state = {
  token: localStorage.getItem(TOKEN_KEY) || null,
  email: localStorage.getItem(TOKEN_EMAIL_KEY) || null,
};

// ---------------------------------------------------------
// Appearance (theme + accent)
//
// The initial attributes are set by the inline script in
// index.html's <head> so there's no flash before this file even
// loads; everything here is about CHANGING them afterward.
// ---------------------------------------------------------

const SUN_ICON = '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><circle cx="10" cy="10" r="3.4"/><path d="M10 1.8v2M10 16.2v2M18.2 10h-2M3.8 10h-2M15.8 4.2l-1.4 1.4M5.6 14.4l-1.4 1.4M15.8 15.8l-1.4-1.4M5.6 5.6L4.2 4.2"/></svg>';
const MOON_ICON = '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M17 11.6A7.3 7.3 0 0 1 8.4 3 7.5 7.5 0 1 0 17 11.6z"/></svg>';

function currentTheme() {
  return document.documentElement.getAttribute("data-theme") || "light";
}

function currentAccent() {
  return document.documentElement.getAttribute("data-accent") || "violet";
}

function storeSetting(key, value) {
  try { localStorage.setItem(key, value); } catch (_) { /* private mode */ }
}

function commitTheme(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  storeSetting(THEME_KEY, theme);
  syncAppearanceControls();
}

/**
 * Switches theme with a circular wipe originating at `origin`
 * (the element that was clicked), using the View Transitions
 * API. Falls back to an instant swap wherever the API is
 * missing or the user asked for reduced motion - the theme still
 * changes, just without the flourish.
 */
function setTheme(theme, origin) {
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  if (!document.startViewTransition || reduceMotion) {
    commitTheme(theme);
    return;
  }

  const rect = origin
    ? origin.getBoundingClientRect()
    : { left: window.innerWidth - 60, top: 30, width: 0, height: 0 };

  const x = rect.left + rect.width / 2;
  const y = rect.top + rect.height / 2;

  // Distance to the furthest corner - the circle has to grow at
  // least this far to cover the whole viewport.
  const endRadius = Math.hypot(
    Math.max(x, window.innerWidth - x),
    Math.max(y, window.innerHeight - y)
  );

  const transition = document.startViewTransition(() => commitTheme(theme));

  transition.ready.then(() => {
    document.documentElement.animate(
      {
        clipPath: [
          `circle(0px at ${x}px ${y}px)`,
          `circle(${endRadius}px at ${x}px ${y}px)`,
        ],
      },
      {
        duration: 520,
        easing: "cubic-bezier(0.4, 0, 0.2, 1)",
        pseudoElement: "::view-transition-new(root)",
      }
    );
  }).catch(() => { /* transition unsupported mid-flight; theme already applied */ });
}

function setAccent(accent) {
  document.documentElement.setAttribute("data-accent", accent);
  storeSetting(ACCENT_KEY, accent);
  syncAppearanceControls();
}

/** Keeps every appearance control showing the live state. */
function syncAppearanceControls() {
  const theme = currentTheme();
  const accent = currentAccent();

  const toggle = document.getElementById("theme-toggle");
  if (toggle) toggle.innerHTML = theme === "dark" ? SUN_ICON : MOON_ICON;

  document.querySelectorAll("#mode-toggle [data-mode]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.mode === theme);
  });

  document.querySelectorAll("#accent-options [data-accent]").forEach((btn) => {
    const isActive = btn.dataset.accent === accent;
    btn.classList.toggle("active", isActive);
    const check = btn.querySelector(".accent-check");
    if (check) check.hidden = !isActive;
  });
}

function openCustomizer() {
  document.getElementById("customizer").hidden = false;
  document.getElementById("customizer-backdrop").hidden = false;
}

function closeCustomizer() {
  document.getElementById("customizer").hidden = true;
  document.getElementById("customizer-backdrop").hidden = true;
}

document.getElementById("theme-toggle").addEventListener("click", (e) => {
  setTheme(currentTheme() === "dark" ? "light" : "dark", e.currentTarget);
});

const SIDEBAR_KEY = "lr.sidebar";

document.getElementById("sidebar-toggle").addEventListener("click", () => {
  const collapsed = document.documentElement.getAttribute("data-sidebar") === "collapsed";
  const next = collapsed ? "expanded" : "collapsed";
  document.documentElement.setAttribute("data-sidebar", next);
  storeSetting(SIDEBAR_KEY, next);
});

document.getElementById("customizer-open").addEventListener("click", openCustomizer);
document.getElementById("customizer-close").addEventListener("click", closeCustomizer);
document.getElementById("customizer-backdrop").addEventListener("click", closeCustomizer);

document.getElementById("mode-toggle").addEventListener("click", (e) => {
  const btn = e.target.closest("[data-mode]");
  if (btn) setTheme(btn.dataset.mode, btn);
});

document.getElementById("accent-options").addEventListener("click", (e) => {
  const btn = e.target.closest("[data-accent]");
  if (btn) setAccent(btn.dataset.accent);
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closeCustomizer();
});

syncAppearanceControls();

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

function displayNameFromEmail(email) {
  const localPart = (email || "").split("@")[0] || "";
  const name = localPart
    .split(/[._-]+/)
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
  return name || email || "";
}

function showApp() {
  document.getElementById("login-screen").hidden = true;
  document.getElementById("app-shell").hidden = false;

  const name = displayNameFromEmail(state.email);
  document.getElementById("user-menu-name").textContent = name;
  document.getElementById("user-menu-sub").textContent = state.email || "";
  document.getElementById("user-avatar").textContent = name.charAt(0).toUpperCase();
  document.getElementById("user-menu-email").textContent = state.email || "";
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

document.getElementById("user-menu-trigger").addEventListener("click", (e) => {
  e.stopPropagation();
  const dropdown = document.getElementById("user-menu-dropdown");
  dropdown.hidden = !dropdown.hidden;
});
document.addEventListener("click", () => {
  document.getElementById("user-menu-dropdown").hidden = true;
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
    Present: "success", success: "success", completed: "success", Approved: "success",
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
  analytics: "Analytics",
  participants: "Participants",
  companies: "Companies",
  attendance: "Attendance",
  reconciliation: "Reconciliation",
  upload: "Upload",
  reports: "Reports",
};

// Extra search terms per view, beyond its own title - so typing
// what you're actually thinking about ("approve", "excel",
// "roster") finds the right page, not just its exact name.
const SEARCH_KEYWORDS = {
  dashboard: "home overview stats",
  analytics: "charts graphs insights breakdown trends top participants",
  participants: "people roster students trainees",
  companies: "organizations orgs employer",
  attendance: "records minutes sessions technology cycle",
  reconciliation: "review approve reject pending unmatched needs review",
  upload: "import batch files zoom lms csv excel",
  reports: "download excel export workbook",
};

const VIEWS = {
  dashboard: renderDashboard,
  analytics: renderAnalytics,
  participants: renderParticipants,
  companies: renderCompanies,
  attendance: renderAttendance,
  reconciliation: renderReconciliation,
  upload: renderUpload,
  reports: renderReports,
};

// Small hand-drawn inline icons shared across stat cards and the
// Analytics page - no icon font/external library, consistent
// with the rest of the app.
const ICONS = {
  people: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><circle cx="7" cy="6.5" r="3"/><path d="M2 17c0-3 2.2-5 5-5s5 2 5 5"/><circle cx="15" cy="7.5" r="2.3"/><path d="M13.3 12.2c2.3.3 3.9 2 3.9 4.8"/></svg>',
  building: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="10" height="14" rx="1"/><path d="M6 6.5h1M9.5 6.5h1M6 9.5h1M9.5 9.5h1M6 12.5h1M9.5 12.5h1"/><path d="M13 8h3.5a.6.6 0 0 1 .6.6V17h-4"/></svg>',
  review: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><circle cx="10" cy="10" r="7.3"/><path d="M6.8 10.2l2.1 2.1 4.3-4.6"/></svg>',
  clock: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><circle cx="10" cy="10" r="7.3"/><path d="M10 6v4.3l3 2"/></svg>',
  trophy: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M6 3h8v4.2a4 4 0 0 1-8 0V3z"/><path d="M6 4H3.5a1 1 0 0 0-1 1.2c.3 1.7 1.4 3.1 3.5 3.6M14 4h2.5a1 1 0 0 1 1 1.2c-.3 1.7-1.4 3.1-3.5 3.6"/><path d="M10 11.5V15M7 17h6M8 15h4v2H8z"/></svg>',
  layers: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M10 2.5l7.5 4L10 10.5 2.5 6.5 10 2.5z"/><path d="M2.5 10.5L10 14.5l7.5-4M2.5 14.5L10 18.5l7.5-4"/></svg>',
  trend: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M2.5 13.5l4.5-4.5 3 3 6-6.5"/><path d="M12 5.5h4v4"/></svg>',
  portal: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="2.5" y="3.5" width="15" height="11" rx="1.5"/><path d="M7 17.5h6M10 14.5v3"/></svg>',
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
  container.classList.remove("view-enter");
  container.innerHTML = `<div class="loading-state">Loading…</div>`;

  try {
    await VIEWS[view](container);
  } catch (err) {
    container.innerHTML = `<div class="empty-state">Couldn't load this view: ${escapeHtml(err.message)}</div>`;
  }

  // Reading offsetWidth forces a synchronous reflow, which is
  // what makes re-adding the class actually restart the entrance
  // animation. Without it the browser coalesces the remove/add
  // into no change at all and every view after the first would
  // appear with no transition.
  void container.offsetWidth;
  container.classList.add("view-enter");
}

window.addEventListener("hashchange", handleRoute);

document.getElementById("nav").addEventListener("click", (e) => {
  const btn = e.target.closest(".nav-item");
  if (btn) navigate(btn.dataset.view);
});

// ---------------------------------------------------------
// Global "jump to page" search
// ---------------------------------------------------------

const searchInput = document.getElementById("global-search-input");
const searchResultsEl = document.getElementById("topbar-search-results");
let searchActiveIndex = -1;

function matchViews(query) {
  const q = query.trim().toLowerCase();
  if (!q) return [];
  return Object.keys(VIEW_TITLES).filter((view) => {
    const haystack = `${VIEW_TITLES[view]} ${SEARCH_KEYWORDS[view] || ""}`.toLowerCase();
    return haystack.includes(q);
  });
}

function renderSearchResults(matches) {
  searchActiveIndex = matches.length ? 0 : -1;

  if (!matches.length) {
    searchResultsEl.innerHTML = `<div class="empty-state">No matching page</div>`;
    searchResultsEl.hidden = false;
    return;
  }

  searchResultsEl.innerHTML = matches.map((view, i) => `
    <button type="button" class="search-result-item${i === 0 ? " active" : ""}" data-view="${view}">${escapeHtml(VIEW_TITLES[view])}</button>
  `).join("");
  searchResultsEl.hidden = false;

  searchResultsEl.querySelectorAll("[data-view]").forEach((btn) => {
    btn.addEventListener("click", () => {
      navigate(btn.dataset.view);
      closeSearchResults();
    });
  });
}

function closeSearchResults() {
  searchResultsEl.hidden = true;
  searchResultsEl.innerHTML = "";
  searchInput.value = "";
  searchActiveIndex = -1;
}

searchInput.addEventListener("input", (e) => {
  renderSearchResults(matchViews(e.target.value));
});

searchInput.addEventListener("keydown", (e) => {
  const items = () => Array.from(searchResultsEl.querySelectorAll("[data-view]"));

  if (e.key === "Escape") {
    closeSearchResults();
    searchInput.blur();
  } else if (e.key === "ArrowDown") {
    e.preventDefault();
    const list = items();
    if (!list.length) return;
    searchActiveIndex = (searchActiveIndex + 1) % list.length;
    list.forEach((el, i) => el.classList.toggle("active", i === searchActiveIndex));
  } else if (e.key === "ArrowUp") {
    e.preventDefault();
    const list = items();
    if (!list.length) return;
    searchActiveIndex = (searchActiveIndex - 1 + list.length) % list.length;
    list.forEach((el, i) => el.classList.toggle("active", i === searchActiveIndex));
  } else if (e.key === "Enter") {
    const list = items();
    if (list[searchActiveIndex]) {
      navigate(list[searchActiveIndex].dataset.view);
      closeSearchResults();
    }
  }
});

document.addEventListener("click", (e) => {
  if (!document.getElementById("topbar-search").contains(e.target)) {
    closeSearchResults();
  }
});

document.addEventListener("keydown", (e) => {
  if (e.key !== "/") return;
  const tag = document.activeElement && document.activeElement.tagName;
  if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA") return;
  e.preventDefault();
  searchInput.focus();
});

// =========================================================
// Dashboard
// =========================================================

async function renderDashboard(container) {
  const [participants, companies, pending, pendingPreview, batches] = await Promise.all([
    api("/participants?page=1&page_size=1&is_active=true&is_spoc=false"),
    api("/companies?page=1&page_size=1"),
    api("/reconciliation/pending?page=1&page_size=1&classification=Needs%20Review"),
    api("/reconciliation/pending?page=1&page_size=5&classification=Needs%20Review"),
    api("/batch/runs?page=1&page_size=6"),
  ]);

  container.innerHTML = `
    <div class="page-head">
      <div>
        <div class="page-heading-title">Dashboard</div>
        <div class="page-heading-subtitle">An overview of participants, batch runs, and what still needs review.</div>
      </div>
    </div>

    <div class="stat-grid">
      <div class="stat-card">
        <div class="stat-card-top">
          <div class="stat-icon">
            ${ICONS.people}
          </div>
        </div>
        <div class="stat-value">${participants.total}</div>
        <div class="stat-label">Active participants (excl. SPOCs)</div>
      </div>
      <div class="stat-card">
        <div class="stat-card-top">
          <div class="stat-icon">
            ${ICONS.building}
          </div>
        </div>
        <div class="stat-value">${companies.total}</div>
        <div class="stat-label">Companies</div>
      </div>
      <div class="stat-card">
        <div class="stat-card-top">
          <div class="stat-icon">
            ${ICONS.review}
          </div>
        </div>
        <div class="stat-value">${pending.total}</div>
        <div class="stat-label">${pending.total > 0 ? "Pending review" : "All caught up"}</div>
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

  document.getElementById("dash-view-all-pending").addEventListener("click", () => {
    pendingState.status = "pending";
    pendingState.classification = "Needs Review";
    pendingState.page = 1;
    navigate("reconciliation");
  });
}

// =========================================================
// Analytics
// =========================================================

const CHART_COLORS = [
  "var(--chart-1)", "var(--chart-2)", "var(--chart-3)", "var(--chart-4)",
  "var(--chart-5)", "var(--chart-6)", "var(--chart-7)",
];

// ---------------------------------------------------------
// Chart tooltip
//
// One delegated listener for the whole page rather than handlers
// per chart element: charts are re-rendered on every filter
// change, and per-element listeners would have to be re-attached
// (and leak) each time. Anything with a data-tip attribute gets
// a tooltip for free, in any chart, forever.
// ---------------------------------------------------------

let tooltipEl = null;

function chartTooltip() {
  if (!tooltipEl) {
    tooltipEl = document.createElement("div");
    tooltipEl.className = "chart-tooltip";
    tooltipEl.hidden = true;
    document.body.appendChild(tooltipEl);
  }
  return tooltipEl;
}

function positionTooltip(event) {
  const el = chartTooltip();
  const pad = 14;
  const rect = el.getBoundingClientRect();

  // Flip to the other side of the cursor near the viewport edge
  // so the tooltip never gets clipped off-screen.
  let x = event.clientX + pad;
  let y = event.clientY + pad;

  if (x + rect.width > window.innerWidth - 8) x = event.clientX - rect.width - pad;
  if (y + rect.height > window.innerHeight - 8) y = event.clientY - rect.height - pad;

  el.style.left = `${Math.max(x, 8)}px`;
  el.style.top = `${Math.max(y, 8)}px`;
}

document.addEventListener("mouseover", (e) => {
  const target = e.target.closest("[data-tip]");
  if (!target) return;
  const el = chartTooltip();
  el.innerHTML = target.getAttribute("data-tip");
  el.hidden = false;
  positionTooltip(e);
});

document.addEventListener("mousemove", (e) => {
  if (!tooltipEl || tooltipEl.hidden) return;
  if (!e.target.closest("[data-tip]")) {
    tooltipEl.hidden = true;
    return;
  }
  positionTooltip(e);
});

document.addEventListener("mouseout", (e) => {
  if (tooltipEl && !e.relatedTarget?.closest?.("[data-tip]")) tooltipEl.hidden = true;
});

/** Escapes only what a double-quoted HTML attribute needs. */
function attrEscape(value) {
  return String(value).replace(/&/g, "&amp;").replace(/"/g, "&quot;");
}

/**
 * Builds tooltip markup for a data-tip attribute.
 *
 * Two escaping passes, in this order, on purpose: dynamic values
 * are HTML-escaped first so a company name containing markup can
 * never become live HTML, then the finished snippet is
 * attribute-escaped so it survives being written into the
 * attribute. The browser undoes exactly one layer when
 * getAttribute reads it back, leaving the wrapper tags as real
 * elements and the data as inert text.
 */
function tip(title, lines) {
  const body = lines
    .filter(Boolean)
    .map((l) => `<div class="tip-line">${escapeHtml(l)}</div>`)
    .join("");
  return attrEscape(`<div class="tip-title">${escapeHtml(title)}</div>${body}`);
}

function formatMinutes(totalMinutes) {
  const hours = Math.floor(totalMinutes / 60);
  const minutes = Math.round(totalMinutes % 60);
  if (hours === 0) return `${minutes}m`;
  return `${hours}h ${minutes}m`;
}

/** Compact form for headline numbers - "1,189h", not "1189h 37m". */
function formatHoursShort(totalMinutes) {
  return `${Math.round(totalMinutes / 60).toLocaleString()}h`;
}

// ---------------------------------------------------------
// Donut
// ---------------------------------------------------------

/**
 * SVG arc donut rather than a CSS conic-gradient: a gradient is
 * one paint on one element, so individual slices can't be
 * hovered or highlighted. Separate stroked circles give each
 * slice its own hit area, which is what the tooltips need.
 */
function buildDonutChart(items, holeLabel) {
  const total = items.reduce((sum, item) => sum + item.count, 0) || 1;

  const size = 250;
  const stroke = 46;
  const radius = (size - stroke) / 2;
  const circumference = 2 * Math.PI * radius;

  // Hole edge derived from the ring geometry rather than a fixed
  // CSS inset, so the centre label stays correctly sized if the
  // donut or its stroke is ever resized.
  const holeInset = (size - (2 * radius - stroke)) / 2;

  let offset = 0;

  const segments = items.map((item, i) => {
    const color = item.color || CHART_COLORS[i % CHART_COLORS.length];
    const pct = item.count / total;
    const len = pct * circumference;
    const dash = `${len} ${circumference - len}`;
    const thisOffset = offset;
    offset += len;

    const pctLabel = Math.round(pct * 100);

    return `
      <circle class="donut-seg" data-seg="${i}"
              cx="${size / 2}" cy="${size / 2}" r="${radius}"
              fill="none" stroke="${color}" stroke-width="${stroke}"
              stroke-dasharray="${dash}" stroke-dashoffset="${-thisOffset}"
              style="--seg-index:${i}"
              data-tip="${tip(item.label, [
                `${item.count.toLocaleString()} · ${pctLabel}%`,
              ])}"/>
    `;
  }).join("");

  const legendRows = items.map((item, i) => {
    const color = item.color || CHART_COLORS[i % CHART_COLORS.length];
    const pct = Math.round((item.count / total) * 100);
    return `
      <div class="legend-row" data-seg="${i}"
           data-tip="${tip(item.label, [`${item.count.toLocaleString()} · ${pct}%`])}">
        <div class="legend-label"><span class="legend-dot" style="background:${color}"></span><span>${escapeHtml(item.label)}</span></div>
        <div><span class="legend-value">${item.count.toLocaleString()}</span><span class="legend-pct">${pct}%</span></div>
      </div>
    `;
  }).join("");

  return `
    <div class="donut-wrap">
      <div class="donut" style="--donut-size:${size}px; --donut-hole-inset:${holeInset}px">
        <svg class="donut-svg" viewBox="0 0 ${size} ${size}" width="${size}" height="${size}">
          <g transform="rotate(-90 ${size / 2} ${size / 2})">${segments}</g>
        </svg>
        <div class="donut-hole">
          <div class="donut-hole-value">${total.toLocaleString()}</div>
          <div class="donut-hole-label">${escapeHtml(holeLabel)}</div>
        </div>
      </div>
      <div class="legend">${legendRows || '<div class="empty-state">No data yet</div>'}</div>
    </div>
  `;
}

// ---------------------------------------------------------
// Column chart
// ---------------------------------------------------------
/**
 * Splits a label into at most two centred lines so it can sit
 * horizontally under its column. Tilting the labels was what made
 * the axis look messy - wrapping keeps them upright and readable
 * while still fitting a narrow slot.
 */
function wrapLabel(label, maxChars) {
  const words = String(label).split(" ");
  if (words.length === 1 || label.length <= maxChars) return [label];

  const lines = [""];
  for (const word of words) {
    const candidate = lines[lines.length - 1] ? `${lines[lines.length - 1]} ${word}` : word;
    if (candidate.length > maxChars && lines[lines.length - 1] && lines.length < 2) {
      lines.push(word);
    } else {
      lines[lines.length - 1] = candidate;
    }
  }
  return lines;
}

/**
 * Builds a column path with only the TOP corners rounded.
 *
 * A column stands on its baseline, so rounding all four corners
 * (what `rx` on a <rect> does) lifts it off the axis and reads as
 * a toy. Top-only rounding is the convention every serious
 * analytics surface uses, and it needs a path to express.
 */
function columnPath(x, y, w, h, r) {
  const radius = Math.min(r, w / 2, h);
  const bottom = y + h;
  if (h <= 0) return "";
  return [
    `M${x},${bottom}`,
    `V${(y + radius).toFixed(2)}`,
    `Q${x},${y} ${(x + radius).toFixed(2)},${y}`,
    `H${(x + w - radius).toFixed(2)}`,
    `Q${(x + w).toFixed(2)},${y} ${(x + w).toFixed(2)},${(y + radius).toFixed(2)}`,
    `V${bottom}`,
    "Z",
  ].join(" ");
}

/**
 * Vertical columns on a quiet value axis.
 *
 * Hierarchy is deliberate: bar heights and their printed values
 * carry the data, technology names name it, axis ticks give
 * scale, and gridlines sit almost at the threshold of visibility.
 * Printing the values is what lets the gridlines recede that far
 * without the chart becoming unreadable.
 *
 * One restrained accent, no per-bar colour ramp: every column is
 * the same measure, so colouring them differently implied a
 * distinction that does not exist. The tallest column reads as
 * dominant because it is tallest - nothing else is doing that
 * work.
 *
 * Ordering is the caller's responsibility and is deliberately
 * stable across filter changes, so a column keeps its position
 * when the cycle changes instead of re-sorting under the cursor.
 *
 * items: [{ label, value, sub }]
 */
function buildColumnChart(items, valueUnit) {
  if (!items.length) return '<div class="empty-state">No data for this selection</div>';

  const width = 940;
  const height = 300;
  const padTop = 34;      // headroom for the value labels
  const padBottom = 54;   // two lines of wrapped label
  const padLeft = 44;
  const padRight = 8;

  const rawMax = Math.max(...items.map((i) => i.value), 1);

  // Round the axis top up to a clean step so tick labels read as
  // round numbers, and keep the count low - four intervals is
  // plenty of reference for a chart that prints its own values.
  const magnitude = Math.pow(10, Math.floor(Math.log10(rawMax)));
  const step = Math.ceil(rawMax / (magnitude * 2)) * (magnitude / 2);
  const max = Math.ceil(rawMax / step) * step;

  const plotW = width - padLeft - padRight;
  const plotH = height - padTop - padBottom;
  const slot = plotW / items.length;
  const barW = Math.min(slot * 0.46, 44);
  const baseline = padTop + plotH;

  const yFor = (v) => padTop + plotH - (v / max) * plotH;

  const ticks = [];
  for (let v = 0; v <= max + 0.001; v += step) ticks.push(v);

  const gridlines = ticks.map((v) => {
    const isBase = v === 0;
    return `
      <line x1="${padLeft}" y1="${yFor(v).toFixed(1)}" x2="${width - padRight}" y2="${yFor(v).toFixed(1)}"
            stroke="var(--border)" stroke-width="1" stroke-opacity="${isBase ? 1 : 0.45}"/>
      <text x="${padLeft - 14}" y="${(yFor(v) + 3.5).toFixed(1)}" font-size="10.5"
            fill="var(--text-faint)" text-anchor="end"
            letter-spacing="0.01em">${Math.round(v).toLocaleString()}</text>
    `;
  }).join("");

  const maxChars = Math.max(Math.floor(slot / 6.2), 8);

  const columns = items.map((item, i) => {
    const x = padLeft + slot * i + (slot - barW) / 2;
    const y = yFor(item.value);
    const h = Math.max(baseline - y, 0);
    const centreX = padLeft + slot * i + slot / 2;
    const lines = wrapLabel(item.label, maxChars);

    const labelTspans = lines.map((line, li) => `
      <tspan x="${centreX.toFixed(1)}" dy="${li === 0 ? 0 : 11.5}">${escapeHtml(line)}</tspan>
    `).join("");

    // A zero column still needs to hold its place on the axis -
    // a faint stub keeps the slot legible without printing a
    // meaningless "0h" above it.
    const mark = item.value > 0
      ? `<path class="column-bar" d="${columnPath(x, y, barW, h, 4)}" fill="var(--accent)"/>`
      : `<rect class="column-empty" x="${x.toFixed(1)}" y="${(baseline - 2).toFixed(1)}"
               width="${barW.toFixed(1)}" height="2" rx="1" fill="var(--border)"/>`;

    const valueLabel = item.value > 0
      ? `<text class="column-value" x="${centreX.toFixed(1)}" y="${(y - 11).toFixed(1)}"
               font-size="11" font-weight="600" fill="var(--text)"
               text-anchor="middle">${item.value.toLocaleString()}${escapeHtml(valueUnit || "")}</text>`
      : "";

    return `
      <g class="column-group" style="--col-index:${i}"
         data-tip="${tip(item.label, [item.sub])}">
        <rect class="column-hit" x="${(padLeft + slot * i).toFixed(1)}" y="${padTop}"
              width="${slot.toFixed(1)}" height="${plotH.toFixed(1)}" fill="transparent"/>
        ${mark}
        ${valueLabel}
        <text class="column-label" x="${centreX.toFixed(1)}"
              y="${(baseline + 19).toFixed(1)}" font-size="10.5" font-weight="400"
              fill="var(--text-muted)" text-anchor="middle">${labelTspans}</text>
      </g>
    `;
  }).join("");

  return `
    <svg class="column-chart" viewBox="0 0 ${width} ${height}" preserveAspectRatio="xMidYMid meet">
      ${gridlines}
      ${columns}
    </svg>
  `;
}

/**
 * Radar (spider) chart.
 *
 * items: [{ label, count }] - one axis per item, so six items
 * give the hexagon this is tuned for.
 */
function buildRadarChart(items, unitLabel) {
  if (!items.length) return '<div class="empty-state">No data yet</div>';

  const size = 300;
  const cx = size / 2;
  const cy = size / 2 + 4;
  const radius = 96;
  const rings = 4;

  const max = Math.max(...items.map((i) => i.count), 1);
  const total = items.reduce((sum, i) => sum + i.count, 0) || 1;

  // Start at 12 o'clock and go clockwise, which is how these read.
  const angleFor = (i) => (Math.PI * 2 * i) / items.length - Math.PI / 2;

  const pointAt = (i, r) => [
    cx + Math.cos(angleFor(i)) * r,
    cy + Math.sin(angleFor(i)) * r,
  ];

  const polygonAt = (r) =>
    items.map((_, i) => pointAt(i, r).map((n) => n.toFixed(1)).join(",")).join(" ");

  // Concentric guide rings, outermost first so the faint inner
  // ones sit on top rather than being covered.
  const guides = Array.from({ length: rings }, (_, ringIndex) => {
    const r = radius * ((ringIndex + 1) / rings);
    return `<polygon points="${polygonAt(r)}" fill="none"
             stroke="var(--border)" stroke-width="1"/>`;
  }).join("");

  const spokes = items.map((_, i) => {
    const [x, y] = pointAt(i, radius);
    return `<line x1="${cx}" y1="${cy}" x2="${x.toFixed(1)}" y2="${y.toFixed(1)}"
             stroke="var(--border)" stroke-width="1"/>`;
  }).join("");

  const dataPoints = items.map((item, i) => pointAt(i, (item.count / max) * radius));
  const dataPolygon = dataPoints.map((p) => p.map((n) => n.toFixed(1)).join(",")).join(" ");

  const dots = dataPoints.map(([x, y], i) => {
    const item = items[i];
    const pct = Math.round((item.count / total) * 100);
    return `<circle class="radar-dot" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="4"
             fill="var(--accent)" stroke="var(--surface)" stroke-width="2"
             style="--dot-index:${i}"
             data-tip="${tip(`${item.label} ${escapeHtml(unitLabel || "")}`.trim(), [
               `${item.count.toLocaleString()} participants · ${pct}%`,
             ])}"/>`;
  }).join("");

  const axisLabels = items.map((item, i) => {
    // Push labels just past the outer ring, and let the angle
    // decide their anchor so they never overlap the shape.
    const [x, y] = pointAt(i, radius + 22);
    const dx = x - cx;
    const anchor = Math.abs(dx) < 12 ? "middle" : dx > 0 ? "start" : "end";
    return `
      <text class="radar-label" x="${x.toFixed(1)}" y="${(y + 4).toFixed(1)}"
            font-size="11.5" font-weight="600" fill="var(--text-muted)"
            text-anchor="${anchor}" style="--dot-index:${i}">${escapeHtml(item.label)}</text>
      <text class="radar-label" x="${x.toFixed(1)}" y="${(y + 17).toFixed(1)}"
            font-size="10.5" fill="var(--text-faint)"
            text-anchor="${anchor}" style="--dot-index:${i}">${item.count.toLocaleString()}</text>
    `;
  }).join("");

  return `
    <div class="radar-wrap">
      <svg class="radar-chart" viewBox="0 0 ${size} ${size}" preserveAspectRatio="xMidYMid meet">
        <defs>
          <linearGradient id="radar-fill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="var(--accent)" stop-opacity="0.42"/>
            <stop offset="100%" stop-color="var(--accent)" stop-opacity="0.16"/>
          </linearGradient>
        </defs>
        ${guides}
        ${spokes}
        <polygon class="radar-area" points="${dataPolygon}" fill="url(#radar-fill)"
                 stroke="var(--accent)" stroke-width="2" stroke-linejoin="round"/>
        ${dots}
        ${axisLabels}
      </svg>
      <div class="radar-caption">Sessions attended, per participant</div>
    </div>
  `;
}

// ---------------------------------------------------------
// Ring gauges
// ---------------------------------------------------------

/**
 * SVG progress rings, one per company. Same reasoning as the
 * donut: stroked arcs give a real hit area for the tooltip, and
 * a stroke can carry a round cap, which a conic-gradient can't.
 */
function buildRingGrid(rows) {
  if (!rows.length) return '<div class="empty-state">No attendance in this cycle</div>';

  const size = 58;
  const stroke = 7;
  const radius = (size - stroke) / 2;
  const circumference = 2 * Math.PI * radius;

  return `
    <div class="ring-grid">
      ${rows.map((c, i) => {
        const color = CHART_COLORS[i % CHART_COLORS.length];
        const len = (c.attendance_rate / 100) * circumference;
        return `
          <div class="ring-row" style="--ring-index:${i}"
               data-tip="${tip(c.company_name, [
                 `${c.attendance_rate}% of sessions attended`,
                 `${c.participant_count} ${c.participant_count === 1 ? "participant" : "participants"} · ${formatHoursShort(c.total_minutes)} logged`,
                 c.is_small_sample ? "Small sample — ranks last" : "",
               ])}">
            <div class="ring">
              <svg viewBox="0 0 ${size} ${size}" width="${size}" height="${size}">
                <circle cx="${size / 2}" cy="${size / 2}" r="${radius}" fill="none"
                        stroke="var(--neutral-soft)" stroke-width="${stroke}"/>
                <circle class="ring-arc" cx="${size / 2}" cy="${size / 2}" r="${radius}" fill="none"
                        stroke="${color}" stroke-width="${stroke}" stroke-linecap="round"
                        stroke-dasharray="${len.toFixed(1)} ${(circumference - len).toFixed(1)}"
                        transform="rotate(-90 ${size / 2} ${size / 2})"
                        style="--ring-index:${i}"/>
              </svg>
              <div class="ring-hole"><span class="ring-num">${c.attendance_rate}<span class="ring-pct">%</span></span></div>
            </div>
            <div class="ring-main">
              <div class="ring-name">${escapeHtml(c.company_name)}${c.is_small_sample ? " *" : ""}</div>
              <div class="ring-sub">${c.participant_count} ${c.participant_count === 1 ? "person" : "people"} · ${formatHoursShort(c.total_minutes)}</div>
            </div>
          </div>
        `;
      }).join("")}
    </div>
  `;
}
function buildLeaderboard(items) {
  return `
    <div class="leaderboard">
      ${items.map((p, i) => `
        <div class="leaderboard-row">
          <div class="leaderboard-rank">${i + 1}</div>
          <div class="leaderboard-main">
            <div class="leaderboard-name">${escapeHtml(p.participant_name)}</div>
            <div class="leaderboard-sub">${escapeHtml(p.company_name || "")}</div>
          </div>
          <div class="leaderboard-value">${formatMinutes(p.total_minutes)}</div>
        </div>
      `).join("") || '<div class="empty-state">No attendance recorded yet</div>'}
    </div>
  `;
}

function buildTrendChart(items) {
  if (!items.length) return '<div class="empty-state">No reporting cycles yet</div>';

  const width = 560;
  const height = 200;
  const padTop = 16;
  const padBottom = 28;
  // Wide enough that the first/last x-axis labels (which are
  // centred on their data point) don't overhang the viewBox and
  // get clipped - "June 2026" was rendering as "ne 2026".
  const padSide = 52;

  const max = Math.max(...items.map((item) => item.total_minutes), 1);
  const usableWidth = width - padSide * 2;
  const stepX = items.length > 1 ? usableWidth / (items.length - 1) : 0;

  const points = items.map((item, i) => {
    const x = items.length > 1 ? padSide + stepX * i : width / 2;
    const y = height - padBottom - (item.total_minutes / max) * (height - padBottom - padTop);
    return [x, y];
  });

  const linePath = points.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const areaPath = `${linePath} L${points[points.length - 1][0].toFixed(1)},${height - padBottom} L${points[0][0].toFixed(1)},${height - padBottom} Z`;

  const labels = items.map((item, i) => `
    <text class="trend-label" x="${points[i][0].toFixed(1)}" y="${height - 6}" font-size="10.5" fill="var(--text-muted)" text-anchor="middle">${escapeHtml(item.label)}</text>
  `).join("");

  // Dots appear as the line reaches them, so the draw reads as
  // one motion rather than a line and then a set of dots.
  const dots = points.map(([x, y], i) => `
    <circle class="trend-dot" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="3.5"
            fill="var(--accent)" stroke="var(--surface)" stroke-width="1.5"
            style="animation-delay:${300 + i * (800 / Math.max(points.length - 1, 1))}ms"/>
  `).join("");

  // Rough path length for the stroke-dash draw. An approximation
  // is fine (and avoids needing the element in the DOM to call
  // getTotalLength): overshooting just means the line finishes a
  // touch early, which is invisible - undershooting would leave a
  // permanent gap, so this deliberately rounds up.
  let pathLength = 0;
  for (let i = 1; i < points.length; i++) {
    pathLength += Math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]);
  }
  pathLength = Math.ceil(pathLength * 1.1) || 1200;

  return `
    <svg class="trend-chart" viewBox="0 0 ${width} ${height}">
      <defs>
        <linearGradient id="trend-fill" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="var(--accent)" stop-opacity="0.22"/>
          <stop offset="100%" stop-color="var(--accent)" stop-opacity="0"/>
        </linearGradient>
      </defs>
      <path class="trend-area" d="${areaPath}" fill="url(#trend-fill)" stroke="none"/>
      <path class="trend-line" d="${linePath}" fill="none" stroke="var(--accent)" stroke-width="2.4"
            stroke-linecap="round" stroke-linejoin="round" style="--trend-length:${pathLength}"/>
      ${dots}
      ${labels}
    </svg>
  `;
}

let analyticsData = null;
let analyticsState = { techCycle: "all", companyCycle: "all", trendCount: "12" };

/**
 * Rows for the technology chart under the current cycle filter,
 * always in the same order.
 *
 * The backend sorts each slice by its own values, so switching
 * cycles used to re-sort the columns and make them jump around
 * under the cursor. Positions are pinned to the all-cycles
 * ranking instead, and technologies absent from the selected
 * cycle are kept at zero rather than dropped - so a column means
 * the same thing in the same place whatever is selected.
 */
function analyticsTechRows() {
  const canonical = analyticsData.minutes_by_technology;

  if (analyticsState.techCycle === "all") return canonical;

  const slice = analyticsData.minutes_by_technology_by_cycle[analyticsState.techCycle] || [];
  const byName = new Map(slice.map((r) => [r.technology_name, r]));

  return canonical.map((r) => byName.get(r.technology_name) || {
    technology_name: r.technology_name,
    total_minutes: 0,
    average_minutes: 0,
    attendee_count: 0,
  });
}

/** Rows for the company chart under the current cycle filter. */
function analyticsCompanyRows() {
  return analyticsState.companyCycle === "all"
    ? analyticsData.engagement_by_company
    : analyticsData.engagement_by_company_by_cycle[analyticsState.companyCycle] || [];
}

/** Trailing slice of the cycle trend, per the range selector. */
function analyticsTrendRows() {
  const all = analyticsData.engagement_by_cycle;
  const n = parseInt(analyticsState.trendCount, 10);
  return all.slice(Math.max(all.length - n, 0));
}

/**
 * Ring gauges rather than another bar list: this card sits
 * directly beside "time spent by technology", and two horizontal
 * bar charts side by side read as the same chart drawn twice.
 * A percentage is also what a ring expresses best.
 */
function cycleOptions(selected) {
  return `
    <option value="all"${selected === "all" ? " selected" : ""}>All cycles</option>
    ${analyticsData.cycles.map((c) => `
      <option value="${c.id}"${String(selected) === String(c.id) ? " selected" : ""}>${escapeHtml(c.label)}</option>
    `).join("")}
  `;
}

function updateAnalyticsTechCard() {
  const rows = analyticsTechRows();
  document.getElementById("an-tech-body").innerHTML = buildColumnChart(
    rows.map((t) => ({
      label: t.technology_name,
      value: Math.round(t.total_minutes / 60),
      sub: `${Math.round(t.total_minutes / 60).toLocaleString()} hours · avg ${formatMinutes(t.average_minutes)} per person`,
    })),
    "h"
  );
}

function updateAnalyticsCompanyCard() {
  const rows = analyticsCompanyRows();
  document.getElementById("an-company-body").innerHTML = buildRingGrid(rows);
  document.getElementById("an-company-note").hidden = !rows.some((c) => c.is_small_sample);
}

function updateAnalyticsTrendCard() {
  document.getElementById("an-trend-body").innerHTML = buildTrendChart(analyticsTrendRows());
}

async function renderAnalytics(container) {
  analyticsData = await api("/analytics/overview");
  const data = analyticsData;

  const topTech = data.minutes_by_technology[0];
  const topCompany = data.participants_by_company.find((c) => c.label !== "Other");

  container.innerHTML = `
    <div class="page-head">
      <div>
        <div class="page-heading-title">Analytics</div>
        <div class="page-heading-subtitle">How engagement breaks down across companies, technologies, and cycles - active, non-SPOC participants only.</div>
      </div>
    </div>

    <div class="stat-grid">
      <div class="stat-card">
        <div class="stat-card-top">
          <div class="stat-icon">${ICONS.people}</div>
        </div>
        <div class="stat-value">${data.total_active_participants.toLocaleString()}</div>
        <div class="stat-label">Active participants</div>
        <div class="stat-hint">${topCompany ? `Largest cohort: ${escapeHtml(topCompany.label)} (${topCompany.count})` : "No companies yet"}</div>
      </div>

      <div class="stat-card">
        <div class="stat-card-top">
          <div class="stat-icon">${ICONS.clock}</div>
        </div>
        <div class="stat-value">${formatHoursShort(data.session_total_minutes)}</div>
        <div class="stat-label">Total session time</div>
        <div class="stat-hint">Live sessions only — LMS portal time counted separately</div>
      </div>

      <div class="stat-card">
        <div class="stat-card-top">
          <div class="stat-icon">${ICONS.trend}</div>
        </div>
        <div class="stat-value">${data.attendance_rate}%</div>
        <div class="stat-label">Attendance rate</div>
        <div class="stat-hint">Present vs. absent — excludes ignored &amp; unreviewed rows</div>
      </div>

      <div class="stat-card">
        <div class="stat-card-top">
          <div class="stat-icon">${ICONS.layers}</div>
        </div>
        <div class="stat-value">${formatMinutes(data.average_session_minutes)}</div>
        <div class="stat-label">Avg. session time per attendee</div>
        <div class="stat-hint">${topTech ? `Most attended: ${escapeHtml(topTech.technology_name)}` : "No sessions recorded yet"}</div>
      </div>
    </div>

    <div class="chart-grid">
      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Participants by company</div>
            <div class="card-subtitle">Top ${Math.max(data.participants_by_company.length - 1, 0)} companies by headcount</div>
          </div>
        </div>
        <div class="card-body">
          ${buildDonutChart(
            data.participants_by_company.map((c) => ({ label: c.label, count: c.count })),
            "Participants"
          )}
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Most engaged companies</div>
            <div class="card-subtitle">Share of sessions actually attended</div>
          </div>
          <select class="card-select" id="an-company-cycle">${cycleOptions(analyticsState.companyCycle)}</select>
        </div>
        <div class="card-body" id="an-company-body"></div>
        <div class="insight-strip" id="an-company-note" hidden>
          <span class="insight-icon">${ICONS.review}</span>
          <p class="insight-text">
            <strong>*</strong> Fewer than 3 participants — the percentage is real, but it rests
            on too few people to compare fairly, so these rank last.
          </p>
        </div>
      </div>
    </div>

    <div class="card chart-card" style="margin-bottom: 20px;">
      <div class="card-header chart-card-header">
        <div>
          <div class="card-title">Time spent by technology</div>
          <div class="card-subtitle">Hours delivered · taught sessions only</div>
        </div>
        <div class="select-wrap">
          <select class="card-select" id="an-tech-cycle" aria-label="Filter by reporting cycle">${cycleOptions(analyticsState.techCycle)}</select>
        </div>
      </div>
      <div class="card-body chart-card-body" id="an-tech-body"></div>
      <div class="insight-strip">
        <span class="insight-icon">${ICONS.portal}</span>
        <p class="insight-text">
          <strong>${formatHoursShort(data.portal_total_minutes)}</strong>
          of LMS portal time across ${data.portal_attendee_count.toLocaleString()} records.
          Self-paced, so it is tracked apart from taught sessions rather than compared against them.
        </p>
      </div>
    </div>

    <div class="chart-grid">
      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Engagement across cycles</div>
            <div class="card-subtitle">Total reported minutes per reporting cycle</div>
          </div>
          <select class="card-select" id="an-trend-range">
            <option value="3">Last 3 cycles</option>
            <option value="6">Last 6 cycles</option>
            <option value="12" selected>Last 12 cycles</option>
          </select>
        </div>
        <div class="card-body" id="an-trend-body"></div>
      </div>

      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Participation spread</div>
            <div class="card-subtitle">How many sessions each participant actually attended</div>
          </div>
        </div>
        <div class="card-body">
          ${buildRadarChart(
            data.participation_bands.map((b) => ({ label: b.label, count: b.count })),
            "sessions"
          )}
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-header">
        <div>
          <div class="card-title">Top participants by engagement</div>
          <div class="card-subtitle">Highest total reported attendance, all technologies and cycles combined</div>
        </div>
      </div>
      ${buildLeaderboard(data.top_participants)}
    </div>
  `;

  updateAnalyticsTechCard();
  updateAnalyticsCompanyCard();
  updateAnalyticsTrendCard();

  document.getElementById("an-tech-cycle").addEventListener("change", (e) => {
    analyticsState.techCycle = e.target.value;
    updateAnalyticsTechCard();
  });
  document.getElementById("an-company-cycle").addEventListener("change", (e) => {
    analyticsState.companyCycle = e.target.value;
    updateAnalyticsCompanyCard();
  });
  document.getElementById("an-trend-range").addEventListener("change", (e) => {
    analyticsState.trendCount = e.target.value;
    updateAnalyticsTrendCard();
  });
}

// =========================================================
// Participants
// =========================================================

let participantsState = { page: 1, pageSize: 20, search: "", isActive: "true", isSpoc: "", companyId: "" };

async function renderParticipants(container) {
  const companies = await api("/companies?page=1&page_size=100");
  const sortedCompanies = [...companies.items].sort((a, b) => a.name.localeCompare(b.name));

  container.innerHTML = `
    <div class="toolbar">
      <input type="search" class="search-input" id="p-search" placeholder="Search name or email…" value="${escapeHtml(participantsState.search)}" />
      <select id="p-company">
        <option value="">All companies</option>
        ${sortedCompanies.map((c) => `<option value="${c.id}">${escapeHtml(c.name)}</option>`).join("")}
      </select>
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

  document.getElementById("p-company").value = participantsState.companyId;
  document.getElementById("p-active").value = participantsState.isActive;
  document.getElementById("p-spoc").value = participantsState.isSpoc;

  document.getElementById("p-search").addEventListener("input", debounce((e) => {
    participantsState.search = e.target.value;
    participantsState.page = 1;
    loadParticipantsTable();
  }, 350));
  document.getElementById("p-company").addEventListener("change", (e) => {
    participantsState.companyId = e.target.value;
    participantsState.page = 1;
    loadParticipantsTable();
  });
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
  if (participantsState.companyId) params.set("company_id", participantsState.companyId);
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
// Attendance
// =========================================================

let attendanceState = { page: 1, pageSize: 20, companyId: "", technologyId: "", cycleId: "", status: "" };

async function renderAttendance(container) {
  const [companies, technologies, cycles] = await Promise.all([
    api("/companies?page=1&page_size=100"),
    api("/technologies"),
    api("/reporting-cycles?page=1&page_size=50"),
  ]);

  const sortedCompanies = [...companies.items].sort((a, b) => a.name.localeCompare(b.name));
  const sortedCycles = [...cycles.items].sort((a, b) =>
    `${a.year}${a.month}`.localeCompare(`${b.year}${b.month}`)
  ).reverse();

  container.innerHTML = `
    <div class="toolbar">
      <select id="a-cycle">
        <option value="">All cycles</option>
        ${sortedCycles.map((c) => `<option value="${c.id}">Cohort ${escapeHtml(c.cohort)} Phase ${escapeHtml(c.phase)} — ${escapeHtml(c.month)} ${escapeHtml(c.year)}</option>`).join("")}
      </select>
      <select id="a-technology">
        <option value="">All technologies</option>
        ${technologies.map((t) => `<option value="${t.id}">${escapeHtml(t.name)}</option>`).join("")}
      </select>
      <select id="a-company">
        <option value="">All companies</option>
        ${sortedCompanies.map((c) => `<option value="${c.id}">${escapeHtml(c.name)}</option>`).join("")}
      </select>
      <select id="a-status">
        <option value="">All statuses</option>
        <option value="Present">Present</option>
        <option value="Absent">Absent</option>
        <option value="Ignored">Ignored</option>
        <option value="Review">Review</option>
      </select>
    </div>
    <div class="card" id="a-table-card"></div>
  `;

  document.getElementById("a-cycle").value = attendanceState.cycleId;
  document.getElementById("a-technology").value = attendanceState.technologyId;
  document.getElementById("a-company").value = attendanceState.companyId;
  document.getElementById("a-status").value = attendanceState.status;

  document.getElementById("a-cycle").addEventListener("change", (e) => {
    attendanceState.cycleId = e.target.value;
    attendanceState.page = 1;
    loadAttendanceTable();
  });
  document.getElementById("a-technology").addEventListener("change", (e) => {
    attendanceState.technologyId = e.target.value;
    attendanceState.page = 1;
    loadAttendanceTable();
  });
  document.getElementById("a-company").addEventListener("change", (e) => {
    attendanceState.companyId = e.target.value;
    attendanceState.page = 1;
    loadAttendanceTable();
  });
  document.getElementById("a-status").addEventListener("change", (e) => {
    attendanceState.status = e.target.value;
    attendanceState.page = 1;
    loadAttendanceTable();
  });

  await loadAttendanceTable();
}

async function loadAttendanceTable() {
  const card = document.getElementById("a-table-card");
  card.innerHTML = `<div class="loading-state">Loading…</div>`;

  const params = new URLSearchParams({ page: attendanceState.page, page_size: attendanceState.pageSize });
  if (attendanceState.cycleId) params.set("reporting_cycle_id", attendanceState.cycleId);
  if (attendanceState.technologyId) params.set("technology_id", attendanceState.technologyId);
  if (attendanceState.companyId) params.set("company_id", attendanceState.companyId);
  if (attendanceState.status) params.set("status", attendanceState.status);

  const data = await api(`/attendance?${params}`);

  const table = document.createElement("div");
  table.innerHTML = `
    <div class="table-wrap">
      <table>
        <thead><tr><th>Participant</th><th>Company</th><th>Technology / Cycle</th><th>Minutes</th><th>Status</th></tr></thead>
        <tbody>
          ${data.items.map((a) => `
            <tr>
              <td>${escapeHtml(a.participant_name)}<br /><span class="cell-muted">${escapeHtml(a.participant_email)}</span></td>
              <td class="cell-muted">${escapeHtml(a.company_name)}</td>
              <td class="cell-muted">${escapeHtml(a.technology_name)} — ${escapeHtml(a.month)} ${escapeHtml(a.year)}</td>
              <td class="cell-mono">${a.reported_minutes}${a.is_corrected ? ' <span class="badge badge-neutral">corrected</span>' : ""}</td>
              <td>${statusBadge(a.status)}</td>
            </tr>`).join("") || `<tr><td colspan="5" class="empty-state">No attendance matches these filters</td></tr>`}
        </tbody>
      </table>
    </div>
  `;

  card.innerHTML = "";
  card.appendChild(table);
  card.appendChild(paginationBar(data.page, data.page_size, data.total, (newPage) => {
    attendanceState.page = newPage;
    loadAttendanceTable();
  }));
}

// =========================================================
// Reconciliation
// =========================================================

let pendingState = { page: 1, pageSize: 20, status: "pending", classification: "", hasSuggestion: "" };

async function renderReconciliation(container) {
  container.innerHTML = `
    <div class="toolbar">
      <select id="r-status">
        <option value="pending">Pending</option>
        <option value="approved">Approved</option>
        <option value="rejected">Rejected</option>
      </select>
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

  document.getElementById("r-status").value = pendingState.status;
  document.getElementById("r-classification").value = pendingState.classification;
  document.getElementById("r-suggestion").value = pendingState.hasSuggestion;

  document.getElementById("r-status").addEventListener("change", (e) => {
    pendingState.status = e.target.value;
    pendingState.page = 1;
    loadPendingTable();
  });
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

  const status = pendingState.status;

  const params = new URLSearchParams({ page: pendingState.page, page_size: pendingState.pageSize });
  params.set("review_status", status);
  if (pendingState.classification) params.set("classification", pendingState.classification);
  if (pendingState.hasSuggestion) params.set("has_suggestion", pendingState.hasSuggestion);

  const data = await api(`/reconciliation/pending?${params}`);

  const matchHeader = status === "approved" ? "Approved match" : status === "rejected" ? "Rejected" : "Suggested match";
  const emptyMessage = { pending: "Nothing pending review", approved: "Nothing approved yet", rejected: "Nothing rejected" }[status];

  const table = document.createElement("div");
  table.innerHTML = `
    <div class="table-wrap">
      <table>
        <thead><tr><th>Attendee</th><th>Technology / Cycle</th><th>Classification</th><th>${matchHeader}</th><th class="col-actions"></th></tr></thead>
        <tbody>
          ${data.items.map((row) => `
            <tr>
              <td>${escapeHtml(row.raw_name || row.raw_email)}<br /><span class="cell-muted">${escapeHtml(row.raw_email)}</span></td>
              <td class="cell-muted">${escapeHtml(row.technology_name)} — ${escapeHtml(row.month)} ${escapeHtml(row.year)}</td>
              <td>${row.classification === "Ignored" ? statusBadge("Ignored") : statusBadge("Needs Review")}</td>
              <td>
                ${status === "approved"
                  ? (row.resolved_participant_name
                      ? `${escapeHtml(row.resolved_participant_name)}<br /><span class="cell-muted">${escapeHtml(row.resolved_participant_email)}${row.approved_by ? ` · by ${escapeHtml(row.approved_by)}` : ""}${row.resolved_at ? ` · ${formatDate(row.resolved_at)}` : ""}</span>`
                      : '<span class="cell-muted">—</span>')
                  : status === "rejected"
                  ? `<span class="cell-muted">${row.reviewed_by ? `by ${escapeHtml(row.reviewed_by)}` : ""}${row.resolved_at ? ` · ${formatDate(row.resolved_at)}` : ""}${row.reason ? ` · ${escapeHtml(row.reason)}` : ""}</span>`
                  : (row.suggested_participant_name
                      ? `${escapeHtml(row.suggested_participant_name)}<br /><span class="cell-muted">${escapeHtml(row.suggested_participant_email)} · ${row.suggested_confidence}% confidence</span>`
                      : '<span class="cell-muted">No candidate</span>')}
              </td>
              <td class="col-actions row-menu-cell">
                ${status === "pending" && row.suggested_participant_id
                  ? `<button class="btn btn-primary btn-sm" data-approve="${row.id}" data-email="${escapeHtml(row.raw_email)}" data-pid="${row.suggested_participant_id}">Approve</button>`
                  : ""}
                <div class="row-menu">
                  <button class="row-menu-toggle" data-menu-toggle="${row.id}" aria-label="More actions">⋮</button>
                  <div class="row-menu-list" data-menu-list="${row.id}" hidden>
                    ${status === "pending" ? `
                      <button data-action="assign" data-id="${row.id}" data-email="${escapeHtml(row.raw_email)}">Assign to participant…</button>
                      <button data-action="reject" data-id="${row.id}" data-email="${escapeHtml(row.raw_email)}">Reject</button>
                    ` : `
                      <button data-action="reset" data-id="${row.id}" data-email="${escapeHtml(row.raw_email)}">Reset to pending</button>
                    `}
                  </div>
                </div>
              </td>
            </tr>`).join("") || `<tr><td colspan="5" class="empty-state">${emptyMessage}</td></tr>`}
        </tbody>
      </table>
    </div>
  `;

  table.querySelectorAll("[data-approve]").forEach((btn) => {
    btn.addEventListener("click", () => approveUnmatched(btn.dataset.email, parseInt(btn.dataset.pid, 10), btn));
  });

  table.querySelectorAll("[data-menu-toggle]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const list = table.querySelector(`[data-menu-list="${btn.dataset.menuToggle}"]`);
      const wasOpen = !list.hidden;
      table.querySelectorAll("[data-menu-list]").forEach((l) => { l.hidden = true; });
      if (!wasOpen) {
        const rect = btn.getBoundingClientRect();
        list.style.position = "fixed";
        list.style.top = `${rect.bottom + 4}px`;
        list.style.right = `${document.documentElement.clientWidth - rect.right}px`;
        list.hidden = false;
      }
    });
  });

  table.querySelectorAll("[data-action]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      table.querySelectorAll("[data-menu-list]").forEach((l) => { l.hidden = true; });
      const rowId = parseInt(btn.dataset.id, 10);

      if (btn.dataset.action === "assign") {
        openAssignParticipantModal(rowId, btn.dataset.email);
      } else if (btn.dataset.action === "reject") {
        await rejectUnmatched(rowId);
      } else if (btn.dataset.action === "reset") {
        await resetUnmatched(rowId);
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

document.addEventListener("click", () => {
  document.querySelectorAll("[data-menu-list]").forEach((l) => { l.hidden = true; });
});

async function approveUnmatched(zoomEmail, participantId, btn) {
  if (btn) btn.disabled = true;
  try {
    const result = await api("/reconciliation/mappings/approve", {
      method: "POST",
      body: JSON.stringify({
        zoom_email: zoomEmail,
        registered_participant_id: participantId,
        approved_by: state.email,
      }),
    });

    const count = result.resolved_unmatched_count || 0;
    const recordWord = count === 1 ? "record" : "records";
    const warnings = result.excel_update_warnings || [];

    if (warnings.length) {
      toast(`Approved, but ${warnings.join("; ")}`, "danger");
    } else {
      toast(
        count ? `Approved — ${count} attendance ${recordWord} updated` : "Mapping approved",
        "success"
      );
    }

    loadPendingTable();
  } catch (err) {
    toast(err.message, "danger");
    if (btn) btn.disabled = false;
  }
}

async function rejectUnmatched(rowId) {
  try {
    await api(`/reconciliation/pending/${rowId}/reject`, {
      method: "POST",
      body: JSON.stringify({ reviewed_by: state.email }),
    });
    toast("Marked as not a match", "success");
    loadPendingTable();
  } catch (err) {
    toast(err.message, "danger");
  }
}

async function resetUnmatched(rowId) {
  try {
    const result = await api(`/reconciliation/pending/${rowId}/reset`, {
      method: "POST",
      body: JSON.stringify({ reviewed_by: state.email }),
    });
    toast(result.warning || "Moved back to pending review", result.warning ? "danger" : "success");
    loadPendingTable();
  } catch (err) {
    toast(err.message, "danger");
  }
}

function openAssignParticipantModal(rowId, zoomEmail) {
  const body = `
    <div class="field">
      <span class="field-label">Search participants by name or email</span>
      <input type="search" id="assign-search" placeholder="Start typing…" autocomplete="off" />
    </div>
    <div id="assign-results" class="panel-list"></div>
  `;

  openModal(`Assign ${zoomEmail}`, body);

  const resultsEl = document.getElementById("assign-results");

  const search = debounce(async (query) => {
    if (!query || query.trim().length < 2) {
      resultsEl.innerHTML = `<div class="empty-state">Type at least 2 characters</div>`;
      return;
    }
    const data = await api(`/participants?search=${encodeURIComponent(query)}&page_size=10`);
    resultsEl.innerHTML = data.items.map((p) => `
      <div class="panel-row clickable" data-pick="${p.id}">
        <div class="panel-row-main">
          <div class="panel-row-title">${escapeHtml(p.name)}</div>
          <div class="panel-row-sub">${escapeHtml(p.email)} · ${escapeHtml(p.company_name)}</div>
        </div>
      </div>
    `).join("") || `<div class="empty-state">No participants match</div>`;

    resultsEl.querySelectorAll("[data-pick]").forEach((el) => {
      el.addEventListener("click", async () => {
        closeModal();
        await approveUnmatched(zoomEmail, parseInt(el.dataset.pick, 10));
      });
    });
  }, 300);

  document.getElementById("assign-search").addEventListener("input", (e) => search(e.target.value));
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

    const cycles = data.reporting_cycles || [];

    resultsEl.innerHTML = `
      ${data.results.map((r) => `
        <div class="file-row">
          <span>${escapeHtml(r.file)}</span>
          <span>${statusBadge(r.status)} ${r.detail ? `<span class="cell-muted">${escapeHtml(r.detail)}</span>` : ""}</span>
        </div>
      `).join("")}
      ${cycles.length ? `
        <div class="file-row file-row-downloads">
          <span>Reports updated by this upload</span>
          <span class="download-group">
            ${cycles.map((c) => `
              <button class="btn btn-secondary btn-sm" data-download="${c.id}" data-filename="${escapeHtml(c.output_filename || "")}">
                Download Cohort ${escapeHtml(c.cohort)} Phase ${escapeHtml(c.phase)} — ${escapeHtml(c.month)} ${escapeHtml(c.year)}
              </button>
            `).join("")}
          </span>
        </div>
      ` : ""}
    `;

    resultsEl.querySelectorAll("[data-download]").forEach((btn) => {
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
