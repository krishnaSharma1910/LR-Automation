"""
Attendance queries. reported_minutes is computed via
CompanyReport.apply_cap() - the same function the Excel/DB
write path uses (lr/reports/company_report.py) - rather than
re-implementing the cap rule here, per the explicit
requirement not to duplicate attendance-resolution logic.
"""

from sqlalchemy import select, func
from sqlalchemy.orm import Session

from lr.reports.company_report import CompanyReport
from lr.reports.session_columns import SessionLabelCache
from lr.db.models import (
    AttendanceRecord,
    Participant,
    Company,
    Technology,
    ReportingCycle,
)


def list_attendance(
    db: Session,
    page: int,
    page_size: int,
    participant_id: int | None = None,
    company_id: int | None = None,
    technology_id: int | None = None,
    reporting_cycle_id: int | None = None,
    status: str | None = None,
):

    query = (
        select(AttendanceRecord, Participant, Company.name, Technology, ReportingCycle)
        .join(Participant, AttendanceRecord.participant_id == Participant.id)
        .join(Company, Participant.company_id == Company.id)
        .join(Technology, AttendanceRecord.technology_id == Technology.id)
        .join(ReportingCycle, AttendanceRecord.reporting_cycle_id == ReportingCycle.id)
    )

    if participant_id is not None:
        query = query.where(AttendanceRecord.participant_id == participant_id)

    if company_id is not None:
        query = query.where(Participant.company_id == company_id)

    if technology_id is not None:
        query = query.where(AttendanceRecord.technology_id == technology_id)

    if reporting_cycle_id is not None:
        query = query.where(
            AttendanceRecord.reporting_cycle_id == reporting_cycle_id
        )

    if status is not None:
        query = query.where(AttendanceRecord.status == status)

    total = db.execute(
        select(func.count()).select_from(query.subquery())
    ).scalar_one()

    rows = db.execute(
        query.order_by(AttendanceRecord.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    label = SessionLabelCache(db)

    items = [
        {
            **_attendance_dict(*row),
            "session_label": label(row[4].id, row[3], row[0].session_date),
        }
        for row in rows
    ]

    return items, total


def _attendance_dict(
    record: AttendanceRecord,
    participant: Participant,
    company_name: str,
    technology: Technology,
    cycle: ReportingCycle,
) -> dict:

    reported_minutes = CompanyReport.apply_cap(
        record.raw_minutes, technology.max_minutes
    )

    return {
        "id": record.id,
        "participant_id": participant.id,
        "participant_name": participant.name,
        "participant_email": participant.email,
        "company_name": company_name,
        "technology_id": technology.id,
        "technology_name": technology.name,
        "reporting_cycle_id": cycle.id,
        "cohort": cycle.cohort,
        "phase": cycle.phase,
        "month": cycle.month,
        "year": cycle.year,
        "raw_minutes": record.raw_minutes,
        "reported_minutes": reported_minutes,
        "raw_minutes_is_exact": record.raw_minutes_is_exact,
        "status": record.status,
        "is_corrected": record.is_corrected,
        "updated_at": record.updated_at,
    }
