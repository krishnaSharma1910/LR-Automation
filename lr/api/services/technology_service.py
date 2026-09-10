from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from lr.db.models import Technology


def list_technologies(db: Session):

    # selectinload fetches every technology's aliases in one extra
    # query instead of one per technology - this endpoint isn't
    # paginated, so without it the cost grew with the table.
    technologies = db.execute(
        select(Technology)
        .options(selectinload(Technology.aliases))
        .order_by(Technology.name)
    ).scalars().all()

    return [_technology_dict(t) for t in technologies]


def get_technology(db: Session, technology_id: int):

    technology = db.get(Technology, technology_id)

    if technology is None:
        return None

    return _technology_dict(technology)


def _technology_dict(technology: Technology) -> dict:

    return {
        "id": technology.id,
        "name": technology.name,
        "max_minutes": technology.max_minutes,
        "aliases": [alias.alias_name for alias in technology.aliases],
    }
