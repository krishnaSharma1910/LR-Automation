# Deep Mentoring attendance tally

An operator runbook for `lr/deep_mentoring/` — the separate, read-only
pipeline that turns a Zoom participant export into an attendance workbook
for a Deep Mentoring session. Written for Krishna to run this himself
without re-deriving anything from the code. Contains no personal data —
every path here points at `data/deep_mentoring/`, which is entirely
gitignored (`data/*` in `.gitignore`).

This is **not** the monthly Learning Report. It never touches
`attendance_records`, `reporting_cycles`, roster snapshots,
`unmatched_attendees`, or any of the monthly exporters — and nothing here
ever writes to the database. See ROADMAP.md's Phase 2 section for what
persistence (if any) is planned later.

---

## 1. Before you start

`data/deep_mentoring/` should already have:

- The roster workbook (currently
  `Phase 1+2,2 Deep mentoring Participant Database (1).xlsx`) — sheets
  AI, BDA, BLC, CC, CS, IOT, RPA.
- `sessions.csv` — which Zoom file goes with which group and session
  number.
- `resolutions.csv` — your confirmed answers to Review-sheet questions
  from a past run (starts out header-only).
- `roster_overrides.csv` — your fixes for roster rows that don't match
  an active participant by email (starts out header-only).

If any of these don't exist yet, copy the header row from the examples
below and start empty.

## 2. Add a new Zoom export

1. Drop the Zoom CSV into `data/deep_mentoring/` (any filename — the
   pipeline never parses filenames to decide anything, only to warn if
   one looks off).
2. Add one line to `data/deep_mentoring/sessions.csv`:

   ```
   file,group,session
   Deep Mentoring- New Export.csv,DM-AI-15 (B2),2
   ```

   - `file` is the exact on-disk filename (spaces and all — don't rename
     it to match a convention).
   - `group` is the exact group code from the roster's "DMS Group"
     column, bracketed level included (e.g. `DM-AI-15 (B2)`).
   - `session` is a number you choose — the pipeline doesn't infer it.
     Reuse a number only when re-processing the same real session (see
     "Re-running a session" below).

   You can add several rows in one sitting — each is a separate
   (file, group, session) to process in the same run.

## 3. Filling in `resolutions.csv`

After a run, the Review sheet lists every attendee the pipeline
couldn't confidently match, with its top 3 candidates and scores (see
"Reading the output" below). For each one you're confident about, add a
row:

```
group,session,raw_name,raw_email,resolution,resolved_by
DM-AI-08 (B2),1,Aastha,,aastha.shrivastava@csgi.com,Krishna
DM-AI-08 (B2),1,Suspicious Name,,reject,Krishna
```

- `group`, `session`, `raw_name`, `raw_email` must match the Review
  sheet's row **exactly** (copy-paste them, don't retype) — this is how
  the pipeline finds which row you're answering.
- `resolution` is either the roster member's registered email (from the
  candidate columns), or the literal word `reject` if nobody in the
  group is actually this person.
- `resolved_by` is required on every row — who made the call. The
  pipeline refuses to load a resolutions file with a blank one.

Leave a row out entirely if you're still unsure — it'll just keep
showing up on Review next run.

## 4. Filling in `roster_overrides.csv`

For roster rows that don't match any participant by email (see
`phase0_exceptions.csv`/`phase0_candidates.csv` from the Phase 0 audit),
add a row once you've confirmed which participant they actually are:

```
roster_email,participant_email
anu.bhardwaj@in.bosch.com,anu.bhardwaj@bosch.com
```

This only affects which participant record supplies the person's
company on the output sheets — it has no effect on Zoom matching, which
always works off the roster's own name/email.

## 5. Supplying the database connection

The pipeline reads participants and companies from production
(Postgres, branch `production`, database `neondb`), **read-only** —
`default_transaction_read_only=on` is set on the connection itself, so
even a bug in the pipeline can't write to production.

1. From the Neon console, copy the connection string for branch
   `production`, database `neondb`.
2. Save it as the only line in a new file, e.g.
   `data/deep_mentoring/prod.local.txt`. Anything matching
   `data/*.local.txt` is gitignored — it will never be committed.
3. Run the command below (section 6). It reads the file at runtime; the
   string is never printed, logged, or copied anywhere else.
4. **Delete the file as soon as the run finishes.** It's your credential
   sitting in plaintext on disk for exactly as long as this run takes,
   never longer.

## 6. Running it (PowerShell)

