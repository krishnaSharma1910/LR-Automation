# Architecture Contract

The binding agreement between the two work streams on this project: the
**portal stream** (PostgreSQL on Neon, FastAPI, the React SPA) and the
**Power Platform stream** (Microsoft Forms, Power Automate, the
WWRTScheduler Dataverse solution). The streams produced contradictory
designs while there was no shared contract. This is that contract.

It is binding on both streams. If a clause looks wrong given what you can
see in front of you, say so with evidence and stop - do not silently
comply, and do not silently deviate.

## How to read this file

It is an append-only log, recorded as issued: the v1 text, then each
changelog in order. Clauses are never rewritten in place. Several
amendments exist because an earlier premise was wrong, and the record of
what was believed and why it changed is part of what makes the contract
trustworthy. To know a clause's current meaning, read its v1 text and
then every later changelog entry for that clause number.

**Current as of 2026-09-15:** v1 baseline, v1→v2 changelog, v2→v3
changelog, v3 unblock packet.

> The v3 changelog referred to D1, D9, the §5 staging path and Q10
> without supplying them. The unblock packet below supplies them, and
> clause 23 exists so that doesn't happen again.

---

## v1 - baseline

This contract was agreed after reviewing the actual codebase and the
actual Power Platform solution export. It is binding on both work
streams. If you believe any clause is wrong given what you can see in
front of you, SAY SO with evidence and stop - do not silently comply,
and do not silently deviate. Two clauses below exist precisely because
earlier assumptions were wrong and were only caught by reading code.

### System of record

1. PostgreSQL on Neon is the sole system of record for all business
   data. There is no second store. Nothing is "synced" between two
   databases.
2. FastAPI is the only writer to PostgreSQL. No other component holds
   database credentials. The Power Automate PostgreSQL connector is not
   used.
3. ALL participant creation and update converges on
   `lr/db/participant_admin.py` - `create_participant()`,
   `update_participant()`, `set_active()`. NOT
   `roster_sync.sync_participants()`: that function takes no participant
   data, loads the whole `Participant_Master.xlsx` via
   `_find_master_file()`, diffs it, and deactivates any active participant
   not present in the file. Calling it per row would deactivate the
   roster. `roster_sync` remains the internal bulk-Excel entrance,
   unchanged.

### Dataverse

4. Dataverse holds no business data. The six WWRTScheduler tables
   (`new_Participants`, `new_Companies`, `new_Sessions`,
   `new_DistributionList`, `new_Templates`, `new_CampaignRecipients`) are
   retired. Their DESIGNS are ported into PostgreSQL - the session option
   sets and the per-recipient delivery log are good work in the wrong
   store. `new_DistributionList` is the exception: M365 group membership
   legitimately stays in Microsoft 365.

### Power Automate

5. Power Automate is a thin adapter: trigger and carry only. It holds no
   business state and makes no decisions. Test to apply at review time:
   if a flow contains a condition, filter, lookup, field mapping, or a
   loop over rows, the boundary has been crossed.
6. Power Automate retains the Microsoft Forms trigger because there is no
   supported Graph API for Forms responses. That is its only
   load-bearing role.
7. FastAPI calls Microsoft Graph DIRECTLY for meeting creation,
   invitations and attendance retrieval. Power Automate does not do any
   of these.

### Intake

8. Microsoft Forms is the external, company-facing intake channel. The
   React SPA is the internal operations portal. These are different jobs.
9. Submissions land in staging (`intake_submission` /
   `intake_submission_row`). NOTHING touches the participants table until
   a row is individually approved by a human. Approval is a deliberate
   business control.
10. Ingest contract: `POST /intake/forms/responses`, authenticated with a
    service-account JWT holding a `service` role narrower than `admin`.
    Power Automate forwards the response payload UNTOUCHED.
11. Idempotency: `UNIQUE (source, external_response_id)` using the Forms
    responseId. Re-delivery returns HTTP 200 with
    `{"status":"already_ingested"}` - never 409. A 4xx marks the Power
    Automate run failed and raises a false alert for what is correct
    behaviour.
12. Forms payloads return every value as a STRING, keyed by question GUID
    (e.g. `r917f27f11e4b433c93bfad308c133b94`), not by question text. The
    question-GUID-to-field map lives in FastAPI and is versioned per form.
    It must never live in the flow.

### Attendance

13. Teams attendance enters through a new TeamsParser that normalises
    Graph JSON to the same (email, minutes) shape ZoomParser already
    produces. Everything downstream - reconciliation, caps, snapshots,
    reporting - is UNCHANGED. The Zoom file-upload path keeps working in
    parallel.

### General

14. The frontend is React + Vite. Not Next.js. That was a deliberate
    decision recorded in ROADMAP.md.
15. Retention: nothing is deleted as a side effect of any operation - no
    cascade delete, no cleanup job. Removal happens only through the
    organisation's approved data-retention policy.
16. No new infrastructure unless required by a stated MVP requirement.
    Already excluded: message queues, Redis, Azure Functions, Dataverse,
    Power Apps, Power BI, Postgres RLS, a system-wide outbox, an
    enrollment table.

### MVP scope

Intake (Form -> relay -> staging -> validation -> matching -> review ->
partial approval -> commit); Sessions (`scheduled_sessions`, Graph
calendar event with Teams meeting, per-participant invitations);
Attendance (TeamsParser -> existing pipeline). The proof-of-concept that
gates any Zoom decommissioning is Teams attendance retrieval for REAL
EXTERNAL participants.

OUT OF MVP: participant self-service tier, feedback, Power BI, report
approval gate, RLS, recordings, enrollment table, M365 group sync, email
templating.

---

## v1 → v2 changelog

**Why.** v1 stated the WWRTScheduler solution "contains tables only" and
concluded Dataverse retirement was cheap. That was drawn from the
solution export. It was an invalid inference: Campaign Send Engine lives
in My Flows, is solution-unaware, and runs against those tables while
being invisible to any solution export. The flow is published, live and
verified. The cost basis was wrong.

**New clause 0.** Absence of evidence in an export is not evidence of
absence in the environment. Enumerate the environment, not the solution,
before any retirement decision.

**Clause 4 amended - Dataverse retirement is now STAGED, not immediate.**
The only genuine duplication is `new_Participants` and `new_Companies`.
Campaigns, Templates, Distribution Lists and Campaign Recipients have no
Postgres equivalent and are NOT duplicated. So:
(a) De-duplicate now: Campaign Send Engine sources participants from
FastAPI over HTTP instead of from Dataverse.
(b) Everything else stays until the Graph send path is proven, then is
decommissioned on evidence.
This is the same parallel-run principle already agreed for Zoom.

**Clause 5 - time-boxed exception.** Campaign Send Engine is a
business-logic engine in Power Automate and violates clause 5. It is
permitted to keep running until cutover. NO NEW LOGIC may be added to
it. Every new flow follows clause 5 in full.

**Clause 7 reframed.** FastAPI calling Graph for invitations REPLACES a
working, verified capability. It is not complete until it matches what
the send engine already does: template merge, IST conversion,
null-guarding, per-recipient delivery logging, and partial-failure
semantics.

**Clause 10 - prerequisite added.** No service account is provisioned
until `roles_for()` supports a real role lattice AND `users.role` carries
a CHECK constraint. Currently any role string that is not "super_admin"
collapses to `{"admin"}`, so a "service" row would silently hold full
admin.

