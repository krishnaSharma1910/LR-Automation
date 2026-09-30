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

## 2. How roster rows get linked to a participant (automatic)

Before any Zoom file is touched, every roster row is resolved to at most
one **active** Postgres participant. This matters for more than the
Company column: the roster is form data people typed themselves, and its
email is sometimes a different address of the same person (a personal
Gmail, a work address missing a subdomain). If that goes unnoticed, a
roster member who attends Zoom with their real registered email shows up
as an unknown attendee AND gets marked absent — wrong in both directions.
So linking happens first, and Zoom matching uses the linked identity
(roster email **and** participant email, roster name **and** participant
name) rather than the roster email alone.

Three ways a row links automatically, from strongest to weakest signal:

1. **Exact email match** — the roster email is exactly one active
   participant's email, the two names aren't wildly different (below a
   similarity floor, it goes to Review instead — someone typing a
   colleague's address by mistake must not silently link to that
   colleague), **and** the names agree on more than a first name: at
   least two words must line up, in any order, with spelling variants
   and initials allowed ("Chaturvedi Anuradha", "Anuradha Chathurvedi"
   and "Anuradha C" all match "Anuradha Chaturvedi"). A shared first name
   with a different surname goes to Review as "Email matches, surname
   differs". If either name is a single word, that word matching a whole
   word on the other side is enough. This check applies to new links
   only: a Phase 2 re-import never unlinks a row an earlier import
   already linked (section 12).
2. **Name + email-username corroboration** — no exact email match, but
   exactly one active participant has the exact same name, and the email
   usernames (the part before @) are close enough to be plausibly the
   same person under a different address.
3. **Name + organization corroboration** — same exact-name requirement,
   corroborated instead by the roster's free-text organization loosely
   matching the participant's company name (a short code like "BGSW"
   won't match "Bosch" — that case needs the username test instead).

Everything else — no exact name match, more than one participant sharing
the exact name (always ambiguous, never auto-linked), or an exact name
match with no corroboration at all — lands on the **Review** sheet as a
roster-link question, resolved via `roster_overrides.csv` (section 5).

You don't need to do anything for this step beyond supplying the
database connection (section 6) — it runs automatically as part of every
`python -m lr.deep_mentoring` call. Audit the result on the **Roster
Links** sheet (section 8) rather than authoring links by hand.

## 3. Add a new Zoom export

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

## 4. Filling in `resolutions.csv`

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

## 5. Filling in `roster_overrides.csv` — an exception, not routine

Section 2's automatic linking handles the normal case now, so this file
should usually stay header-only. It exists for the roster rows that
still land on Review as a linking question (Kind = "Roster Link") after
an automatic run — you're the tie-breaker only when the pipeline
couldn't confidently decide on its own. Check the **Roster Links** sheet
first; only touch this file for a row that's actually flagged there.

```
roster_email,participant_email
anu.bhardwaj@in.bosch.com,anu.bhardwaj@bosch.com
```

An override here always wins over automatic linking (recorded as
`manual_override` on the Roster Links sheet) — use it to correct a
linking mistake, not to second-guess a row that already linked cleanly.
It affects both the Company column AND which email/name Zoom matching
accepts for that person (see section 2) — unlike before this change,
it's no longer display-only.

## 6. Supplying the database connection

The pipeline reads participants and companies from production
(Postgres, branch `production`, database `neondb`), **read-only** —
`default_transaction_read_only=on` is set on the connection itself, so
even a bug in the pipeline can't write to production.

1. From the Neon console, copy the connection string for branch
   `production`, database `neondb`.
2. Save it as the only line in a new file, e.g.
   `data/deep_mentoring/prod.local.txt`. Anything matching
   `data/*.local.txt` is gitignored — it will never be committed.
3. Run the command below (section 7). It reads the file at runtime; the
   string is never printed, logged, or copied anywhere else.
4. **Delete the file as soon as the run finishes.** It's your credential
   sitting in plaintext on disk for exactly as long as this run takes,
   never longer.

## 7. Running it (PowerShell)

```powershell
$env:DEEP_MENTORING_DATABASE_URL = Get-Content data/deep_mentoring/prod.local.txt -Raw
python -m lr.deep_mentoring
Remove-Item data/deep_mentoring/prod.local.txt
```

