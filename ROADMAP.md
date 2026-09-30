# Roadmap

Living document for the next phase of this project. See
[ARCHITECTURE.md](ARCHITECTURE.md) for what exists today. This captures a
planning discussion (2026-09) so it isn't lost. Two-tier roles (Super
Admin/Admin) have since been built — marked below — everything else here
is still just a plan.

## Go-live gates

Not urgent while Krishna is the only person with access to the portal,
Render, Neon, and this repo. Both items below must be done before that
stops being true - giving anyone else access changes what "accepted
risk" means for each.

1. **Rotate `neondb_owner`'s password.** Exposed in this project's own
   session transcripts twice (2026-09-16, 2026-09-29), both times via a
   Neon connection string used for validation work. See
   [CREDENTIAL_ROTATION.md](CREDENTIAL_ROTATION.md) for the incident
   record, the decision to defer, and the exact per-branch reset order
   to run when the trigger below is hit.
   - **Trigger:** before any other person is given access to the
     portal, Render, Neon, or the repo.
2. **Create a genuine least-privilege `lr_app` role**, instead of the
   app running as `neondb_owner` (Postgres's root role) in production.
   Attempted 2026-09-16 and blocked - see
   [CREDENTIAL_ROTATION.md](CREDENTIAL_ROTATION.md) for why. Worth
   revisiting: a 2026-09-29 read-only check found `neondb_owner` is now
   a member of `neon_superuser` on production, which it was not on
   2026-09-16 - the privilege that blocked the ownership-transfer step
   before may no longer be missing. Not verified end to end; a real
   retry is a separate exercise from rotating the password itself.

## The pivot

Today this is an internal reporting tool: staff process attendance files,
the system reconciles and reports. The plan is to grow it into an in-house
participant-facing LMS + scheduling platform — replacing the outsourced LMS
portal — built solo, with AI support. That's a genuinely different product
scope, not just "more features," and the sections below reflect that.

## New capabilities this requires

1. **Real roles** (see below) — the current "every logged-in user is admin"
   cannot survive real participants logging in.
2. **Self-service participant accounts** — real email+password login, same
   mechanism staff already use, but scoped to see only their own
   profile/schedule/attendance.
3. **Live session access** — a participant's profile shows their next
   session and a join link (Teams/Zoom). The calendar invite in their own
   inbox is the primary real-world delivery channel; the in-app link is
   secondary/redundant, not the only path.
4. **Recorded lecture access** — a link to wherever the platform (Teams/
   Zoom cloud recording, Stream, SharePoint) already hosts the recording.
   **Explicitly not building video hosting/streaming/transcoding in-house**
   — that's a separate product on its own and not worth the scope for a
   solo build. This app holds and displays the link; the recording lives
   wherever the meeting platform already puts it.
5. **Scheduling, admin-only** — participants never schedule anything.
   Admins/Super Admins create sessions; the system creates the actual
   Teams/Zoom meeting (not just links to one made by hand elsewhere).

## Three-tier roles

- **Super Admin** ✅ *built* — can change the system's own configuration/
  structure (companies, technologies, who else is an admin). The tier
  above Admin.
- **Admin** ✅ *built* — day-to-day operations: schedule sessions, manage
  participants, process attendance, generate reports. This is what every
  current user already does — today's single tier became this tier,
  unchanged.
- **Participant** — not yet built. Read-only view of their own world: their
  profile, their upcoming/past sessions, their attendance. No scheduling,
  no admin actions.

Super Admin and Admin shipped: `User.role`, `lr/api/auth.py`'s
`roles_for()` (a Super Admin's role set is a strict superset of an Admin's,
so every existing `require_role("admin")` route stayed open unchanged), and
a Super-Admin-only "Accounts" page for creating/deactivating logins
(`lr/api/routers/users.py`). Participant is still new ground — it needs
self-service accounts and participant-facing views that don't exist yet
(see "New capabilities" above), not just a third role string.

## The scheduler: single database, FastAPI owns Microsoft Graph

Now governed by the [Architecture Contract](ARCHITECTURE_CONTRACT.md),
agreed between this portal work stream and the Power Platform work
stream after the two had produced contradictory designs. What it settled:

- **Postgres is the only store for business data.** Scheduling lives in
  a new `scheduled_sessions` table, with per-recipient delivery in
  `session_recipients` - not in Dataverse. Two independent sources of
  truth for the same facts is exactly the "two spreadsheets that
  disagree" problem this project exists to escape.
- **Dataverse retirement is staged, not immediate.** A live Power
  Automate send engine (Campaign Send Engine) already runs against the
  WWRTScheduler tables, and was invisible to the solution export. Only
  participants and companies are genuinely duplicated, so those move
  first - the send engine reads them from this API. Campaigns,
  templates, distribution lists and campaign recipients stay until the
  Graph send path is proven, then are decommissioned on evidence. Same
  parallel-run principle as Zoom.

**Integration pattern — reversed.** This previously recorded as decided
that FastAPI would call an HTTP-triggered Power Automate flow to create
the Teams meeting and send the calendar invite. That is withdrawn:
**FastAPI calls Microsoft Graph directly** for meeting creation,
invitations and attendance retrieval (contract clause 7). A flow in that
path added a network hop, a second failure mode, and a place for
business logic to leak out of the tested backend. Power Automate is now
a thin adapter that triggers and carries only (clause 5), and its one
load-bearing job is the Microsoft Forms trigger, since Forms responses
have no supported Graph API (clause 6).

The Graph path is a **replacement, not greenfield**: it isn't complete
until it matches what the send engine already does - template merge,
IST conversion, null-guarding, per-recipient delivery logging and
partial-failure semantics.

Unchanged: a Power Apps canvas app is never embedded in the React
frontend (different auth session, different visual language, no control
over its UX). One frontend, fully controlled. See
[TEAMS_AUTOMATION_FLOW.md](TEAMS_AUTOMATION_FLOW.md) for the stage-by-stage
flow.

## Stack decision: not moving to Next.js

Discussed and settled — the React SPA + FastAPI split stays. Next.js's real
advantages (SSR, streaming, file routing, SEO) don't apply to an
internal/participant tool behind login with no public-facing pages to rank.
It would also add real operational cost: a second server process, a second
deploy target, CORS to manage — versus today's single `uvicorn` process
serving both API and static frontend from one origin. None of what's
described above (roles, participant views, Dataverse integration) needs
anything Next.js-specific; it needs role-aware routing/permissions in the
existing app and a clean API boundary to Dataverse/Power Automate. Same
frontend framework, same backend language for all business logic — the
growth is in scope and data model, not the stack.

## Open questions (not yet decided)

1. When a session gets scheduled (a new `scheduled_sessions` row), does
   that need to automatically create/attach to the corresponding
   `ReportingCycle` (so attendance reconciliation has somewhere to land),
   or does that stay a separate manual step? Simpler than the old
   Dataverse-sync version of this question now that it's one database,
   but still needs an answer before scheduling and reporting are wired
   together end to end.
2. Exact shape of "Super Admin can change the architecture" — assumed to
   mean a configuration surface (add a company, promote an admin), not
   literal infrastructure/deployment control. Worth confirming before
   building a permissions model around it.

## Future: participant codes (2027 cohort)

Decided: from the January 2027 cohort, participants get a human-readable
code (e.g. `WWRT-27-0142` — programme, year, sequence). It's a display
code alongside `participants.id`, never a replacement for it, and never
encodes the company (companies change; the roster-linking saga this
quarter is exactly what happens when an identifier quietly carries more
meaning than it should). Same rule as roster linking: never a sole
matching key — always corroborated by name or email, not trusted alone.

Not yet decided, and the real first question (the code is secondary to
this): how Forms intake establishes identity in the first place — Entra
sign-in, or a per-participant pre-filled link — rather than asking people
to type their own email, which is the root cause of everything Deep
Mentoring's roster-linking step had to work around.

## Parked findings (not forgotten, not urgent)

1. `block_requests_on_schema_drift` (`lr/api/app.py`) runs a blocking
   SQLAlchemy query and alembic-directory parse directly inside an async
   middleware on every request while drifted, serializing all concurrent
   traffic behind it instead of just the failing request — should run in
   a threadpool like every other blocking DB call in this codebase.
2. `test_error_detail_may_be_omitted_entirely` (`tests/test_send_engine.py`)
   only passes because an earlier test in the same module-scoped `world`
   fixture creates the row it updates; run alone it 201s instead of 200s —
   needs its own fixture setup, not implicit ordering.
3. `roster_sync` must never deactivate `@nasscomfoundation.org`
   participants. `sync_participants()`'s deactivation step
   (`lr/db/roster_sync.py:433-438`) marks any active participant absent
   from that month's master roster file `is_active = False`, with no
   exception — it will flip the send-engine pilot participant
   (`krishna@nasscomfoundation.org`, see
   [ARCHITECTURE_CONTRACT.md](ARCHITECTURE_CONTRACT.md)) at every monthly
   run, since that address is never in the roster file by design. Filter
   on **email domain**, not `is_spoc` — real company SPOCs are themselves
   sourced from the roster and must stay subject to normal deactivation;
   only an internal `@nasscomfoundation.org` address should be exempt.
   *Fixed 2026-09-29:* absent participants on a domain listed in
   `ROSTER_SYNC_EXEMPT_DOMAINS` (default `nasscomfoundation.org`, exact
   and case-insensitive) are no longer deactivated, and each sync reports
   them separately (`exempt_not_deactivated`). The fix does not
   reactivate anyone already deactivated.
4. Flow pre-send validation: after the guard, check the campaign has
   start/end time and every field its template needs; if not, set a
   failure status and stop before any send.
5. A reporting cycle can be `snapshot_status='frozen'` with
   `output_filename` set in the database, and still 404 on the
   portal's Download button. `generate_from_snapshot()` (the path
   that writes a report file) is only ever called from `main.py`,
   run locally wherever it's run — never from `lr/api`, which only
   reads `output_filename` back off its OWN disk
   (`lr/api/routers/reporting_cycles.py`'s `/download` route).
   Nothing in this codebase uploads a locally-generated report onto
   the server. `lr-automation-api` also has no persistent disk
   (Render free plan), so even the one path that DOES write a file
   server-side — the Regenerate route, via
   `reporting_cycle_service.regenerate_cycle_report()` — only
   produces something downloadable until the next deploy wipes it.
   September 2026 (cycle 237) hit exactly this: frozen, filename
   recorded, the actual file only ever existed on the machine that
   generated it.
6. Deep Mentoring surname check treats merged/split names as different
   words ("Theruvathveedu" vs "Theruvath Veedu", "AishwaryaPatil" vs
   "Aishwarya Pandurang Patil"), so such exact-email matches go to
   review. Fix if the review queue gets noisy: also compare names with
   spaces removed.
7. `frontend-next/src/api/schema.d.ts` had drifted from the actual API
   before PR #7 (auth-batch) regenerated it as part of that change -
   nothing catches this automatically. Regenerating it
   (`npm run types`, per `frontend-next/README.md`) needs to become a
   routine step whenever a router/schema in `lr/api` changes, not
   something that only happens to get done as a side effect of an
   unrelated PR touching the same area.

## Suggested sequencing

Don't build the whole thing at once. Prove the smallest end-to-end slice
first: one cohort, a participant with a real self-service login, a session
scheduled by an admin, a join link that actually works, and attendance
captured automatically the way Zoom's already is today (Teams exports a
very similar attendance CSV — extending the existing reconciliation
pipeline to understand it is a small, well-scoped addition, not new
architecture). Get that loop working end to end before layering on
recordings, the full Power Automate integration, or scaling to hundreds
of participants.
