"""
=========================================================
Learning Report Automation

Module:
    session_service.py

Purpose:
    The Sessions page: Teams sessions (scheduled_sessions rows that
    aren't Deep Mentoring), which monthly report each one's attendance
    goes into, its meeting format and trainers - and the trainers
    themselves. Fetching and adding attendance are
    graph_attendance_service and teams_attendance_service.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lr.api.services import teams_attendance_service
from lr.api.services.graph_attendance_service import SessionNotFoundError
from lr.core.option_sets import MEETING_FORMATS
from lr.db.models import GraphAttendanceRaw, ScheduledSession, Technology, Trainer
from lr.db.write_path import build_technology_lookup
from lr.metadata.metadata_parser import MetadataParser
from lr.reports.company_report import normalize_text


class InvalidSessionChangeError(Exception):
    pass


class TrainerNotFoundError(Exception):
    pass


class DuplicateTrainerError(Exception):
    pass


EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _suggestion(subject: str | None, lookup: dict) -> dict | None:
    """Technology, cohort and phase from a subject written like a
    Zoom Topic - shown as a pre-fill, never saved on its own."""

    parsed = MetadataParser.parse_topic(subject or "")
    technology = lookup.get(normalize_text(parsed["technology"]))

    if technology is None and not parsed["cohort"] and not parsed["phase"]:
        return None

    return {
        "technology_id": technology.id if technology else None,
        "cohort": parsed["cohort"] or None,
        "phase": parsed["phase"] or None,
    }


def _session_dicts(db: Session, rows: list[ScheduledSession]) -> list[dict]:

    ids = [row.id for row in rows]
    lookup = build_technology_lookup(db)
    names = dict(db.execute(select(Technology.id, Technology.name)).all())

    fetches = {
        session_id: (reports, fetched_at)
        for session_id, reports, fetched_at in db.execute(
            select(
                GraphAttendanceRaw.scheduled_session_id,
                func.count(func.distinct(GraphAttendanceRaw.graph_report_id)),
                func.max(GraphAttendanceRaw.fetched_at),
            )
            .where(GraphAttendanceRaw.scheduled_session_id.in_(ids))
            .group_by(GraphAttendanceRaw.scheduled_session_id)
        )
    } if ids else {}

    added = teams_attendance_service.last_applied(db, ids)

    items = []

    for row in rows:

        month = year = None
        if row.starts_at is not None:
            month, year, _ = teams_attendance_service.session_period(row)

        reports, fetched_at = fetches.get(row.id, (0, None))

        items.append({
            "id": row.id,
            "subject": row.subject,
            "webinar_title": row.webinar_title,
            "starts_at": row.starts_at,
            "ends_at": row.ends_at,
            "lifecycle_status": row.lifecycle_status,
            "technology_id": row.technology_id,
            "technology_name": names.get(row.technology_id),
            "cohort": row.cohort,
            "phase": row.phase,
            "report_month": month,
            "report_year": year,
            "meeting_format": row.meeting_format,
            "trainers": [_trainer_dict(trainer) for trainer in row.trainers],
            "has_meeting": bool(row.graph_event_id),
            "has_online_meeting_id": bool(row.graph_online_meeting_id),
            "attendance_reports": reports,
            "attendance_fetched_at": fetched_at,
            "attendance_added_at": added.get(row.id),
            "suggestion": (
                None if row.technology_id and row.cohort and row.phase
                else _suggestion(row.subject or row.webinar_title, lookup)
            ),
        })

    return items


def list_sessions(db: Session, page: int, page_size: int) -> tuple[list[dict], int]:
    """Newest first; sessions with no start time last. Deep Mentoring
    sessions are left out - they have their own pages."""

    query = select(ScheduledSession).where(ScheduledSession.group_id.is_(None))

    total = db.execute(select(func.count()).select_from(query.subquery())).scalar_one()

    rows = db.execute(
        query.order_by(
            ScheduledSession.starts_at.is_(None),
            ScheduledSession.starts_at.desc(),
            ScheduledSession.id.desc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).scalars().all()

    return _session_dicts(db, rows), total


def get_session_dict(db: Session, session_id: int) -> dict:

    row = db.get(ScheduledSession, session_id)

    if row is None:
        raise SessionNotFoundError(f"No session with id {session_id}")

    return _session_dicts(db, [row])[0]


def _number(value, label: str) -> str | None:

    if value is None:
        return None

    value = str(value).strip()

    if not value:
        return None

    if not value.isdigit():
        raise InvalidSessionChangeError(
            f"{label} must be a number, like 6 - not '{value}'."
        )

    return str(int(value))


def update_session(db: Session, session_id: int, changes: dict) -> dict:
    """Applies only the fields present in changes (technology_id,
    cohort, phase, meeting_format, trainer_ids)."""

    row = db.get(ScheduledSession, session_id)

    if row is None:
        raise SessionNotFoundError(f"No session with id {session_id}")

    if row.group_id is not None:
        raise InvalidSessionChangeError(
            "Deep Mentoring sessions are managed on the Deep Mentoring pages."
        )

    if "technology_id" in changes:
        technology_id = changes["technology_id"]
        if technology_id is not None and db.get(Technology, technology_id) is None:
            raise InvalidSessionChangeError(f"No technology with id {technology_id}.")
        row.technology_id = technology_id

    if "cohort" in changes:
        row.cohort = _number(changes["cohort"], "Cohort")

    if "phase" in changes:
        row.phase = _number(changes["phase"], "Phase")

    if "meeting_format" in changes:
        meeting_format = changes["meeting_format"]
        if meeting_format is not None and meeting_format not in MEETING_FORMATS:
            raise InvalidSessionChangeError(
                f"Meeting format must be one of {', '.join(sorted(MEETING_FORMATS))}."
            )
        row.meeting_format = meeting_format

    if "trainer_ids" in changes:
        trainer_ids = list(dict.fromkeys(changes["trainer_ids"] or []))
        trainers = (
            db.execute(select(Trainer).where(Trainer.id.in_(trainer_ids))).scalars().all()
            if trainer_ids else []
        )
        missing = set(trainer_ids) - {trainer.id for trainer in trainers}
        if missing:
            raise InvalidSessionChangeError(
                f"No trainer with id {', '.join(str(i) for i in sorted(missing))}."
            )
        row.trainers = trainers

    db.commit()
    db.refresh(row)

    return _session_dicts(db, [row])[0]


# =========================================================
# Trainers
# =========================================================

def _trainer_dict(trainer: Trainer) -> dict:

    return {
        "id": trainer.id,
        "name": trainer.name,
        "email": trainer.email,
        "is_internal": trainer.is_internal,
        "entra_object_id": trainer.entra_object_id,
        "active": trainer.active,
    }


def list_trainers(db: Session, include_inactive: bool = False) -> list[dict]:

    query = select(Trainer).order_by(Trainer.name)

    if not include_inactive:
        query = query.where(Trainer.active.is_(True))

    return [_trainer_dict(trainer) for trainer in db.execute(query).scalars()]


def _clean_trainer_fields(changes: dict) -> dict:

    cleaned = dict(changes)

    if "name" in cleaned:
        cleaned["name"] = str(cleaned["name"] or "").strip()
        if not cleaned["name"]:
            raise InvalidSessionChangeError("A trainer needs a name.")

    if "email" in cleaned:
        cleaned["email"] = str(cleaned["email"] or "").strip().lower()
        if not EMAIL_PATTERN.match(cleaned["email"]):
            raise InvalidSessionChangeError(
                f"'{cleaned['email']}' doesn't look like an email address."
            )

    if "entra_object_id" in cleaned:
        cleaned["entra_object_id"] = str(cleaned["entra_object_id"] or "").strip() or None

    return cleaned


def create_trainer(db: Session, fields: dict) -> dict:

    fields = _clean_trainer_fields(fields)

    if db.execute(select(Trainer.id).where(Trainer.email == fields["email"])).first():
        raise DuplicateTrainerError(f"{fields['email']} is already a trainer.")

    trainer = Trainer(**fields)
    db.add(trainer)
    db.commit()
    db.refresh(trainer)

    return _trainer_dict(trainer)


def update_trainer(db: Session, trainer_id: int, changes: dict) -> dict:

    trainer = db.get(Trainer, trainer_id)

    if trainer is None:
        raise TrainerNotFoundError(f"No trainer with id {trainer_id}")

    # Required columns: a null means "leave as is", not "clear".
    changes = _clean_trainer_fields({
        key: value for key, value in changes.items()
        if value is not None or key == "entra_object_id"
    })

    if "email" in changes and changes["email"] != trainer.email:
        if db.execute(select(Trainer.id).where(Trainer.email == changes["email"])).first():
            raise DuplicateTrainerError(f"{changes['email']} is already a trainer.")

    for key, value in changes.items():
        setattr(trainer, key, value)

    db.commit()
    db.refresh(trainer)

    return _trainer_dict(trainer)
