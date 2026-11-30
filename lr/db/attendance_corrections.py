"""
=========================================================
Learning Report Automation

Module:
    attendance_corrections.py

Purpose:
    Applies a reviewed list of hand corrections to
    AttendanceRecord - a Review cell resolved, minutes moved from
    the wrong participant to the right one - and logs each change
    to AttendanceCorrection (old value, new value, who, why).

    All or nothing: every row is checked first (cycle, participant
    and technology must exist; minutes must be whole, non-negative
    and never above the technology's cap) and nothing is written
    if any row fails. Re-applying the same file changes nothing.

Usage:
    python -m lr.db.attendance_corrections FILE --by "Name"            (dry run)
    python -m lr.db.attendance_corrections FILE --by "Name" --apply

    FILE is .xlsx or .csv with columns Cohort, Phase, Month, Year,
    Email, Subject, Minutes to apply, Reason, and optionally
    "Apply?" (only rows marked Yes are used).

    In a month where a subject ran more than once, Subject names the
    session as its report column does - "Cyber Security 1",
    "Cyber Security 2" (date order); plain "Cyber Security" is then
    refused as ambiguous.

Author:
    Krishna Sharma
=========================================================
"""

import argparse
import csv
from dataclasses import dataclass
from pathlib import Path

from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from lr.core.logger import Logger
from lr.db.models import (
    AttendanceCorrection,
    AttendanceRecord,
    Participant,
    ReportingCycle,
    Technology,
)
from lr.reports.company_report import base_technology_header, normalize_text
from lr.reports.session_columns import session_dates


@dataclass(frozen=True)
class Correction:
    cohort: str
    phase: str
    month: str
    year: str
    email: str
    technology: str
    minutes: int
    reason: str


class CorrectionError(ValueError):
    pass


_COLUMNS = {
    "cohort": "cohort",
    "phase": "phase",
    "month": "month",
    "year": "year",
    "email": "email",
    "subject": "technology",
    "minutes to apply": "minutes",
    "reason": "reason",
}


def _whole_number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    try:
        return int(str(value).strip())
    except ValueError:
        return None


def load_corrections(path) -> list[Correction]:

    path = Path(path)

    if path.suffix.lower() == ".csv":
        with open(path, newline="", encoding="utf-8-sig") as handle:
            rows = list(csv.reader(handle))
    else:
        worksheet = load_workbook(path, read_only=True, data_only=True).worksheets[0]
        rows = [list(row) for row in worksheet.iter_rows(values_only=True)]

    if not rows:
        return []

    headers = [normalize_text(h) if h is not None else "" for h in rows[0]]
    missing = [name for name in _COLUMNS if name not in headers]

    if missing:
        raise CorrectionError(f"{path.name} is missing column(s): {', '.join(missing)}")

    apply_index = headers.index("apply?") if "apply?" in headers else None

    corrections = []

    for line, row in enumerate(rows[1:], start=2):

        if all(value in (None, "") for value in row):
            continue

        if apply_index is not None and normalize_text(row[apply_index]) != "yes":
            continue

        fields = {
            field: row[headers.index(column)] for column, field in _COLUMNS.items()
        }

        minutes = _whole_number(fields["minutes"])

        if minutes is None or minutes < 0:
            raise CorrectionError(
                f"row {line}: 'Minutes to apply' must be a whole number >= 0, "
                f"got {fields['minutes']!r}"
            )

        corrections.append(Correction(
            cohort=str(fields["cohort"]).strip(),
            phase=str(fields["phase"]).strip(),
            month=str(fields["month"]).strip(),
            year=str(fields["year"]).strip(),
            email=str(fields["email"]).strip().lower(),
            technology=str(fields["technology"]).strip(),
            minutes=minutes,
            reason=str(fields["reason"] or "").strip(),
        ))

    return corrections


def _resolve(session: Session, corrections: list[Correction]) -> list[tuple]:
    """
    Looks up every row's cycle, participant and technology, and
    checks it against the cap. Raises CorrectionError listing every
    bad row, so nothing is written unless all of them are valid.
    """

    cycles = {
        (normalize_text(c.cohort), normalize_text(c.phase),
         normalize_text(c.month), normalize_text(c.year)): c
        for c in session.execute(select(ReportingCycle)).scalars()
    }

    participants: dict[str, list[Participant]] = {}
    for participant in session.execute(select(Participant)).scalars():
        if participant.email:
            participants.setdefault(participant.email.strip().lower(), []).append(participant)

    technologies = {
        normalize_text(t.name): t
        for t in session.execute(select(Technology)).scalars()
    }

    errors, resolved, seen = [], [], set()

    for number, correction in enumerate(corrections, start=1):

        label = (
            f"#{number} {correction.email} / {correction.technology} / "
            f"{correction.month} {correction.year}"
        )

        cycle = cycles.get((
            normalize_text(correction.cohort), normalize_text(correction.phase),
            normalize_text(correction.month), normalize_text(correction.year),
        ))
        matches = participants.get(correction.email, [])
        technology = technologies.get(normalize_text(correction.technology))
        session_number = None

        if technology is None:
            base = base_technology_header(correction.technology)
            technology = technologies.get(normalize_text(base))
            if technology is not None:
                session_number = int(correction.technology.strip()[len(base):])

        if cycle is None:
            errors.append(
                f"{label}: no reporting cycle Cohort {correction.cohort} "
                f"Phase {correction.phase} {correction.month} {correction.year}"
            )
        if not matches:
            errors.append(f"{label}: no participant with this email")
        elif len(matches) > 1:
            errors.append(f"{label}: more than one participant has this email")
        if technology is None:
            errors.append(f"{label}: unknown subject '{correction.technology}'")
        elif (
            technology.max_minutes is not None
            and correction.minutes > technology.max_minutes
        ):
            errors.append(
                f"{label}: {correction.minutes} minutes is above the "
                f"{technology.name} cap of {technology.max_minutes}"
            )
        if not correction.reason:
            errors.append(f"{label}: a reason is required")

        if cycle is None or len(matches) != 1 or technology is None:
            continue

        dates = session_dates(session, cycle.id, technology.id)
        session_date = dates[0] if dates else None

        if session_number is None and len(dates) > 1:
            errors.append(
                f"{label}: {technology.name} ran {len(dates)} times that month - "
                f"say which session, e.g. '{technology.name} 1'"
            )
            continue

        if session_number is not None:
            if not 1 <= session_number <= max(len(dates), 1):
                errors.append(
                    f"{label}: {technology.name} has no session {session_number} "
                    f"that month"
                )
                continue
            if dates:
                session_date = dates[session_number - 1]

        key = (cycle.id, matches[0].id, technology.id, session_date)

        if key in seen:
            errors.append(f"{label}: listed more than once")

        seen.add(key)
        resolved.append((correction, cycle, matches[0], technology, session_date))

    if errors:
        raise CorrectionError(
            f"{len(errors)} problem(s), nothing was changed:\n  " + "\n  ".join(errors)
        )

    return resolved


