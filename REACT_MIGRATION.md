# React Migration Plan

Living document. Tick boxes as phases complete. Written to survive
context loss between sessions — if you are picking this up cold,
read "Ground rules" and "Domain rules that must not be lost" first.

**Status:** Migration complete. The React app serves `/` directly; the old
vanilla frontend is deleted from the working tree (still in git history).

---

## Why

The current frontend is three hand-written static files (`frontend/index.html`,
`static/app.js` ~2.3k lines, `static/style.css` ~2.2k lines). It works and is
fully functional, but rendering via template strings is past the size where it
is comfortable to extend, and sustained feature growth is expected.

This was a deliberate decision, not drift. The earlier recommendation was to
*stay* on vanilla, conditioned on the project not growing much. That condition
no longer holds.

## Ground rules

1. **The backend does not change.** No route, schema, service, or migration is
   touched by this migration. All 57 tests must still pass, untouched, at every
   phase. If a phase seems to require a backend change, stop and reconsider.
2. **Build in parallel, never incrementally.** The new app lives in
   `frontend-next/` and is developed to full parity before it replaces anything.
   Do not migrate page-by-page in place — that leaves two live frontends to
   maintain and is where these efforts stall.
3. **The old frontend keeps working until the switch.** It stays served and
   functional right up to Phase 7. It is the fallback.
4. **Node is a build-time dependency only.** Vite compiles to static files that
   FastAPI serves exactly as it serves `frontend/` today. Nothing new runs in
   production.

## Stack

| Concern | Choice | Installed |
| --- | --- | --- |
| Runtime | Node (build-time only) | 24.19.0 LTS |
| Build | Vite | 8.2.2 |
| Framework | React + TypeScript | 19.2 / TS 6.0 |
| Styling | Tailwind | 4.3 (`@tailwindcss/vite`) |
| Components | shadcn/ui | `radix-nova`, Lucide icons |
| Charts | Recharts | Phase 6 |
| Routing | React Router (hash or browser — see Phase 2) | Phase 2 |
| Types | Generated from FastAPI's `/openapi.json` | Phase 2 |

React 19 rather than the 18 originally written here — that is simply what
`create-vite` scaffolds now, and both shadcn/ui and Recharts support it.

Note: shadcn's docs assume Next.js. It works on Vite; the init flow differs.
Tailwind v4 has **no `tailwind.config.js`** — theme tokens are declared in CSS
(`src/index.css`, under `@theme` and `:root`/`.dark`).

**Generate API types from OpenAPI.** FastAPI already publishes the schema.
Deriving TypeScript types from it (e.g. `openapi-typescript`) means frontend
types come from the real backend contract rather than being hand-copied and
drifting. Do this in Phase 2, before any page is written against the API.

---

## Phases

### Phase 0 — Commit current work ✅
- [x] Commit and push all outstanding work (`7daec22`)
- [x] Confirm working tree clean, 57 tests green
- [x] Confirm DB schema and repo in sync (both Alembic migrations committed)

### Phase 1 — Scaffold ✅
- [x] Node 24.19.0 LTS installed (was not present on the machine at all)
- [x] `frontend-next/` — Vite + React + TS
- [x] Tailwind v4 configured via `@tailwindcss/vite`
- [x] shadcn/ui initialised (`components.json`, `button`, `lib/utils`)
- [x] `@/*` alias wired in **both** `vite.config.ts` and the tsconfigs
- [x] Vite `base: "/next/"` so assets resolve behind the mount
- [x] FastAPI mounts `frontend-next/dist` at `/next`, registered **before**
      the catch-all `/` mount. The existing `/` mount is untouched.
- [x] `npm run build` produces a page that loads at `/next`
- [x] Decided: `node_modules/` and `dist/` are both gitignored; the build runs
      at deploy time. 17 source files tracked, no build artefacts.
- [x] Backend unchanged in behaviour — 57 tests still pass

Notes for whoever picks this up:

