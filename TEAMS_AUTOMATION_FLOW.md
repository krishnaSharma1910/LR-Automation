# Teams/Power Platform Automation Flow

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
sync the first time someone edits one and not the other. Power Automate's
job here is entirely: *trigger the right thing, move data between
systems, call this backend's API to do anything that needs a real rule
applied.*

## The flow, stage by stage

Matches your teammate's diagram order exactly. Each stage: what tool,
what actually happens, what's new vs. already built.

### 1. Registration — MS Forms → master database

Participant fills an MS Forms registration form (Phase 1). A Power
Automate flow triggers on form submission, calls a **new** endpoint on
this backend (`POST /participants/intake` or similar) that runs the same
create-or-update-by-email logic `roster_sync.py` already does for a bulk
Excel upload - just one row at a time instead of a whole file. Same
audit trail (`ParticipantAuditLog`), same soft-delete/is_active handling,
same "existing person got a new company" correction path. **Nothing in
the reconciliation/roster logic changes** - this is a new entry point
into code that already exists.

The "manual cleaning" step in the diagram becomes: admin reviews new
intake rows in this app's existing Participants page before they're
marked active, or the intake auto-activates and gets corrected later the
same way any roster mistake gets corrected today. Worth deciding which,
not assuming.

### 2. Distribution groups — MS Outlook, organized by company

A flow triggers on a participant being added/changed, calls a **new**
read endpoint (`GET /companies/{id}/participants/emails` - trivial, this
data already exists) and uses the Outlook/Groups connector to add that
email to the company's Microsoft 365 Group. Purely additive - this app
doesn't need to know these groups exist, it just needs to answer "who's
active at Company X" accurately, which it already does.

### 3. Scheduling — MS Teams meeting + calendar invites + reminder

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

### 7. Dashboard — Power BI

**No new backend work at all.** Power BI has a native PostgreSQL
connector and can point directly at the Neon database - read-only,
no API layer needed. The one piece of design work worth doing:
a couple of SQL VIEWs (e.g. `vw_company_attendance_summary`) purpose-
built for Power BI to consume, so it's reading a clean denormalized
shape instead of joining eight internal tables itself. Keeps Power BI's
side simple and keeps this app's internal schema free to evolve without
breaking a dashboard built against raw tables.

### 8. Reports emailed — MS Outlook

A flow, triggered once a cycle/session's report is finalized, calls
Outlook's connector to email the relevant org-wise group. No new backend
work - this reads whatever this app already generates (today: the Excel
workbook; could equally be a Power BI report link).

### 9. Feedback — MS Forms → master database

Same shape as step 1: form submission → Power Automate → a new
`POST /feedback` endpoint (needs a new `feedback` table - trivial
addition, doesn't touch anything existing) unless feedback data doesn't
actually need to live in this database at all and Forms' own response
export is enough. Worth deciding once the reporting requirement for
feedback is clearer - not assumed here.

## Authentication: how does Power Automate call this backend at all

Every flow above that calls this backend's API needs to authenticate as
someone. Simplest approach for now: one dedicated **service account**
(a real row in the `users` table, `admin` role, a strong generated
password) whose credentials live in Power Automate's connection
configuration, not in a person's hands. This reuses 100% of the existing
JWT-bearer auth - no new auth mechanism needed. A proper machine-to-
machine credential (API key or client-credentials flow) is a reasonable
later upgrade, not a blocker to starting.

## What does NOT change

- The reconciliation engine, cap logic, snapshot lifecycle, audit trail -
  all of it, completely untouched. Every new integration point above is
  additive: a new parser, a few new thin endpoints, one new table for
  sessions and optionally one for feedback.
- The existing Zoom-file-upload path keeps working exactly as it does
  today. This isn't a replacement of the current pipeline - Teams
  attendance becomes a second way data enters the same pipeline,
  alongside the file-upload path, not instead of it. Useful during a
  transition period where some sessions might still run on Zoom.
- `ARCHITECTURE.md`'s "how the pieces fit together" diagram stays true -
  this just adds more callers into the same `lr/` core.

## Suggested build order

1. Confirm the Graph API application-permission / admin-consent
   question with IT - this gates step 5 and is worth knowing early.
2. `scheduled_sessions` table + `POST /sessions` (small, unblocks the
   scheduling half of the flow independent of everything else).
3. `TeamsParser` + `POST /attendance/teams-import` (the core of the
   whole thing - reuses the existing pipeline almost entirely).
4. Power BI views + connection (no backend code, can happen anytime,
   fully parallel to the above).
5. Forms→intake and Forms→feedback endpoints (small, low-risk, can slot
   in whenever the Power Automate side is ready to build against them).

Each of these is independently useful and shippable on its own - none of
them require the others to already exist.
