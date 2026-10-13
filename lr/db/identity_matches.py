"""
=========================================================
Learning Report Automation

Module:
    identity_matches.py

Purpose:
    Saves a reviewed list of identity matches - "this Zoom/LMS
    email is this roster participant" - as ReconciliationMapping
    rows, so every future file resolves them automatically, and
    closes any matching review-queue rows as approved.

    Attendance is deliberately not touched here: past cycles are
    corrected through lr/db/attendance_corrections.py, where every
    change is logged with the value it replaced.

    All or nothing, like attendance_corrections: every row is
    checked first and nothing is written if any row fails.

Usage:
    python -m lr.db.identity_matches FILE --by "Name"            (dry run)
    python -m lr.db.identity_matches FILE --by "Name" --apply

    FILE is the identity review workbook; only rows whose "Your
    decision" is Approve are used.

Author:
    Krishna Sharma
=========================================================
"""

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from lr.core.logger import Logger
from lr.db.models import Participant, ReconciliationMapping, UnmatchedAttendee
from lr.reports.company_report import normalize_text


@dataclass(frozen=True)
class IdentityMatch:
    source_email: str
    participant_email: str
    reason: str


class IdentityMatchError(ValueError):
    pass


def load_identity_matches(path) -> list[IdentityMatch]:

    worksheet = load_workbook(path, read_only=True, data_only=True).worksheets[0]
    rows = [list(r) for r in worksheet.iter_rows(values_only=True)]

    if not rows:
        return []

    headers = [normalize_text(h) if h is not None else "" for h in rows[0]]
    needed = ["your decision", "joined as (email / id)", "participant's registered email"]
    missing = [h for h in needed if h not in headers]

    if missing:
        raise IdentityMatchError(f"{Path(path).name} is missing column(s): {', '.join(missing)}")

    decision = headers.index("your decision")
    source = headers.index("joined as (email / id)")
    target = headers.index("participant's registered email")
    note = headers.index("decision note") if "decision note" in headers else None

    matches = []

    for row in rows[1:]:
        if normalize_text(row[decision]) != "approve":
            continue
        matches.append(IdentityMatch(
            source_email=str(row[source]).strip().lower(),
            participant_email=str(row[target]).strip().lower(),
            reason=str(row[note]).strip() if note is not None and row[note] else "Identity review",
        ))

    return matches


def apply_identity_matches(
    session: Session,
    matches: list[IdentityMatch],
    approved_by: str,
    dry_run: bool = True,
) -> list[dict]:
    """
    Returns one result per match: "created" or "unchanged" (already
    saved for the same participant), plus how many pending review
    rows it closed.
    """

    if not approved_by.strip():
        raise IdentityMatchError("approved_by is required")

    participants = {
        p.email.strip().lower(): p
        for p in session.execute(select(Participant)).scalars()
        if p.email
    }
    mappings = {
        m.source_email: m
        for m in session.execute(select(ReconciliationMapping)).scalars()
    }

    errors, resolved, seen = [], [], set()

    for match in matches:

        participant = participants.get(match.participant_email)

        if participant is None:
            errors.append(f"{match.source_email}: no participant with email {match.participant_email}")
            continue
        if match.source_email in participants:
            errors.append(
                f"{match.source_email} is itself a registered participant's email - "
                f"it can't also mean {participant.name}"
            )
            continue
        if match.source_email in seen:
            errors.append(f"{match.source_email}: listed more than once")
            continue
        seen.add(match.source_email)

        existing = mappings.get(match.source_email)

        if existing is not None and existing.registered_participant_id != participant.id:
            errors.append(
                f"{match.source_email} is already matched to a different participant "
                f"(id {existing.registered_participant_id})"
            )
            continue

        resolved.append((match, participant, existing))

    if errors:
        raise IdentityMatchError(
            f"{len(errors)} problem(s), nothing was changed:\n  " + "\n  ".join(errors)
        )

    now = datetime.now(timezone.utc)
    results = []

    try:

        for match, participant, existing in resolved:

            if existing is None:
                session.add(ReconciliationMapping(
                    source_email=match.source_email,
                    registered_participant_id=participant.id,
                    reason=match.reason[:255],
                    approved_by=approved_by.strip(),
                    approved_at=now,
                    active=True,
                ))
                outcome = "created"
            else:
                if not existing.active:
                    existing.active = True
                outcome = "unchanged"

            pending = session.execute(
                select(UnmatchedAttendee).where(
                    UnmatchedAttendee.raw_email == match.source_email,
                    UnmatchedAttendee.review_status == "pending",
                )
            ).scalars().all()

            for row in pending:
                row.review_status = "approved"
                row.resolved_participant_id = participant.id
                row.resolved_at = now

            results.append({
                "source_email": match.source_email,
                "participant": participant.name,
                "participant_email": participant.email,
                "outcome": outcome,
                "queue_rows_closed": len(pending),
            })

        if dry_run:
            session.rollback()
        else:
            session.commit()

    except BaseException:
        session.rollback()
        raise

    return results


def main(argv=None) -> int:

    parser = argparse.ArgumentParser(description="Save approved identity matches.")
    parser.add_argument("file")
    parser.add_argument("--by", required=True, help="who approved these matches")
    parser.add_argument("--apply", action="store_true", help="write them (default: dry run)")
    args = parser.parse_args(argv)

    from lr.db.session import get_session

    session = get_session()

    try:
        results = apply_identity_matches(
            session, load_identity_matches(args.file),
            approved_by=args.by, dry_run=not args.apply,
        )
    except IdentityMatchError as exc:
        Logger.error(str(exc))
        return 1
    finally:
        session.close()

    for r in results:
        print(f"{r['outcome']:9} {r['source_email']:40} -> {r['participant']} <{r['participant_email']}>"
              f"{'  (closed ' + str(r['queue_rows_closed']) + ' review row(s))' if r['queue_rows_closed'] else ''}")

    created = sum(1 for r in results if r["outcome"] == "created")
    verb = "Saved" if args.apply else "DRY RUN - would save"
    Logger.success(f"{verb}: {created} new match(es), {len(results) - created} already saved")

    if not args.apply:
        Logger.info("Nothing was written. Re-run with --apply to save these.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
