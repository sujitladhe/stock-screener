"""
fno_service.py — everything the Market Breadth page needs.

1. refresh_fno_list(db)   : marks which instruments are F&O stocks (from
                            Angel's master: NFO stock futures -> underlying).
2. sync_fno_candles(db)   : stores each F&O stock's finished daily candle.
                            Run after market close (see scripts/sync_fno_candles.py).
3. get_live_breadth(db)   : next day, compares live prices (Angel quote API)
                            with the previous trading day's high / low / close.
"""

import threading
import time
from datetime import date, datetime, timedelta, time as dtime
from decimal import Decimal
from zoneinfo import ZoneInfo

import requests
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app import angel_client
from app.config import settings
from app.models import Instrument, FnoDailyCandle

IST = ZoneInfo("Asia/Kolkata")

MASTER_URL = "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"
CANDLE_URL = "https://apiconnect.angelone.in/rest/secure/angelbroking/historical/v1/getCandleData"
QUOTE_URL = "https://apiconnect.angelone.in/rest/secure/angelbroking/market/v1/quote/"

CANDLE_THROTTLE_SECONDS = 0.6     # historical API: ~1.6 req/s
QUOTE_BATCH = 50                  # quote API max tokens per request
QUOTE_THROTTLE_SECONDS = 1.1      # quote API limit: 1 request / second
RATE_LIMIT_RETRY_DELAYS = [3, 8, 15]
CANDLE_LOOKBACK_DAYS = 7          # enough to cover long weekends / holidays
LIVE_CACHE_SECONDS = 10           # many browsers share one quote fetch
MARKET_CLOSE_SETTLED = dtime(15, 45)


def now_ist() -> datetime:
    return datetime.now(IST)


def _is_rate_limit_error(e: Exception) -> bool:
    m = str(e).lower()
    return "exceeding access rate" in m or "too many requests" in m or "ab1021" in m


def _angel_post(db: Session, url: str, payload: dict) -> dict:
    resp = angel_client.request_with_retry(
        db,
        client_code=settings.angel_client_code,
        mpin=settings.angel_mpin,
        api_key=settings.angel_api_key,
        totp_secret=settings.angel_totp_secret,
        method="POST",
        url=url,
        json=payload,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:300]}")
    body = resp.json()
    if not body.get("status"):
        raise RuntimeError(f"Angel API error: {body.get('message')} ({body.get('errorcode')})")
    return body


def _angel_post_retry(db: Session, url: str, payload: dict) -> dict:
    last = None
    for delay in [0] + RATE_LIMIT_RETRY_DELAYS:
        if delay:
            time.sleep(delay)
        try:
            return _angel_post(db, url, payload)
        except Exception as e:
            last = e
            if not _is_rate_limit_error(e):
                raise
    raise RuntimeError(f"Still rate-limited after retries: {last}")


# ---------------------------------------------------------------------------
# 1. F&O stock list
# ---------------------------------------------------------------------------

def refresh_fno_list(db: Session) -> dict:
    """Sets instruments.is_fno from Angel's NFO stock-futures underlyings."""
    resp = requests.get(MASTER_URL, timeout=60)
    resp.raise_for_status()
    names = {
        i.get("name") for i in resp.json()
        if i.get("exch_seg") == "NFO" and i.get("instrumenttype") == "FUTSTK" and i.get("name")
    }
    if len(names) < 100:   # sanity: ~200 expected; never wipe the flags on a bad download
        raise RuntimeError(f"Only {len(names)} F&O underlyings found in Angel master — refusing to update.")

    equities = (
        db.query(Instrument)
        .filter_by(exchange="NSE", instrument_type="EQ", is_active=True)
        .all()
    )
    by_symbol = {e.trading_symbol: e for e in equities}
    matched = {n for n in names if n in by_symbol}

    for e in equities:
        e.is_fno = e.trading_symbol in matched and e.angel_symbol_token is not None
    db.commit()
    return {
        "fno_underlyings": len(names),
        "matched": len(matched),
        "unmatched": sorted(names - matched),
    }