That's the whole run — it reads the roster, links every row to a
participant (section 2), reads `sessions.csv`, `resolutions.csv`,
`roster_overrides.csv`, and writes the workbook. All four input files
default to their usual location under `data/deep_mentoring/`; pass
`--roster`, `--sessions`, `--resolutions`, `--overrides`, or `--output`
to point at something else for one run (`python -m lr.deep_mentoring
--help` lists everything).

The console output tells you how many roster rows linked (and by which
method), how many review rows and warnings the run produced, and where
the workbook landed.

## 8. Where the output lands

`data/deep_mentoring/output/Deep_Mentoring_Attendance.xlsx` (overwritten
each run — it's always the latest full picture, not an accumulating
history). Sheets:

- **Roster Links** — every one of the 271 roster rows, its linked
  participant (if any), which of the three rules caught it (or
  `manual_override`/`unlinked`), and the score. This is what you audit
  instead of authoring links by hand (section 2).
- **Main** — every Deep Mentoring participant, one row per person,
  grouped by group. One column per session number that's been
  processed anywhere in `sessions.csv`; a cell is blank if that
  specific person's group hasn't had that session processed yet
  (different from Absent, which means the session happened and they
  weren't in it).
- **One sheet per company** — same columns, that company's people only,
  across all their groups, sourced from the LINKED participant record.
  An unlinked roster row never appears here.
- **Review** — two kinds of open questions, distinguished by the "Kind"
  column: roster-link questions (from linking, section 2 — resolved via
  `roster_overrides.csv`) and Zoom-attendee questions (from matching —
  resolved via `resolutions.csv`, section 4).
- **Warnings** — see below.

## 9. Reading Review and Warnings — what to do with each

**Review sheet** — one row per open question, either kind:

| Column | What it means |
|---|---|
| Kind | "Roster Link" (answer via `roster_overrides.csv`) or "Zoom Attendee" (answer via `resolutions.csv`). |
| Session / Minutes | Blank for a Roster Link row — linking isn't session-specific. |
| Candidate 1/2/3 + score | The pipeline's best guesses, ranked, scored 0-100. Scores are shown even when low (there's no cutoff) — a low score just means "weak guess, look closely." |
| Reason | Why this row needed a human - e.g. "email matches a participant but the names look unrelated", or "Email matches, surname differs", for a Roster Link row. |

**What to do:**
- **Roster Link rows**: decide whether Candidate 1 (or another
  candidate) really is this roster member, then add a line to
  `roster_overrides.csv` (section 5) and re-run.
- **Zoom Attendee rows**: decide whether it's really one of that group's
  roster members (usually the Candidate 1 name matches with a typo'd or
  missing email) or a genuine non-member, then add a line to
  `resolutions.csv` (an email to assign, or `reject`, section 4) and
  re-run.

Either way, the row disappears from Review once resolved. Leave a row
out entirely if you're still unsure — it'll just keep showing up next
run.

**Warnings sheet** (informational — nothing here blocks the run):

| Type | What it means | What to do |
|---|---|---|
| `no_participant_match` | A roster row is still unlinked after both automatic linking and any override. | It's also on Review as a Roster Link question (or wasn't linkable at all, e.g. a genuine gap in Postgres) — check there first. |
| `group_inference_disagreement` | An attendee who wasn't matched to the chosen group instead resolves (by email or exact name, including a linked participant's identity) to a **different** group elsewhere in the roster. | Usually means someone joined the wrong Zoom link, or the wrong group was picked in `sessions.csv` for this file. Check both. |
| `filename_mismatch` | The Zoom filename doesn't obviously name the assigned group's technology. | A soft sanity check only — filenames are never used to choose a group. Confirm the right file was assigned to the right group in `sessions.csv`, then ignore if it's a false alarm. |
| `reference_difference` | Only appears for AI groups' session 1. The AI sheet's hand-filled "DM Session 1" column (from before this pipeline existed) disagrees with what was just computed for one person. | Usually expected — a 1-minute attendee the hand-tally missed still counts as present here (see "Present" below). Worth a glance, not an error. |
| `no_reference` | Also AI-session-1-only: that group's hand-filled column is entirely blank, so there was nothing to cross-check against. | Nothing to do — informational only. |

