from sqlalchemy import select
from sqlalchemy.orm import Session

from lr.db.models import Technology, TechnologyAlias


def list_technologies(db: Session):

    technologies = db.execute(
        select(Technology).order_by(Technology.name)
    ).scalars().all()

    return [_technology_dict(db, t) for t in technologies]


def get_technology(db: Session, technology_id: int):

    technology = db.get(Technology, technology_id)

    if technology is None:
        return None

    return _technology_dict(db, technology)


def _technology_dict(db: Session, technology: Technology) -> dict:

    aliases = db.execute(
        select(TechnologyAlias.alias_name).where(
            TechnologyAlias.technology_id == technology.id
        )
    ).scalars().all()

    return {
        "id": technology.id,
        "name": technology.name,
        "max_minutes": technology.max_minutes,
        "aliases": list(aliases),
    }