**Clause 11 clarified.** Response editing is disabled on the Form.
responseId is therefore stable and re-delivery means ignore, not update.

**New clause 17.** Capture option-set integer values before removing any
table. Send Status: Draft 100000000, Pending 100000001, Sent 100000002,
Invalidated 100000003, Sent (v2) 100000004, Sent with Errors 805530001.
Delivery Status: Sent 100000000, Failed 100000001. Delivery Method and
SessionType still to be captured.

**New clause 18.** "Sent (v2)" and "Invalidated" are unexplained
pre-existing options referenced nowhere in the flow. Do NOT port them
until their purpose is established.

**Withdrawn from v1.** The v1 claim that `new_DistributionList` is an M365
group and "legitimately stays in Microsoft 365" is withdrawn. It is a
Dataverse table with a ListName column. Its real role is an open
question (see Stream B Q2).

### Decisions recorded with v2

- `roles_for()` privilege escalation: accepted as a HARD PREREQUISITE.
  Fix the lattice AND add a CHECK constraint on `users.role`. Defence in
  depth: the constraint catches a future role string nobody handled.
  Nothing that needs a service account starts until this lands.
- The service account takes a `@nasscomfoundation.org` address.
- E5 approval columns: DO NOT add now. The workflow is out of MVP;
  columns nothing writes contradict clause 16. They land with the
  workflow.
- E3 rename: batch it with E1/E2. `zoom_email` only becomes actively
  wrong when TeamsParser lands.
- Frontend: sibling pages, shared primitives extracted.
- responseId: response editing will be disabled on the Form, so the id is
  stable and "already ingested" means ignore.

---

## v2 → v3 changelog

*Numbered v3 here for reference; this changelog was issued without a
version label.*

| Clause | Change |
|---|---|
| New 19 | No session requiring attendance tracking is created as a Dataverse Campaign. |
| New 20 | Record logical name, display name and entity set name for every ported table. Three namespaces; Xrm.WebApi takes logical, @odata.bind and OData take entity set. |
| New 21 | Any premise sourced from a document is provisional until confirmed by direct query against the running system. |
| New 22 | The send engine may not be pointed at production participant data until the staging-branch path in §5 is verified. |
| 4 | Retirement is table-by-table in dependency order, not solution uninstall. The solution is unmanaged. |
| 16 | Templating is deferred to cutover, not excluded. A templates table is a prerequisite for retiring the send engine. |
| 17 | Complete: Send Status - Draft 100000000, Pending 100000001, Sent 100000002, Invalidated 100000003, Sent (v2) 100000004, Sent with Errors 805530001. Delivery Status - Sent 100000000, Failed 100000001. Delivery Method - Calendar Invite 100000000, Email 100000001. SessionType - WWRT Company Webinar 100000000, Deep Mentoring 100000001, Monthly Tech 100000002, Assessment 100000003. Group Type - Company 100000000, Mentoring Group 100000001, Custom List 100000002. |

### Decisions recorded with v3

- **E4 (`companies.type`) is withdrawn.** Stream B confirmed "Group" is
  `new_companies` under a display rename, so Dataverse conflated employer
  and targeting set into one table. Postgres separates them: `groups`,
  `group_members` (many-to-many), `distribution_lists`,
  `distribution_list_groups`, as E14-E17. The model is specified in D1.
- E5 stays deferred.
- The send engine reads exactly one participant field (`new_email`) and
  reads nothing off a Group beyond its participants. The
  participant-source response is `{id, name, email}` plus `is_spoc` - no
  speculative fields. It is served under a dedicated `send_engine` role.
- An explicit `group_id` is mandatory. There is no route that returns all
  participants. The D9 test-data safety measures are implemented before
  the endpoints are reachable from any flow.
- `include_spocs` has no default.

---

## v3 unblock packet

*Issued 2026-09-15 to supply what the v3 changelog referenced. Not
version-labelled; recorded here as an addendum to v3.*

**New clause 23.** Every cross-stream handoff is self-contained and
references nothing the receiving stream does not already hold.

### D1 - the group model (E14-E17)

In Dataverse, "Group" is `new_companies` under a display rename. There
is no separate group table: Dataverse conflated employer and targeting
set, which is also why Distribution List -> Group had to be
one-to-many. Postgres must not inherit that.

- `companies` - the EMPLOYER. One per participant; reporting keys off
  it. Unchanged. No `type` column. E4 withdrawn.
- **E14 `groups`** - a TARGETING SET. `id, name, type (smallint),
  external_system, external_ref, active, created_at`. Type values
  ported verbatim: Company 100000000, Mentoring Group 100000001, Custom
  List 100000002.
- **E15 `group_members`** - many-to-many. `group_id, participant_id,
  added_at, added_by`, UNIQUE (group_id, participant_id).
- **E16 `distribution_lists`** - `id, name, external_system,
  external_ref, active`.
- **E17 `distribution_list_groups`** - many-to-many.
  `distribution_list_id, group_id`, UNIQUE on the pair.

Structure confirmed by Stream B: Campaign -> 1 Distribution List -> N
Groups -> Participants. Many-to-many is deliberate: a company can be a
partner "Company" and part of a Deep Mentoring cohort at once. A
Company-type group usually mirrors one company; that is a convenience,
not a constraint, and nothing may depend on it.

Kept open on purpose: Group Type and SessionType both contain "Deep
Mentoring". Port both option sets; implement no rule matching them
until the business says what it should be.

### Q10 - what a Campaign sends

A Campaign is always an invitation to one session: Start Time and End
Time are Business Required, every Campaign carries a SessionType, and
both delivery branches produce something time-bound. So
`session_recipients.session_id` is NOT NULL, and question (b) is
closed.

Recorded rather than designed around: a general announcement with no
session would be a schema change, accepted as a known trade-off; and
the Required constraints are a week old, which doesn't matter because
no historical Dataverse rows are ported.

"Campaign" is a display rename of `new_sessions` (the Campaign lookup
targets `["new_sessions"]`; there is no `new_campaign` table). So
`scheduled_sessions` (E1) is the direct successor to Campaign. Clause
19 distinguishes attendance-tracked sessions from legacy plain-calendar
sends, not two entities.

### D16/D17 - the transitional external reference

"Get Groups for Campaign" stays on Dataverse through the swap; only
the participant read moves. The flow therefore holds a Dataverse Group
GUID FastAPI can't otherwise resolve.

- `groups` and `scheduled_sessions` both get `external_system` +
  `external_ref`, nullable, unique where not null. Unused at cutover.
- The endpoint resolves by external ref on its own path, so internal
  ids and GUIDs are never confused:
  `GET /send-engine/groups/by-external-ref/{guid}/participants`.
- Postgres `groups` must be populated with the Dataverse groups and
  their GUIDs before the swap, as part of the participant
  reconciliation (same work as its UNMAPPED_COMPANY category).

D17: the send engine logs deliveries for Campaigns with no Postgres
session row. Rather than a nullable `session_id`, the delivery-log
endpoint upserts `scheduled_sessions` by external ref, then inserts
the recipient row, so cutover inherits history already in shape. The
POST carries `campaign_external_ref, subject, webinar_title,
start_time_utc, end_time_utc, session_type, delivery_method`
(integers), `participant_id, recipient_name, sent_at, delivery_status,
error_detail`. Stream B is confirming these against the flow
definition.

### D9/D20 - test-data safety (blocking)

