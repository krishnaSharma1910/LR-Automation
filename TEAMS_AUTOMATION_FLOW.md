# Teams/Power Platform Automation Flow

> **Status (2026-09-14): governed by the [Architecture Contract](ARCHITECTURE_CONTRACT.md).**
> The contract was agreed between the portal work stream (Postgres,
> FastAPI, React) and the Power Platform work stream after the two had
> produced contradictory designs. Where this document and the contract
> disagree, the contract wins. Sections 1, 7 and 9 and the
> Authentication section have been amended to match it. Sections 2, 3, 5
> and 8 carry a *Superseded* note where the contract changed who does
> the work; the rest of their reasoning still stands.

Deep-dive on the Microsoft-native workflow your teammate sketched
(2026-02-26 notebook page, WWRT workflow) — what each stage actually
requires, where this backend fits, what's genuinely new build, and what
already exists and just gets reused. Written after confirming enterprise
Azure/Teams/Power Platform access already exists org-wide, which is what
makes this worth building instead of staying on Zoom + the outsourced LMS.
See [ROADMAP.md](ROADMAP.md) for how this fits the three-tier-role plan,
[ARCHITECTURE.md](ARCHITECTURE.md) for what this backend already is.

## The one decision everything else depends on

**This backend's Postgres database stays the single master database.**
Power Automate/Power Apps do not get their own copy of the data in
Dataverse. Every flow either reads from or writes to this same database,
through this backend's REST API — never directly, and never through a
second parallel store.

**Why**: Power Automate is a low-code orchestration tool, good at
"when X happens, do Y." It is not a good place to keep the actual rules -
the roster-snapshot versioning, per-technology attendance caps, the SPOC
exception, the full audit trail. That logic already exists, is tested,
and works. Duplicating it into flow logic means re-fixing bugs that are
already fixed, and a second database means the two stores drift out of
sync the first time someone edits one and not the other.

The contract draws Power Automate's role tighter still: it is a thin
adapter that **triggers and carries**, holding no business state and
making no decisions (clause 5). If a flow contains a condition, filter,
lookup, field mapping, or a loop over rows, the boundary has been
crossed. The one existing exception is the Campaign Send Engine, which
may keep running unchanged — with no new logic added — until the Graph
send path replaces it. Dataverse retirement is staged (clause 4):
participants and companies are de-duplicated first; the campaign,
template, distribution-list and recipient tables stay until the Graph
path is proven, then retire table by table in dependency order.

## The flow, stage by stage

Matches your teammate's diagram order exactly. Each stage: what tool,
what actually happens, what's new vs. already built.

### 1. Registration — MS Forms → staging → human approval → participants

> **Corrected.** This section previously said intake should run "the
> same create-or-update-by-email logic `roster_sync.py` already does …
> just one row at a time instead of a whole file." That was wrong, and
> would have been destructive. `roster_sync.sync_participants()` takes no
> participant data at all: it loads the whole `Participant_Master.xlsx`
> via `_find_master_file()`, diffs it against the database, and marks
> every active participant *absent from that file* inactive. Called once
> per form response, it would deactivate the roster. It remains the
> internal bulk-Excel entrance, unchanged. It also previously left open
> whether intake might auto-activate; the contract closes that - approval
> is mandatory.

Participant fills an MS Forms registration form. A Power Automate flow
triggers on the submission and forwards the response payload
**untouched** to `POST /intake/forms/responses`, authenticated as the
service account (see Authentication). The flow does nothing else - no
field mapping, no filtering, no lookups.

FastAPI owns everything after that:

1. **Idempotent ingest.** Each submission is keyed
   `UNIQUE (source, external_response_id)` on the Forms `responseId`.
   Response editing is disabled on the form, so a `responseId` is stable
   and re-delivery means *ignore*: it returns HTTP 200
   `{"status": "already_ingested"}`, never 409 - a 4xx would mark the
   Power Automate run failed and raise a false alert for correct
   behaviour.
2. **Decoding.** Forms returns every value as a string, keyed by question
   GUID rather than question text. The GUID-to-field map lives in
   FastAPI, versioned per form - never in the flow.
3. **Staging.** The submission lands in `intake_submission` /
   `intake_submission_row`. **Nothing touches the `participants` table
   yet.**
4. **Validation and matching** against existing participants and
   companies, surfaced for review.
5. **Human approval, per row.** A reviewer approves rows individually,
   so one submission can be partially approved. A deliberate business
   control, not a formality.
6. **Commit** through `lr/db/participant_admin.py` -
   `create_participant()`, `update_participant()`, `set_active()` - the
   per-row, audited path every participant write converges on (clause 3).
   Same `ParticipantAuditLog` trail as any other change.

### 2. Distribution groups — MS Outlook, organized by company