- **`base: "/next/"` must become `"/"` at cutover** (Phase 7), or every asset
  URL will 404 from the root.
- **The dev proxy is a maintenance point.** `API_PREFIXES` in `vite.config.ts`
  lists every backend path prefix. A new router added to `lr/api/app.py`
  without a matching entry will 404 in `npm run dev` but work in the build —
  a confusing failure mode.
- **shadcn's dark variant is class-based** by default; Phase 2 repointed it at
  `[data-theme="dark"]` to match what already ships.
- The mount is skipped when `frontend-next/dist` is absent, so the backend
  still starts on a machine that has never run a build.

### Phase 2 — Core infrastructure ✅
- [x] TS types generated from `/openapi.json` into `src/api/schema.d.ts`,
      re-runnable with `npm run types` (uvicorn must be running)
- [x] `src/api/types.ts` — friendly aliases over the generated schema, plus a
      unified `Page<T>` (FastAPI emits one concrete schema per paginated
      resource, so the envelope had to be reunified by hand)
- [x] API client: fetch wrapper, `Authorization: Bearer`, `ApiError` carrying
      the status, FastAPI `detail` flattening, 401 → force logout,
      authenticated blob download. **Token is header-only, never in a URL.**
- [x] Auth: login page, token persistence, route guard, cross-tab logout,
      background `/auth/me` session check
- [x] HashRouter + the eight routes, each behind the guard
- [x] Theme system: `data-theme` × `data-accent`, persisted, with the
      View-Transitions circular reveal ported over
- [x] No-flash theme init inline in `index.html`
- [x] App shell: collapsible sidebar, topbar, global search, user menu,
      appearance customizer, toasts

Decisions taken:

- **HashRouter, not BrowserRouter.** Deep links are served by a plain static
  mount with no SPA fallback, so `/next/participants` would 404 on reload.
  Hash routing also keeps existing `#/reconciliation` links working.
- **shadcn's `.dark` class variant was repointed at `[data-theme="dark"]`**
  rather than the app being changed to use a class. One mechanism means a
  shadcn component and a hand-written one cannot disagree about the mode.
- **shadcn's semantic tokens are mapped onto the LR palette** in `@theme`
  (`--color-primary: var(--accent)` and so on), so every shadcn component
  picks up both theme and accent for free.
- **`openapi-typescript` is NOT a dependency.** It peers on TypeScript 5 and
  the project is on 6; installing it would make `npm ci` fail on a clean
  machine. `npm run types` invokes it through a pinned `npx` instead.
- **Session check is fire-and-forget.** `/auth/me` runs on mount but is not
  awaited — blocking first paint on a round trip to catch a rare, self-
  correcting case is the wrong trade.

Verified in a real headless browser over the DevTools protocol, not just by a
green build: all eight routes cold-load and deep-link, in light and dark,
across all three accents; sidebar collapse and theme toggle persist; a forged
token is rejected and returns the user to login with a toast; global search
opens, filters by keyword, and closes.

One real bug was found and fixed this way that the build could not catch:
shadcn's `CommandDialog` renders a `Dialog` **without** a `<Command>` root, so
every cmdk primitive inside it threw on open and the dialog never appeared.
Search now wraps its children in `<Command>` explicitly.

### Phase 3 — Simple pages ✅
- [x] Reports (list cycles, authenticated file download)
- [x] Upload (drag-drop, multi-file, per-file results, post-upload download links)
- [x] `useApi` hook — shared by every page from here on
- [x] Shared loading / error / empty states, page header, download button

Notes:

- **`useApi` discards stale responses.** Change a filter twice quickly and the
  two requests can land out of order; a sequence number means only the newest
  may write state. It also distinguishes `loading` (nothing to show yet) from
  `fetching` (refreshing), so a filter change does not blank the table. Phases
  4-6 depend on both behaviours.
- **A cycle with no `output_filename` gets a disabled button**, not a live one.
  The endpoint 404s in that case, so the old build offered a download that was
  guaranteed to fail.
