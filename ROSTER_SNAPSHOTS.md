# Per-Cycle Roster Snapshots

Living document. Written to survive context loss between sessions — if you
are picking this up cold, read "Why", "Facts established", and "Decisions
made" before touching any code. Tick boxes as phases complete.

**Status:** Phases 0-5's pipeline cutover complete, audited, and verified
(78/78 tests passing, including against the real production database). A
dedicated pre-merge audit (see Phase 5 section below) found and fixed one
real, serious gap - a grandfathered cycle could have been given a
retroactive snapshot - before it ever reached production traffic. The old
`LearningReport.generate()` has been deleted (confirmed zero callers). The
real pipeline now generates from the roster snapshot. The admin-only
snapshot reset/replace feature and the production Regenerate wiring that
closes its correction loop (see the two sections near the end of this
document) are both complete and tested (104/104 passing). Not yet merged
to `main` - awaiting review.
**Branch:** `feature/roster-snapshots` (created off `main` at commit `4eec860`).
`main` is untouched and stays deployable until the merge happens.

---

## Why

Today, participant roster membership for a report comes from
`data/master/Company_Layout_Template.xlsx` — a hand-maintained file with one
worksheet per company and one row per participant, baked in. Two things are
wrong with that, both raised directly by the user:

1. **The app is meant to be the primary way people get edited from now on**,
   not Excel — that's the whole reason the dashboard exists. But right now,
   nothing the app does (create a participant, deactivate one, change a
   company) has any effect on that template. Someone still has to open Excel
   and edit it by hand, every time, or new participants simply never appear
   in a report.
2. **There is no concept of "the roster as it stood in a given month."** The
   template is one static file, reused for every cycle. If someone leaves in
   August, and you regenerate July's report later, July's report is *wrong*
   — it reflects today's roster, not July's. The user's own example: someone
   present in June and July, gone by August, must still appear if July is
   ever regenerated, and must never appear in August once they've left.

A comment already in `lr/db/models.py` (near `ParticipantAuditLog`)
anticipated exactly this and deliberately deferred it:

> "ParticipantAuditLog is an append-only change log, not full temporal
> versioning (e.g. SCD2). That's sufficient because the deliverable is a
> frozen monthly snapshot - nothing today needs to regenerate a past month's
> report using the roster exactly as it stood back then. Revisit this only
> if that requirement shows up later."

It showed up. This document is that revisit.

## Ground rules

1. **`main` does not change until Phase 5.** All work happens on
   `feature/roster-snapshots`. `main` stays exactly as it is — the current
   pipeline, the current frontend — deployable at every point.
2. **New pipeline logic is proven against a sandboxed database first**, never
   against production. `DATABASE_URL` already supports pointing at any
   SQLite file (see `lr/db/session.py`), so a second, fully separate
   database is nearly free to stand up — no reason to risk a real
   `AttendanceRecord` or `ReportingCycle` while this is still being built.
3. **The existing generation pipeline keeps working exactly as it does
   today, for the entire duration of this work.** Uploading more files for
   an existing cycle must keep adding to that cycle's file, not silently
   rebuild it — this is a normal, frequent thing (a company's report can go
   out mid-month on partial data, then get more data later in the month).
4. **Once a cycle's roster snapshot is frozen, nothing may change it
   automatically, ever** — not a participant edit, not a deactivation, not
   a company change, not time passing. That is the entire point of this
   feature. The only two ways a frozen cycle's *content* changes at all are
   (a) reconciliation approving an already-matched person's attendance value
   (unaffected by this work, see below), and (b) someone explicitly clicking
   "Regenerate" on that specific cycle.
5. **Old cycles are grandfathered.** June/July/August 2026 (already
   generated before this feature exists) are never touched, never get a
   retroactive snapshot, and stay exactly as they are — the physical files
   already sitting in `data/output/` are their own historical record. This
   feature applies to cycles processed from here forward.

## Facts established (verified against the real codebase and real data,
not assumed — re-verify if anything here seems to have drifted)

- **There are three separate master files**, not one:
  - `data/master/Participant_Master.xlsx` — flat list (Sno, Company, Name,
    Email; 746 rows). Feeds `roster_sync.py: sync_participants()`, which
    diffs it against the `Participant` table (Excel → DB, one direction).
  - `data/master/Company_Layout_Template.xlsx` — one sheet per company
    (25 sheets), one row per **non-SPOC** participant, technology columns
    blank, ending in a `Grand Total` row and a disclaimer row. Copied fresh
    as the starting point for a cycle's report **only the first time** that
    cycle's output file doesn't yet exist (`learning_report.py:103`); once
    it exists, later processing opens and adds to it rather than resetting.
  - `data/master/Reconciliation_Master.xlsx` — known zoom-email → registered-
    participant mappings, feeds `ReconciliationMapping` via `roster_sync`.
- **Row-insertion into the layout template is safe**, because the code that
  reads it already works by scanning, not fixed offsets:
  - `CompanyReport.get_participant_rows()` scans column A/email column for
    whatever rows exist.
  - `CompanyReport.find_grand_total_row()` finds it **by searching for the
    label**, not an offset.
  - `CompanyReport.calculate_totals()` **recomputes the SUM formula ranges
    from a fresh scan every time it runs** — insert a row above Grand Total
    and the totals correctly extend to include it on the next call.
- **`sync_companies()` sources companies from the `COMPANY_SHEET_MAPPING`
  config**, never from Excel or the DB — so every company that exists in the
  DB today is guaranteed to already have a mapped sheet name. A genuinely
  *new* company (no existing sheet at all) cannot occur through today's UI.
- **`AttendanceRecord` already stores everything needed to fully rebuild a
  report's attendance values** — `raw_minutes`, `status`, `is_corrected`,
  keyed by `reporting_cycle_id`. Regeneration does not need the original
  uploaded Zoom/LMS files; it can rebuild purely from the database.
- **`ParticipantAuditLog` has zero entries with `field='email'`, ever.** The
  registered-email-edit feature (`PATCH /participants/{id}` with a new
  email, or the `participant_admin.py update-email` CLI command) has never
  actually been used, through any path, in this system's history.
- **The "two people who changed email" the user recalled were reconciliation
  mappings, not registered-email edits** — verified by opening the real
  `Learning_Report_Cohort6_Phase2_August2026.xlsx` directly: Akhila
  Gundrathi's row (MCO sheet, row 4) and Valarmathi Gopal's row (Cognizant
  Technology Solutions sheet, row 13) both show the corrected value with the
  yellow "corrected" fill, exactly as expected. Their *registered* email
  never changed — a *different* zoom-reported email got linked to their
  existing, unchanged record. This worked correctly because
  `patch_participant_cell` looks up a row by the participant's current DB
  email, and in both cases that value was never edited.
- **The real, still-theoretical risk**: if a registered email *is* ever
  edited (now genuinely possible via the app), and that participant already
  has a row in an existing report keyed by their old email,
  `patch_participant_cell` (used by reconciliation approve) would fail to
  find a matching row — safely, as a warning, not a wrong write, but it
  would fail. This has never happened because the edit-email feature has
  never been used. It will need to happen correctly once this feature ships.
- ~~There is currently no "edit participant" UI anywhere in the frontend.~~
  **No longer true as of Phase 1** — `EditParticipantDialog.tsx` now calls
  `PATCH /participants/{id}` from both the participants table and the
  detail dialog. Before Phase 1, this was true, and is almost certainly
  *why* a past email correction needed manual intervention: there was no
  other way to do it. Left here so the reasoning survives, not because
  it's still current.

## Decisions made