**A reminder on what "Present" means** (D2 from the original brief):
appearing in the Zoom report at all counts as present, regardless of how
many minutes. Minutes are recorded internally but never shown on the
workbook.

## 10. Re-running a session

Re-adding the same (file, group, session) combination to `sessions.csv`
and re-running simply recomputes that column from scratch — there's no
accumulation to worry about. If a Zoom export gets re-exported with
corrections, just re-run; the whole workbook is rebuilt from the current
inputs every time.

## 11. Something looks wrong

- **A roster row shows nobody, but you know they attended** — check
  they're actually a member of the group you assigned that file to
  (`sessions.csv`); matching only ever considers that one group's
  members, never the whole roster. Also check the Roster Links sheet —
  an unlinked row still matches on its own roster name/email, but not on
  any participant identity, so if they attended under their registered
  email and that differs from the roster email, resolve the link first.
- **Two Zoom rows for the same person show as one row here, minutes
  added together** — expected (D2's dedupe rule), not a bug.
- **A roster row you expected to link cleanly shows "unlinked" with a
  low score in the Reason column** — this is the email-name-mismatch
  check working as intended (section 2, rule 1): an exact email match
  alone isn't enough if the two names look unrelated. Check the Roster
  Links sheet's score; if it really is the same person (a maiden name, a
  nickname), confirm via `roster_overrides.csv` rather than treating it
  as a false alarm. "Email matches, surname differs" is the same kind of
  check (a shared first name alone doesn't count): confirm it the same
  way if it really is one person, such as after a surname change.
- **The whole run fails with a read-only/permission error** — good,
  that's the safety net working. It means something in the pipeline
  tried to write to production; stop and report it rather than working
  around it.

## 12. Phase 2: persisted attendance (database-backed)

Sections 1-11 above are `python -m lr.deep_mentoring` (Phase 1) — a
stateless, read-only CLI that never writes anything, and still works
exactly as documented. Phase 2 adds a second, separate path that
**does** write to the database: real `groups`/`group_members` rows and
real attendance, queried by the portal instead of a regenerated
workbook. The two paths don't interfere; running Phase 1 never touches
what Phase 2 wrote, and vice versa.

**The roster import stays a local CLI you run, not a portal upload.**
Importing the roster from the portal itself is a later decision, not
made yet — for now, `python -m lr.deep_mentoring.import_roster` is the
only thing that ever creates a group, a group membership, or a roster
link, and you run it deliberately from your own machine, the same way
you already run the Phase 1 CLI:

```powershell
$env:DEEP_MENTORING_WRITE_DATABASE_URL = Get-Content data/deep_mentoring/<branch>.local.txt -Raw
python -m lr.deep_mentoring.import_roster --imported-by "your.email@nasscomfoundation.org"
Remove-Item data/deep_mentoring/<branch>.local.txt
```

Same file-handling discipline as section 6 (host confirmed before the
first write, connection string never printed, file deleted the moment
the run finishes) — except this connection is write-capable, so it
must point at a throwaway Neon branch while you're testing, never at
`production` directly without an explicit go-ahead. It reads the same
roster workbook and `roster_overrides.csv` as Phase 1, links every row
exactly as section 2 describes, and is safe to re-run: an existing
group/membership/roster-link is reused or updated in place, never
duplicated, and a roster row that was unlinked and is now linked has
its open review row resolved with provenance rather than left open or
deleted.

**An existing roster link that would now fail the surname check is
kept, silently.** If a stricter rule lands after a link was already
made (as happened 2026-09-30 — see section 2, rule 1), a re-import
does not unlink it and raises no review row for it either
(`existing_links_kept` in the run summary counts these but doesn't
name them). That's deliberate — the check applies to new links, not
retroactively — but it also means a link you already know is wrong
(such as the Anuradha Shrotriya / Anuradha Chaturvedi case) is never
surfaced again on its own. Correcting one is a manual step: fix it via
`roster_overrides.csv` and re-import, or update/delete the
`deep_mentoring_roster_links` row directly.

**The attendance-upload endpoint reads only the database — never a
file.** `POST /deep-mentoring/groups/{group_id}/sessions/{sequence_number}/attendance`
(admin-only) matches an uploaded Zoom export against
`deep_mentoring_roster_links` (written by the import above, joined to
`group_members`/`participants`) and writes real
`deep_mentoring_attendance`/`deep_mentoring_review_queue` rows. It
never reads the roster workbook or `roster_overrides.csv`, and never
recomputes roster-linking — that's deliberate: this endpoint has to
work on a deployed server, which has neither file, and links are meant
to be resolved once, at import time, not re-derived on every upload
(a later roster correction should only ever affect attendance captured
*after* it, never rewrite what an earlier upload already recorded).
If a roster row genuinely has no linked participant yet, it simply
isn't in `deep_mentoring_roster_links` and can't be matched here at
all — run the import above to resolve it first.

## 13. Try it locally (Phase 2 portal)

**Nothing below has been exercised in a browser.** The three pages and
the download button were built and verified by build/typecheck/lint
(`npm run build`, `npm run lint`) and by the backend's pytest suite
running against a real database — never clicked through by a human or
driven by browser automation, because none is available in this
environment. Treat this walkthrough as untested until you've clicked
through it yourself.

**1. Point the backend at `deep-mentoring-phase2`, not production.**
Same connection-string discipline as sections 6/12 — save the branch's
connection string to a `data/*.local.txt` file, confirm the host with
me before I use it, delete it the moment you're done. This one only
needs to be set for the one PowerShell terminal you start the server
from (it does *not* touch `.env`, so closing that terminal reverts to
whatever `.env` already points at):

```powershell
$env:DATABASE_URL = Get-Content data/deep_mentoring/<branch>.local.txt -Raw
python -m uvicorn lr.api.app:app --host 127.0.0.1 --port 8000 --reload
```

**2. Build the frontend once** (the server serves the built
`frontend-next/dist/`, not live source — see QUICKSTART.md):

```powershell
cd frontend-next
npm run build
cd ..
```

**3. Open the app and log in.** `http://127.0.0.1:8000` — log in with
your existing admin account. The branch was cut from production with
data included, so your real login already works there; nothing new to
create.

**4. The three pages:**

| Page | URL | What you should see |
|---|---|---|
| Upload | `http://127.0.0.1:8000/#/deep-mentoring/upload` | A group dropdown (names like "Deep Mentoring - AI - DM-AI-15 (B2)"), a session-number field, and a drop zone for a `.csv`. A "Download workbook" button top-right. |
| Review | `http://127.0.0.1:8000/#/deep-mentoring/review` | With no `?session=`, a picker: every group/session that still has unresolved Zoom attendees, with a pending count — click one instead of typing anything. Reached that way, or directly via the "Review the N unmatched attendees" link on the Upload page's result card. The `?session=<id>` in the URL is the database session id, an implementation detail neither page ever asks you to type. |
| Roster | `http://127.0.0.1:8000/#/deep-mentoring/roster` | Any roster rows still open for a link decision, independent of session — likely empty right now since the acceptance rounds resolved what was open at the time. |

**5. Data already in this branch.** Five groups already have one
session's worth of real attendance (written during step (b)/(c)
acceptance) — re-uploading the same file to the same group/session is
safe (re-processing updates, never duplicates) and a good first test:

