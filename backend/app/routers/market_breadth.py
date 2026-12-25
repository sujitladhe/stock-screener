"""
routers/market_breadth.py — live F&O market breadth.

GET /market-breadth
  advances / declines vs previous close, plus F&O stocks trading above the
  previous trading day's high and below its low (stocks inside the range
  are ignored).
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_session
from app.models import UserSession
from app import fno_service

router = APIRouter(prefix="/market-breadth", tags=["market_breadth"])


@router.get("")
def get_market_breadth(
    db: Session = Depends(get_db),
    _: UserSession = Depends(get_current_session),
):
    try:
        return fno_service.get_live_breadth(db)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not fetch live prices: {e}")