Today the flow touches 18 test participants. After the swap, one
accidental production pointer resolves 712 real people at 25
companies, and email can't be recalled. The failure mode is not "the
flow errors"; it is "the flow works perfectly and sends 712 correct
invitations three weeks early."

1. The flow's HTTP target is a staging backend on a Neon branch.
   Nothing points at production until verified end to end.
2. The staging branch is seeded with the same 18 test participants
   and the same Gmail plus-addresses.
3. The endpoint is curl-verified by hand before any flow run: exactly
   18 across 5 uneven groups.
4. `group_id` (or external ref) is mandatory on every send-engine
   route. No route returns all participants. Ever.
5. Test groups exist as real `groups` rows on the branch.
6. Cutover to the production URL is a separate, explicitly approved
   step.
7. Production dry-run before cutover, delivery disabled, so the read
   path resolves and logs without sending.
8. The first Campaign pointing at production targets a Distribution
   List containing one Group with one internal participant.

### Decisions recorded with the packet

- Role deploy, contract commit, reconciliation spec and the SPOC
  answer accepted. The test that `include_spocs=true` really returns
  SPOCs should exist.
- **E12:** child table `company_email_domains (company_id, domain
  UNIQUE)`. A domain must resolve to at most one company.
- `create_participant()` takes a `source` parameter.
- **Production service probe: run it.** "The deployed code is the same
  code that passed locally" is the class of inference that has been
  wrong four times on this project. Create the account, probe, keep it
  deactivated.
- The `send_engine` role needs a second `ck_users_role` migration,
  batched with the endpoints.
- Reconciliation spec accepted, plus: populate `groups` and their
  external refs as part of it; `NON_COMPANY_GROUP` resolves to E15
  `group_members` rather than deferring.

**Build order:** (1) E14-E17, E1, E2, E3, E12 in one migration batch;
(2) the `create_participant()` source parameter; (3) D9/D20
safeguards, before the endpoints are reachable; (4) the `send_engine`
role migration and the two read endpoints; (5) the delivery-log
endpoint with the D17 upsert; (6) the production service probe.

### Raised by the portal stream against this packet

Pending acceptance. Per the preamble: evidence, then stop.

- **D1 `groups.type` cannot be `smallint`.** Postgres `smallint` holds
  at most 32767; the smallest Dataverse option value is 100000000. The
  first insert failed with a range error, reproduced locally. Built as
  `integer`, as are `session_type` and `delivery_method`.
- **An ordinary Neon branch of production defeats D9 item 2.** A
  branch copies all data, so the "staging" branch would hold the 712
  real participants, reachable by any wrong group id. The staging
  database must start empty; `SEND_ENGINE_STAGING.md` specifies how,
  and the seed tool refuses a database holding anyone not in its seed
  file.

---

## Response to the packet: staging built, findings from the real extract

*2026-09-15, same day. Records what changed once Stream B's actual
CSVs arrived, and one gap in the packet itself.*

**Gap, not a finding.** This packet referenced D22, D23 and D27 as
"standing." No record of receiving them exists in this stream -
clause 23 exists precisely so a handoff doesn't do this. Nothing
below turned out to depend on their content, so this did not block,
but it is flagged rather than silently accepted.

**Finding 1 confirmed by running the diff, not inferred.** The real
Dataverse extract (18 rows) against live Postgres (712 active, 145
inactive): TEST_DATA 18, POSTGRES_ONLY 712, every other category 0.
`lr/db/dataverse_reconciliation.py` is the diff tool - read-only,
counts and a hashed report, no reviewer UI or apply path, per Finding
1's instruction.

**Staging is built and verified**, not just documented - see the
status note now at the top of `SEND_ENGINE_STAGING.md`. Seeded from
`staging_seed.csv`, curl-verified for exactly 4/3/4/3/4 across the
five real Dataverse GUIDs, an unknown GUID, a missing `include_spocs`,
and the switch both off and back on - all against the live deployment,
not a local test double.

**One technical necessity the packet's files didn't cover:** neither
CSV carries a company for these participants (all five of their groups
are Custom List, none Company). `participants.company_id` is NOT
NULL, so the seed assigns one synthetic company, "Send Engine Scale
Test," to all 18 - not a name that exists in the real roster, and not
a business decision, just what the schema requires.

**Deploy done.** Migrations `e5b1c7d90a24` and `f8c2d4e6a1b3` applied
to Neon production and verified there directly (constraint text, new
tables, `source_email` column, unchanged row counts), then pushed.
Production logs show nothing since. This closed the window where the
already-deployed code queries the renamed column against the old
schema, which is why migrate came immediately before push rather than
after.

**On the flagged question (production `groups` will be empty and
nothing maps to the 25 real companies):** not built, as asked. My
recommendation - an admin-facing "create group from company" action,
owned by whoever administers companies today (the `admin` role, same
as company management already is), created on demand when a company
is first targeted rather than a bulk backfill of all 25 up front,
since a Company-type group existing is a convenience only (D1) and an
unused one is dead weight. Open for a different call.

---

## D22/D23/D27 - the session/delivery split

*2026-09-16. This round's handoff named the clause 23 violation from
its own opening line and corrected it in the same message - full
text included, nothing left to infer.*

**D22 implemented.** `session_type` is no longer requested, accepted,
or required anywhere in the send-engine path. `scheduled_sessions.session_type`
is now nullable (migration `a3c6e9f2b7d5`) rather than removed - the
column and its CHECK stay as the documented target shape for the
deferred Group Type <-> SessionType rule, simply unpopulated by
anything today.

**D23 implemented.** `POST /send-engine/sessions` is new: posted once
per Campaign, carrying `campaign_external_ref, subject, webinar_title,
start_time_utc, end_time_utc, delivery_method`. `POST
/send-engine/deliveries` is narrowed to `campaign_external_ref,
participant_id, recipient_name, sent_at, delivery_status,
error_detail` - no session detail on it at all. The find-or-create
fallback stays in `/deliveries`, but it can now only create a bare
stub (external_ref alone); a later `/sessions` call for the same ref
fills the stub in rather than creating a second row.
`scheduled_sessions.starts_at`/`ends_at` are nullable for the same
reason as `session_type` (same migration) - the fallback stub has no
value to put there.