- **New table `ReportingCycleParticipant`** — the frozen roster snapshot.
  One row per participant, per cycle, with **denormalized** fields (name,
  email, company_id, company_name, program_phase) captured *as they were at
  snapshot time* — never a live join to the current `Participant` row, so a
  later correction to that person's record never silently rewrites a past
  cycle's history.
- **Captured once**: the first time any file is processed for a cycle (the
  same moment `generate()` today decides to copy the template because the
  output doesn't exist yet). Every subsequent touch to that cycle — adding
  more technology files, or an explicit Regenerate — reuses the existing
  snapshot rows. It is never recomputed automatically.
- **`Company_Layout_Template.xlsx` becomes layout-only**: headers, the ten
  technology columns, the Grand Total row, the disclaimer — zero baked-in
  participant rows. At generation time, the app writes that cycle's frozen
  snapshot rows into a fresh copy of this skeleton, then proceeds through
  the **existing, unmodified** `update_attendance()` / `calculate_totals()`.
- **The database becomes the sole authority for roster membership**,
  starting now. `Participant.is_active` and `.company_id` decide who's on
  the roster for the next cycle to be snapshotted; the layout template's
  rows (or lack of them) no longer matter for that question at all.
- **Company changes** (moving between two *existing* companies): affects
  only cycles that haven't been snapshotted yet. Never retroactive to an
  already-frozen cycle — same rule as everything else here.
- **Creating a genuinely new company is out of scope for this work.** It
  needs a fresh Excel sheet skeleton with correct formatting, a materially
  different problem than writing a row into a sheet that already exists.
  Stays a `COMPANY_SHEET_MAPPING` code change for now.
- **Regenerate is an explicit, deliberate action** (a button on a cycle),
  never automatic. Reprocessing/uploading more files for an existing cycle
  must keep behaving exactly as today (open the file, add to it) — that's
  routine and frequent. Rebuilding the whole workbook from scratch is not
  something that should ever happen as a side effect of an upload.
- **Regenerate rebuilds purely from the database**: that cycle's frozen
  `ReportingCycleParticipant` rows, plus every `AttendanceRecord` already
  stored for that `reporting_cycle_id`. No original files are needed.
- **`patch_participant_cell` needs to look up rows by that cycle's *frozen*
  snapshot email**, not the participant's live email, once
  `ReportingCycleParticipant` exists — this is what keeps a future
  registered-email edit from silently breaking a reconciliation patch to an
  old, already-frozen report.
- ~~An "Edit participant" dialog (name / email / company) needs to be
  built.~~ **Done in Phase 1** (`EditParticipantDialog.tsx`) — built first,
  ahead of the schema work, exactly as planned.

## Domain rules that must not be lost

These are easy to get subtly wrong later. Re-derive them from first
principles only if this section is somehow missing — don't guess.

- **A frozen cycle's roster never changes automatically, for any reason.**
  The only way its content changes after the fact is a deliberate, explicit
  action — a reconciliation approval patching one already-matched person's
  value, or someone clicking Regenerate. Nothing else.
- **Reconciliation-mapping approval and editing a registered email are two
  different actions with different consequences.** Approving a mapping
  links a *different* raw email to an existing, unchanged participant
  record — it must never be conflated with, or implemented as, an edit to
  `Participant.email`.
- **SPOCs are excluded from every snapshot**, matching how
  `Company_Layout_Template.xlsx`'s rows already exclude them today (verified:
  Vidhita Khanna, a SPOC, has no row in the current Aon sheet).
- **Regeneration reuses the existing frozen snapshot — it never recomputes
  one**, no matter how long after the original freeze it's clicked.
- **Raw-vs-capped minutes, LMS-not-a-technology, and every other existing
  reporting rule are untouched by this work.** Regeneration reads
  `AttendanceRecord.raw_minutes` and re-applies `Technology.max_minutes` at
  write time, exactly like the current pipeline already does — capping is
  still never computed anywhere except at that one point.

## Phases

### Phase 0 — Sandbox infrastructure ✅ done
- [x] Second, dedicated SQLite database (`data/db/sandbox_roster.db`), own
      engine/session (`lr/db/sandbox_session.py`), fully separate from
      production `DATABASE_URL` — hardcoded, not env-driven, so it can
      never accidentally point at production regardless of environment.
      Production is actually Postgres (see `.env`); the sandbox being
      SQLite makes the two structurally incapable of colliding.
- [x] Seed script (`lr/db/sandbox_seed.py`, `python -m lr.db.sandbox_seed`):
      a realistic slice of real-shaped data — all 25 real companies and
      all real technologies (via the same config-driven
      `sync_companies()`/`sync_technologies()` the real pipeline uses),
      plus 11 hand-seeded participants across 3 companies (mix of active/
      inactive/SPOC). Rebuilds the sandbox schema by running the REAL
      Alembic migration chain (`alembic upgrade head` with `DATABASE_URL`
      overridden in a subprocess) rather than `create_all()` — proves
      every migration actually applies cleanly, not just that model
      definitions match.
