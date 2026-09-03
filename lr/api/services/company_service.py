from sqlalchemy import select, func
from sqlalchemy.orm import Session

from lr.db.models import Company, Participant


def list_companies(
    db: Session, page: int, page_size: int, active: bool | None = None
):

    query = select(Company)

    if active is not None:
        query = query.where(Company.active == active)

    total = db.execute(
        select(func.count()).select_from(query.subquery())
    ).scalar_one()

    companies = db.execute(
        query.order_by(Company.name)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).scalars().all()

    items = [_company_dict(db, company) for company in companies]

    return items, total


def get_company(db: Session, company_id: int):

    company = db.get(Company, company_id)

    if company is None:
        return None

    return _company_dict(db, company)


def _company_dict(db: Session, company: Company) -> dict:

    participant_count = db.execute(
        select(func.count())
        .select_from(Participant)
        .where(
            Participant.company_id == company.id,
            Participant.is_active == True,  # noqa: E712
        )
    ).scalar_one()

    spoc_count = db.execute(
        select(func.count())
        .select_from(Participant)
        .where(
            Participant.company_id == company.id,
            Participant.is_active == True,  # noqa: E712
            Participant.is_spoc == True,  # noqa: E712
        )
    ).scalar_one()

    return {
        "id": company.id,
        "name": company.name,
        "worksheet_name": company.worksheet_name,
        "active": company.active,
        "participant_count": participant_count,
        "spoc_count": spoc_count,
    }