def apply_corrections(
    session: Session,
    corrections: list[Correction],
    corrected_by: str,
    source: str | None = None,
    dry_run: bool = True,
) -> list[dict]:
    """
    Returns one result per correction: "changed", "created" (no
    record existed yet) or "unchanged" (already holds this value).
    With dry_run, nothing is committed.
    """

    if not corrected_by.strip():
        raise CorrectionError("corrected_by is required")

    resolved = _resolve(session, corrections)

    results = []

    try:

        for correction, cycle, participant, technology, session_date in resolved:

            new_status = "Present" if correction.minutes > 0 else "Absent"

            record = session.execute(
                select(AttendanceRecord).where(
                    AttendanceRecord.participant_id == participant.id,
                    AttendanceRecord.technology_id == technology.id,
                    AttendanceRecord.reporting_cycle_id == cycle.id,
                    AttendanceRecord.session_date.is_not_distinct_from(session_date),
                )
            ).scalar_one_or_none()

            result = {
                "email": correction.email,
                "technology": technology.name,
                "month": f"{cycle.month} {cycle.year}",
                "old_minutes": record.raw_minutes if record else None,
                "old_status": record.status if record else None,
                "new_minutes": correction.minutes,
                "new_status": new_status,
            }

            if (
                record is not None
                and record.raw_minutes == correction.minutes
                and record.status == new_status
            ):
                results.append({**result, "outcome": "unchanged"})
                continue

            if record is None:
                record = AttendanceRecord(
                    participant_id=participant.id,
                    technology_id=technology.id,
                    reporting_cycle_id=cycle.id,
                    session_date=session_date,
                    raw_minutes=0,
                    raw_minutes_is_exact=True,
                    status="Absent",
                )
                session.add(record)
                session.flush()
                outcome = "created"
            else:
                outcome = "changed"

            session.add(AttendanceCorrection(
                attendance_record_id=record.id,
                participant_id=participant.id,
                technology_id=technology.id,
                reporting_cycle_id=cycle.id,
                old_raw_minutes=result["old_minutes"],
                old_status=result["old_status"],
                new_raw_minutes=correction.minutes,
                new_status=new_status,
                reason=correction.reason,
                corrected_by=corrected_by.strip(),
                source=source,
            ))

            # Within the cap (checked above), so the stored value is what
            # the report shows whether or not the record was backfilled.
            record.raw_minutes = correction.minutes
            record.status = new_status

            results.append({**result, "outcome": outcome})

        if dry_run:
            session.rollback()
        else:
            session.commit()

    except BaseException:
        session.rollback()
        raise

    return results


def main(argv=None) -> int:

    parser = argparse.ArgumentParser(description="Apply hand corrections to attendance.")
    parser.add_argument("file")
    parser.add_argument("--by", required=True, help="who is making these corrections")
    parser.add_argument("--apply", action="store_true", help="write them (default: dry run)")
    args = parser.parse_args(argv)

    from lr.db.session import get_session

    session = get_session()

    try:
        corrections = load_corrections(args.file)
        results = apply_corrections(
            session, corrections, corrected_by=args.by,
            source=Path(args.file).name, dry_run=not args.apply,
        )
    except CorrectionError as exc:
        Logger.error(str(exc))
        return 1
    finally:
        session.close()

    for r in results:
        if r["outcome"] != "unchanged":
            print(
                f"{r['outcome']:9} {r['month']:15} {r['technology']:16} {r['email']:45} "
                f"{r['old_minutes']!s:>6} {r['old_status']!s:8} -> {r['new_minutes']:>5} {r['new_status']}"
            )

    counts = {o: sum(1 for r in results if r["outcome"] == o) for o in ("changed", "created", "unchanged")}
    verb = "Applied" if args.apply else "DRY RUN - would apply"
    Logger.success(
        f"{verb}: {counts['changed']} changed, {counts['created']} created, "
        f"{counts['unchanged']} already correct"
    )

    if not args.apply:
        Logger.info("Nothing was written. Re-run with --apply to write these.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
