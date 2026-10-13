from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from lr.db.models import Company, Participant


def list_companies(
    db: Session,
    page: int,
    page_size: int,
    active: bool | None = None,
    with_active_participants: bool | None = None,
):

    query = select(Company)

    if active is not None:
        query = query.where(Company.active == active)

    if with_active_participants is not None:
        # Derived rather than a flag someone has to remember to flip:
        # a company is in the programme while it has at least one
        # active, non-SPOC participant.
        has_participants = (
            select(Participant.id)
            .where(
                Participant.company_id == Company.id,
                Participant.is_active.is_(True),
                Participant.is_spoc.is_(False),
            )
            .exists()
        )
        query = query.where(has_participants if with_active_participants else ~has_participants)

    total = db.execute(
        select(func.count()).select_from(query.subquery())
    ).scalar_one()

    companies = db.execute(
        query.order_by(Company.name)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).scalars().all()

    counts = _participant_counts(db, [company.id for company in companies])

    items = [
        _company_dict(company, *counts.get(company.id, (0, 0)))
        for company in companies
    ]

    return items, total


def get_company(db: Session, company_id: int):

    company = db.get(Company, company_id)

    if company is None:
        return None

    participant_count, spoc_count = _participant_counts(db, [company.id]).get(
        company.id, (0, 0)
    )

    return _company_dict(company, participant_count, spoc_count)


def _participant_counts(
    db: Session, company_ids: list[int]
) -> dict[int, tuple[int, int]]:
    """
    Active and SPOC counts for many companies in ONE query.

    Counting per company instead meant two queries each, so a full
    page of 100 companies cost 200 round trips to the database on
    top of the two the page itself needs - the single most
    expensive thing this API did, and paid on every screen with a
    company dropdown. Grouping makes it one, regardless of how
    many companies come back.

    A company with no active participants has no row in the result
    at all (there is nothing to group), which is why callers supply
    the (0, 0) default rather than expecting every id back.
    """

    if not company_ids:
        return {}

    rows = db.execute(
        select(
            Participant.company_id,
            func.count().label("participants"),
            # A plain COUNT(...) FILTER would read better but isn't
            # portable to every SQLite build this runs on in dev;
            # summing a CASE is the same thing everywhere.
            func.sum(
                case((Participant.is_spoc.is_(True), 1), else_=0)
            ).label("spocs"),
        )
        .where(
            Participant.company_id.in_(company_ids),
            Participant.is_active.is_(True),
        )
        .group_by(Participant.company_id)
    ).all()

    return {row.company_id: (int(row.participants), int(row.spocs)) for row in rows}


def _company_dict(company: Company, participant_count: int, spoc_count: int) -> dict:

    return {
        "id": company.id,
        "name": company.name,
        "worksheet_name": company.worksheet_name,
        "active": company.active,
        "participant_count": participant_count,
        "spoc_count": spoc_count,
    }