- **Reports is deliberately not paginated** — one cycle per month means years
  of history fits, and paging would hide how far back the data goes.
- No dependency was added for data fetching. TanStack Query would be
  reasonable later, but the hook is ~60 lines and nothing yet needs a cache.

Verified against the live API in a headless browser: the Reports table renders
all three real cycles, and clicking Download produced a 107 KB `.xlsx` on disk
that is **byte-identical** to the file in `data/output` — so the authenticated
blob path is proven end to end, not just assumed.

Upload was tested without mutating anything. A `.txt` is rejected before the
pipeline stages it, so a real request exercises the form, the per-file result
list and the counts while writing nothing (confirmed: no new `BatchRun`). The
success path — including the post-upload download links and the disabled
button for a cycle with no report — was verified by stubbing that one endpoint
in the browser. **Uploading a genuine Zoom/LMS export was deliberately not
done: it would rewrite real workbooks and real database rows.**

### Phase 4 — Table pages ✅
- [x] Participants (search, company/active/SPOC filters, pagination, detail
      modal, create, activate/deactivate)
- [x] Companies (list, active filter, detail modal with attendance)
- [x] Attendance (cycle/technology/company/status filters, clear-all, pagination)
- [x] Shared: `Pagination`, `FilterSelect`, `MinutesCell`, status badges,
      `useDebounced`, `useAllPages`

Two real bugs were found by driving a browser, both invisible to `tsc`:

- **`page_size` is capped at 100, and exceeding it is a 422, not a clamp.**
  The lookup hooks asked for 200, so the 422 arrived as "no data" and every
  **company dropdown was silently empty** — on Participants, on Attendance,
  and in the create dialog. Fixed by `useAllPages`, which reads `total_pages`
  and fetches the rest, so a reference list can never silently omit options.
- **A required `FilterSelect` rendered blank.** It always substituted its
  "unset" sentinel, but a required select has no matching item, so Radix
  showed neither a value nor the placeholder.

Notes:

- **`useAllPages` is only for small bounded reference lists** (companies,
  technologies, cycles). Never point it at participants or attendance.
- **Capping is displayed, never computed.** `MinutesCell` shows
  `reported_minutes` and adds "of N" only when `raw_minutes_is_exact` is true.
  Every current row has that flag false, so the hint correctly never appears
  on real data — verified with stubbed rows that it appears when it should and
  stays hidden for inexact historical rows.
- **Participants defaults to active only**, matching the old build.
- **`changed_by` is the signed-in user**, not `"api"` — it lands in the audit
  log, so it has to name whoever actually clicked.

Verified against live data: every table's totals match the API exactly
(714 participants, 25 companies, 21,006 attendance rows), and so does every
filter — SPOC 714→23, Present 21,006→4,040, Bosch 714→229 and 21,006→6,834.
Pagination, both detail dialogs, and dark mode all check out.

**Writes were verified without performing them.** Creating a participant or
deactivating one mutates real roster data, so the requests were intercepted
and their shape checked instead: the create body carries the right fields and
`changed_by`, deactivate hits the right URL, and submitting without a company
is refused client-side with zero requests sent. Confirmed afterwards that the
roster was unchanged — 714 participants, none deactivated, no test row left
behind.

### Phase 5 — Reconciliation ✅
- [x] Pending / approved / rejected views driven by `review_status`
- [x] Approve (with the resolved-count + Excel-warning response)
- [x] Reject (with optional reason), reset-to-pending
- [x] Per-row ⋮ menu, assign-to-participant search modal
- [x] Filters held in the URL, so the queue is linkable

How the domain rules are expressed in the UI:

- **Approve reports which half succeeded.** The Excel patch is best effort: a
  locked file returns a warning while the database is already correct. A clean
  approve says "Approved — N attendance records updated"; a warned one says
  "Approved — but the report file was not updated" and names the file. Telling
  the user only "failed" would be wrong, and telling them only "approved"
  would hide a stale workbook.
