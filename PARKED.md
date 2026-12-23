# PARKED: resume list (parked 2026-12-23)

The Teams / permissions work is parked while the NF-LMS (Moodle) work runs.
It is parked, not abandoned. Pick up from the top.

Deployments named below:
- production: Render `lr-automation-api`, Neon branch `production`, database `neondb`
- staging: Render `lr-automation-send-engine-staging`, Neon branch `send-engine-staging`, database `lr_send_engine_staging`

## State at parking

| Item | State |
|---|---|
| Staff rule (4bdd13b, 5b6c874) | Pushed to origin/main on 2026-12-21. Nobody has confirmed it is live: check the Render deploy. No migration, so the schema gate stays at `d4f8b2a6c9e1`. |
| `staff_queue_close` | NOT run on production. It is optional clean-up, not needed for uploads. |
| Zoom uploads | PAUSED since 2026-12-15. See "Unpausing Zoom uploads" below. |
| fb96591 (`staff_domain_check --explain-participants`) | Committed locally, NOT pushed. It is a read-only diagnostic and runs from a local checkout. |
| Krishna's own participant record | OPEN. 28 pending queue rows. 23-vs-28 not explained yet. `--explain-participants` has not been run on production. |
| Import meeting by join link | NOT built. The proposal is approved, but the decisions (recurring series, editable start time) never reached the coding session. |
| Cognizant two-person discrepancy | NOT traced. For two people the app's earlier-month hours are higher than the Excel file (54 vs 34.12; 33 vs 28.02). Their names were given in the coding session's December-total report and are kept out of the repo on purpose. `data/LR - Cognizant December.xlsx` (gitignored) is on hold. |
| Test 2c (Graph: query a colleague's meeting) | No result recorded. |
| GRAPH_ variables on staging | Not checked. Staging needs all four: `GRAPH_TENANT_ID`, `GRAPH_CLIENT_ID`, `GRAPH_CLIENT_SECRET`, `GRAPH_ORGANISER_ID`. |
| Exchange Calendars grant (+ Mail.Send) | Not granted, as far as this repo knows. Session creation and the meeting-settings PATCH wait on it. |
| Meeting-settings PATCH | Design only. |
| Production cold start | Open. Render free tier sleeps, and the first request takes about 60 s. |
| Dataverse dev environment backup | No record of it in the coding session. State unknown. |

## Unpausing Zoom uploads

Nothing on production is half-done. These commits have no migration, and the close script was never started. Each run of the close script is one transaction anyway.

1. In Render, open `lr-automation-api`, then Events. Confirm the latest deploy shows commit `5b6c874` and says "Deploy live". If it failed, redeploy before going further.
2. Optional: run a quick read-only check that the code is live. Upload nothing yet.
3. Resume Zoom uploads. From now on, staff addresses (@nasscomfoundation.org) that no participant and no saved mapping uses are left out instead of queued.
4. Known clutter, not a blocker: new rows may keep landing on Krishna's own address. If the record is a SPOC, every run adds a 0-minute "Ignored" row. That happens for every SPOC and predates the staff rule. Fix it when this file is resumed.

## Resume order

1. Run on production, read-only:
   `python -m lr.db.staff_domain_check --explain-participants --dry-run`, then without `--dry-run`. Look at the SPOC flag and at the queue rows by reason and day.
2. Decide on Krishna's record. If it is only a test record, deactivate it (never delete it). Then preview `python -m lr.db.staff_queue_close` and run it with `--apply`.
3. If SPOC rows are the cause, fix SPOC rows going to the review queue on every run (main.py STEP 8.1 plus `write_unmatched_attendees`) for all SPOCs.
4. Import by join link: get the two decisions, then build it.
5. Cognizant: trace the two people's month-by-month hours in the database against the Excel file, then finish the December file.
6. Graph and IT items: test 2c, the staging GRAPH_ variables, the Calendars and Mail.Send grant, the meeting-settings PATCH.
7. Production cold start. Find out the state of the Dataverse dev environment backup.
