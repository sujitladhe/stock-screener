"""
oi_breadth_service.py — everything the Market Breadth (F&O Open Interest) page needs.

Once a day, after market close, collect_snapshot(db):
  1. reads Angel One's instrument master and finds every F&O stock,
  2. picks the nearest monthly expiry AFTER the trading day (so on expiry
     day itself the next month is used),
  3. takes 11 strikes per stock: ATM, 5 above and 5 below,
  4. adds up call OI and put OI over those 11 strikes,
  5. saves ONE row per stock per day (no strike-wise data is stored).

get_breadth(db, date) reads those rows back for the page.
"""

import time
from datetime import date, datetime, time as dtime
from zoneinfo import ZoneInfo

import requests
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import angel_client
from app.config import settings
from app.engine_scheduler import is_trading_day, load_holidays
from app.models import FnoOiDaily

IST = ZoneInfo("Asia/Kolkata")

MASTER_URL = "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"
QUOTE_URL = "https://apiconnect.angelone.in/rest/secure/angelbroking/market/v1/quote/"

QUOTE_BATCH = 50                  # quote API: max tokens per request
QUOTE_THROTTLE_SECONDS = 1.1      # quote API: 1 request per second
RETRY_DELAYS = [3, 8, 15]
STRIKES_EACH_SIDE = 5             # ATM + 5 above + 5 below = 11 strikes
SAFE_AFTER = dtime(15, 35)        # today's data is final only after this time
TOP_N = 5

# Rule asked for this page: more CALL OI = Bullish, more PUT OI = Bearish.
# Set to False to use the opposite (option-writer / PCR) reading.
CALL_HEAVY_IS_BULLISH = False


def now_ist() -> datetime:
    return datetime.now(IST)


# ---------------------------------------------------------------------------
# Angel One helpers
# ---------------------------------------------------------------------------

def _post_quote(db: Session, exchange: str, tokens: list) -> list:
    """One FULL-mode quote request (max 50 tokens), with retries."""
    last = None
    for delay in [0] + RETRY_DELAYS:
        if delay:
            time.sleep(delay)
        try:
            resp = angel_client.request_with_retry(
                db,
                client_code=settings.angel_client_code,
                mpin=settings.angel_mpin,
                api_key=settings.angel_api_key,
                totp_secret=settings.angel_totp_secret,
                method="POST",
                url=QUOTE_URL,
                json={"mode": "FULL", "exchangeTokens": {exchange: tokens}},
            )
            if resp.status_code != 200:
                raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:200]}")
            body = resp.json()
            if not body.get("status"):
                raise RuntimeError(f"Angel API error: {body.get('message')} ({body.get('errorcode')})")
            return (body.get("data") or {}).get("fetched") or []
        except Exception as e:
            db.rollback()
            last = e
    print(f"  Quote request failed ({exchange}, {len(tokens)} tokens): {last}")
    return []


def _fetch_quotes(db: Session, exchange: str, tokens: list) -> dict:
    """{token: quote}. Tokens missing after the first pass are asked for once more."""
    quotes: dict = {}
    for _ in range(2):
        missing = [t for t in tokens if t not in quotes]
        if not missing:
            break
        for n in range(0, len(missing), QUOTE_BATCH):
            for q in _post_quote(db, exchange, missing[n:n + QUOTE_BATCH]):
                quotes[str(q.get("symbolToken"))] = q
            time.sleep(QUOTE_THROTTLE_SECONDS)
    return quotes


# ---------------------------------------------------------------------------
# Instrument master
# ---------------------------------------------------------------------------

def load_fno_universe(master: list) -> dict:
    """
    {symbol: {"spot_token": str,
              "expiries": {date: {strike: {"CE": token, "PE": token}}}}}
    """
    spot_tokens, options = {}, {}
    for row in master:
        segment = row.get("exch_seg")
        symbol = row.get("symbol") or ""
        if segment == "NSE" and symbol.endswith("-EQ"):
            spot_tokens[symbol[:-3]] = str(row.get("token"))
        elif segment == "NFO" and row.get("instrumenttype") == "OPTSTK":
            name = row.get("name") or ""
            side = symbol[-2:]
            if not name or "NSETEST" in name or side not in ("CE", "PE"):
                continue
            try:
                expiry = datetime.strptime(row["expiry"], "%d%b%Y").date()
                strike = float(row["strike"]) / 100     # master stores strike x 100
            except (KeyError, ValueError, TypeError):
                continue
            (options.setdefault(name, {}).setdefault(expiry, {})
                    .setdefault(strike, {}))[side] = str(row.get("token"))

    return {
        name: {"spot_token": spot_tokens[name], "expiries": expiries}
        for name, expiries in options.items() if name in spot_tokens
    }