- **Reset warns before it acts, not after.** Resetting an approved row does not
  undo the attendance record or the patched cell. The confirm dialog says so up
  front, and the server's own warning is surfaced afterwards as well.
- **Reject is a decision, so it asks for a reason** (optional). Six months on,
  "external speaker" is the difference between a decision and a mystery.
- **An approved or rejected row offers only Reset** — never approve or reject
  directly, matching the backend's 409 on those transitions.
- **A pending row with no candidate has no Approve button.** There is nothing
  to approve; assigning a participant by hand is the path.
- **Assign searches the whole roster**, not just suggestions — the reason a row
  is in the queue is usually that automatic matching failed.

Verified against live data: all three tabs match the API exactly (335 pending,
3 approved, 2 rejected), the column heading adapts per tab, and both deep links
resolve correctly — `?classification=Needs Review` → 14, `?has_suggestion=true`
→ 11.

**Every write was verified without performing it.** Approving is the most
destructive action in the app — it writes a mapping, backfills attendance rows,
and patches cells in a workbook on disk — so all three writes were intercepted
and answered with canned responses, deliberately including the two cases a
happy-path test would miss: an approve that could not patch the workbook, and a
reset of an approved row. Request shapes, both toast variants, and both dialogs
were confirmed. Afterwards the database was checked unchanged (335/3/2, 11
mappings, 21,006 attendance rows) and no workbook had been modified.

Testing note: the row ⋮ menu appeared broken under automation until the
headless viewport was widened. Radix opens menus on `pointerdown`, and at the
default 800×600 the rightmost action column sits outside the viewport, so
coordinate-based clicks miss it. That was the harness, not the app.

### Phase 6 — Dashboard + Analytics ✅
- [x] Dashboard: stat cards, recent batch runs, needs-review panel
- [x] Analytics: four stat cards, participants-by-company donut, technology
      column chart, company engagement bars, cycle trend, participation radar,
      top-participants leaderboard
- [x] Cycle filters on technology + company charts; 3/6/12-month range on trend
- [x] Tooltips on all charts (Recharts + JSX, so values escape automatically)
- [x] Placeholder page deleted — `PAGES` is now a total `Record<ViewId, ...>`,
      so adding a view without a component is a type error

Notes:

- **Recharts is code-split.** It is the largest dependency by far and only
  Analytics uses it. Lazily loading that one route keeps it out of the initial
  download: 154 kB gzip for the app, plus a 121 kB chunk on first visit to
  Analytics.
- **"View all" cannot disagree with its own count.** The dashboard's count and
  its link are built from one shared query string, which is what the old build
  got wrong — the card said one thing and the page you landed on showed another.
- **Exclusions live on the card, not in a footnote.** "691 active participants"
  and "691 excluding SPOCs" are different claims; the qualifier is part of the
  stat. Same for the LMS card, which says "self-paced, not a session".
- **Recharts 3 types tooltip content and formatters loosely.** `tooltipFor` and
  `numberFormatter` in `chart-utils.ts` do the narrowing once so no chart casts.

Verified against live data. Dashboard matches the API exactly (691 active
non-SPOC, 25 companies, 14 needing review), and "View all 14" lands on a queue
showing exactly 14. Analytics stat cards match too, and **LMS appears only as
its own card, never in the technology chart**.

The stable-column rule was tested on the hardest available case: August has
only 2 of 9 technologies, and July returns its 8 in a *different* order from
the canonical list. In both, all nine keep their canonical positions and the
missing ones hold their slot at zero.

Two paths real data cannot currently reach were verified with doctored
payloads: small-sample flagging (no company presently qualifies — the faded bar
and the alternate footer both work), and the 3/6/12-month trend windows (only
three cycles exist — with twelve, the windows slice correctly to the most
recent 3 and 6).

