"""
routers/market_breadth.py — daily F&O open interest breadth.

GET /market-breadth                    -> latest saved day
GET /market-breadth?date=2026-12-24    -> that day
"""

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_session
from app.models import UserSession
from app import oi_breadth_service

router = APIRouter(prefix="/market-breadth", tags=["market_breadth"])


@router.get("")
def get_market_breadth(
    day: Optional[date] = Query(None, alias="date"),
    db: Session = Depends(get_db),
    _: UserSession = Depends(get_current_session),
):
    return oi_breadth_service.get_breadth(db, day)