> **Superseded.** This assumed distribution groups were Microsoft 365
> groups; the contract withdrew that. Stream B confirmed that in
> Dataverse a "Group" is the `new_companies` table under a display
> rename - one table standing in for both an employer and a targeting
> set. Postgres separates the two: companies stay employers, and
> targeting lives in `groups`, `group_members` (many-to-many),
> `distribution_lists` and `distribution_list_groups` (E14-E17). M365
> group sync remains out of MVP scope.

A flow triggers on a participant being added/changed, calls a **new**
read endpoint (`GET /companies/{id}/participants/emails` - trivial, this
data already exists) and uses the Outlook/Groups connector to add that
email to the company's Microsoft 365 Group. Purely additive - this app
doesn't need to know these groups exist, it just needs to answer "who's
active at Company X" accurately, which it already does.

### 3. Scheduling — MS Teams meeting + calendar invites + reminder

> **Superseded by contract clauses 7 and 16.** FastAPI - not Power
> Automate - creates the calendar event with its Teams meeting through
> Microsoft Graph and sends per-participant invitations itself. Power
> Apps is excluded. A live Power Automate send engine (Campaign Send
> Engine) already does template merge, IST conversion, null-guarding,
> per-recipient delivery logging and partial-failure reporting, so the
> Graph path is a *replacement*: it isn't done until it matches that, and
> the engine keeps running unchanged until then. The `scheduled_sessions`
> sketch below is also superseded by the contract's provider-neutral
> shape (`meeting_provider`, `external_meeting_id`, `join_url`,
> `calendar_event_id`, `timezone`, `idempotency_key`) - Zoom keeps running
> in parallel, so column names must not assume Teams.

This is where Power Apps (the scheduler your teammate is building
separately) hands off to Power Automate: admin picks a date/time/company
in the scheduler → a flow uses Teams/Outlook's native "Create event with
Teams meeting" connector action to generate the meeting and its join
link → sends the calendar invite to the company's Outlook group → a
second, scheduled flow (fires 1 day before) sends the reminder.

**New on this backend's side**: there is currently no concept of an
individual scheduled session in the data model - `ReportingCycle` is
monthly-grain, not per-meeting. A new table is needed:

```
scheduled_sessions
  id, company_id, technology_id, scheduled_at,
  teams_meeting_id, teams_join_url, created_by, status
```