def pick_strikes(strikes: list, spot: float) -> tuple:
    """(atm, [ATM-5 .. ATM+5]) using the strikes that really exist."""
    ordered = sorted(strikes)
    i = min(range(len(ordered)), key=lambda n: abs(ordered[n] - spot))
    return ordered[i], ordered[max(0, i - STRIKES_EACH_SIDE): i + STRIKES_EACH_SIDE + 1]


def diff_percent(call_oi: int, put_oi: int):
    """
    How much bigger one side is than the other. Positive = calls higher,
    negative = puts higher. Example: put 1,00,000 and call 1,20,000 = +20.
    """
    if call_oi <= 0 or put_oi <= 0:
        return None
    pct = (max(call_oi, put_oi) - min(call_oi, put_oi)) / min(call_oi, put_oi) * 100
    return round(pct if call_oi >= put_oi else -pct, 2)


# ---------------------------------------------------------------------------
# End-of-day collection
# ---------------------------------------------------------------------------

def _trade_date_from(quotes: dict):
    """The latest trading day seen in the spot quotes (None if unreadable)."""
    days = []
    for q in quotes.values():
        for key in ("exchTradeTime", "exchFeedTime"):
            try:
                days.append(datetime.strptime(str(q.get(key))[:11], "%d-%b-%Y").date())
                break
            except ValueError:
                continue
    return max(days) if days else None


def collect_snapshot(db: Session, limit: int | None = None, force: bool = False) -> dict:
    resp = requests.get(MASTER_URL, timeout=120)
    resp.raise_for_status()
    universe = load_fno_universe(resp.json())
    if len(universe) < 100:
        raise RuntimeError(f"Only {len(universe)} F&O stocks found in Angel master — not saving anything.")

    symbols = sorted(universe)
    if limit:
        symbols = symbols[:limit]

    spot_quotes = _fetch_quotes(db, "NSE", [universe[s]["spot_token"] for s in symbols])
    if not spot_quotes:
        raise RuntimeError("Could not fetch any stock prices from Angel One.")

    now = now_ist()
    trade_date = _trade_date_from(spot_quotes)
    if trade_date is None:
        if not is_trading_day(now.date(), load_holidays()):
            raise RuntimeError("Cannot tell which trading day this data belongs to — try on a trading day.")
        trade_date = now.date()

    if trade_date == now.date() and now.time() < SAFE_AFTER and not force:
        raise RuntimeError("Market data is not final yet. Run after 15:35 IST (or use --force).")

    existing = {r.trading_symbol: r for r in db.query(FnoOiDaily).filter_by(trade_date=trade_date).all()}
    if trade_date != now.date() and len(existing) >= len(symbols) * 0.95 and not force:
        return {"trade_date": trade_date, "saved": 0, "skipped": [],
                "note": "Data for the last trading day is already saved."}

    # Work out the 22 option contracts for every stock.
    plan, tokens, skipped = {}, [], []
    for symbol in symbols:
        info = universe[symbol]
        quote = spot_quotes.get(info["spot_token"])
        spot = float(quote.get("ltp") or 0) if quote else 0
        expiries = sorted(e for e in info["expiries"] if e > trade_date)
        if spot <= 0 or not expiries:
            skipped.append(symbol)
            continue
        chain = info["expiries"][expiries[0]]
        atm, strikes = pick_strikes(list(chain), spot)
        legs = [(k, side, chain[k][side]) for k in strikes for side in ("CE", "PE") if side in chain[k]]
        plan[symbol] = {"expiry": expiries[0], "spot": spot, "atm": atm, "legs": legs}
        tokens.extend(t for _, _, t in legs)

    print(f"  Trading day {trade_date}: {len(plan)} stocks, {len(tokens)} option contracts to fetch.")
    option_quotes = _fetch_quotes(db, "NFO", tokens)

    saved = 0
    for symbol, p in plan.items():
        # A missing contract would give a wrong total, so skip the whole stock.
        if any(t not in option_quotes for _, _, t in p["legs"]):
            skipped.append(symbol)
            continue
        oi = {"CE": {}, "PE": {}}
        for strike, side, token in p["legs"]:
            oi[side][strike] = int(float(option_quotes[token].get("opnInterest") or 0))
        call_total, put_total = sum(oi["CE"].values()), sum(oi["PE"].values())
        if call_total == 0 and put_total == 0:
            skipped.append(symbol)
            continue
        res = max(oi["CE"], key=oi["CE"].get) if call_total else None
        sup = max(oi["PE"], key=oi["PE"].get) if put_total else None

        row = existing.get(symbol)
        if row is None:
            row = FnoOiDaily(trade_date=trade_date, trading_symbol=symbol)
            db.add(row)
        row.expiry = p["expiry"]
        row.spot = p["spot"]
        row.atm_strike = p["atm"]
        row.total_call_oi = call_total
        row.total_put_oi = put_total
        row.diff_pct = diff_percent(call_total, put_total)
        row.resistance_strike = res
        row.resistance_oi = oi["CE"].get(res)
        row.support_strike = sup
        row.support_oi = oi["PE"].get(sup)
        saved += 1

    db.commit()
    return {"trade_date": trade_date, "saved": saved, "skipped": sorted(skipped), "note": None}


