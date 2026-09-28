# Send Engine: staging path and cutover

> **Status, 2026-09-15: live.** The staging branch, database, backend
> and seed below all exist and are verified - this is no longer only a
> runbook. Details:
> - Neon branch `send-engine-staging` (`br-quiet-frog-aetktgpr`),
>   database `lr_send_engine_staging`, migrated to head (`6b9f074bc0c6`
>   as of 2026-09-24). Note the database name: this branch also carries
>   an unused `neondb` copy, and migrating that one instead would leave
>   the real staging database behind - check the `alembic target:` line
>   ends in `/lr_send_engine_staging`.
> - Render service `lr-automation-send-engine-staging`
>   (`srv-dakgucgae00c73bdrsd0`) -
>   https://lr-automation-send-engine-staging.onrender.com -
>   `SEND_ENGINE_ENABLED=true`, its own `JWT_SECRET_KEY` (not
>   production's).
> - Seeded from Stream B's `staging_seed.csv` (2026-09-15): 1 synthetic
>   company ("Send Engine Scale Test" - Dataverse gave these
>   participants no real company), 5 groups matching the 5 SCALE TEST
>   Dataverse GUIDs, 18 participants, 18 memberships. Re-running the
>   seed against this database is a no-op (every row already exists).
> - Curl-verified (D9 item 3): by-external-ref returns 4/3/4/3/4 for
>   the five real GUIDs, an unknown GUID 404s, `include_spocs` omitted
>   422s, and every route 404d with `SEND_ENGINE_ENABLED` unset (toggled
>   off and back on to confirm, both against the live deployment).
> - The account is `sendengine-staging@nasscomfoundation.org`; its
>   password lives only in this session's local scratchpad, not here.
>
> Steps 1-4 below are therefore already done for this staging
> instance; keep them as the runbook for rebuilding it or building a
> second one.

How the Campaign Send Engine moves from reading Dataverse participants
to reading them from this API without emailing real people by
accident. Implements contract D9/D20 and clause 22; see
[ARCHITECTURE_CONTRACT.md](ARCHITECTURE_CONTRACT.md).

The risk this guards against isn't a failing flow. It's a flow that
works perfectly against production and sends 712 correct invitations
three weeks early.

## What the code already enforces

These hold on every deployment, whatever the flow is configured to do:

- **Every read names a group.** `GET /send-engine/groups/{group_id}/participants`
  or `GET /send-engine/groups/by-external-ref/{guid}/participants`. No
  route returns participants without a group; `tests/test_send_engine.py`
  fails if one is added (D9 item 4).
- **The routes don't exist unless switched on.** They answer 404 unless
  the deployment's environment has `SEND_ENGINE_ENABLED=true`, read on
  every request. Production does not set it until cutover is approved
  (item 6).
- **Only the `send_engine` role reaches them.** Not `service`, not
  `admin`, not `super_admin`.
- **An unknown or inactive group is a 404, never an empty list.** A
  missing `groups` row fails the run instead of silently inviting
  nobody.
- **Every read is logged with its count**:
  `send-engine: group 3 ('...', ref=...) resolved 18 recipient(s), include_spocs=true, caller=...`.
  That line is what the production dry-run (item 7) is read from.
- **The staging seed refuses any database holding real people.**

## 1. Create the staging database (items 1, 5)

**Don't branch production the ordinary way.** A Neon branch copies
all data, so it would contain the 712 real participants with real
email addresses, and a wrong group id on "staging" would resolve
them. The staging database must start empty.

1. Create a Neon branch `send-engine-staging` in project
   `tiny-butterfly-16775926`.
2. On that branch, create a new, empty database:
   `lr_send_engine_staging`.
3. Build the schema with the real migration chain, not `create_all()`:

   ```
   $env:DATABASE_URL = "<staging connection string>"
   python -m alembic upgrade head
   python -m alembic current      # must print the head revision
   ```

   Check the value in `$env:DATABASE_URL` before running this. The
   local `.env` points at localhost, and a real environment variable
   always wins over it.

## 2. Seed the same test data (items 2, 5)

Stream B supplies a seed file with the 5 test groups (Dataverse GUIDs
and Group Types) and the 18 test participants (the same Gmail
plus-addresses, companies, SPOC flags and group memberships). **Keep it
out of the repository**, because it contains real inboxes. The format is in the
docstring of `lr/db/send_engine_staging_seed.py`.

```
python -m lr.db.send_engine_staging_seed --file <seed.json> --expect-host <staging host>
python -m lr.db.send_engine_staging_seed --file <seed.json> --expect-host <staging host> --commit
```

It prints the target host and refuses when:
- the host isn't `--expect-host`
- the database holds any participant not in the file
- the file itself has errors (all of them are listed)

After `--commit` it prints each group's active and SPOC counts.

## 3. Deploy the staging backend (item 1)

A second Render web service from this repository, separate from
production, with its own environment:

| Variable | Value |
|---|---|
| `DATABASE_URL` | the staging database from step 1 |
| `JWT_SECRET_KEY` | a new secret, **not** production's, so no token works on both |
| `SEND_ENGINE_ENABLED` | `true` |

Then create its send-engine account against the staging database:

```
python -m lr.db.user_admin create --email <send-engine address>@nasscomfoundation.org --role send_engine --generate-password
```

## 4. Verify by hand before any flow run (item 3)

```
TOKEN=$(curl -s -X POST https://<staging>/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"...","password":"..."}' | jq -r .access_token)

for GUID in <the 5 test group GUIDs>; do
  curl -s -H "Authorization: Bearer $TOKEN" \
    "https://<staging>/send-engine/groups/by-external-ref/$GUID/participants?include_spocs=true" \
    | jq length
done
```

Pass: each of the five counts matches the seed summary, the distinct
emails across all five come to exactly 18, and every one is a test
address. A person in two groups appears in both. Also confirm:

- `include_spocs=false` drops exactly the SPOCs
- a made-up GUID returns 404
- the same request against the **production** URL returns 404

## 5. Point the flow at staging and run it end to end (item 1)

The swapped "Get Participants" action and the delivery-log POST both
use the **staging** base URL. They must always use the same one: a
participant id from one database means a different person in another.

Check `session_recipients` on staging afterwards: one row per
recipient, sent or failed, and a `scheduled_sessions` row carrying the
Campaign's GUID.

## 6. Cutover is a separate approval (item 6)

Nothing below happens until this step is explicitly approved.

Before approving, confirm:
- production `groups` is populated with the real Dataverse groups and
  their GUIDs, via the participant reconciliation (contract D16)
- the production `send_engine` account exists

## 7. Production dry run, no writes at all (item 7)

Not "delivery disabled" - **delivery unreachable**. Stream B runs a copy
of the flow truncated right after Get Participants: Login -> Get Groups
(Dataverse-side, unchanged) -> Get Participants
(`GET /send-engine/groups/by-external-ref/{external_ref}/participants`).
It never reaches Create Session or Log Delivery, so it cannot write a
`scheduled_sessions` or `session_recipients` row - there is no flag on
those steps to disable, because the copy doesn't include them.

This is provable from the code, not just the flow design: of the four
`send-engine` routes (`lr/api/routers/send_engine.py`), only
`POST /send-engine/sessions` and `POST /send-engine/deliveries` write
anything - `create_or_update_session()` and `record_delivery()` are the
only two functions in `send_engine_service.py` that call `db.commit()`.
Both `GET .../participants` routes call `list_recipients()`, which is a
single `SELECT` plus a log line - no `db.add()`, no commit. A truncated
flow that stops after Get Participants is a read, full stop.

1. Set `SEND_ENGINE_ENABLED=true` on production.
2. Run the truncated flow against the pilot group - group id 33,
   external_ref `9d1d06ea-04b8-f111-aaae-7ced8dbb341e` ("WWRT Pilot -
   Send Engine Dry Run"), one member.
3. Read the `send-engine: group 33 ('WWRT Pilot - Send Engine Dry Run',
   ref=9d1d06ea-...) resolved N recipient(s)` line in Render's logs. N
   must be **1** - the pilot group's only member is the send-engine test
   participant (id 1419), which `roster_sync` deactivates monthly and
   must be reactivated through the portal before this step if it has
   dropped (see `ARCHITECTURE_CONTRACT.md`, "Send-engine pilot
   participant is deactivated by every roster sync"). Any other N means
   the wrong group resolved, or the pilot participant's membership/active
   state isn't what's expected - stop and check before running the
   untruncated flow against a real Campaign.

## 8. First real production Campaign (item 8)

Its Distribution List contains exactly one Group, and that Group
contains exactly one internal participant.

## Expected state after a successful matrix run

*Task 3 of the D22/D23/D27 packet: this section is deliberately the
one place both sides read. Stream B's pass criteria and this project's
expected state are the same text, not two texts that might drift.*

The staging matrix is one Campaign per SCALE TEST group - 5 campaigns,
18 recipients total, sizes 4/3/4/3/4 matching the seed. For each
campaign the flow calls `POST /send-engine/sessions` once, then
`POST /send-engine/deliveries` once per recipient in that group.

**Invariants that hold for any successful run**, whatever the shape:

- Exactly one `scheduled_sessions` row per distinct
  `campaign_external_ref` posted - never two rows for the same
  campaign, however many times it was retried.
- `external_system = 'dataverse'`, `external_ref` = the campaign GUID
  lowercased, `lifecycle_status = 'scheduled'`,
  `timezone = 'Asia/Kolkata'`.
- **`session_type` is NULL on every row.** A non-null value here means
  something reintroduced the fetch D22 says not to add.
- `subject`, `webinar_title`, `delivery_method`, `starts_at`, `ends_at`
  are non-null on any session whose `/sessions` call is known to have
  succeeded before its deliveries were posted (the normal order). A
  session with these still null after the run means its `/sessions`
  POST never arrived - the D23 fallback stub, unfilled.
- Exactly one `session_recipients` row per `(session_id,
  participant_id)` pair - the `UNIQUE` constraint makes a duplicate
  impossible outright, so this is really "the count matches the
  recipient list, not more."
- `recipient_email` on every row equals that participant's CURRENT
  `participants.email` - never a value typed separately by the flow.
- `delivery_status` is `'sent'` for everything that actually
  delivered. A row is `'failed'` only if every attempt failed - one
  successful attempt anywhere in its history means `'sent'`, permanently
  (the "never undeliver" rule).
- `attempt_count` equals how many times that recipient was reported,
  minimum 1.
- `error_detail` is null on every `'sent'` row.

**Concrete numbers for this staging matrix, one clean pass, no
retries:**

| | Expected |
|---|---|
| `scheduled_sessions` rows | 5 |
| `session_recipients` rows | 18 |
| Rows per session | 4, 3, 4, 3, 4 (matching the seed) |
| `delivery_status` | `'sent'` on all 18 |
| `attempt_count` | 1 on all 18 |
| `session_type` | NULL on all 5 sessions |
| distinct `recipient_email` values | 18, all `krish6025270+...@gmail.com` |

**Verification query** (run against the staging database):

```sql
select ss.external_ref, ss.subject, ss.session_type,
       count(sr.id) as recipients,
       count(*) filter (where sr.delivery_status = 'sent') as sent,
       count(*) filter (where sr.delivery_status = 'failed') as failed,
       max(sr.attempt_count) as max_attempts
from scheduled_sessions ss
left join session_recipients sr on sr.session_id = ss.id
where ss.external_system = 'dataverse'
group by ss.id
order by ss.external_ref;
```

A passing run: 5 rows, `recipients` matching 4/3/4/3/4 in some order,
`sent` equal to `recipients` on every row, `failed` = 0,
`max_attempts` = 1, `session_type` null on all five.

## What a green flow run does not prove

*Added 2026-09-17 after Stream B's Run 1 found a pre-existing flow
defect: `HasFailures` is only set inside the "Attempt Send" scope, so
a failure BEFORE that - a bad Template lookup, a Login failure, a
failed participants GET - leaves the Campaign marked "Sent" with zero
participants processed, and the run itself reports Succeeded.*

The D40 409 guard (`lr/api/services/send_engine_service.py`'s
`EmptyRecipientListError`) does not catch this. It's correctly placed
to catch an empty *recipient list* - but it sits one layer past where
this failure happens: if the flow never reaches the participants GET
at all, there is no request for the guard to answer, empty or
otherwise. A green flow run is evidence the flow reported success, not
evidence anything was actually sent - the two came apart in exactly
this run.

**The signature of this failure on this side**: a `scheduled_sessions`
row with zero `session_recipients` rows. `POST /send-engine/sessions`
succeeded (or the D23 fallback stub exists) but no delivery for it was
ever logged - the mirror image of the "5 rows, 18 recipients" table
above, invisible to the flow side because nothing there ever calls
back to report the gap.

**Reconciliation check - specified here, not built yet**: after a
campaign run, for each `scheduled_sessions` row posted this run,
`count(session_recipients WHERE session_id = ...)` should equal that
Dataverse group's actual membership count (the same number
`GET /send-engine/groups/.../participants` would resolve to, via
`send_engine_service.list_recipients()`). A mismatch - and especially
a session with a real `/sessions` row but **zero** recipients - is
this failure's signature, checkable entirely from data already
written, with no new column or flow change needed. Not built this
round: specifying it here so a future round can build it against a
firm shape rather than re-deriving one, same as attendance retrieval
was specified before it was built (see ARCHITECTURE_CONTRACT.md's
Graph-direct entries).

## Operator notes: real sends

**A campaign stuck on Sending means a run crashed partway.** Do NOT set
it back to Pending, because that re-sends to everyone. Check
`session_recipients` to see who was sent, and ask before retrying. (The
guard described in `ARCHITECTURE_CONTRACT.md`, "Send-engine duplicate-run
guard", is what makes Sending mean this.)

**"Campaign Send Engine - PROD DRY RUN"** is the intentionally truncated
dry-run copy (section 7) and must never be used for real sends. The
production flow is to be created as a fresh copy of the guarded original
flow, pointed at the production API.

**Pre-send checklist for real campaigns:**
- Every field the template uses, including the registration link, is
  filled.
- The flow is the guarded version (trigger concurrency 1, trigger
  condition status = Pending, re-read and terminate unless still
  Pending, then status Sending before any send).
- Participant 1419 is active.
- Send one test to yourself first.

## Rolling back

Unset `SEND_ENGINE_ENABLED` on production (or set it to anything but
`true`). The routes return 404 on the very next request, with no
deploy needed.