### Phase 7 — Cutover ✅
- [x] Full parity pass against the checklist below
- [x] Verified in light **and** dark, all three accents (six combinations,
      all eight routes each, zero console errors)
- [x] Vite `base` set back to `"/"`
- [x] FastAPI's `/` mount points at `frontend-next/dist`; the `/next` mount
      and its redirect are removed
- [x] `frontend/` deleted (present in git history before this commit)
- [x] `frontend-next/README.md` rewritten for the post-cutover world

Additional checks beyond the checklist, because this was the point of no
return for the live app (not for history — `frontend/` remains recoverable
with `git checkout <commit before deletion> -- frontend/`):

- **Logout**, clicked for real: clears the token, clears `localStorage`,
  returns to `/login`.
- **Session persists across a hard reload** — same route, still signed in.
- **`prefers-reduced-motion: reduce`** collapses animation duration to ~0, as
  the stylesheet's blanket override intends.
- **A 390×844 viewport produces no horizontal scroll** on the dashboard or on
  Attendance, the widest table in the app.
- **The "corrected" badge was checked against a real corrected record**
  (11 exist in the live data), not a stub.
- **A real authenticated download was repeated at the new `/` mount** after
  the cutover — not just re-run from `/next` — confirming the blob path
  survived the mount change: the file landed and matched the source exactly.

The migration's actual outcome, restated: eight pages, zero backend changes,
57 tests untouched throughout. Every domain rule enumerated below survived
the rewrite, most of them caught and fixed via real browser testing rather
than being taken on faith from the type checker.

---

## Parity checklist

Every one of these works today. None may regress.

**Auth** — login (domain-restricted), logout, session persistence across
reload, 401 handling, page guarding.

**Dashboard** — active participant count *excluding SPOCs and inactive*,
company count, pending-review count, recent batch runs, needs-review preview,
"View all" deep-linking into Reconciliation pre-filtered.

**Participants** — paginated, search, company filter, active filter, SPOC
filter, sorted by company then name, detail modal (attendance + audit log),
create, deactivate/reactivate.

**Companies** — paginated list, detail modal with attendance.

**Attendance** — filters for cycle, technology, company, status; pagination;
"corrected" badge.

**Reconciliation** — pending/approved/rejected views; approve (writes mapping,
backfills attendance, patches the workbook); reject; reset; assign to arbitrary
participant via search; classification and suggestion filters.

**Upload** — multi-file drag-drop, per-file status, download links for cycles
the batch touched.

**Reports** — cycle list, authenticated `.xlsx` download.

**Analytics** — four stat cards; six charts; cycle filters; trend range filter;
LMS reported separately; hover tooltips.

**Cross-cutting** — light/dark toggle, three accents, collapsible sidebar,
global page search (`/` focuses), toasts, modals, responsive layout,
`prefers-reduced-motion` respected.

---

## API surface

All routes except `/health` require `Authorization: Bearer <jwt>`.

```
POST   /auth/login                              GET    /auth/me
POST   /auth/logout

GET    /participants                            GET    /participants/{id}
POST   /participants                            PATCH  /participants/{id}
POST   /participants/{id}/deactivate
POST   /participants/{id}/reactivate

GET    /companies                               GET    /companies/{id}
GET    /companies/{id}/attendance

GET    /technologies                            GET    /technologies/{id}
GET    /attendance
GET    /reporting-cycles                        GET    /reporting-cycles/{id}
GET    /reporting-cycles/{id}/download

GET    /reconciliation/pending                  GET    /reconciliation/mappings
POST   /reconciliation/mappings/approve
POST   /reconciliation/pending/{id}/reject
POST   /reconciliation/pending/{id}/reset

GET    /batch/runs                              GET    /batch/runs/{id}
POST   /batch/files/process
POST   /batch/files/process-batch

GET    /analytics/overview                      GET    /health   (no auth)
```

Query conventions: `page`, `page_size` (max 100) on paginated routes; list
responses are `{items, total, page, page_size, total_pages}`.

