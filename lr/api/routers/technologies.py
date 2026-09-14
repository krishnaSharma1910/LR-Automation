from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from lr.api.dependencies import get_db
from lr.api.auth import require_role
from lr.api.schemas.technology import TechnologyOut
from lr.api.services import technology_service

router = APIRouter(
    prefix="/technologies",
    tags=["technologies"],
    dependencies=[Depends(require_role("admin"))],
)


@router.get("", response_model=list[TechnologyOut])
def list_technologies(db: Session = Depends(get_db)):
    return technology_service.list_technologies(db)


@router.get("/{technology_id}", response_model=TechnologyOut)
def get_technology(technology_id: int, db: Session = Depends(get_db)):

    technology = technology_service.get_technology(db, technology_id)

    if technology is None:
        raise HTTPException(status_code=404, detail="Technology not found")

    return technology