The scheduling flow calls a **new** `POST /sessions` once the Teams
meeting exists, storing its `teams_meeting_id` (needed later to pull the
attendance report) and `teams_join_url` (needed later for a Participant-
tier "your next session" view, per `ROADMAP.md`'s three-tier plan).

### 4. Hosting — MS Teams

No integration work here. This is just the live session happening.

### 5. Attendance — the step that looks automatic but isn't

> **Superseded in part by contract clause 7.** FastAPI retrieves the
> attendance report from Graph itself; no Power Automate flow sits in
> this path. Everything else below - the `TeamsParser` normalising Graph
> JSON to the same `(email, minutes)` shape `ZoomParser` produces, and the
> unchanged downstream pipeline - stands as written. So does the
> admin-consent blocker, which now gates the MVP proof of concept: Teams
> attendance retrieval for real *external* participants.

**This is the one part of the diagram worth being precise about.** Teams
does not natively produce an aggregated, org-wise, multi-session report.
What it produces, per meeting, is a per-meeting attendance report,
reachable via Microsoft Graph:

```
GET /users/{organizerId}/onlineMeetings/{meetingId}/attendanceReports
GET /users/{organizerId}/onlineMeetings/{meetingId}/attendanceReports/{reportId}?$expand=attendanceRecords
```

The second call returns each attendee's email, display name, and total
attended duration - structurally the same information Zoom's CSV export
gives today, just shaped differently.

**The integration point**: write one new parser,
`lr/parsers/teams_parser.py`, whose job is identical in spirit to
`ZoomParser` - take the raw Graph API JSON and normalize it into the
exact same DataFrame shape (`email`, `attendance_minutes`) that
`ZoomParser.load()` already produces. Once that shape matches,
**everything downstream is completely unchanged**: `resolve_attendance()`,
`apply_cap()`, the reconciliation/review/ignored logic, snapshot writing,
the whole pipeline this project already spent months getting right. A
Power Automate flow (triggered when a `scheduled_sessions` row's meeting
end time passes) calls the Graph API for that meeting's attendance
report and `POST`s the raw JSON to a **new** endpoint,
`POST /attendance/teams-import`, which runs it through `TeamsParser` and
then the existing pipeline exactly as if it were a Zoom file.

"Manual review of reports," as drawn in the diagram, maps directly onto
this app's existing Review/Ignored reconciliation states - nothing new
needed there either.

**The real blocker to flag with IT, not a code problem**: reading
another user's meeting attendance report via Graph API requires an Azure
AD app registration with `OnlineMeetingArtifact.Read.All` (or
`OnlineMeetings.Read.All`) **application permission**, which needs a
Global Admin's consent. This is the step that actually gates this whole
stage - worth raising with IT now rather than discovering it mid-build.

### 6. Database update

Automatic - it's the same write path attendance already goes through in
step 5 (`resolve_attendance` → `AttendanceRecord` rows). Nothing separate
happens here.

### 7. Dashboard — Power BI (struck)

> **Struck.** This proposed pointing Power BI's native PostgreSQL
> connector directly at the Neon database. That violates two contract
> clauses: clause 2 - FastAPI is the only component that holds database
> credentials - and clause 16, which excludes Power BI. This is struck,
> not deferred: a direct database connection is ruled out regardless of
> timing. Reporting stays the app's Analytics page and the generated
> Excel workbooks. Any future BI tool would have to read through the API,
> and would need its own contract amendment.

### 8. Reports emailed — MS Outlook

> **Out of MVP scope.** The report approval gate is outside the MVP.
> Templating is deferred to cutover rather than excluded: a templates
> table is a prerequisite for retiring the Campaign Send Engine
> (clause 16). Kept for when these come into scope.

A flow, triggered once a cycle/session's report is finalized, calls
Outlook's connector to email the relevant org-wise group. No new backend
work - this reads whatever this app already generates (today: the Excel
workbook; could equally be a Power BI report link).

### 9. Feedback — MS Forms → master database (deferred)

> **Deferred - out of MVP scope.** Not built now. The reasoning below is
> kept because it still describes the right questions for when feedback
> comes into scope. If it does, it follows the same pattern as intake in
> section 1 - untouched payload, `responseId` idempotency, GUID map in
> FastAPI, staging before anything is written - rather than writing
> straight to a table.

Same shape as step 1: form submission → Power Automate → a new
`POST /feedback` endpoint (needs a new `feedback` table - trivial
addition, doesn't touch anything existing) unless feedback data doesn't
actually need to live in this database at all and Forms' own response
export is enough. Worth deciding once the reporting requirement for
feedback is clearer - not assumed here.

## Authentication: how does Power Automate call this backend at all

Every flow that calls this backend authenticates as a dedicated
**service account**: a real row in the `users` table with the `service`
role, a `@nasscomfoundation.org` address, and a strong generated password
held in Power Automate's connection configuration rather than by a
person. It reuses the existing JWT bearer auth - no new mechanism.

> **Corrected.** This previously said the service account would hold the
> `admin` role. It must not: contract clause 10 requires a `service` role
> strictly narrower than `admin`. That needed a real fix first, because
> `roles_for()` used to collapse every role string that wasn't
> `"super_admin"` into `{"admin"}` - a `service` row would silently have
> been a full admin, able to read every participant's details.

That prerequisite is now in the codebase. `lr/core/roles.py` defines the
grants; an unknown role gets no access at all; `users.role` carries a
CHECK constraint; and every data route requires a named role rather than
just a valid login. A `service` account today can authenticate and
nothing else. Each endpoint it may call has to name `"service"`
explicitly, and the complete list is enforced by `tests/test_roles.py`.

A proper machine-to-machine credential (API key or client-credentials
flow) is a reasonable later upgrade, not a blocker to starting.

## What does NOT change

- The reconciliation engine, cap logic, snapshot lifecycle, audit trail -
  all of it, completely untouched. Every new integration point above is
  additive: a new parser, a few new thin endpoints, and new tables for
  intake and sessions.
- Bulk roster import through `roster_sync` stays exactly as it is. It is
  simply not the intake path.
- The existing Zoom-file-upload path keeps working exactly as it does
  today. This isn't a replacement of the current pipeline - Teams
  attendance becomes a second way data enters the same pipeline,
  alongside the file-upload path, not instead of it. Useful during a
  transition period where some sessions might still run on Zoom.
- `ARCHITECTURE.md`'s "how the pieces fit together" diagram stays true -
  this just adds more callers into the same `lr/` core.

## Suggested build order

1. Confirm the Graph API application-permission / admin-consent question
   with IT - it gates steps 4 and 5 and is worth knowing early.
2. **Done:** the role lattice and `users.role` CHECK constraint - the
   prerequisite for any service account.
   **Built, not yet deployed:** the Campaign Send Engine's transition
   endpoints under a dedicated `send_engine` role - recipients by group
   id or Dataverse Group GUID, and the delivery log that upserts
   `scheduled_sessions` (contract D16/D17). They answer 404 until
   `SEND_ENGINE_ENABLED=true`, and are verified on staging first - see
   [SEND_ENGINE_STAGING.md](SEND_ENGINE_STAGING.md).
3. Intake: staging tables, `POST /intake/forms/responses`, review and
   per-row commit (section 1).
4. `scheduled_sessions` + `session_recipients` and the Graph event and
   invitation path (section 3), built to match the Campaign Send Engine.
5. `TeamsParser` + Graph attendance retrieval (section 5) - the proof of
   concept that gates any Zoom decommissioning.

Step 3 depends on step 2, because a flow calls in. Steps 4 and 5 don't
involve Power Automate calling this backend, so they need no service
account; they depend on step 1's Graph consent instead. Power BI
(section 7) is struck; feedback (section 9) is deferred.
