# Architecture & Status

Living document — what this system is, how it's put together, and what's
already been built. See [ROADMAP.md](ROADMAP.md) for what's planned next,
[DEPLOYMENT.md](DEPLOYMENT.md) for putting it online, and
[QUICKSTART.md](QUICKSTART.md) to actually run it.

## What this is

Learning Report Automation, for Nasscom Foundation's WWRT program. It ingests
Zoom attendance exports and LMS engagement reports, reconciles them against a
company/participant roster, and produces per-company Excel attendance
workbooks — the deliverable stakeholders actually read. A React admin
dashboard sits on top for day-to-day management (roster, attendance,
reconciliation, reports) without needing Excel or the CLI at all.

## Stack

- **Backend**: Python, FastAPI, PostgreSQL (production) / SQLite (local
  sandbox + tests), SQLAlchemy 2.0 ORM, Alembic migrations, openpyxl for
  Excel, pandas for data wrangling, JWT auth.
- **Frontend**: React + Vite (`frontend-next/`), Tailwind, shadcn/radix
  components. Built to static files and served by the same FastAPI process
  (`StaticFiles` mount) — one process, one origin, no CORS needed.
- **CLI**: `python main.py` / `python main.py --batch <folder>` — the
  original interface, still fully functional, and NOT a separate
  implementation: it calls the exact same `lr/` modules the API does.

## How the pieces fit together

All real business logic — file parsing, reconciliation, Excel generation,
the roster-snapshot lifecycle, roster sync — lives in plain Python modules
under `lr/`, `config/`. Neither `main.py` (CLI) nor `lr/api/` (FastAPI)
reimplements any of it; they're both thin callers into the same core. This
is why the CLI and the web API never drift apart in behavior.

```
main.py (CLI)  ─┐
                 ├─→  lr/  (parsers, reconciliation, exporters, db)  →  Postgres
lr/api/ (FastAPI)┘
                            ↑
        frontend-next/ (React SPA, built to static files, served by FastAPI)
```

Key modules:
- `lr/parsers/` — Zoom/LMS/participant-master file readers.
- `lr/db/write_path.py`, `roster_sync.py`, `roster_snapshot.py` — how data
  gets INTO the database (attendance records, roster sync from Excel, the
  per-cycle frozen-roster lifecycle).
- `lr/db/repository.py` — the read-path the live pipeline uses (database is
  the system of record now, not `Participant_Master.xlsx` directly).
- `lr/exporters/`, `lr/reports/` — Excel generation (`generate_from_snapshot`,
  `regenerate_cycle`), the company-worksheet column/row logic.
- `lr/api/routers/` + `lr/api/services/` — the REST surface, one router+
  service pair per resource (participants, companies, attendance,
  reconciliation, reporting-cycles, batch, analytics, auth).

## Data model (the essentials)

- **Company** — one worksheet per company in the generated report. Config-
  driven identity (`config/company_sheet_mapping.py`), not derived from any
  one roster file.