| Group code (in the dropdown's name) | Session | Source file |
|---|---|---|
| `DM-CS-03 (I1I2A)` | 1 | `data/deep_mentoring/Deep Mentoring- Cyber Security.csv` |
| `DM-AI-15 (B2)` | 1 | `data/deep_mentoring/Deep Mentroing-AI-.csv` |
| `DM-AI-16 (I1)` | 1 | `data/deep_mentoring/Deep Mentoring-AI.csv` |
| `DM-AI-08 (B2)` | 1 | `data/deep_mentoring/Deep Mentoring-Artificial Intelligence.csv` |
| `DM-BDA-01 (B1B2)` | 1 | `data/deep_mentoring/Deep Mentoring- Big Data.csv` |

`DM-AI-08 (B2)` at session 1 is the one with review rows expected — it
was the "5 present, before review" acceptance case, so it's the
better one to try first for the Review page's assign/reject flow. It
should show up as one of the entries in the Review page's picker.

**6. Download the workbook** from the Upload page's header button and
confirm it opens in Excel with the five sheets described in section 12
above (Main, per-company, Review, Warnings, Roster Links).

**When you're done:** stop the server (`Ctrl+C`), delete the
`data/*.local.txt` connection file you saved for this, and let me know
what broke, if anything, before we talk about step (d).
