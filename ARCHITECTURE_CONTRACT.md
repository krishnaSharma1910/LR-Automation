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

**Current as of 2026-09-14:** v1 baseline, v1→v2 changelog, v2→v3
changelog.

> **Referenced but not yet in this repository.** The v3 changelog and its
> decisions refer to documents that have not been supplied to the portal
> stream: **D1** (the group model behind E14-E17), **D9** (test-data
> safety measures), the **§5 staging-branch path** named in clause 22,
> and Stream B's question list, including **Q10**. Per clause 21, work
> that depends on them is blocked rather than inferred until they are
> added here.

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
