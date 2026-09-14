from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from lr.api.dependencies import get_db
from lr.api.auth import require_role
from lr.api.schemas.analytics import AnalyticsOverviewOut
from lr.api.services import analytics_service

router = APIRouter(
    prefix="/analytics",
    tags=["analytics"],
    dependencies=[Depends(require_role("admin"))],
)


@router.get("/overview", response_model=AnalyticsOverviewOut)
def get_overview(db: Session = Depends(get_db)):
    """
    Everything the Analytics page renders, in one call - see
    analytics_service.get_overview for what each piece means.
    """

    return analytics_service.get_overview(db)