```powershell
$env:DEEP_MENTORING_DATABASE_URL = Get-Content data/deep_mentoring/prod.local.txt -Raw
python -m lr.deep_mentoring
Remove-Item data/deep_mentoring/prod.local.txt
```

That's the whole run — it reads the roster, `sessions.csv`,
`resolutions.csv`, `roster_overrides.csv`, connects read-only, and
writes the workbook. All four input files default to their usual
location under `data/deep_mentoring/`; pass `--roster`, `--sessions`,
`--resolutions`, `--overrides`, or `--output` to point at something
else for one run (`python -m lr.deep_mentoring --help` lists everything).

The console output tells you how many roster rows, review rows, and
warnings the run produced, and where the workbook landed.

## 7. Where the output lands

`data/deep_mentoring/output/Deep_Mentoring_Attendance.xlsx` (overwritten
each run — it's always the latest full picture, not an accumulating
history). Sheets:

- **Main** — every Deep Mentoring participant, one row per person,
  grouped by group. One column per session number that's been
  processed anywhere in `sessions.csv`; a cell is blank if that
  specific person's group hasn't had that session processed yet
  (different from Absent, which means the session happened and they
  weren't in it).
- **One sheet per company** — same columns, that company's people only,
  across all their groups. A roster row with no participant match
  (see below) never appears here.
- **Review** — attendees the pipeline couldn't confidently match. See
  section 3 above for how to resolve these.
- **Warnings** — see below.

## 8. Reading Review and Warnings — what to do with each

**Review sheet** (one row per unresolved Zoom attendee):

| Column | What it means |
|---|---|
| Candidate 1/2/3 + score | The pipeline's best guesses, ranked, scored 0-100. Scores are shown even when low (there's no cutoff) — a low score just means "weak guess, look closely." |
| No candidates at all | Nobody in that group scored meaningfully close — likely a genuine outsider (a mentor, a wrong-link guest) rather than a mis-typed roster member. |

**What to do:** for each row, decide whether it's really one of that
group's roster members (usually the Candidate 1 name matches with a
typo'd or missing email) or a genuine non-member. Either way, add a line
to `resolutions.csv` (an email to assign, or `reject`) and re-run — the
row disappears from Review once resolved.

**Warnings sheet** (informational — nothing here blocks the run):

| Type | What it means | What to do |
|---|---|---|
| `no_participant_match` | A roster member has no matching participant record at all (not even a candidate to consider — that's `phase0_candidates.csv`'s job). | Confirm whether they're a genuine gap in Postgres or a typo, then fill in `roster_overrides.csv`. |
| `group_inference_disagreement` | An attendee who wasn't matched to the chosen group instead resolves (by email or exact name) to a **different** group elsewhere in the roster. | Usually means someone joined the wrong Zoom link, or the wrong group was picked in `sessions.csv` for this file. Check both. |
| `filename_mismatch` | The Zoom filename doesn't obviously name the assigned group's technology. | A soft sanity check only — filenames are never used to choose a group. Confirm the right file was assigned to the right group in `sessions.csv`, then ignore if it's a false alarm. |
| `reference_difference` | Only appears for AI groups' session 1. The AI sheet's hand-filled "DM Session 1" column (from before this pipeline existed) disagrees with what was just computed for one person. | Usually expected — a 1-minute attendee the hand-tally missed still counts as present here (see "Present" below). Worth a glance, not an error. |
| `no_reference` | Also AI-session-1-only: that group's hand-filled column is entirely blank, so there was nothing to cross-check against. | Nothing to do — informational only. |

**A reminder on what "Present" means** (D2 from the original brief):
appearing in the Zoom report at all counts as present, regardless of how
many minutes. Minutes are recorded internally but never shown on the
workbook.

## 9. Re-running a session

Re-adding the same (file, group, session) combination to `sessions.csv`
and re-running simply recomputes that column from scratch — there's no
accumulation to worry about. If a Zoom export gets re-exported with
corrections, just re-run; the whole workbook is rebuilt from the current
inputs every time.

## 10. Something looks wrong

- **A roster row shows nobody, but you know they attended** — check
  they're actually a member of the group you assigned that file to
  (`sessions.csv`); matching only ever considers that one group's
  members, never the whole roster.
- **Two Zoom rows for the same person show as one row here, minutes
  added together** — expected (D2's dedupe rule), not a bug.
- **The whole run fails with a read-only/permission error** — good,
  that's the safety net working. It means something in the pipeline
  tried to write to production; stop and report it rather than working
  around it.