- [x] New API routes namespaced separately (`/beta/...`, `lr/api/routers/
      beta.py`), bound only to `get_sandbox_db` — reuses the exact same
      `participant_service`/`company_service` functions the production
      routers call (both take a plain `Session`, agnostic to which engine
      it's bound to), so business logic can't drift between the two
      surfaces. Verified isolated end-to-end in
      `tests/test_beta_sandbox.py`: a participant seeded only in the
      sandbox is invisible to `/participants`, a write through `/beta/
      participants/{id}/deactivate` never changes production row counts.

### Phase 1 — Edit participant + the schema ✅ done
- [x] Edit-participant dialog (name / email / company) —
      `EditParticipantDialog.tsx`, wired into both the participants table's
      row menu and the detail dialog's footer. The first real use of
      `PATCH /participants/{id}` from the frontend (verified via headless
      CDP: prefilled correctly, sends the right body, shows a toast, closes
      cleanly from both entry points, zero console errors). Deliberately
      scoped to name/email/company only, per this doc's own scope note —
      SPOC and program phase stay out of this dialog.
- [x] `ReportingCycleParticipant` table + migration
      (`alembic/versions/2a9cb171ed96_...py`, chained onto the real
      production head `b2d5f8a1c3e7`) — denormalized name/email/
      company_id/company_name/program_phase, `captured_at`, a unique
      constraint on (reporting_cycle_id, participant_id). No `updated_at`
      — the row is never expected to change after creation.
- [x] Snapshot-capture step (`lr/db/roster_snapshot.py:capture_snapshot`) —
      idempotent (a second call for the same cycle returns the existing
      rows untouched, even if the live roster changed since), excludes
      SPOCs and inactive participants, denormalizes fields at call time
      so a later Participant edit can never retroactively rewrite a
      captured cycle. **Deliberately NOT yet wired into the live
      `main.py`/`write_path.get_or_create_reporting_cycle` pipeline** —
      see the module's own docstring: nothing reads
      `ReportingCycleParticipant` yet (that's Phase 2), so wiring capture
      into real uploads now would mean writing rows into the production
      database for a mechanism that isn't finished or consumed. That
      wiring is Phase 2's job, once generation actually reads from this
      table.
- [x] Company-change rule: affects only not-yet-frozen cycles — enforced
      structurally by capture_snapshot()'s denormalization (nothing ever
      re-derives a snapshot row's company from the live Participant), and
      proven directly in
      `test_earlier_cycle_snapshot_survives_a_later_dropout_and_company_move`
      using the user's own June/July/August example: a participant who
      drops out or changes company between two cycles' captures still
      shows correctly in the earlier cycle's snapshot and correctly
      excluded/updated in the later one.
- [x] All of the above tested against the Phase 0 sandbox with real
      inserts/queries (`tests/test_roster_snapshot.py`, 3 tests, all
      passing), not assumptions. Full suite: 61 passed.

### Phase 2 — Generation rebuilt on the snapshot ✅ done
- [x] `Company_Layout_Template.xlsx` slimmed to layout-only (no rows) — via
      `lr/exporters/snapshot_report.py:slim_template()`, a general
      transformer (not a one-off script) that strips every sheet down to
      header + one blank "style scaffold" row + Grand Total + disclaimer.
      **Never runs against the real master file in place** — it copies
      source → dest first (proven in
      `test_slim_template_never_touches_the_source`, which hashes the real
      `data/master/Company_Layout_Template.xlsx` before and after). The
      real file only ever becomes a `dest_path` at Phase 5 cutover,
      deliberately, once this is proven.
- [x] Generation writes a cycle's frozen snapshot into a fresh skeleton
      copy — `generate_from_snapshot()`, matching `generate()`'s existing
      accumulate-across-runs behavior exactly (template copied only the
      first time `output_path` doesn't exist; later calls open and add).
      Roster rows are grouped by company and written once per worksheet
      via `write_roster_rows()` (idempotent — a second call for an
      already-populated sheet is a no-op), independent of which companies
      happen to appear in any one technology file's dataframe.
- [x] Existing `update_attendance()` / `calculate_totals()` confirmed
      unchanged and still correct against snapshot-written rows — not just
      "confirmed", but structurally guaranteed: `generate()` was refactored
      to extract the per-technology worksheet loop into
      `LearningReport.apply_attendance_updates()` (behavior-preserving; the
      full suite was green before and after), and `generate_from_snapshot()`
      calls that exact same method. Both paths run identical code, so they
      cannot silently drift apart. Proven in
      `test_generate_from_snapshot_accumulates_across_two_technology_files`
      (two technology files, same cycle: roster rows written once, both
      technologies' data survive, `Total Minutes` still holds a live `=SUM(...)`
      formula).
- [x] `resolve_patch_email()` added (`lr/db/roster_snapshot.py`) — resolves
      the correct email to patch a cell by: a cycle's frozen snapshot email
      if one was captured, else the participant's live email (for
      grandfathered pre-feature cycles). **Not yet wired into
      `reconciliation_service._patch_report_cell`** — that's real,
      currently-shipping code, and no production cycle has a snapshot yet,
      so today's live-email lookup is still correct for every cycle that
      actually exists. Wiring it in belongs at Phase 5, once real cycles
      start getting snapshots — tracked in Open Items below.

### Phase 3 — Regenerate ✅ done
- [x] Explicit "Regenerate" action (`snapshot_report.regenerate_cycle()`),
      rebuilding a cycle's workbook from its frozen snapshot + every stored
      `AttendanceRecord` for it. Refuses (raises `ValueError`) for a cycle
      with zero snapshot rows — protects ground rule 5 at this layer too,
      so a grandfathered June/July/August cycle can never accidentally get
      a retroactive snapshot just because someone clicks Regenerate on it.
      Always overwrites from a fresh template copy — unlike `generate()`/
      `generate_from_snapshot()`, which only replace the template on a
      cycle's first file — because a full rebuild is the entire point of
      this action, not something to guard against.
- [x] No dependency on original uploaded files — writes directly from
      `AttendanceRecord.raw_minutes` / `.status` / `.is_corrected` fields
      (re-applying `Technology.max_minutes` via the same
      `CompanyReport.apply_cap()` the live pipeline uses), never touches a
      Zoom/LMS file. A SPOC's `AttendanceRecord` (SPOCs are excluded from
      every snapshot) is skipped rather than crashing — proven in
      `test_regenerate_rebuilds_purely_from_database`, along with cap
      application and `CORRECTED_FILL` restoration.

### Phase 4 — Beta dashboard page ✅ done, later removed (2026-09)
**Removed** once its purpose was fulfilled: this page existed to prove the
snapshot mechanism end to end before trusting it in production. Phase 5
below did that cutover, and everything since (reset/replace, Regenerate,
the WWRT data refresh) has exercised the real mechanism directly against
production for months - the beta page had no remaining purpose as a live
feature, so `RosterSnapshotsBetaPage.tsx`, `beta.py`, `beta_report_service.py`,
`beta_report.py`, and their tests were deleted. The sandbox itself
(`sandbox_session.py`, `sandbox_seed.py`) was NOT removed - it's still
this project's only way to test snapshot logic without touching
production, and every sandbox-based test in this doc still depends on it.
Left below verbatim as the historical record of what Phase 4 was and why.
- [x] "Roster Snapshots" page under a new **Beta** sidebar group
      (`RosterSnapshotsBetaPage.tsx`, `/#/roster-snapshots-beta`), wired
      only to `/beta/...` routes → `get_sandbox_db` → the Phase 0 sandbox.
      "Upload" here is a plain `email,minutes` CSV, not a real Zoom/LMS
      export — a deliberate scope decision (see
      `beta_report_service.py`'s module docstring): this phase proves the
      snapshot mechanism end to end, not a second implementation of
      Zoom/LMS parsing against sandbox data that could never match a real
      export's shape anyway. `generate_from_snapshot()` itself is the same
      real Phase 2 function, unmodified. Page includes a "Reset sandbox"
      action (wipes + reseeds via `sandbox_seed.seed_sandbox()`) so a
      click-through can always start from a known state.
- [x] Full click-through, proven twice — once via the real HTTP API
      (`tests/test_beta_report_routes.py`, 5 tests) and once through the
      actual rendered UI in a headless browser (technology dropdown
      populated from `/beta/technologies`, a real file set on the CSV
      input via CDP `DOM.setFileInputFiles`, real form submission, real
      toasts, real table update) — not stubbed fetches: upload a cycle,
      deactivate a participant, upload a second cycle and confirm they're
      excluded from it while still present if the first cycle is read
      again, then Regenerate and confirm the rebuilt file has the exact
      minutes values that were originally uploaded.
- **Bug caught during this phase's own verification, not by a static
  review**: the beta upload path initially only called
  `generate_from_snapshot()` (writes Excel cells) and never
  `write_path.write_attendance()` (writes `AttendanceRecord` rows) — the
  same two-call order `main.py` always uses. Regenerate, which rebuilds
  *purely* from `AttendanceRecord`, silently produced an empty workbook
  (a real UI click reported "0 attendance values applied" instead of
  erroring). Fixed by calling the real, unmodified `write_attendance()`
  right after generation, in the same order and with the same SPOC-folded-
  into-`ignored_df` shape `main.py` already uses. The test that should
  have caught this only asserted `>= 0`; it's now `> 2` and checks the
  actual regenerated cell values match what was uploaded — a lesson worth
  keeping: a Regenerate/reproduction test needs to assert on a real
  number, not just "didn't crash."

### Phase 5 — Cutover
- [x] Point the real pipeline at the new generation path
- [ ] Merge `feature/roster-snapshots` into `main`
- [x] Retire the old baked-in-rows template approach (see note below on what
      "retired" means concretely)
- [ ] Update this document's status to complete (blocked on the merge above)

**A real, necessary prerequisite surfaced during this phase**: the
`reporting_cycle_participants` migration (`2a9cb171ed96`, added in Phase 1)
had only ever been applied to the SQLite sandbox, never to the real
production Postgres database. The first attempt to run the cutover code
against production failed with `relation "reporting_cycle_participants"
does not exist` - a clean, loud failure exactly as intended, not silent
data corruption. Fixed by running `alembic upgrade head` for real, once,
against production. Purely additive (one `CREATE TABLE` + two indexes,
nothing dropped or altered) - production is now at head (`2a9cb171ed96`).
Anyone repeating this cutover on a different environment needs to do the
same before the new code path will work there.

**How `main.py`'s `run_reconciliation_and_report()` actually changed** -
the reliability discussion that preceded this work (see conversation, not
reproduced here) established that database availability was ALREADY a
hard, unprotected requirement for this function (`load_participants()` a
few lines in has never had a try/except around it) - so resolving the
cycle/snapshot doesn't introduce new fragility, it just makes that same
existing requirement apply one step earlier. Concretely:

- **New, load-bearing, unprotected step ("STEP 5.5")**, added right after
  session setup and BEFORE `load_participants()`: resolves the
  `ReportingCycle` and calls `capture_snapshot()`. If either raises (DB
  unreachable), the whole run fails immediately - no Excel is written, no
  silent fallback to the live roster.
- **`cycle_info` is now a required parameter**, not optional - report
  generation has no meaning without a cycle to attach a snapshot to, and
  both real callers (`process_zoom_report`, `process_lms_report`) already
  always built and passed one. The `if cycle_info is not None:` dead branch
  in STEP 10 is gone.
- **Generation itself** (`LearningReport.generate()` → replaced by
  `generate_from_snapshot()`) stays in the exact same position it always
  was: after the reconciliation steps, still UNPROTECTED, still the
  primary, load-bearing deliverable. `Company_Layout_Template.xlsx` is
  never opened directly anymore - `ensure_slim_template()` lazily builds
  `Company_Layout_Template.slim.xlsx` from it once (copy-then-edit, proven
  never to touch the source - see `test_slim_template_never_touches_the_
  source`, and re-verified by hash after this phase's own test run
  actually built the real slim file for the first time).
- **STEP 10's `try/except` is unchanged in shape and purpose** - it now
  wraps only what it always conceptually protected: `set_reporting_cycle_
  output_filename`, `build_technology_lookup`, `write_attendance`,
  `promote_reconciliation_suggestions`, `write_unmatched_attendees`,
  `finish_batch_run_file`. The redundant second `get_or_create_reporting_
  cycle()` call that used to live inside this block is gone (the cycle
  resolved in STEP 5.5 is reused).

  > **Superseded 2026-09-29 (F3 in REVIEW_2026-09.md).** STEP 10's
  > `try/except` is gone. It logged a write-path failure and still
  > returned True, leaving the database half-written behind a
  > "successful" run - and from 2026-09-21 it was hiding a real bug
  > (`promote_reconciliation_suggestions()` failing on every run with
  > a username-match suggestion). A pipeline run is now one unit of
  > work: `main.run_reconciliation_and_report()` runs every step,
  > STEP 5.5's cycle and snapshot included, through one
  > `PipelineSession` (`lr/db/session.py`) and commits once at the
  > end. Any failure rolls the whole run back, restores the report
  > file to how it was before the run, and is re-raised to the
  > caller. See `tests/test_pipeline_transaction.py`.
- **`write_attendance`'s `participant_df` is now scoped to the snapshot**,
  not every currently-active participant - this was a real gap found
  during verification (see below), not something explicitly planned in
  earlier phases.

**Two real bugs found and fixed during this phase's own verification, not
by static review alone:**

1. **`write_attendance()` was still being handed the full live roster.**
   `write_path.write_attendance()` itself was never touched (it does
   exactly what it's told), but `main.py` was passing it `participant_df`
   = every active participant, not the cycle's frozen snapshot. Someone
   added to the roster AFTER a cycle's snapshot froze would still have
   gotten an `AttendanceRecord` for that cycle - a real mismatch between
   `AttendanceRecord` and `ReportingCycleParticipant` that would have
   quietly reintroduced exactly the "historical snapshot + live roster
   mixture" this whole feature exists to prevent, just in the database
   rather than the Excel file. Fixed by filtering `participant_df` to
   `snapshot_participant_ids` before the call, in both `main.py` and
   `beta_report_service.py` (which had the identical gap). Proven by
   `test_cutover_never_leaks_live_roster_into_a_frozen_cycle`, which adds
   a brand-new participant mid-cycle and asserts they get neither a
   worksheet row nor an `AttendanceRecord` for that cycle. One consequence
   worth knowing: since `capture_snapshot()` already excludes SPOCs
   entirely, SPOCs no longer get an `AttendanceRecord` at all going
   forward (previously they got one with status "Ignored"). Checked this
   is safe - `analytics_service` already filters `Participant.is_spoc`
   directly via a join, never by relying on a SPOC having an
   `AttendanceRecord` - so nothing downstream depended on that record
   existing.
2. **Reconciliation's cell-patch used the participant's LIVE company and
   email, not the cycle's frozen values.** `reconciliation_service.
   _patch_report_cell()` looked up `participant.company_id` (to pick the
   worksheet) and `participant.email` (to find the row) directly from the
   live `Participant` row. After a company change or an email correction
   made after a cycle's snapshot froze, this would have patched the WRONG
   worksheet, or failed to find a row that still exists correctly under
   the old (frozen) email. Fixed to look up the cycle's
   `ReportingCycleParticipant` row first and use its `company_id`/`email`
   when one exists, falling back to the live values only for a
   grandfathered cycle with no snapshot at all.

**"Retire the old baked-in-rows template approach" - what this concretely
means**: `Company_Layout_Template.xlsx` being opened directly and read for
its pre-baked participant rows is retired - nothing in the live pipeline
opens that file directly anymore; it is only ever a `source_path` for
`ensure_slim_template()`, exactly once. `LearningReport.generate()` itself
(the pre-cutover function) was confirmed to have zero remaining callers
(grepped the whole repo for `LearningReport.generate(` - only comments/
docstrings referenced it by name, no actual call site) during the
pre-merge audit below, and was deleted outright rather than left as dead
code - `apply_attendance_updates()` and `build_output_filename()`, the
two pieces of it still genuinely used, were already extracted as
independent staticmethods before this, so deleting it touched nothing
else. Full suite re-verified green immediately after (78 passed).

**Tests run**: full suite, 78 passed after the pre-merge audit fixes below
(74 from Phases 0-4 plus 4 in `tests/test_main_pipeline_cutover.py`, which
calls `main.run_reconciliation_and_report()` directly against the sandbox
with a synthetic, already-parsed `attendance_df` - Zoom/LMS parsing
itself, steps 1-5, is completely untouched by this cutover, so re-testing
it wasn't necessary). Also ran the reconciliation-approve tests
(`test_approve_mapping_resolves_pending_row_and_writes_attendance`,
`test_reset_approved_row_warns_about_side_effects`) against real
production Postgres specifically, since they're the ones exercising the
now-changed `_patch_report_cell` path.

## Pre-merge audit (found and fixed a real bug before it shipped)

A dedicated audit pass, done specifically because merging this changes the
actual live pipeline, checked 8 things. **One of them (#7) surfaced a
serious, previously-undetected gap** - the tests above were green, but
they never happened to exercise the one scenario where it mattered.

1. **Any remaining `LearningReport.generate()` calls in production
   paths?** None (verified by grepping the whole repo). Since deleted -
   see above.
2. **Any remaining live `Participant` queries that can affect report
   membership?** None. Every `select(Participant)` in the codebase was
   individually checked: identity-matching (`load_participants`, one call
   site), CRUD, roster sync, or a suggest-only reconciliation candidate
   (`write_unmatched_attendees` - never written to Excel or promoted
   automatically). `company_report.py`, `learning_report.py`, and
   `snapshot_report.py` - the modules that actually decide report/DB
   membership - reference only `ReportingCycleParticipant`, never
   `Participant`, confirmed by grep.
3. **Any accidental fallback from snapshot to live roster?** None
   structural - traced every `try/except` near the snapshot/generation
   call chain in `main.py` and found the cycle-resolution and generation
   calls sit entirely outside any of them. The one INTENTIONAL, narrow
   exception is documented under #6/#7 below and is not the "accidental"
   kind this question is about.
4. **Database migration status on production?** At head (`2a9cb171ed96`),
   confirmed via `alembic current`.
5. **Does `regenerate_cycle` respect the frozen snapshot?** Yes - it
   queries `ReportingCycleParticipant` directly, never `Participant`, and
   raises rather than capturing one if none exists.
6. **Do reports generated before the migration still work?** Yes - the
   three real pre-existing files (June/July/August 2026) were opened
   directly and confirmed to still load correctly with their original
   rows intact, file hashes/mtimes unchanged from before this session's
   work. The download route was never touched.
7. **Is the snapshot captured once per cycle, not recaptured/replaced
   during generation? THIS IS WHERE THE REAL BUG WAS.** The as-shipped
   Phase 5 code called `capture_snapshot()` unconditionally at the top of
   both `main.py`'s STEP 5.5 and inside `generate_from_snapshot()`
   itself. `capture_snapshot()`'s own idempotency check ("does this cycle
   already have snapshot rows") cannot distinguish a genuinely new cycle
   from an existing, grandfathered one that simply has never had a
   snapshot **by design** (June/July/August 2026, all three confirmed via
   direct query to have exactly zero `ReportingCycleParticipant` rows).
   If ANY of those three cycles had been touched again after this cutover
   shipped - a routine, expected event (a late correction, an LMS file
   arriving after the Zoom files) - it would have silently captured a
   snapshot from TODAY's roster and treated it as that cycle's historical
   one. **Fixed**: `write_path.get_or_create_reporting_cycle()` now
   returns `(cycle, was_created)`; `main.py` captures a snapshot only when
   `was_created` is True; `generate_from_snapshot()` no longer captures
   anything itself, only reads whatever rows already exist (capturing is
   now entirely the caller's decision). A grandfathered cycle therefore
   keeps zero snapshot rows forever, and both `write_attendance()`'s
   participant scoping and Excel roster-row writing correctly fall back
   to pre-cutover behavior (full live roster; existing baked-in rows) for
   that cycle specifically - a deliberate, narrow fallback that only ever
   applies to a cycle with NO snapshot at all, never one that overrides
   or replaces an existing snapshot. Proven directly by
   `test_grandfathered_cycle_never_gets_a_retroactive_snapshot`, which
   simulates a real pre-existing cycle (DB row + baked-in-rows output
   file, no snapshot) and confirms a later file touching it still gets
   zero snapshot rows, still writes attendance correctly into the
   existing rows, and still gets an `AttendanceRecord`.
8. **Can the old `LearningReport.generate()` be safely deleted?** Yes -
   confirmed zero callers, deleted (see above).

**A second, smaller bug was also caught while fixing #7**: the rewritten
STEP 5.5 used `select(ReportingCycleParticipant)` without either being
imported in `main.py` - an immediate `NameError` on first real use, caught
by re-running the test suite right after the fix rather than trusting the
static edit. Both are now imported at module level.

---

## Post-merge-audit addition: snapshot reset/replace (data-integrity feature)

Added after the pre-merge audit above, before the actual merge: an
explicit, admin-only, auditable way to correct a snapshot that was
captured wrong - the escape hatch that was genuinely missing (before this,
the only fix was a raw database edit).

**Lifecycle** (`ReportingCycle.snapshot_status`): `none` (never captured -
covers both a grandfathered cycle and a brand-new one in the instant
before its first capture) → `frozen` (valid, in use) → `invalidated` (an
admin reset it) → back to `frozen` at a new version once a replacement is
explicitly captured. Reset and replacement-capture are two SEPARATE
actions, deliberately: reset never auto-recaptures, so an admin can fix
the live roster first if that's what's actually wrong.

**Schema** (migration `074bc2ce8069`, additive, applied to production):
`ReportingCycle` gains `snapshot_status` / `latest_snapshot_version`.
`ReportingCycleParticipant` gains `snapshot_version` (unique constraint
now includes it, so v1 and v2 rows coexist - old versions are NEVER
deleted, only superseded). New table `reporting_cycle_snapshot_events` -
one row per capture or reset, with actor/reason/participant_count - the
audit trail. SQLite (the sandbox) needed `op.batch_alter_table()` for the
constraint swap; Postgres doesn't, but batch mode is transparent on both.

**Enforcement is in `lr/db/roster_snapshot.py`, not the UI**: `capture_
snapshot()` refuses (raises `SnapshotInvalidatedError`) if a cycle is
invalidated - the automatic pipeline path can never treat "invalidated"
as "needs capturing." `reset_snapshot()`/`capture_replacement_snapshot()`
use a conditional atomic `UPDATE ... WHERE status = X` (not a locking
scheme) so two concurrent attempts can't both succeed - the loser's
`rowcount == 0` becomes a clean 409, never a silent double-processing or
two competing "current" snapshots. `generate_from_snapshot()` and
`regenerate_cycle()` both check status before doing anything and refuse
outright if invalidated - no silent reuse, no silent live-roster
fallback. `main.py`'s STEP 5.5 checks it earliest of all, before
reconciliation even starts.

**Grandfathered cycles stay protected** - `reset_snapshot()` requires
status `frozen` to begin with, so it's structurally impossible to reset
(or therefore ever "replace") a cycle that never had a snapshot; verified
directly against the real June/July/August 2026 cycles, still `status=
'none'` after all of this shipped.

**API**: `POST /reporting-cycles/{id}/reset-snapshot` (body: `reason`,
required) and `/capture-replacement-snapshot`, both `require_role
("admin")`; `GET /snapshot-events` for the history. `ReportingCycleOut`
gained `snapshot_status`/`snapshot_version`/`snapshot_participant_count`.
`reporting_cycle_service.get_reporting_cycle()` now returns an augmented
dict (matching `company_service`'s existing `_company_dict` pattern) to
carry the computed participant count - callers that need the raw ORM row
(the download routes) use the new `get_reporting_cycle_orm()` instead.

**UI**: a Snapshot column on the Reports page (badge: frozen count /
"Replacement required" / "—"), a per-cycle ⋮ menu with Reset Snapshot
(only shown when frozen), Capture New Snapshot (only when invalidated),
and Snapshot history. Reset requires a reason. Verified via stubbed-fetch
CDP probes for both the frozen and invalidated states - real production
cycles are all grandfathered (`none`), so this was the only safe way to
exercise the frozen/invalidated UI paths without risking real data.

**Tests**: `tests/test_snapshot_lifecycle.py` (12, sandbox) covers the
full state machine, the grandfather protection, and two full-pipeline
tests (invalidated cycle fails loudly with zero side effects; works again
after an explicit replacement).
`tests/test_reporting_cycle_snapshot_routes.py` (6, real production, real
throwaway cycles cleaned up after) covers the HTTP layer - auth, 404s,
409 conflicts, the full reset→replace flow, and that resetting one cycle
never touches another. Full suite: 96 passed.

---

## Running the sandbox tests locally

If the API dev server (`uvicorn lr.api.app:app --reload`) is running,
every sandbox-touching test (anything that calls `seed_sandbox()`) will
fail with `PermissionError: The process cannot access the file` — SQLite
on Windows won't let a second process delete a file the server's own
connection pool still has open. Stop the dev server before running
`pytest`, then restart it afterward. Not a bug, just a Windows/SQLite
file-locking fact worth not re-discovering under time pressure.

## Open items to resolve when work starts

- Resolved: the Edit-participant dialog doesn't take a reason field at all
  (unlike Deactivate) — every field change already gets its own audit log
  entry with the old/new value, which is more precise than a free-text
  reason would be, so nothing was missing.
- **Phase 5 needs to decide exactly where `capture_snapshot()` and
  `generate_from_snapshot()` get called from**, replacing `main.py`'s
  current calls to `write_path.get_or_create_reporting_cycle()` +
  `LearningReport.generate()`. The natural hook is
  `get_or_create_reporting_cycle`, but that function currently only
  returns the `ReportingCycle`, not whether it was newly created.
  Capturing on every call (keying off "does this cycle have zero snapshot
  rows yet") would incorrectly give a retroactive snapshot to a
  grandfathered pre-feature cycle (June/July/August 2026) the first time
  it's ever touched again after this ships — violating ground rule 5.
  `get_or_create_reporting_cycle` will need to signal "was this newly
  created in this call", and only that case should trigger a capture.
- **Phase 5 also needs to wire `resolve_patch_email()` into
  `reconciliation_service._patch_report_cell`** (currently still passes
  `participant.email` directly — see Phase 2 notes above) and **produce a
  real slimmed `Company_Layout_Template.xlsx`** by running
  `slim_template()` against the actual master file once, as part of
  cutover — every test so far has run it against a throwaway copy on
  purpose, so this has never yet touched the real file.
- Resolved: Phase 4's beta page has its own lazily-built slim template
  (`Company_Layout_Template.beta_slim.xlsx`, built once by
  `ensure_slim_template()`) and generates real `AttendanceRecord` +
  `ReportingCycleParticipant` rows on every upload, realistic enough that
  the full generate → deactivate → second cycle → Regenerate
  click-through is proven both via the API and the real UI.
- **Phase 5 needs `upload_attendance()`'s fix carried over correctly**:
  the live pipeline (`main.py`) already calls both
  `LearningReport.generate()` and `write_path.write_attendance()` in that
  order, so this is really a reminder to double check the replacement
  call (`generate_from_snapshot()`) keeps sitting in the exact same spot
  in that sequence — not a new risk, but worth explicitly re-verifying
  given a beta-only version of this exact mistake already happened once.

Final Pre-Merge Audit Report — commit 71d7241
Read-only audit. No code changes made; working tree confirmed clean throughout. All verification below was done by re-reading the actual current code and running fresh, direct checks — not by re-citing the earlier session's findings.

PASS
State machine (items 1–3, 9) — Traced and empirically verified, not just read. I ran a live script through v1 frozen → invalidated → v2 frozen → invalidated → v3 frozen: all three versions' rows persist in the table (7 each), get_current_snapshot_rows returns only v3, and the event log shows the complete, correctly-ordered 5-event history. Exactly one version is ever authoritative at a time.

I also specifically verified the concurrency claim empirically rather than trusting the code comment: with expire_on_commit=False on this app's sessions, I confirmed that SQLAlchemy's ORM-enabled bulk UPDATE still correctly synchronizes an already-loaded ReportingCycle object's in-memory snapshot_status/latest_snapshot_version after the conditional UPDATE ... WHERE status = X runs — so a caller reading the object immediately afterward (as the API routes do) never sees stale state, with no explicit refresh() needed. The conditional-update pattern itself is correct: a losing concurrent request gets rowcount == 0 and a clean 409, never a silent double-transition.

Historical integrity (items 2, 10) — reset_snapshot never touches ReportingCycleParticipant rows, only ReportingCycle.snapshot_status and one new event row, in one transaction. capture_replacement_snapshot inserts new rows and flips status atomically in one transaction; a failure partway through leaves nothing committed (verified by reading the commit placement — one session.commit() at the very end of each function, no intermediate commits). Every event carries cycle/type/version/actor/reason/count/timestamp.

Current-snapshot definition (item 3) — latest_snapshot_version plus snapshot_status together define authoritative-vs-historical; confirmed no code path anywhere reads ReportingCycleParticipant for a cycle without going through get_current_snapshot_rows() or an equivalently version-scoped query (checked all 4 direct query sites individually).

Grandfathered cycles (item 6) — Re-confirmed directly against real production: June/July/August 2026 are still snapshot_status='none', zero ReportingCycleParticipant/ReportingCycleSnapshotEvent rows. reset_snapshot requires status == 'frozen' to begin with, so it's structurally impossible to reset a cycle that never had one — not a behavioral choice that could regress, a precondition.

Generation safety (item 7) — Re-traced capture_snapshot, generate_from_snapshot, regenerate_cycle, main.py STEP 5.5, beta_report_service, and reconciliation_service's patch path fresh. No path reaches an invalidated cycle without raising SnapshotInvalidatedError first; no path falls back to a live Participant query for report membership.

Authorization (item 8) — Reset and replacement routes both carry Depends(require_role("admin")) at the route level, independent of the UI. The history endpoint intentionally only requires authentication, matching this app's existing convention for every other read-only audit-trail endpoint (e.g. /participants/{id}/audit-log). As instructed, documenting the real limitation plainly: this app currently has one role tier — every authenticated user already has "admin" — so require_role("admin") today enforces "must be logged in," not a distinct privilege boundary. That's a pre-existing, scope-appropriate limitation, not something this feature should fix.

Migration (item 11) — Purely additive; production is confirmed at head (074bc2ce8069). No backfill statements exist — the new NOT NULL columns rely only on server_default, and since production had zero ReportingCycleParticipant rows before this shipped, the constraint swap was lossless. Confirmed zero leftover test data in production (3 real ReportingCycle rows, exactly the real cycles).

UI (item 12) — Re-verified via stubbed-response CDP probes (real cycles are all grandfathered, so this was the only safe way to exercise both states without risking real data): frozen shows count + Reset; invalidated shows "Replacement required" + Capture New Snapshot, no Reset option; Reset requires a non-empty reason and names the cycle explicitly; nothing implies an invalidated snapshot is in use.

Tests (item 13) — Ran fresh at 71d7241, not reused from before: 96 passed, 0 failed.

Final search (item 14) — Zero live LearningReport.generate() calls, zero direct deletes of ReportingCycleParticipant in application code (only in test cleanup, on throwaway rows), zero unconditional/unsafe capture_snapshot() calls, and every select(Participant) site individually re-classified as identity/CRUD/suggestion-only.

CONCERNS
Regenerate has no production path at all. There is no /reporting-cycles/{id}/regenerate route and no Regenerate button on the real Reports page — it exists only on the beta page. This predates this commit and isn't something reset/replace broke, but it directly limits what this feature can accomplish in practice: capture_replacement_snapshot corrects the database immediately, but the already-generated Excel file for that cycle keeps showing the old, invalidated roster until either a new file happens to be processed for that cycle, or Regenerate is separately wired to production. For the exact scenario this feature was built for ("we already sent the report, then found 3 missing participants"), there's currently no way to produce a corrected deliverable without a new file arriving. Worth a decision before or shortly after merge — not a defect in the code just audited, but a real gap in the feature's usefulness as-is.
NON-BLOCKING NOTES
A narrow, pre-existing class of race: main.py's STEP 5.5 reads the snapshot once at the start of a pipeline run; if an admin resets that exact cycle in the seconds it takes that run to finish, the in-flight run keeps using the version that was valid when it started rather than re-checking mid-run. It never falls back to the live roster — it uses a snapshot that was genuinely frozen at read time — so this is a narrow staleness window, not a correctness violation, and closing it would require locking a cycle for the duration of file processing, which is more machinery than this warrants.
beta_report_service's upload/regenerate routes don't catch SnapshotLifecycleError, so an invalidated beta cycle would surface as a raw 500 rather than a clean 409. Confirmed unreachable today: beta cycles live in a physically separate sandbox database with no reset/replace routes exposed against them at all, so there's currently no way to actually put one into "invalidated" state. Worth adding the same exception handling if beta ever gets its own reset routes later.
MERGE RECOMMENDATION
READY TO MERGE.

The reset/replace implementation itself is correct, safe, and matches every acceptance criterion — no functional changes are recommended to it before merge. The one item worth resolving is a decision, not a code fix: whether "Regenerate not being wired to production" is acceptable to ship alongside this, or should be addressed first so the feature can actually produce a corrected report, not just a corrected database record.

Before I give you the next implementation task, compact the conversation/context. Preserve all information necessary to continue safely from the current state, especially the roster-snapshot architecture, lifecycle/state machine, grandfathered June/July/August behavior, reset/replacement implementation, commit history, current branch/main state, production migration status, test results, and the findings from the final pre-merge audit. Do not make any code changes during compaction.
Compacted Context — Roster-Snapshot Feature
No code changes made. This is a full state summary to preserve continuity.

Repository / Branch State
Working directory: c:\Users\Krishna Sharma\Desktop\LR Automation
main: untouched at commit 4eec860 ("Add per-row and bulk activate/deactivate for participants"). Not touched at any point in this entire multi-session engagement.
Feature branch: feature/roster-snapshots, currently at commit 71d7241 ("Add roster-snapshot reset/replace: admin-only correction for a wrong snapshot"). Pushed to origin/feature/roster-snapshots. Working tree clean.
Commit history on the branch (chronological): plan doc → Phase 0 (sandbox) → Phase 1 (edit dialog + snapshot schema) → Phase 2 (generation from snapshot) → Phase 3 (regenerate) → Phase 4 (beta dashboard page) → Phase 5 cutover (real pipeline generates from snapshot) → pre-merge audit fix (556a266, grandfathered-cycle retroactive-snapshot bug found and fixed) → reset/replace feature (71d7241).
Not yet merged to main, and explicitly should not be until the user says so.
Planning document: ROSTER_SNAPSHOTS.md at repo root is the living design doc — fully up to date through this session, includes Phases 0–5, the pre-merge audit findings, and the reset/replace feature writeup. Read it first if picking this up cold.
Why This Feature Exists
Before this work, report generation read roster membership from static, hand-maintained rows baked into data/master/Company_Layout_Template.xlsx. There was no way to have "who was on the roster in June" differ correctly from "who's on the roster now" — editing to reflect a dropout fixed the current month but corrupted history if an old month was ever regenerated, and vice versa. The fix: each reporting cycle gets its own frozen roster snapshot, captured once, that never changes automatically afterward.

Core Architecture
Database is sole roster authority. ReportingCycleParticipant — denormalized (name/email/company_id/company_name/program_phase) rows captured at snapshot time, never a live join — is what Excel generation and AttendanceRecord writes read from, not the live Participant table.

Snapshot lifecycle (ReportingCycle.snapshot_status, string column):


none  →  frozen  →  invalidated  →  frozen (v2)  →  invalidated  →  frozen (v3)  → ...
none: never captured. Covers (a) a grandfathered pre-feature cycle and (b) a genuinely new cycle in the instant before its first capture. Cannot be distinguished by "zero snapshot rows" alone — see grandfather section below.
frozen: has a valid, current, authoritative snapshot at ReportingCycle.latest_snapshot_version.
invalidated: an admin explicitly reset a wrong snapshot. No generation/regeneration may proceed; no auto-recapture; no live-roster fallback.
Versioning: ReportingCycleParticipant.snapshot_version (default 1). Unique constraint is (reporting_cycle_id, participant_id, snapshot_version). Old versions' rows are never deleted, only superseded — full historical record stays queryable forever. ReportingCycle.latest_snapshot_version points at whichever version is current (frozen) or was most recently invalidated.

Audit trail: new table reporting_cycle_snapshot_events — one row per capture or reset, with event_type (captured/reset), snapshot_version, actor (system:pipeline for automatic captures, admin email for manual actions), reason (required for reset, null for captures), participant_count, created_at.

Grandfathered Cycles (June/July/August 2026)
These predate the entire feature. Real production state, reconfirmed multiple times including in the final audit: snapshot_status='none', latest_snapshot_version=None, zero ReportingCycleParticipant/ReportingCycleSnapshotEvent rows. This must never change.

The mechanism that protects this: write_path.get_or_create_reporting_cycle() returns (cycle, was_created: bool). Only was_created=True (a cycle literally just inserted) triggers automatic capture_snapshot() in main.py's STEP 5.5. An existing cycle with zero snapshot rows (indistinguishable from "brand new" by row-count alone) is never captured automatically. reset_snapshot() additionally requires snapshot_status == 'frozen' to begin with, so it's structurally impossible to reset (and therefore ever version-replace) a grandfathered cycle. A real bug was found and fixed here during the Phase 5 pre-merge audit (commit 556a266) — the original cutover code called capture_snapshot unconditionally, which would have silently given a grandfathered cycle a retroactive snapshot from today's roster the next time it was touched. Fixed before it ever ran in production.

Key Modules
lr/db/models.py: ReportingCycle (+ snapshot_status, latest_snapshot_version), ReportingCycleParticipant (+ snapshot_version), new ReportingCycleSnapshotEvent.
lr/db/roster_snapshot.py — all lifecycle logic:
capture_snapshot(session, cycle_id): automatic path, idempotent for frozen, raises SnapshotInvalidatedError for invalidated, captures v1 for none.
get_current_snapshot_rows(session, cycle_id): the only correct way to read "what's authoritative now" — empty for none/invalidated, scoped to latest_snapshot_version for frozen.
reset_snapshot(session, cycle_id, actor, reason): admin-only, frozen → invalidated, conditional atomic UPDATE ... WHERE status='frozen' for concurrency safety, never touches participant rows, never generates Excel. Raises NoSnapshotToResetError (status none) or SnapshotAlreadyInvalidatedError (already invalidated / lost race).
capture_replacement_snapshot(session, cycle_id, actor): admin-only, invalidated → frozen at version+1, same conditional-atomic-update pattern. Raises SnapshotNotInvalidatedError otherwise.
list_snapshot_events, resolve_patch_email (version-aware, used by reconciliation cell-patching).
Exception hierarchy: SnapshotLifecycleError base, with the four specific subclasses above.
lr/exporters/snapshot_report.py: generate_from_snapshot() and regenerate_cycle() both check snapshot_status first and raise SnapshotInvalidatedError immediately if invalidated — no file touched at all in that case. Neither auto-captures.
main.py: STEP 5.5 (new) resolves cycle + checks invalidated status + conditionally captures, all unprotected/load-bearing, before the expensive reconciliation steps. STEP 10 (existing try/except) does peripheral bookkeeping only, scoped write_attendance to snapshot participants when a snapshot exists, falls back to full live roster only for grandfathered (none-status, is_new_cycle=False) cycles — a deliberate, narrow, pre-cutover-preserving fallback, not a bug.
API: lr/api/routers/reporting_cycles.py — POST /reporting-cycles/{id}/reset-snapshot (reason required, require_role("admin")), POST /capture-replacement-snapshot (admin), GET /snapshot-events (authenticated only, matching existing read-endpoint convention). reporting_cycle_service.py has both dict-returning (get_reporting_cycle, includes computed snapshot_participant_count) and ORM-returning (get_reporting_cycle_orm) accessors — routes needing raw attribute access (download) use the ORM one.
UI: frontend-next/src/pages/ReportsPage.tsx — Snapshot column (badge: frozen+count / "Replacement required" / "—"), per-cycle ⋮ menu (Reset only if frozen, Capture New Snapshot only if invalidated, Snapshot history if status≠none). New components ResetSnapshotDialog.tsx (required reason, shows participant count) and SnapshotHistoryDialog.tsx.
Production Database State (confirmed multiple times, most recently in final audit)
Alembic head: 074bc2ce8069 ("add roster snapshot lifecycle state and events"), applied to real Postgres and confirmed via alembic current.
Prior migration 2a9cb171ed96 (reporting_cycle_participants table itself) also applied to production during Phase 5 cutover — this was a required prerequisite fix discovered mid-cutover (the table had only ever existed in the SQLite sandbox before).
Real ReportingCycle rows: exactly 3 (June/July/August 2026), all snapshot_status='none'.
Zero ReportingCycleParticipant rows, zero ReportingCycleSnapshotEvent rows in production — confirmed no leftover test data from any test run.
Migration 074bc2ce8069 uses op.batch_alter_table() for the reporting_cycle_participants column-add + constraint-swap, required because SQLite (sandbox) can't do ALTER ... DROP CONSTRAINT natively; batch mode is transparent/correct on Postgres too. Purely additive; no backfill logic needed since production had zero snapshot rows.
Test Results (fresh run at 71d7241, confirmed in final audit — not reused from an earlier report)
96 passed, 0 failed. Key files: test_roster_snapshot.py, test_snapshot_report.py, test_main_pipeline_cutover.py (includes the grandfathered-cycle regression test), test_snapshot_lifecycle.py (12 tests, full reset/replace state machine against the sandbox), test_reporting_cycle_snapshot_routes.py (6 tests, HTTP-layer against real production Postgres with real throwaway cycles cleaned up after), plus all pre-existing suites (test_api.py, test_beta_*, etc.) still green.

Final Pre-Merge Audit Verdict (just completed, this turn)
MERGE RECOMMENDATION: READY TO MERGE. No functional changes recommended to the reset/replace implementation itself.

PASS: full state-machine trace (including empirically verified multi-cycle v1→v2→v3 scenario and SQLAlchemy identity-map/concurrency correctness under expire_on_commit=False), historical integrity, current-snapshot definition, grandfather protection, generation-safety trace across every write path, authorization (route-level require_role("admin"), not UI-hidden), migration safety, UI semantics (verified via stubbed-fetch CDP probes since real cycles are all grandfathered and can't be safely used to exercise frozen/invalidated states), full test suite, final codebase searches (no live LearningReport.generate() calls, no direct ReportingCycleParticipant deletes in app code, every select(Participant) site individually reclassified as safe).

CONCERNS (1): Regenerate has no production route or UI at all — exists only on the beta page. This predates this commit and isn't a defect in the audited code, but it means capture_replacement_snapshot() corrects the database immediately while the already-generated Excel file for that cycle keeps showing the old roster until either a new file is processed for that cycle or Regenerate is separately wired to production. This materially limits the feature's usefulness for its stated purpose (correcting an already-sent report) and is worth a decision before or shortly after merge.

NON-BLOCKING NOTES (2): (a) a narrow mid-run race where an in-flight pipeline run keeps using the snapshot version that was valid when it started if reset happens seconds later — never falls back to live roster, just narrow staleness; (b) beta_report_service's routes don't catch SnapshotLifecycleError (would surface as raw 500 instead of clean 409) but this is confirmed unreachable today since beta cycles live in a separate sandbox database with no reset/replace routes exposed against them.

Authorization limitation explicitly documented per user's request: this app has one role tier — every authenticated user already has "admin" — so require_role("admin") today enforces "must be logged in," not a distinct privilege boundary. Acceptable for this scope, not something this feature should expand.

Environment State
Dev server (uvicorn lr.api.app:app --reload) was stopped for the final audit's test runs and diagnostic scripts; not currently confirmed running — check/restart if the user needs the live site.
Sandbox DB (data/db/sandbox_roster.db) gets wiped/reseeded by seed_sandbox() on every sandbox-touching test run — current contents are whatever the last test run left (not meaningful state to preserve).
Known operational gotcha (documented in ROSTER_SNAPSHOTS.md): the dev server holds a lock on the sandbox SQLite file; any test calling seed_sandbox() will fail with PermissionError if the server is running. Stop it first, run tests, restart after.
Scratchpad CDP tooling (cdp.mjs and various probe-*.mjs files) still exists in the session scratchpad directory for headless-browser UI verification if needed again.

---

## Production regenerate wiring (closing the reset/replace loop)

The pre-merge audit above flagged one real gap: `regenerate_cycle()` existed
and worked, but nothing in the real app could reach it - Regenerate was
beta-only. Without it, `capture_replacement_snapshot()` could correct the
database but never produce a corrected Excel file for a cycle that had
already been generated once. This closes that gap by exposing the SAME
function production already trusted (unchanged) through the real API and
Reports page.

**No new business logic** - `lr/exporters/snapshot_report.py:regenerate_cycle()`
was not touched. `reporting_cycle_service.regenerate_cycle_report()` only
resolves the two real file paths it needs (the same slim template
`main.py`'s STEP 9 builds/reuses, and `OUTPUT_DIR / cycle.output_filename`)
and calls straight through - mirroring what `beta_report_service.regenerate()`
already did for the sandbox.

**API**: `POST /reporting-cycles/{id}/regenerate`, `require_role("admin")`.
404 if the cycle doesn't exist, 409 (never a raw 500) if the snapshot is
invalidated, was never captured (every grandfathered cycle included), or
the cycle has never been generated at all (`output_filename` still null) -
every one of `regenerate_cycle()`'s own refusals, mapped the same way
reset/replace's routes already map `SnapshotLifecycleError`.

**UI**: a "Regenerate Report" item in the Reports page's per-cycle ⋮ menu,
shown only when `snapshot_status === "frozen"` - never for invalidated
(where "Capture New Snapshot" is the only path forward) and never for a
grandfathered `none` cycle. Verified via a stubbed-fetch CDP probe (same
technique as the reset/replace UI, for the same reason - real cycles are
all grandfathered): frozen shows Regenerate + Reset + history; invalidated
shows Capture New Snapshot + history, no Regenerate; `none` shows no menu
items at all.

**Proven against the sandbox** (`tests/test_snapshot_report.py`, 3 new
tests): after v1 → reset → replace → v2, regenerate rebuilds from v2, and
a participant added to the live roster AFTER v2 was captured never appears
in the output - regeneration never touches the live roster, only ever the
current authoritative snapshot version. After a second reset/replace
(v2 → invalidated → v3), regenerate uses v3 specifically, not merely "the
newest version ever created" - and v1/v2's rows remain in the table,
untouched, as historical record. A reset-but-not-yet-replaced (invalidated)
cycle raises `SnapshotInvalidatedError` before writing anything.

**Proven at the HTTP layer** (`tests/test_reporting_cycle_regenerate_routes.py`,
5 new tests, real production database, real throwaway cycles cleaned up
after): auth required, an unknown cycle 404s, a never-generated cycle
409s, an invalidated cycle 409s without changing its state, and a frozen
cycle actually rebuilds its file on disk without its snapshot version or
status changing.

**No schema change** - this is a pure application-layer addition; nothing
in the database changed, so no new migration was needed or created.

Full suite after this addition: **104 passed** (96 baseline + 3 snapshot-
report tests + 5 route tests). Still not merged to `main`.
The user's next implementation task. No merge to main has happened. No further code changes are pending from this audit — it was read-only as instructed.