# ---------------------------------------------------------------------------
# Reading for the page
# ---------------------------------------------------------------------------

def _num(v):
    return float(v) if v is not None else None


def _change(now_value: int, before: int):
    return round((now_value - before) / before * 100, 2) if before else None


def get_breadth(db: Session, day: date | None = None) -> dict:
    dates = [d for (d,) in db.query(FnoOiDaily.trade_date).distinct()
             .order_by(FnoOiDaily.trade_date.desc()).all()]
    day = day or (dates[0] if dates else None)
    rows = db.query(FnoOiDaily).filter(FnoOiDaily.trade_date == day).all() if day else []

    prev_date = db.query(func.max(FnoOiDaily.trade_date)).filter(FnoOiDaily.trade_date < day).scalar() if day else None
    prev = {r.trading_symbol: r for r in db.query(FnoOiDaily).filter(FnoOiDaily.trade_date == prev_date).all()} \
        if prev_date else {}

    sign = 1 if CALL_HEAVY_IS_BULLISH else -1
    stocks = []
    for r in rows:
        diff = _num(r.diff_pct)
        score = 0 if diff is None else diff * sign
        before = prev.get(r.trading_symbol)
        if before is not None and before.expiry != r.expiry:
            before = None      # different month's contracts — not comparable
        stocks.append({
            "symbol": r.trading_symbol,
            "sentiment": "Bullish" if score > 0 else "Bearish" if score < 0 else "Neutral",
            "spot": _num(r.spot),
            "expiry": r.expiry.isoformat(),
            "total_call_oi": r.total_call_oi,
            "total_put_oi": r.total_put_oi,
            "diff_pct": None if diff is None else abs(diff),
            "resistance": _num(r.resistance_strike),
            "resistance_oi": r.resistance_oi,
            "support": _num(r.support_strike),
            "support_oi": r.support_oi,
            "call_oi_change_pct": _change(r.total_call_oi, before.total_call_oi) if before else None,
            "put_oi_change_pct": _change(r.total_put_oi, before.total_put_oi) if before else None,
        })
    stocks.sort(key=lambda s: (-(s["diff_pct"] or 0), s["symbol"]))

    bullish = [s for s in stocks if s["sentiment"] == "Bullish"]
    bearish = [s for s in stocks if s["sentiment"] == "Bearish"]
    return {
        "date": day.isoformat() if day else None,
        "prev_date": prev_date.isoformat() if prev_date else None,
        "available_dates": [d.isoformat() for d in dates],
        "bullish_count": len(bullish),
        "bearish_count": len(bearish),
        "top_bullish": bullish[:TOP_N],
        "top_bearish": bearish[:TOP_N],
        "stocks": stocks,
    }