---

## Domain rules that must not be lost

These were established over many sessions. Re-deriving them wrongly in React
would introduce real data bugs.

**LMS is not a technology.** It is a `Technology` row so the pipeline can write
against it, but it is self-paced portal time, not a taught session, and it is
uncapped where sessions are capped. It must be reported separately and never
included in per-technology comparisons. See `PORTAL_TECHNOLOGY_NAME`.

**Raw vs capped minutes.** `AttendanceRecord.raw_minutes` is the true uncapped
duration. The per-technology cap is applied only when a value is *displayed*,
via `CompanyReport.apply_cap()` — the single source of truth. Never re-implement
capping in the frontend.

**SPOCs and inactive participants are excluded** from every count and
aggregate. A SPOC attends but must never count toward a tally.

**Attendance rate = Present / (Present + Absent).** `Ignored` and `Review` rows
are excluded — they are not someone failing to attend, they are rows the
pipeline could not attribute or is required to exclude.

**Name-based reconciliation is suggest-only, never auto-applied.** A name match
is far weaker than an email match; auto-applying would silently credit
attendance to the wrong person.

**Approving a mapping is not just a mapping.** It also backfills the
`AttendanceRecord` and patches the existing `.xlsx` cell. The Excel patch is
best-effort — a locked file returns a warning, not a failure, because the
database is already correct at that point.

**Resetting an approved row does not undo its side effects.** The attendance
record and patched cell are deliberately left; the UI must surface that warning.

**Rejected rows stay rejected.** Approving an email elsewhere must not silently
resurrect a row a human explicitly rejected.

**Small-sample companies sort last** in engagement ranking regardless of rate,
so a one-person 100% cannot outrank a large genuinely-engaged company. They are
still shown and flagged, never hidden.

**Technology column order is pinned** to the all-cycles ranking and does not
re-sort when the cycle filter changes; technologies absent from a cycle render
at zero rather than disappearing.

---

## Frontend implementation notes worth carrying over

**Theme system — no flash.** Theme/accent must be applied to `<html>` before
first paint. In the current build that is an inline `<script>` in `<head>`
(`app.js` loads at end of `<body>`, far too late — dark-mode users saw a white
flash). In Vite, put the equivalent inline script in `index.html`, not in a
React effect. Wrap localStorage access in try/catch — it throws outright in
some privacy modes.

**Charts.** Recharts replaces the hand-built SVG. Two things the current
implementation learned the hard way:
- A CSS `conic-gradient` donut cannot have per-slice hover — it is one paint on
  one element. Stroked arcs (what Recharts uses) give each slice a hit area.
- An SVG mask applies to an element's **children**, so masking a donut wipes
  out its centre label too. Keep the label outside the masked element.

**Tooltip escaping.** If any tooltip renders HTML from data, dynamic values
must be HTML-escaped *before* the snippet is attribute-escaped. Getting the
order wrong lets a company name containing markup execute. React's default JSX
escaping handles this correctly — just never reach for `dangerouslySetInnerHTML`
with company/participant names in it.

**Excel downloads are authenticated** — they need the Bearer header, so they
cannot be a plain `<a href>`. Fetch as a blob and trigger the download.

---

## Known gaps (pre-existing — do not treat as migration regressions)

- Logout is client-side only; no server-side token revocation
- Rate limiting is in-memory: resets on restart, not shared across processes
- Every authenticated user is effectively admin; no real role distinctions
- OTP email verification deferred by the user; never built
- **CORS is hardcoded to localhost and must be changed before any deployment**
- Historical June/July/August records have `raw_minutes_is_exact=False` — the
  capped value was stored before the raw/capped split existed and cannot be
  recovered

---

## Rollback

The cutover is `git revert`-able: reverting that commit restores `frontend/`
and the dual `/` + `/next` mount in `lr/api/app.py`, exactly as they were
through phases 1-6. No backend or database change is bundled into it, so
there is nothing else to unwind.
