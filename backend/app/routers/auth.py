"""
routers/auth.py — the web-facing login/logout endpoints.

Flow:
  POST /auth/login    — user submits Ventura credentials, session cookie set.
  POST /auth/logout   — deactivates session, clears cookie.
  GET  /auth/me       — returns client_id if logged in.
  POST /auth/refresh  — always forces a fresh Ventura relogin, then also a fresh
                        Angel One login + reconnect of the live option feed.
                        Our local expiry check cannot detect all cases where
                        Ventura has invalidated the token server-side before
                        our stored auth_expiry, so we always relogin here
                        rather than trusting the local check.
"""

import logging
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Response, Cookie
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import UserSession, now_ist_naive
from app.security import encrypt, generate_session_token
from app import ventura_client
from app.dependencies import get_current_session
from app.session_service import token_needs_refresh, ensure_fresh_token, refresh_session_token

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    app_key: str
    app_secret: str
    client_id: str
    pin: str
    totp_secret: str


@router.post("/login")
def login(req: LoginRequest, response: Response, db: Session = Depends(get_db)):
    try:
        token_data = ventura_client.login(
            app_key=req.app_key,
            app_secret=req.app_secret,
            client_id=req.client_id,
            pin=req.pin,
            totp_secret=req.totp_secret,
        )
    except RuntimeError as e:
        raise HTTPException(status_code=401, detail="Login failed. Check your credentials and try again.") from e

    session_token = generate_session_token()

    session_row = UserSession(
        session_token=session_token,
        client_id=req.client_id,
        app_key=req.app_key,
        app_secret_encrypted=encrypt(req.app_secret),
        pin_encrypted=encrypt(req.pin),
        totp_secret_encrypted=encrypt(req.totp_secret),
        ventura_auth_token=token_data.get("auth_token"),
        ventura_auth_expiry=_parse_ventura_datetime(token_data.get("auth_expiry")),
        ventura_refresh_token=token_data.get("refresh_token"),
        ventura_refresh_expiry=_parse_ventura_datetime(token_data.get("refresh_expiry")),
        ventura_token_refreshed_date=now_ist_naive().date(),
    )
    db.add(session_row)
    db.commit()

    response.set_cookie(
        key=settings.session_cookie_name,
        value=session_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=60 * 60 * 24 * 30,
    )

    return {"client_id": req.client_id, "status": "logged_in"}


@router.post("/logout")
def logout(
    response: Response,
    db: Session = Depends(get_db),
    session_cookie: str | None = Cookie(default=None, alias="screener_session"),
):
    if session_cookie:
        session_row = db.query(UserSession).filter_by(session_token=session_cookie).first()
        if session_row:
            session_row.is_active = False
            db.commit()

    response.delete_cookie(settings.session_cookie_name)
    return {"status": "logged_out"}


@router.get("/me")
def me(session_row: UserSession = Depends(get_current_session)):
    return {"client_id": session_row.client_id}


@router.post("/refresh")
def refresh_session(
    db: Session = Depends(get_db),
    session_cookie: str | None = Cookie(default=None, alias="screener_session"),
):
    """
    Always forces a fresh Ventura relogin, regardless of whether our local
    expiry check thinks the token is still valid.

    Background: Ventura can invalidate tokens server-side before our stored
    auth_expiry timestamp, so the local check alone is not reliable. When a
    user explicitly hits this endpoint (the topbar refresh button), they are
    telling us the token is suspect — so we always do a real relogin rather
    than trusting our cached expiry.

    Returns {"client_id": ..., "refreshed": true} on success.
    Returns HTTP 401 if the relogin itself fails.
    """
    if not session_cookie:
        raise HTTPException(status_code=401, detail="Not logged in.")

    session_row = (
        db.query(UserSession)
        .filter_by(session_token=session_cookie, is_active=True)
        .first()
    )
    if not session_row:
        raise HTTPException(status_code=401, detail="Session not found or logged out.")

    try:
        refresh_session_token(db, session_row)
    except RuntimeError as e:
        session_row.is_active = False
        db.commit()
        raise HTTPException(
            status_code=401,
            detail="Re-login failed. Please log in again.",
        ) from e

    session_row.last_active_at = datetime.utcnow()
    db.commit()

    # Same click also re-logs in to Angel One and reconnects the live option feed.
    # A failure here must NOT fail the Ventura refresh - it is reported separately.
    angel = {"ok": False, "message": ""}
    try:
        from app.options.router import refresh_angel_login
        refresh_angel_login()
        angel = {"ok": True, "message": ""}
    except Exception as e:
        logger.warning(f"Angel One relogin from refresh button failed: {e}")
        angel = {"ok": False, "message": str(e)[:200]}

    return {
        "client_id": session_row.client_id,
        "refreshed": True,
        "angel": angel,
    }


def _parse_ventura_datetime(value: str | None):
    if not value:
        return None
    return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