def _fno_instruments(db: Session) -> list[Instrument]:
    return (
        db.query(Instrument)
        .filter(Instrument.is_fno == True, Instrument.is_active == True,   # noqa: E712
                Instrument.angel_symbol_token.isnot(None))
        .order_by(Instrument.id)
        .all()
    )


# ---------------------------------------------------------------------------
# 2. Daily candle sync (after market close)
# ---------------------------------------------------------------------------

def _expected_latest_date(now: datetime, include_today: bool) -> date:
    """Most recent trading day whose candle should exist by now (skips weekends + holiday file)."""
    from app.engine_scheduler import is_trading_day, load_holidays
    holidays = load_holidays()
    d = now.date() if include_today else now.date() - timedelta(days=1)
    for _ in range(15):
        if is_trading_day(d, holidays):
            return d
        d -= timedelta(days=1)
    return d


def sync_fno_candles(db: Session, limit: int | None = None, force: bool = False) -> dict:
    """
    Fetches the last few days of daily candles for every F&O stock and stores
    the finished ones. Today's candle is stored only once the market has
    closed (after 15:45 IST) so a half-formed candle never gets saved.
    """
    now = now_ist()
    today = now.date()
    include_today = now.time() >= MARKET_CLOSE_SETTLED

    instruments = _fno_instruments(db)
    if limit:
        instruments = instruments[:limit]

    # Skip stocks that already have the latest expected candle, so a re-run
    # after failures only fetches the stocks that are still missing it.
    skipped = 0
    if not force:
        expected = _expected_latest_date(now, include_today)
        latest = dict(
            db.query(FnoDailyCandle.instrument_id, func.max(FnoDailyCandle.candle_date))
            .group_by(FnoDailyCandle.instrument_id).all()
        )
        pending = [i for i in instruments if (latest.get(i.id) or date.min) < expected]
        skipped = len(instruments) - len(pending)
        print(f"  Expected latest candle: {expected}. Up to date: {skipped}, to fetch: {len(pending)}")
        instruments = pending

    from_dt = datetime.combine(today - timedelta(days=CANDLE_LOOKBACK_DAYS), dtime(0, 0))
    to_dt = datetime.combine(today, dtime(15, 30))

    stored = failed = 0
    failures = []
    for i, inst in enumerate(instruments, 1):
        try:
            body = _angel_post_retry(db, CANDLE_URL, {
                "exchange": "NSE",
                "symboltoken": inst.angel_symbol_token,
                "interval": "ONE_DAY",
                "fromdate": from_dt.strftime("%Y-%m-%d %H:%M"),
                "todate": to_dt.strftime("%Y-%m-%d %H:%M"),
            })
            rows = []
            for c in body.get("data") or []:
                try:
                    d = datetime.strptime(c[0][:10], "%Y-%m-%d").date()
                    if d > today or (d == today and not include_today):
                        continue
                    rows.append({
                        "instrument_id": inst.id, "trading_symbol": inst.trading_symbol,
                        "candle_date": d, "open": c[1], "high": c[2], "low": c[3],
                        "close": c[4], "volume": int(c[5]), "created_at": datetime.utcnow(),
                    })
                except (IndexError, ValueError, TypeError):
                    continue
            if rows:
                stmt = pg_insert(FnoDailyCandle.__table__).values(rows)
                stmt = stmt.on_conflict_do_nothing(index_elements=["instrument_id", "candle_date"])
                db.execute(stmt)
                db.commit()
                stored += len(rows)
        except Exception as e:
            db.rollback()
            failed += 1
            failures.append({"symbol": inst.trading_symbol, "error": str(e)})
        if i % 50 == 0 or i == len(instruments):
            print(f"  Progress: {i}/{len(instruments)} (rows seen: {stored}, failed: {failed})")
        time.sleep(CANDLE_THROTTLE_SECONDS)

    return {"total": len(instruments), "rows_seen": stored, "failed_count": failed, "failed": failures, "skipped": skipped}


# ---------------------------------------------------------------------------
# 3. Live breadth (today vs. previous trading day)
# ---------------------------------------------------------------------------

