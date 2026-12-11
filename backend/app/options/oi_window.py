"""
oi_window.py — data for the OI Dashboard page (GET /options/oi-window).

Compares the latest 1-minute snapshot with an earlier one and returns, for the
strikes within ATM +/- `width` strikes: total OI now and how much it changed.

The window start is chosen one of three ways:
  * minutes=N      "last N minutes" counted back from the latest snapshot (now)
  * start=HH:MM    an exact time today (used by the page's slider)
  * neither        since the first snapshot of the day (market open)

If today's history does not reach that far back, the earliest snapshot of the
day is used and `start_ts` tells the page what was actually used.
"""

from datetime import datetime, time as dtime, timedelta
from typing import Optional

from app.options.history import HistoryStore, STRIKE_STEP


def _num(v) -> int:
    return int(v) if v is not None else 0


def compute_oi_window(
    store: HistoryStore,
    width: int,
    minutes: Optional[int] = None,
    start: Optional[str] = None,
) -> dict:
    new = store.latest()
    if new is None or not new.get("spot") or new["spot"] <= 0:
        return {"empty": True, "message": "Waiting for today's option data..."}

    day = new["ts"].date()
    todays = [b for b in store.buckets if b["ts"].date() == day]
    first = todays[0]

    if start:
        try:
            hh, mm = start.split(":")
            target = datetime.combine(day, dtime(int(hh), int(mm)))
        except Exception:
            target = first["ts"]
    elif minutes:
        target = new["ts"] - timedelta(minutes=minutes)
    else:
        target = first["ts"]

    old = None
    for b in todays:
        if b["ts"] <= target:
            old = b
        else:
            break
    if old is None:
        old = first

    spot = new["spot"]
    atm = int(round(spot / STRIKE_STEP) * STRIKE_STEP)
    max_dist = width * STRIKE_STEP

    rows = []
    tot = {"ce_oi": 0, "pe_oi": 0, "ce_chg": 0, "pe_chg": 0}
    wall_ce = wall_pe = None
    for strike in sorted(new["strikes"]):
        if abs(strike - atm) > max_dist:
            continue
        n = new["strikes"][strike]
        o = old["strikes"].get(strike) or {}
        ce_oi, pe_oi = _num(n.get("ce_oi")), _num(n.get("pe_oi"))
        ce_chg = ce_oi - o["ce_oi"] if o.get("ce_oi") is not None else 0
        pe_chg = pe_oi - o["pe_oi"] if o.get("pe_oi") is not None else 0
        rows.append({"strike": strike, "ce_oi": ce_oi, "pe_oi": pe_oi,
                     "ce_chg": ce_chg, "pe_chg": pe_chg})
        tot["ce_oi"] += ce_oi
        tot["pe_oi"] += pe_oi
        tot["ce_chg"] += ce_chg
        tot["pe_chg"] += pe_chg
        if wall_ce is None or ce_oi > wall_ce["ce_oi"]:
            wall_ce = rows[-1]
        if wall_pe is None or pe_oi > wall_pe["pe_oi"]:
            wall_pe = rows[-1]

    return {
        "empty": False,
        "expiry": new["expiry"],
        "spot": spot,
        "atm": atm,
        "width": width,
        "open_ts": first["ts"].isoformat(),
        "start_ts": old["ts"].isoformat(),
        "end_ts": new["ts"].isoformat(),
        "strikes": rows,
        "totals": tot,
        "pcr": round(tot["pe_oi"] / tot["ce_oi"], 2) if tot["ce_oi"] > 0 else None,
        "call_wall": wall_ce["strike"] if wall_ce else None,
        "put_wall": wall_pe["strike"] if wall_pe else None,
    }