- **Participant** — the live roster. `is_active` (soft-deleted, never hard-
  deleted — history stays attributable), `is_spoc` (excluded from every
  report/tally/snapshot — a company's point of contact, not a trainee),
  `program_phase` (free text, e.g. "Phase 1+2").
- **ReportingCycle** — one per cohort+phase+month+year. Carries a
  `snapshot_status` lifecycle: `none` (grandfathered/pre-feature) →
  `frozen` (has an authoritative roster snapshot) → `invalidated` (admin
  reset it, awaiting a replacement) → `frozen` again at a new version.
- **ReportingCycleParticipant** — a FROZEN, versioned copy of the roster at
  capture time, scoped to the cycle's own phase (a Phase-1-only enrollee
  never lands on a Phase 2 cycle's snapshot, and vice versa). This — not the
  live `Participant` table — is what report generation actually reads from.
  Old versions are never deleted.
- **AttendanceRecord** — one row per participant per technology per cycle,
  written once a file's been processed.
- **ParticipantAuditLog**, **ReportingCycleSnapshotEvent** — append-only
  audit trails. Every roster change and every snapshot capture/reset is
  attributable to who, when, and why.

## What's been built (roughly chronological)

1. **Original pipeline** — Excel-in, Excel-out, no database. `main.py`
   reading `Participant_Master.xlsx`/`Company_Layout_Template.xlsx` directly.
2. **Database-backed pipeline + API** — Postgres became the system of
   record; `roster_sync.py` (diff-and-sync, audit-logged, safe to re-run)
   replaced hand-editing the master file; FastAPI added over it.
3. **React migration** (7 phases) — the original server-rendered/vanilla-JS
   frontend replaced end to end by `frontend-next/`, cut over fully.
4. **Roster snapshots** (`ROSTER_SNAPSHOTS.md` has the full design log) — a
   per-cycle frozen, versioned roster, decoupled from the live participant
   table, so regenerating an old month never reflects today's roster.
   Includes reset/replace (admin-only correction of a wrong snapshot, full
   audit trail) and wiring Regenerate into the production API/UI.
5. **WWRT Cohort 6 Aug'26 data refresh** — real roster rebuilt from the
   authoritative WWRT export; 4 new companies onboarded; phase-scoped
   snapshot capture added (a Phase-1-only person can't end up on a Phase 2
   report); a real bug fixed where a missing `program_phase` could reach the
   database as the literal string `"NaN"`; the "dual-role SPOC + real
   participant" exception handled (excluded from nothing, counted as a real
   participant).
6. **Companies/Participants/Attendance UI redesign** — Companies page is a
   single-row-per-company expandable list (click a row, see who's active
   there inline, participant/SPOC counts broken out separately — not a
   table-plus-modal, and not a multi-column grid, which had its own
   card-stretching bug); Attendance page rebuilt as a searchable participant
   list with a full per-person history dialog, instead of one row per
   lecture attended.
7. **Two-tier roles (Super Admin / Admin)** — `User.role`, a `roles_for()`
   helper making a Super Admin's role set a strict superset of an Admin's
   (`{"admin", "super_admin"}` vs `{"admin"}`), so every existing
   `require_role("admin")` route stayed open to a Super Admin unchanged; a
   Super-Admin-only "Accounts" page/API to create and deactivate logins,
   replacing the old CLI-only path. Deactivating an account invalidates its
   already-issued session immediately, not just future logins. See
   [DEPLOYMENT.md](DEPLOYMENT.md), also added this round, for hosting the
   frontend on Vercel against this backend from a separate origin.
8. **Removed the roster-snapshots beta page** — it existed to prove the
   snapshot mechanism before trusting it in production; that purpose was
   fulfilled once Phase 5's cutover shipped, and everything since has
   exercised the real mechanism directly against production. The sandbox
   testing infrastructure it used (`sandbox_session.py`, `sandbox_seed.py`)
   stayed - the sandbox-based test suite still depends on it - only the
   beta-specific router/service/page/tests were deleted. See
   `ROSTER_SNAPSHOTS.md`'s Phase 4 section for the historical record.

## Known limitations (accepted, not accidental)

- **No CI/deploy automation** — `npm run build` has to be run by hand and
  the server serves whatever's sitting in `frontend-next/dist/`. Worth
  fixing regardless of any bigger roadmap item.
- **Hash-based routing** (`#/reports`) rather than clean URLs — cosmetic.
- **One oversized JS chunk** (Analytics page not code-split) — flagged by
  every build, easy fix, not yet done.
- **An old, pre-React `frontend/` directory** may still be sitting in the
  repo, unused since the React cutover — worth confirming and deleting.
- **Windows/SQLite file-lock quirk** — the dev server holds the sandbox
  SQLite file open, so tests must be run with the server stopped (documented
  in QUICKSTART.md).
