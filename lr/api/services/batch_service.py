from sqlalchemy import select, func
from sqlalchemy.orm import Session, selectinload

from lr.db.models import BatchRun


def list_batch_runs(db: Session, page: int, page_size: int):

    total = db.execute(select(func.count()).select_from(BatchRun)).scalar_one()

    items = db.execute(
        select(BatchRun)
        .order_by(BatchRun.started_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).scalars().all()

    return items, total


def get_batch_run(db: Session, batch_run_id: int):

    return db.execute(
        select(BatchRun)
        .options(selectinload(BatchRun.files))
        .where(BatchRun.id == batch_run_id)
    ).scalar_one_or_none()