_cache_lock = threading.Lock()
_cache: dict = {"at": 0.0, "data": None}


def _previous_candles(db: Session, today: date) -> dict:
    """{instrument_id: FnoDailyCandle} — each F&O stock's latest candle BEFORE today."""
    latest = (
        db.query(FnoDailyCandle.instrument_id, func.max(FnoDailyCandle.candle_date).label("d"))
        .filter(FnoDailyCandle.candle_date < today)
        .group_by(FnoDailyCandle.instrument_id)
        .subquery()
    )
    rows = (
        db.query(FnoDailyCandle)
        .join(latest, (FnoDailyCandle.instrument_id == latest.c.instrument_id)
                      & (FnoDailyCandle.candle_date == latest.c.d))
        .all()
    )
    return {r.instrument_id: r for r in rows}


def _fetch_ltps(db: Session, instruments: list[Instrument]) -> dict:
    """{angel_token: ltp} using the bulk quote API (50 tokens / request, 1 req/s)."""
    ltps = {}
    tokens = [i.angel_symbol_token for i in instruments]
    for n in range(0, len(tokens), QUOTE_BATCH):
        batch = tokens[n:n + QUOTE_BATCH]
        body = _angel_post_retry(db, QUOTE_URL, {"mode": "LTP", "exchangeTokens": {"NSE": batch}})
        for q in (body.get("data") or {}).get("fetched") or []:
            try:
                ltps[str(q["symbolToken"])] = float(q["ltp"])
            except (KeyError, TypeError, ValueError):
                continue
        if n + QUOTE_BATCH < len(tokens):
            time.sleep(QUOTE_THROTTLE_SECONDS)
    return ltps


def _compute(db: Session) -> dict:
    today = now_ist().date()
    instruments = _fno_instruments(db)
    prev = _previous_candles(db, today)
    instruments = [i for i in instruments if i.id in prev]

    prev_dates = sorted({p.candle_date for p in prev.values()})
    ltps = _fetch_ltps(db, instruments) if instruments else {}

    advances = declines = unchanged = 0
    above, below = [], []
    inside = 0
    for inst in instruments:
        ltp = ltps.get(str(inst.angel_symbol_token))
        if ltp is None:
            continue
        p = prev[inst.id]
        pc, ph, pl = float(p.close), float(p.high), float(p.low)
        if ltp > pc:
            advances += 1
        elif ltp < pc:
            declines += 1
        else:
            unchanged += 1

        row = {
            "symbol": inst.trading_symbol,
            "ltp": round(ltp, 2),
            "prev_high": round(ph, 2),
            "prev_low": round(pl, 2),
            "prev_close": round(pc, 2),
            "change_pct": round((ltp - pc) / pc * 100, 2) if pc else 0.0,
        }
        if ltp > ph:
            row["beyond_pct"] = round((ltp - ph) / ph * 100, 2) if ph else 0.0
            above.append(row)
        elif ltp < pl:
            row["beyond_pct"] = round((pl - ltp) / pl * 100, 2) if pl else 0.0
            below.append(row)
        else:
            inside += 1   # in yesterday's range — deliberately not listed

    above.sort(key=lambda r: r["beyond_pct"], reverse=True)
    below.sort(key=lambda r: r["beyond_pct"], reverse=True)

    return {
        "as_of": now_ist().isoformat(timespec="seconds"),
        "prev_date": prev_dates[-1].isoformat() if prev_dates else None,
        "tracked": advances + declines + unchanged,
        "advances": advances,
        "declines": declines,
        "unchanged": unchanged,
        "above_count": len(above),
        "below_count": len(below),
        "above": above,
        "below": below,
    }


def get_live_breadth(db: Session) -> dict:
    """Cached for a few seconds so several open browser tabs share one quote fetch."""
    with _cache_lock:
        if _cache["data"] is not None and time.time() - _cache["at"] < LIVE_CACHE_SECONDS:
            return _cache["data"]
        data = _compute(db)
        _cache["data"], _cache["at"] = data, time.time()
        return data