**D27 - flagged, not changed.** The current schema already does what
D27 describes in substance: the Dataverse integer is translated to
`'sent'`/`'failed'` at the API boundary and only the string is ever
stored (`String(20)` + CHECK) - the integer never reaches the
database. That is the project's established pattern for every ported
option set (see clause 17's own commentary: "Stored as text with a
CHECK; the integers are kept only as a documented mapping"), so no
change was made. If "native enum" meant a literal Postgres `CREATE
TYPE ... AS ENUM`, that is a real departure from that pattern and a
schema change touching a live table on two databases - not a small
rework of an existing endpoint, which is what the task described. Say
so if a literal SQL enum type is actually wanted and it'll be built as
its own piece of work.

**Staging re-verified against the live deployment**, not just
locally: `session_type` refused wherever it's still sent, a session
posted then a delivery for a real staging participant landing on that
same session row. The account's password was rotated first - its
previous value had already appeared in this session's own tool-call
history, which is exactly the exposure clause 23's spirit (and this
round's explicit instruction) rules out; the new one was never typed
into a visible command.

See the "Expected state after a successful matrix run" section of
`SEND_ENGINE_STAGING.md` for Task 3 - written once, meant to be both
sides' pass criteria.

---

## D38, D40, D42, and the credential rotation

*2026-09-16, same round. D27 was accepted as already-satisfied and
split into two clauses once the imprecision it left produced an
actual mismatch.*

**D38 implemented.** `delivery_status` on `POST /send-engine/deliveries`
is now the lowercase string `"sent"`/`"failed"`, not a Dataverse
integer - the endpoint previously expected the integer while Stream
B's spec was already sending the string. The distinction D27 was
missing: `delivery_method` is genuinely sourced FROM Dataverse (an
option-set value being relayed), so translating its integer at the
boundary is correct and unchanged; `delivery_status` is ORIGINATED by
the flow reporting its own send outcome, so there was never a
Dataverse encoding to preserve in the first place. No schema change -
the stored column was already `'sent'`/`'failed'` text; only the
wire contract was wrong.

**D40 implemented.** Both recipient routes (`/groups/{id}/participants`
and `/groups/by-external-ref/{ref}/participants`) now return 409 when
the resolved list is empty - a group with no members, and a group
whose only members are filtered out by `include_spocs=false`, both
count. The guard is on the response the caller would actually
receive, not just "does the group have zero members at all": a group
of three SPOCs with `include_spocs=false` is the same silent-no-op
risk as a genuinely empty group, and is tested as its own case.

**D42 - no action needed.** `session_type` stays nullable, as already
built.

**Credential rotation - specified, then found blocked, then resolved a
different way.** `CREDENTIAL_ROTATION.md`'s `lr_app` plan (ownership
transfer, so Alembic's DDL keeps working) turned out to be
irrunnable from the Neon console: `ALTER TABLE ... OWNER TO lr_app`
needs the connected role to hold membership in `lr_app`, and
`neondb_owner` held membership in nothing, with no way to reach
`neon_superuser` from the console to grant it. Krishna's own read on
this - that a create-a-new-table smoke test would have passed while
missing the real gap (altering an *existing*, still-`neondb_owner`
-owned table) - was checked against this stream's prediction before
anything was run, and agreed. `lr_app` was abandoned; `neondb_owner`'s
password was reset directly instead, which still closes the original
exposure (the old value no longer authenticates), even though the app
keeps running as the database's root role. See the status note at the
top of `CREDENTIAL_ROTATION.md`.

---

## Graph-direct meeting creation - MSAL client, IST rendering, idempotency

*2026-09-16, same day. Attendance retrieval (clause 13) stays blocked
on IT granting `OnlineMeetingArtifact.Read.All` (admin consent) and a
per-organiser Teams application access policy, requested again this
round with the outstanding items from clause 7's original ask now
listed in full (Exchange RBAC scoping, a licensed organiser mailbox,
the exact M365 SKU). Everything below needs neither permission, so it
was built ahead of that answer rather than waiting on it.*

**Built.** `lr/graph/` - MSAL client-credentials token acquisition
(`auth.py`, deliberately not import-time-fatal the way
`JWT_SECRET_KEY` is: Graph credentials gate one feature, not the whole
app, so an unconfigured deployment answers 502 on the one route that
needs them rather than failing to boot) and Graph event creation
(`client.py`, two calls - `POST /events` for the meeting, then a
follow-up `GET /onlineMeetings?$filter=...` to resolve the Teams
`onlineMeeting` id attendance retrieval will need later, since the
first call's response doesn't carry it). `POST
/sessions/{id}/meeting` (`lr/api/routers/graph_meetings.py`,
admin-only - not `send_engine`, which stays a narrow
read-recipients/log-deliveries credential) creates the meeting and
stores `graph_event_id`, `graph_online_meeting_id`, `graph_join_url`,
`graph_ical_uid` on the `scheduled_sessions` row (migration
`dec0e834b106`). Standalone, not called from inside
`create_or_update_session()` - that already retries on a DB race, and
wrapping a slow external call in a retry-on-race block risks firing
Graph twice.

**IST rendering built and pinned to a hard reference.**
`lr/graph/timezones.py` converts a stored UTC timestamp to the
naive-local-plus-Windows-zone-name pair Graph's event API requires
(`"India Standard Time"`, not the IANA `"Asia/Kolkata"` this codebase
otherwise stores - forwarding the stored value verbatim would be
silently wrong). Tested against the confirmed reference:
`2026-09-10T09:30:00Z` renders `15:00:00`/`"India Standard Time"`; the
paired `ends_at` (`10:30:00Z`) renders `16:00:00` - both asserted
against their own raw UTC digits too, so a regression that dropped the
zone shift would fail even though the wrong output still "looks like"
a plausible afternoon time to anyone checking only from India.

**Idempotency (item C) - reuses `graph_event_id`, not a new column.**
Confirmed with Krishna: the original ask named
`scheduled_sessions.idempotency_key`, but no caller has a distinct
value to put in one - `graph_event_id` already is the fact being
checked ("already set" = "already created"), and it's always present
the instant Graph returns success, unlike `graph_online_meeting_id`,
which can lag a beat behind on a genuinely successful call. Checked
under `SELECT ... FOR UPDATE` at the top of
`create_meeting_for_session()`, closing same-session concurrent
retries; a crash between a successful Graph call and the commit that
records it is not closed (clause 16 excludes a system-wide outbox) -
mitigated by logging the full Graph response before the write, same
accepted trade-off class as D17.

**Attendance retrieval - specified, not built**, so the build starts
immediately once IT answers: the two-call report shape
(`attendanceReports` list, then `?$expand=attendanceRecords`), a new
`TeamsParser` landing on the exact DataFrame shape `ZoomParser`
already produces so `EmailReconciliation`/`NameReconciliation` are
reused unchanged (clause 13), and a new `graph_attendance_raw` table
(not a column - attendance reports can legitimately be re-fetched, and
a table preserves that history) to retain the raw response so matching
can be re-run without re-hitting Graph. No migration or model lands
for this yet.

304 backend tests pass (`tests/test_graph_timezones.py`,
`tests/test_graph_client.py` against a mocked Graph API via `respx`,
`tests/test_graph_meetings.py` against a real database). Migration
`dec0e834b106` round-tripped (`upgrade`/`downgrade`/`upgrade`) against
local Postgres.

---

## Item D built: attendance retrieval, stubbed on IT's two grants

*2026-09-17. Built against the spec above, not against attendance data
IT hasn't unblocked yet - the Graph calls are complete and tested
against a mock, but return 401/403 live until
`OnlineMeetingArtifact.Read.All` and the per-organiser Teams
application access policy both land. A focused escalation on the
policy specifically went out this round - it's the one item with no
answer recorded, and the one whose absence fails silently (empty
report, not an auth error) rather than loudly.*

**Built.** `lr/graph/client.py` gained `list_attendance_reports()` and
`get_attendance_report()` (the two-call shape the spec named: list a
meeting's reports, then fetch one with `$expand=attendanceRecords`).
`graph_attendance_raw` (migration `8d2b85111045`) stores each fetch as
its own row - a report can legitimately be fetched more than once, so
this is history, not a value a re-fetch overwrites. `TeamsParser`
(`lr/parsers/teams_parser.py`) normalizes one stored report into the
**exact** column shape `ZoomParser` produces (`ZOOM_COLUMNS` literally,
not "similar" - `AttendanceMapper`, `DuplicateHandler` and
`NameReconciliation` all key on those literal strings, confirmed by
reading each one rather than assumed). `POST
/sessions/{id}/attendance/fetch` and `GET
/sessions/{id}/attendance/reconciliation`
(`lr/api/services/graph_attendance_service.py`, admin-only) run the
stored data through the unchanged ladder - `TeamsParser` ->
`DuplicateHandler.aggregate` -> `AttendanceMapper.map` ->
`classify_unmatched_attendees` -> `EmailReconciliation.reconcile` ->
`NameReconciliation.reconcile` - exactly as clause 13 specified, and
tested end-to-end against a real participant set (an exact-email
match, a same-username-different-domain match caught by
`EmailReconciliation`, and a nonsense name/email confirmed to fall
through to `NameReconciliation` unmatched).

**Deliberately stops short of writing `AttendanceRecord`/
`UnmatchedAttendee` rows or touching reporting-cycle/Excel generation**
- `scheduled_sessions` has no `reporting_cycle`/`technology` tie yet,
and wiring that is separate, larger work the written spec didn't cover
either. This round answers "what would reconciliation find," not "and
then write it to the report."

22 new backend tests (`tests/test_teams_parser.py`,
`tests/test_graph_client.py`'s new attendance cases,
`tests/test_graph_attendance.py`); 326 total passing. Migration
`8d2b85111045` round-tripped locally.

---

## Stream B Run 1: a green flow run is not evidence of a send

*2026-09-17. Stream B found a pre-existing defect: the flow's
`HasFailures` is only set inside "Attempt Send," so a failure before
that (Template lookup, Login, the participants GET) leaves the
Campaign marked "Sent" and the run reporting Succeeded, with zero
participants actually processed.*

The D40 409 guard is correctly built but sits one layer too deep to
catch this - it answers "is the resolved recipient list empty," which
presupposes the participants GET was reached at all. Full account of
what this does and doesn't cover, plus a specified (not yet built)
reconciliation check - `session_recipients` count per session should
equal that group's actual membership - is in `SEND_ENGINE_STAGING.md`,
"What a green flow run does not prove." Kept there rather than
duplicated here since it's staging-run detail, not a contract clause.

---

## Deep Mentoring Phase 2 shipped to production

*2026-09-24. The database-backed Deep Mentoring path is live: both Neon
databases migrated, merge `983cdf8` deployed to both Render services, 32
groups and 271 memberships imported, and five sessions' attendance
captured through the deployed portal.*

Migrations `8bdf12cff0c6` -> `d7446aa0a5a6` -> `bf51a19fa6e8` ->
`6b9f074bc0c6` were applied to **both** databases before the push, per
DEPLOYMENT.md's migrate-then-push checklist: `production`/`neondb` and
`send-engine-staging`/`lr_send_engine_staging`, both starting at
`dbd49096fa92`. A `pre-deep-mentoring-backup` branch
(`br-flat-king-ae4znmgz`) was cut from production immediately beforehand
and retained as the rollback. The send engine's staging data was counted
either side of its migration and was unchanged (5 sessions, 72
`session_recipients`, the two deliberate Run-2 failures intact); the new
`scheduled_sessions.group_id`/`sequence_number` columns are NULL on all
five send-engine rows, which is the isolation the design depends on.

The roster import created 32 groups, 271 memberships and 271 roster
links, with 0 unlinked and 0 open roster-link reviews, against a
production `groups` table that was empty beforehand - so every group in
production is a Deep Mentoring group. No participant was created (712
active before and after), and `attendance_records` stayed at 23,897
across the whole sitting.

First real use through the deployed portal: five Zoom files at session 1,
giving CS-03 4, AI-15 9, AI-16 1, AI-08 9 (5 auto-matched plus 4 resolved
in the portal) and BDA-01 3 - 26 attendance rows. Ten `zoom_attendee`
review rows were raised and four resolved, each recording the signed-in
account as `resolved_by`. The six left open contribute no attendance,
which is the correct resting state for an undecided row. Phase 1's
read-only CLI is unchanged by this work and is retained as the fallback.

Two findings worth keeping:

**The staging branch carries an unused `neondb` alongside
`lr_send_engine_staging`.** Migrating the wrong one would leave the real
staging database behind while appearing to succeed - the same shape as
the four drift incidents this file and DEPLOYMENT.md already record. The
check is that alembic's `target:` line ends in
`/lr_send_engine_staging`. Now recorded in `SEND_ENGINE_STAGING.md`,
whose own migration-head line was seven revisions stale
(`f8c2d4e6a1b3`, actually `dbd49096fa92`) until this sitting - a reminder
that a documented revision is a claim about the past, not a reading.

**DB-ahead-of-code was verified in production, not just reasoned
about.** After production was migrated and before the merge deployed,
`/health` returned 200 with `schema_version 6b9f074bc0c6` while the old
code was still serving: `lr/db/schema_check.py` treats a revision its own
`alembic/versions/` does not contain as unrecognized rather than drift.
That window is what makes migrate-then-push safe, and it is precisely why
a rollback has to run the other way round - **code first, then
database** - since DB-behind-code 503s every route including `/health`.

A corollary for post-deploy checks: `/health`'s `schema_version` reports
the *database's* revision, so it cannot on its own confirm that a
redeploy happened. This sitting used `/openapi.json` containing
`/deep-mentoring/review/sessions` as the proof the new code was actually
running, and `/health` only to confirm the schema underneath it.

---

## Send-engine pilot participant is deactivated by every roster sync

*2026-09-25. The send-engine dry-run pilot participant, id `1419`
(`krishna@nasscomfoundation.org`, company id 30, "NASSCOM Foundation
(Internal)"), is not a real program participant and will never appear in
the monthly master roster file. `sync_participants()`
(`lr/db/roster_sync.py`) marks any active participant absent from that
file `is_active = False` - absence, not presence, is what triggers it
(`roster_sync.py:433-438`). This participant will be deactivated at the
next monthly roster sync, and every one after.*

Set up: the participant was created through the portal (SPOC ticked, so
it's already excluded from tallies), `program_phase` set to `'Pilot'` by
direct SQL since the portal cannot set that field, and added as the sole
member of group id `33` ("WWRT Pilot - Send Engine Dry Run",
`external_system='dataverse'`, `external_ref` the Dataverse Campaign GUID
Stream B supplied, stored lowercase).

This is expected, not a send-engine bug. Before any send-engine run
against this group, check `participants.is_active` for id `1419` and
reactivate through the portal if it has been flipped -
`list_recipients()` (`lr/api/services/send_engine_service.py:114`)
requires `is_active.is_(True)`, so a deactivated pilot participant
resolves to zero recipients with no error, not a failure that announces
itself.

A durable fix - `roster_sync`'s deactivation step should never touch an
`@nasscomfoundation.org` address regardless of roster presence - is
tracked in `ROADMAP.md`, filtered on email domain rather than `is_spoc`
since real company SPOCs are themselves sourced from the roster file and
must stay subject to normal deactivation.

*Superseded 2026-09-29:* `sync_participants()` now skips the deactivation
step for any participant whose email domain is listed in
`ROSTER_SYNC_EXEMPT_DOMAINS` (default `nasscomfoundation.org`; exact
domain, case-insensitive), and logs and returns them as
`exempt_not_deactivated` / `exempt_participant_ids`. Once that is
deployed, id `1419` is no longer flipped by a sync. The check above is
still needed if it was already deactivated, because the fix doesn't
reactivate anyone.

---

## Production send-engine dry run, 2026-09-25

*Run at ~15:56 IST (10:26 UTC) by Stream B against production, using a
copy of the flow truncated right after Get Participants (Login -> Get
Groups -> Get Participants), with `SEND_ENGINE_ENABLED=true` on
`lr-automation-api` and the `sendengine-prod@nasscomfoundation.org`
account. The flows were restored afterwards.*

Target: the pilot group (id `33`), Dataverse Campaign Group GUID
`9d1d06ea-04b8-f111-aaae-7ced8dbb341e`. Result, from Render's log for
`lr-automation-api`:

    send-engine: group 33 ('WWRT Pilot - Send Engine Dry Run',
    ref=9d1d06ea-04b8-f111-aaae-7ced8dbb341e) resolved 1 recipient(s),
    include_spocs=True, caller=sendengine-prod@nasscomfoundation.org

N = 1, as expected. The only `send-engine` request in the window was the
one `GET /send-engine/groups/by-external-ref/.../participants` (200);
no `POST /send-engine/sessions` or `/deliveries` was made.

The truncated flow wrote nothing. Production counts, read from the Neon
`production`/`neondb` database before and after, were identical:
`scheduled_sessions` 5, `session_recipients` 0, `groups` 33,
`group_members` 272, participant `1419` `is_active` true. That is the
read-only property `SEND_ENGINE_STAGING.md` section 7 claims from the
code, now confirmed against a live run. Still open before a real
Campaign: the untruncated flow (Create Session, Log Delivery) has not
been run against production.

---

## Batch E (F8, F12): send-engine scope and the blank-string contract

*2026-09-28. `REVIEW_2026-09.md`'s findings, branch
`claude/full-code-security-review-519j3v` (not yet merged into `main`
as of this entry - recorded here rather than in that file, since this
branch doesn't carry it). Built on `batch-e-send-engine-contract`,
branched from `main` after Batch 1 (F13/F14) merged as `b5d7321`.*

**F8 - send_engine scope, closed without a migration.**
`group_by_id` (`lr/api/services/send_engine_service.py`) now requires
`external_system = 'dataverse'`, the same filter `group_by_external_ref`
already had - a group that exists but isn't Dataverse-linked is refused
exactly like a nonexistent id (404 via `GroupNotFoundError`), not a
different error, so the response can't distinguish "no such id" from
"that id is some other kind of group". `record_delivery` now requires
the participant to be `is_active` **and** a member of at least one
active `external_system='dataverse'` group (`_is_eligible_recipient`);
an ineligible participant raises the same `ParticipantNotFoundError` as
a genuinely unknown id, for the same reason - closing the scope gap
without opening a new "exists but ineligible" oracle. Deliberately
"some" dataverse group, not "the" group a campaign targets: nothing in
the schema links `campaign_external_ref` to a `Group` id (`group_id` on
`scheduled_sessions` is Deep Mentoring's own field, always null on
send-engine rows), so "some" is the real ceiling without a schema
change. Two pre-existing tests turned out to exercise this exact
overreach with a native (non-Dataverse) test group standing in for a
Deep Mentoring one, and needed adjusting once it was closed:
`test_one_participant_can_be_in_several_groups` and
`test_an_inactive_only_group_is_409` (see `tests/test_send_engine.py`).

**The `sent_at` value bug.** `record_delivery` stored the flow's own
attempt-time as `sent_at` even when `delivery_status='failed'` - a
failed send has no real sent time, so this recorded delivery that never
happened as if it had. Fixed at both call sites: `sent_at` is now
`payload.sent_at if status == "sent" else None`. The one existing
guard (an already-`"sent"` row receiving a later `"failed"` report
skips the whole field-update block) already protected the one case
this fix must not touch - a real `sent_at` on a row that really was
delivered - so nothing here can clobber that value; confirmed by a new
assertion in `test_a_repeat_report_counts_the_attempt_and_never_undelivers`
that the original `sent_at` survives the later failed report.

**F12 decision: keep every key required; add blank-to-None, not
defaults.** Evidence from Stream B: the Create Session body always
sends all six keys (`campaign_external_ref`, `subject`,
`webinar_title`, `start_time_utc`, `end_time_utc`, `delivery_method`),
and both loggers always send `campaign_external_ref`, `participant_id`,
`recipient_name`, `sent_at`, `delivery_status` (the failed logger also
sends `error_detail`) - every body is built by string interpolation, so
a blank Dataverse field or a not-yet-available value arrives as the key
present with value `""`, never a missing key and never a JSON null.

Given that, F12's own suggested fix - add `= None` defaults so an
omitted key doesn't 422 - doesn't match what actually happens: no field
is ever omitted here, unlike `error_detail`, which genuinely is (D38's
incident). Adding defaults anyway would only widen the misnamed-field
guard's blind spot for a failure mode that doesn't occur.

**Decision:** every key in `SessionCreateRequest` and
`DeliveryLogRequest` stays required, unchanged. A new
`model_validator(mode="before")` on each turns an exact `""` into
`None` for the fields that can legitimately be blank - `subject`,
`webinar_title`, `start_time_utc`, `end_time_utc`, `delivery_method` on
the session; `recipient_name`, `sent_at` on the delivery - before type
validation runs, so `""` never has to survive being parsed as a
`datetime` or an `int`. `start_time_utc`/`end_time_utc` are widened
from `datetime` to `datetime | None` to accept the resulting null
(matching `scheduled_sessions.starts_at`/`ends_at`, already nullable
for the D23 fallback stub); the other five fields were nullable
already. A key deleted outright still 422s, unchanged - this only
changes what happens to a key that is *present* with an empty string.
Tested per field: `test_blank_session_fields_become_null_not_a_422`
and `test_blank_delivery_fields_become_null_not_a_422`.

Full suite after all three changes: 450 passed (up from 444 on `main`
before this batch - 6 new tests, no regressions).

---

## Send-engine duplicate-run guard, 2026-09-28

*Found during Stream B's staging Run 2 repeat. The fix is in the flow
only; the backend is unchanged.*

**Incident (Run 2b).** One status change on a Campaign fired two
complete flow runs, and recipients were emailed twice. Dataverse
delivered the webhook twice. Exactly one callback registration exists,
so this is at-least-once delivery, not a misconfiguration. The backend
upsert kept the rows correct (`attempt_count` 2 on each recipient), but
an upsert cannot un-send an email: nothing on the backend side can
prevent a duplicate send, so the guard has to live in the flow.

**Fix (flow only).**
- Trigger concurrency set to 1.
- Trigger condition: status = Pending.
- The first actions re-read the Campaign and terminate ("Campaign no
  longer Pending") unless it is still Pending, then set status to
  Sending (100000005) before any send.

**Amendment to clause 17's Send Status list:** Sending = 100000005. The
full list is now Draft 100000000, Pending 100000001, Sent 100000002,
Invalidated 100000003, Sent (v2) 100000004, Sending 100000005, Sent with
Errors 805530001. Recorded here because clauses are not rewritten in
place.

**Verified (Run 2d).** One run, 18 of 18 sent, `attempt_count` 1, final
status Sent. A Resubmit replay of the same trigger terminated at the
guard with nothing sent.

**Run 2c side finding.** A Campaign created through the Web API without
`new_starttime` / `new_endtime` fails every recipient at Merge-Date.
Both fields are Business Required (ApplicationRequired), which only
enforces on the form, not on API writes. Tracked in `ROADMAP.md` as
flow pre-send validation.

---

## Merged-cells fix in write_roster_rows()/slim_template(), 2026-09-29

*Flagged by the cloud reviewer during batch 3 (a stray merge below
Grand Total hiding participant data on the real template); the real
scope turned out larger than the original report.*

**Bug.** `write_roster_rows()`'s `insert_rows()` and `slim_template()`'s
`delete_rows()` each only relocated Grand Total's own merge - openpyxl
shifts cell VALUES on both operations but never merge-range
DEFINITIONS, so any OTHER merge at or below the shifted rows (every
real sheet's disclaimer-area merge, one row after Grand Total) was
left behind. Once enough participants were written to reach that
merge's row, it hid that participant's non-anchor cell values.
Reproduced directly against the real template: the trigger ranges
from 3 participants (HAVISOLUTIONS, Reckitt Benckiser) to 229 (Bosch)
depending on the sheet - exactly the headcount each company's raw
template had baked in before slimming, since `slim_template()`'s
matching bug left that same merge frozen at its own stale row too.

**Fix.** `_unmerge_ranges_from()`/`_remerge_ranges_shifted()` replace
the old single-row-only helpers: every merge at or below the row
being shifted is captured, unmerged, and re-merged at its new
position - Grand Total is no longer a special case, just one range in
the set. `slim_template()`'s delete path additionally discards (does
not re-merge) any span that falls entirely inside the block of rows
being deleted, rather than leaving it dangling at a row number new
content later occupies - found and fixed while writing its own test.

**Cache.** `data/master/Company_Layout_Template.slim.xlsx` is
committed to git (Render never has the raw, PII-bearing template -
see its `.gitignore` exception) and is built once, cached, and reused
by both `main.py` and the Regenerate route
(`reporting_cycle_service.regenerate_cycle_report()`).
`ensure_slim_template()`'s only staleness check used to be "does a
file exist at this path" - so the committed cache kept every one of
the pre-fix stray merges regardless of the fix above, until someone
remembered to rebuild and recommit it by hand; October's reports and
any Regenerate press on the production portal would otherwise have
kept using it exactly as-is. Now stamped
(`_slim_template_stamp()`: a hash of the raw template plus
`_SLIM_TEMPLATE_FORMAT_VERSION`, embedded in the slim file's document
properties) and self-invalidating wherever the raw source is
available to check against - never on Render itself, which only ever
has the committed slim copy (see `ensure_slim_template()`'s
docstring). Rebuilt and recommitted with the fix; verified directly
that all 25 sheets now have Grand Total at row 3 and their
disclaimer-area merge(s) at row 4, nothing stray below. A test
regression-checks the committed file's stamp against current code
directly, so a future edit to the master template or another
slim_template() logic change can't go uncommitted-cache-rebuilt
unnoticed again.

**The committed slim file IS production's template - not a fallback,
not a dev convenience.** `reporting_cycle_service.regenerate_cycle_report()`
runs inside the deployed `lr-automation-api` on Render, and its call
to `ensure_slim_template()` finds `Company_Layout_Template.slim.xlsx`
already present there (git-committed) before it ever needs the raw
source - so pressing Regenerate on the live portal builds a real
report from whatever is currently committed at that path, on Render's
own disk. There is no separate "production copy" of the layout
anywhere else. Consequence: any change to the master template's
layout - a new column, a re-styled Grand Total row, anything - has no
effect on production until someone rebuilds
`Company_Layout_Template.slim.xlsx` locally (where the raw source
exists) and commits the result; editing the raw file alone, or
deploying without that rebuild, changes nothing production-facing.

**September 2026 (cycle 237, `snapshot_status='frozen'`) checked
against the real, already-sent file** - three distributed copies
found (Downloads, two in OneDrive Teams Chat Files), all three hashed
as genuinely different revisions, all three scanned read-only: zero
merges overlap a participant row in any sheet, zero hidden values in
any of the three. **But every company's actual September headcount
sat 1-2 participants under its own trigger threshold** - not by
chance; the raw template's baked-in counts were close to current
rosters at the time it was last authored. Unfixed, the very next
participant added to almost any company's roster would have hit this
for real, in a report that goes out to that company.

Full suite across both fixes: 496 -> 519 passed, 0 failed.

## PLS and Role Model split; unused technology columns dropped, 2026-10

**The bug.** PLS and Role Model shared one `Technology` row (DB) and
one report column (every company sheet) from the start, on the
assumption that only one of the two was ever scheduled in a given
month - `CANONICAL_ALIAS_PAIRS = {"PLS": ["Role Model"]}`
(`lr/db/roster_sync.py`) meant "Role Model" never got its own
`Technology` row at all, only a `TechnologyAlias` pointing at PLS's.
September 2026 had both in the same cycle: whichever file was
processed second silently overwrote every `AttendanceRecord` (and
Excel cell) the first had just written - `write_attendance()`'s
upsert writes one row per ACTIVE participant for a (technology,
cycle), not just that file's own attendees, so this wasn't limited to
people who attended both; PLS's entire cycle was lost under Role
Model's numbers, which landed second.

**The fix.** PLS and Role Model are now fully independent:

- `CANONICAL_ALIAS_PAIRS` is empty (it only ever held this one pair).
  `sync_technologies()` now also RETRACTS any `TechnologyAlias` no
  longer configured - necessary, not just tidy: `build_technology_lookup()`
  applies aliases AFTER real names, so a stale alias row would keep
  silently overriding a freshly created real "Role Model" row
  otherwise. This is also the exact migration path for production's
  existing pre-fix state (a real "PLS" row, a stale alias) - proven in
  `tests/test_roster_sync_technologies.py` by reproducing that state
  and asserting the next sync corrects it, no manual SQL.
- Every company sheet in `Company_Layout_Template.xlsx` (and its
  committed slim cache) now has its own real "PLS" column, immediately
  after "Role Model" - added via two new `CompanyReport` methods,
  `insert_technology_column()`/`remove_technology_columns()`
  (`lr/reports/company_report.py`), both merge-shift-safe: openpyxl's
  `insert_cols()`/`delete_cols()` don't adjust merged-cell ranges, the
  same gap already fixed for row insert/delete
  (see the entry above) - found again here because two real sheets
  (Broadridge Financial Services, Siemens Technology and Services)
  have a disclaimer-row merge sitting exactly where the new column
  needed to go. Confirmed against all 25 real sheets, not just those
  two.
- `TECHNOLOGY_COLUMN_ALIASES` (`config/technologies.py`) is empty too.
  Deliberately not left pointing PLS/Role Model at each other even as
  a "harmless" fallback: once both have real columns, a stale alias
  would silently misroute data into the wrong one again the moment a
  sheet is ever missed, instead of `find_technology_column()` failing
  loudly the way it's designed to.

**Second, related fix: a report no longer shows a technology column
for anything that had no file that cycle.** Previously every company
sheet always carried all 11 technology columns, most sitting at a
permanent 0 most months (realistically 1-3 technologies run in any
given cycle) - cosmetic, but the trigger for noticing the PLS/Role
Model collision in the first place. `CompanyReport.remove_technology_columns()`
deletes (not blanks) any technology column outside a given keep-set,
restoring any merge that touches a deleted column at its correct
surviving span (or as a single plain cell if only one side of it
survives - e.g. exactly the disclaimer-merge case above) rather than
just shifting a span uniformly, since a merge's own anchor cell can
itself be in a column being removed. Wired into both places a report
is produced: `main.py`'s `run_batch()` (keyed on the union of
technologies actually processed that run, applied once per output
file after the whole batch finishes - never mid-batch, which would
delete a column a later file in the same run still needs) and
`regenerate_cycle()` (DB-driven: whichever technologies have an
`AttendanceRecord` for that cycle, applied to every sheet, not just
ones with data, so a company with zero attendance that cycle loses
the same columns everyone else does).

**September 2026's actual data is not yet repaired** - this is a code
and template fix only. Both original files
(`data/Sample/September/Professional Life Skill September.csv`,
`...Role Model September.csv`) are intact, so once this lands on
`main` the plan is to simply reprocess both through the normal
pipeline (upserts correctly into the now-separate `technology_id`s;
`get_or_create_reporting_cycle()` finds the existing cycle rather than
duplicating it) - not a hand-written SQL repair.

Full suite: 622 -> 641 passed, 0 failed.

**Update, 2026-10-09: September repaired in production.** Two things
the plan above missed:

- Deploying does not retract the stale alias. Nothing runs
  `sync_technologies()` automatically - not `run_batch()`, not the
  API's startup. It took an explicit `python -m lr.db.roster_sync`
  against production first; reprocessing without it would have sent
  "Role Model" straight back into PLS's row.
- `run_batch()` trims to the technologies in *that run*. Reprocessing
  only the PLS and Role Model files dropped the other five columns
  (AI, Cloud Computing, Cyber Security, IOT, LMS) from September's
  report although their records were untouched. After a partial
  reprocess, run Regenerate (`regenerate_cycle_report()`), which trims
  to what the database actually holds for the cycle.

Result: PLS and Role Model each 686 records (10,122 and 7,103
minutes), each traced to one source file; all seven columns restored
by Regenerate.

## Total Cohort Hours column, 2026-10

Every company sheet gets a "Total Cohort Hours" column after "Total
hours": a participant's hours across every earlier month of the same
cohort and phase, plus this month. Each row is written as
`=<earlier hours>+<this row's Total hours>`, so the earlier months
are a fixed number from the database and this month stays live.

- **Earlier months come from `AttendanceRecord`, not old report
  files**, and are added the way the reports showed them: each
  month's minutes summed and rounded first (Excel's half-up `ROUND`,
  not Python's half-to-even), then the monthly hours added - so the
  total agrees with adding the old reports up by hand. "Ignored" and
  "Review" count as zero (the sheet's `SUM` skips them). A live record
  gets its technology's cap; a backfilled one (`raw_minutes_is_exact`
  False) is used as stored, because it already holds what its report
  showed under the cap of the time.
- **"Earlier" is relative to the cycle being built**, not today:
  regenerating August later still totals June-August.
- **Same cohort and phase only.** A Phase 3 report won't include
  Phase 2 months.
- **Participants are matched by `participant_id`.** ID corrections are
  forward-only, so hours recorded under a since-replaced record don't
  carry over. Rows that match no participant record get this month's
  hours only and are listed in a warning.
- **Structural, never a technology column**: listed in
  `_STRUCTURAL_HEADERS`, so it is never trimmed or summed into Total
  Minutes. But trimming shifts it left and openpyxl never rewrites
  formula references, so it is rewritten after every trim -
  `apply_cohort_hours()` (`lr/exporters/cohort_hours.py`) runs at the
  end of `generate_from_snapshot()`, `regenerate_cycle()`, and
  `run_batch()`'s trim step.
- **Not backfilled.** The already-delivered June/July/August reports
  were left as they were; the column appears from September onward
  and on any Regenerate.
- **Known gap:** the earlier-hours number is fixed when a report is
  built. If an earlier month's attendance changes afterwards (e.g. a
  reconciliation approval on July), later months' reports show the
  old number until they are regenerated.

## Attendance reconciliation against the team's files, 2026-10

The team had hand-edited all 25 companies' June-September reports. A
cell-by-cell comparison against the raw Zoom/LMS files found the
system and the team each wrong in different places. Applied to
production on 2026-10-16: 56 identity matches, 229 corrected cells,
September regenerated (identical, cell for cell, to the rehearsal).

**Counting rules (decided by Krishna).**

- A person's rows are added - leaving and rejoining is real time,
  and so is a partial overlap.
- The exception is the same connection reported twice (two devices):
  join *and* leave within 60 seconds of each other *and* the two rows
  running at the same time. Back-to-back reconnects (14:41-14:42 then
  14:42-14:43) are added. `DuplicateHandler.drop_same_connection_copies()`.
- Minutes under a matched alias are *added* to the person's own
  minutes. `AttendanceUpdater` used to replace them, so someone who
  joined as herself for 85 minutes and whose Bosch ID registered with 0
  came out as 0.
- A Zoom registrant who never joined (0 minutes) is recorded as
  Ignored, "Registered but did not join". It never goes to review and
  never turns a candidate's cell into "Review".
- A suggestion rejected in the review queue stays rejected when its
  file is reprocessed (`write_path.rejected_review_emails()`).
- Bosch ID-style emails (`iff3kor@bosch.com`) go to review instead of
  being ignored.

**Bosch IDs: check the registration register, not names.**
`data/master/WWRT - Cohort 6 - 27th May.xlsx` maps each Bosch ID login
(column B) to the programme email (column I). It confirmed all 31 ID
matches and named the owner of 16 more. It also showed that two
first-name suggestions were wrong people: `bfs1cob` is Sundarrajan
Abirami, not Murugesan; `eqg2kor` is Aishwarya S Hegde, not Saraswat.

**Tools.** Both read a reviewed spreadsheet, validate every row before
writing any (all or nothing), dry-run unless `--apply`, and are safe to
rerun.

- `python -m lr.db.identity_matches FILE --by NAME [--apply]` saves
  approved matches as `ReconciliationMapping` rows and closes their
  pending review rows. It doesn't touch attendance.
- `python -m lr.db.attendance_corrections FILE --by NAME [--apply]`
  sets a cell's minutes, never above the cap, and logs the old value,
  the new value, the reason and who made it in `attendance_corrections`
  (migration `a3c9e1f7b2d4`). `write_attendance()` won't overwrite a
  corrected cell when its file is reprocessed. It warns instead.

**How it was done, and what to repeat next time.**

- Rehearse on a Neon branch reset from production. The first rehearsal
  caught the alias-replacement bug *in the corrections list itself*:
  applied directly, 213 "corrections" would have lowered some correct
  production values.
- Before the split, June and August Role Model data are stored under
  the PLS row. A comparison must map one onto the other, or it misses
  those cells.
- Migrate production *before* pushing `main` (DEPLOYMENT.md
  checklist). The schema guard returns 503 everywhere until they agree.
- Long runs against Neon fail if the laptop sleeps ("server closed the
  connection unexpectedly"). Each failed file rolls back cleanly, so
  rerun only the files that failed, in a folder of their own, then
  Regenerate.

**Rejecting clears the "Review" it caused** (fixed 2026-10-16).
Rejecting a suggestion in the app sets the suggested participant's
"Review" placeholder to 0 / Absent, in the database and the report,
unless another pending attendee still suggests the same person for
that session. Real minutes are never touched. Resetting the rejection
puts the placeholder back, unless the cell has since been set with the
corrections tool. `reconciliation_service._swap_review_placeholder()`.
