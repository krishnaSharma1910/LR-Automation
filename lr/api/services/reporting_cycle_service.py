from sqlalchemy import select, func
from sqlalchemy.orm import Session

from lr.db.models import ReportingCycle


def list_reporting_cycles(db: Session, page: int, page_size: int):

    total = db.execute(
        select(func.count()).select_from(ReportingCycle)
    ).scalar_one()

    items = db.execute(
        select(ReportingCycle)
        .order_by(ReportingCycle.year, ReportingCycle.month)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).scalars().all()

    return items, total


def get_reporting_cycle(db: Session, cycle_id: int):
    return db.get(ReportingCycle, cycle_id)
