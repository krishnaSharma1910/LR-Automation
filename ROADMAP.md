# Roadmap

Living document for the next phase of this project. See
[ARCHITECTURE.md](ARCHITECTURE.md) for what exists today. This captures a
planning discussion (2026-09) so it isn't lost. Two-tier roles (Super
Admin/Admin) have since been built — marked below — everything else here
is still just a plan.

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

## The scheduler: Dataverse + Power Automate, kept out of the UI

A separate scheduler is being built in Power Apps/Power Automate
(Microsoft-native — Teams/Outlook/Graph integration is already solved well
there, no reason to hand-roll it in Python).

**Where data lives, deliberately split by concern:**
- **Dataverse** — scheduling data: which session, when, who's assigned.
- **Postgres** (this system) — ground truth of who actually attended, and
  the roster/company data it already owns.

**The one thing that has to be gotten right**: a single shared identity
between the two systems. This app already treats `email` as the canonical,
unique identity for a person (`Participant.email` has a hard uniqueness
constraint today) — Dataverse should key off that same email, not invent
its own separate person-ID that can drift. Postgres should stay the
authoritative source for a person's *core identity* (name/email/company);
Dataverse should treat that as read-only/synced-in, never separately edited.
Two independent sources of truth for "who is this person" is exactly the
"two spreadsheets that disagree" problem this whole project already exists
to escape — just wearing a database instead of Excel.

**Integration pattern — decided**: Power Automate is called from the
backend as an automation engine (an HTTP-triggered flow FastAPI calls to
actually create the Teams meeting / send the calendar invite), never
embedded as a separate UI inside the React frontend. Iframing a Power Apps
canvas app into the app was considered and rejected — different auth
session, different visual language no matter how it's themed, no real
control over its UX, and it directly undercuts the goal of one consistent,
polished experience for non-technical end users. One frontend, fully
controlled, with Power Automate as invisible plumbing behind the API.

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

1. When a session gets scheduled in Dataverse, does that need to
   automatically create the corresponding `ReportingCycle` in Postgres (so
   attendance reconciliation has somewhere to land), or does that stay a
   separate manual step? Needs an answer before the two systems can be
   wired together end to end.
2. Exact shape of "Super Admin can change the architecture" — assumed to
   mean a configuration surface (add a company, promote an admin), not
   literal infrastructure/deployment control. Worth confirming before
   building a permissions model around it.

## Suggested sequencing

Don't build the whole thing at once. Prove the smallest end-to-end slice
first: one cohort, a participant with a real self-service login, a session
scheduled by an admin, a join link that actually works, and attendance
captured automatically the way Zoom's already is today (Teams exports a
very similar attendance CSV — extending the existing reconciliation
pipeline to understand it is a small, well-scoped addition, not new
architecture). Get that loop working end to end before layering on
recordings, the full Dataverse sync, or scaling to hundreds of participants.
