"""
guidance.py — the SIMPLE Guidance Engine: it reads the option chain as it is
(open interest, OI change and last traded price) and says whether the chain
looks Bullish / Mild Bullish / Neutral / Mild Bearish / Bearish, from the
option SELLER's point of view. No IV, no skew, no price-direction guessing.

Three readings, each votes -1 / 0 / +1 (only OTM strikes within +/-500 points of
spot, and only options with a real premium):

  1. WALLS       The biggest put-OI strike below spot (support) and the biggest
                 call-OI strike above spot (resistance). Spot closer to support
                 with resistance far away = room to go up = bullish; spot
                 pressed against resistance with support far away = bearish.
  2. POSITIONING OTM PCR (puts below spot / calls above spot), smoothed over the
                 last 5 minutes. High PCR = puts being written = bullish.
                 Its change since the open (09:30 reference) counts too.
  3. FRESH OI    Contracts added/removed in the last 30 minutes on OTM puts vs
                 OTM calls. Put OI growing faster than call OI (or call OI
                 being unwound) = bullish; the reverse = bearish.

Score = sum of the three votes (-3 .. +3):
      +3 BULLISH | +1/+2 MILD BULLISH | 0 NEUTRAL | -1/-2 MILD BEARISH | -3 BEARISH

The engine decides every 5 minutes (the router calls evaluate()).

REMOVED in this version: the fake-spike detector and the selling-opportunity
cards (and the sticky trackers that only served them).
All tunable numbers are in CONSTANTS below.
"""

import logging
from datetime import datetime, date, time as dtime
from statistics import mean
from typing import Dict, List, Optional, Tuple

from app.options.history import HistoryStore, history

logger = logging.getLogger(__name__)

# ============================== CONSTANTS ===================================
EVAL_EVERY_MIN = 5            # full decision cadence (minutes)
SMOOTH_BUCKETS = 5            # 1-minute snapshots averaged for the PCR reading
FRESH_WINDOW_MIN = 30         # look-back for the fresh-OI reading (and the chain's OI-change %)
OPEN_REF_TIME = dtime(9, 30)  # "since open" reference starts here; OI is still settling before

READ_RANGE_PTS = 500          # the three readings use OTM strikes within +/- this of spot
MIN_PREMIUM = 1.0             # ignore options with LTP below this (dead / untraded OI)
DECISION_RANGE_PTS = 1000     # range of strikes that get an OI-change % in the chain table

# reading 1: walls
WALL_SKEW = 0.25              # (dist to resistance - dist to support) / (sum) beyond +-this votes

# reading 2: positioning
PCR_BULL, PCR_BEAR = 1.10, 0.90        # OTM PCR level
PCR_CHG_OPEN = 0.10                    # change since open beyond +-this

# reading 3: fresh OI
FRESH_MIN_PCT = 1.0           # total OI moved must be at least this % of OTM OI
FRESH_SHARE = 0.25            # (put change - call change) / (|put| + |call|) beyond +-this

CONFIRM_CYCLES = 1            # evaluations a NEW label must hold before it is adopted (1 = immediately)
# ============================================================================

BULLISH, MILD_BULLISH, NEUTRAL, MILD_BEARISH, BEARISH = (
    "BULLISH", "MILD BULLISH", "NEUTRAL", "MILD BEARISH", "BEARISH")
ALL_LABELS = (BULLISH, MILD_BULLISH, NEUTRAL, MILD_BEARISH, BEARISH)


# ---------------------------------------------------------------------------
# Chain readings
# ---------------------------------------------------------------------------

def compute_max_pain(strikes: dict) -> Optional[int]:
    """Display only - max pain does not vote."""
    keys = sorted(strikes.keys())
    if not keys:
        return None
    total_oi = sum((strikes[k].get("ce_oi") or 0) + (strikes[k].get("pe_oi") or 0) for k in keys)
    if total_oi <= 0:
        return None
    best, best_loss = None, None
    for target in keys:
        loss = 0
        for s in keys:
            e = strikes[s]
            if target > s:
                loss += (target - s) * (e.get("ce_oi") or 0)
            elif target < s:
                loss += (s - target) * (e.get("pe_oi") or 0)
        if best_loss is None or loss < best_loss:
            best_loss, best = loss, target
    return best


def otm_strikes(b: dict) -> Tuple[List[int], List[int]]:
    """
    (call strikes above spot, put strikes below spot) within READ_RANGE_PTS that
    have OI and a real premium (LTP >= MIN_PREMIUM). Strikes are decided from the
    given bucket's own spot.
    """
    spot, strikes = b["spot"], b["strikes"]
    ces, pes = [], []
    for k, e in strikes.items():
        if spot < k <= spot + READ_RANGE_PTS:
            ltp = e.get("ce_ltp")
            if (e.get("ce_oi") or 0) > 0 and ltp is not None and ltp >= MIN_PREMIUM:
                ces.append(k)
        elif spot - READ_RANGE_PTS <= k < spot:
            ltp = e.get("pe_ltp")
            if (e.get("pe_oi") or 0) > 0 and ltp is not None and ltp >= MIN_PREMIUM:
                pes.append(k)
    return ces, pes


def otm_pcr(b: dict) -> Optional[float]:
    """OTM-only PCR: PE OI of OTM puts / CE OI of OTM calls. None if no OTM call OI."""
    ces, pes = otm_strikes(b)
    ce_oi = sum(b["strikes"][k].get("ce_oi") or 0 for k in ces)
    pe_oi = sum(b["strikes"][k].get("pe_oi") or 0 for k in pes)
    return (pe_oi / ce_oi) if ce_oi > 0 else None


def oi_walls(b: dict) -> Tuple[Optional[Tuple[int, int]], Optional[Tuple[int, int]]]:
    """((support strike, its PE OI), (resistance strike, its CE OI)); the biggest OI wins,
    ties go to the strike nearest spot."""
    spot, strikes = b["spot"], b["strikes"]
    ces, pes = otm_strikes(b)
    sup = res = None
    if pes:
        k = max(pes, key=lambda s: (strikes[s].get("pe_oi") or 0, -abs(spot - s)))
        sup = (k, int(strikes[k].get("pe_oi") or 0))
    if ces:
        k = max(ces, key=lambda s: (strikes[s].get("ce_oi") or 0, -abs(s - spot)))
        res = (k, int(strikes[k].get("ce_oi") or 0))
    return sup, res


def fresh_oi(new: dict, old: dict) -> Optional[dict]:
    """OI added(+)/removed(-) on OTM puts and OTM calls between `old` and `new`."""
    ces, pes = otm_strikes(new)
    put_chg = call_chg = base = 0
    for k in pes:
        o = old["strikes"].get(k)
        if o and o.get("pe_oi") is not None:
            put_chg += (new["strikes"][k].get("pe_oi") or 0) - o["pe_oi"]
            base += o["pe_oi"]
    for k in ces:
        o = old["strikes"].get(k)
        if o and o.get("ce_oi") is not None:
            call_chg += (new["strikes"][k].get("ce_oi") or 0) - o["ce_oi"]
            base += o["ce_oi"]
    if base <= 0:
        return None
    moved = abs(put_chg) + abs(call_chg)
    return {"put_chg": int(put_chg), "call_chg": int(call_chg), "base": int(base),
            "moved_pct": moved / base * 100.0,
            "share": ((put_chg - call_chg) / moved) if moved > 0 else 0.0}


def strike_oi_changes(new: dict, old: dict) -> dict:
    """Per-strike OI % change for the option-chain table (no buy/sell labels)."""
    out = {}
    spot = new["spot"]
    for strike, e in new["strikes"].items():
        if abs(strike - spot) > DECISION_RANGE_PTS:
            continue
        o = old["strikes"].get(strike)
        if not o:
            continue
        row = {}
        for side in ("ce", "pe"):
            a, b0 = e.get(f"{side}_oi"), o.get(f"{side}_oi")
            if a is None or not b0 or b0 <= 0:
                row[side] = None
            else:
                row[side] = {"label": None, "css": None, "vote": 0,
                             "oi_chg_pct": round((a - b0) / b0 * 100.0, 2)}
        if row["ce"] or row["pe"]:
            out[strike] = row
    return out


def label_for(score: int) -> str:
    if score >= 3:
        return BULLISH
    if score >= 1:
        return MILD_BULLISH
    if score <= -3:
        return BEARISH
    if score <= -1:
        return MILD_BEARISH
    return NEUTRAL


def bias_confidence(score: int) -> int:
    """How many of the three readings point the same way, as a percentage."""
    return 50 if score == 0 else int(round(abs(score) / 3.0 * 100))


def _fmt_qty(n: float) -> str:
    sign = "-" if n < 0 else "+"
    n = abs(n)
    if n >= 1_00_000:
        return f"{sign}{n / 1_00_000:.1f}L"
    if n >= 1_000:
        return f"{sign}{n / 1_000:.0f}K"
    return f"{sign}{n:.0f}"


# ---------------------------------------------------------------------------
# The engine
# ---------------------------------------------------------------------------

def _vote_str(v: int) -> str:
    return "bull" if v > 0 else "bear" if v < 0 else "neut"


def _sig(name: str, v: int, value: str, note: str) -> dict:
    return {"name": name, "vote": _vote_str(v), "value": value, "note": note}


class GuidanceEngine:
    def __init__(self, store: HistoryStore):
        self.store = store
        self.bias = NEUTRAL
        self.bias_since: Optional[datetime] = None
        self.pending: Optional[str] = None
        self.pending_count = 0
        self.last_metrics: Optional[dict] = None
        self._open_pcr: Optional[Tuple[date, float]] = None      # (day, OTM PCR near the open)
        self.result: dict = self._warming("Waiting for market data...", None)

    # ----- state helpers ----------------------------------------------------
    def reset_for_new_day(self) -> None:
        self.bias, self.bias_since = NEUTRAL, None
        self.pending, self.pending_count = None, 0
        self.last_metrics = None
        self._open_pcr = None
        self.result = self._warming("New trading day - collecting data...", None)

    def restore(self, bias, pending, pending_count, since) -> None:
        """Re-applies the last saved decision after a server restart."""
        if bias in ALL_LABELS:
            self.bias = bias
        self.pending = pending if pending in ALL_LABELS else None
        self.pending_count = pending_count or 0
        self.bias_since = since

    def _warming(self, message: str, new: Optional[dict]) -> dict:
        return {
            "warming_up": True, "message": message,
            "score": 0, "raw_bias": self.bias, "bias": self.bias, "confidence": 0,
            "pending_bias": None, "pending_count": 0, "confirm_cycles": CONFIRM_CYCLES,
            "bias_since": None,
            "spot": new["spot"] if new else 0.0,
            "expiry": new["expiry"] if new else None,
            "pcr": None, "max_pain": None, "iv_skew": None, "atm_iv": None,
            "expected_move": None,
            "signals": [], "flags": [], "strike_signals": {},
            "evaluated_at": new["ts"].isoformat() if new else None,
            "window_min": None,
            "history_minutes": self.store.minutes_of_data(),
            "readings": None,
        }

    def _pcr_at_open(self, now_ts: datetime) -> Optional[float]:
        """Average OTM PCR over the first SMOOTH_BUCKETS buckets at/after OPEN_REF_TIME."""
        day = now_ts.date()
        if self._open_pcr and self._open_pcr[0] == day:
            return self._open_pcr[1]
        start = datetime.combine(day, OPEN_REF_TIME)
        ref = [b for b in self.store.buckets if b["ts"] >= start and b["ts"].date() == day]
        if len(ref) < SMOOTH_BUCKETS:
            return None
        vals = [v for v in (otm_pcr(b) for b in ref[:SMOOTH_BUCKETS]) if v is not None]
        if not vals:
            return None
        self._open_pcr = (day, round(mean(vals), 3))
        return self._open_pcr[1]

    def _update_bias(self, proposed: str, ts: datetime) -> bool:
        if self.bias_since is None:
            self.bias_since = ts
        if proposed == self.bias:
            self.pending, self.pending_count = None, 0
            return False
        if proposed == self.pending:
            self.pending_count += 1
        else:
            self.pending, self.pending_count = proposed, 1
        if self.pending_count >= CONFIRM_CYCLES:
            self.bias, self.bias_since = proposed, ts
            self.pending, self.pending_count = None, 0
            return True
        return False

    # ----- full decision (every 5 minutes) -------------------------------------
    def evaluate(self) -> dict:
        new = self.store.latest()
        if new is None or new["spot"] <= 0:
            self.result = self._warming("Waiting for the first market snapshot...", new)
            return self.result

        pair = self.store.lookback(new, FRESH_WINDOW_MIN)
        if pair is None:
            self.result = self._warming(
                f"Collecting history ({self.store.minutes_of_data()} min so far) - "
                f"the first decision needs a few minutes of data.", new)
            return self.result
        old, win = pair

        spot = new["spot"]
        signals: List[dict] = []
        score = 0

        # 1) WALLS - where is spot between the biggest put wall and the biggest call wall?
        sup, res_ = oi_walls(new)
        if sup and res_:
            d_sup, d_res = spot - sup[0], res_[0] - spot
            tot = d_sup + d_res
            r = (d_res - d_sup) / tot if tot > 0 else 0.0
            if r >= WALL_SKEW:
                v, note = 1, f"Spot {d_sup:.0f} pts above support, {d_res:.0f} below resistance - room to rise"
            elif r <= -WALL_SKEW:
                v, note = -1, f"Spot {d_res:.0f} pts under resistance, {d_sup:.0f} above support - capped"
            else:
                v, note = 0, f"Spot mid-range ({d_sup:.0f} pts from support, {d_res:.0f} from resistance)"
            val = f"Sup {sup[0]} ({_fmt_qty(sup[1])[1:]}) / Res {res_[0]} ({_fmt_qty(res_[1])[1:]})"
        else:
            v, note, val = 0, "No OTM OI walls found yet", "-"
        score += v
        signals.append(_sig("OI Walls", v, val, note))

        # 2) POSITIONING - OTM PCR level and its change since the open
        recent = [otm_pcr(b) for b in self.store.recent(SMOOTH_BUCKETS)]
        recent = [x for x in recent if x is not None]
        pcr = round(mean(recent), 3) if recent else None
        pcr_open = self._pcr_at_open(new["ts"])
        pcr_chg = round(pcr - pcr_open, 3) if (pcr is not None and pcr_open is not None) else None
        if pcr is None:
            v, note, val = 0, "No OTM OI data yet", "-"
        else:
            lvl = 1 if pcr >= PCR_BULL else -1 if pcr <= PCR_BEAR else 0
            chg = 0 if pcr_chg is None else (1 if pcr_chg >= PCR_CHG_OPEN else -1 if pcr_chg <= -PCR_CHG_OPEN else 0)
            v = max(-1, min(1, lvl + chg))
            lvl_txt = "puts heavier than calls" if lvl > 0 else "calls heavier than puts" if lvl < 0 else "balanced"
            chg_txt = ("open reference not ready" if pcr_chg is None
                       else f"{pcr_chg:+.2f} since open")
            note = f"{lvl_txt}; {chg_txt}"
            val = f"{pcr:.2f}"
        score += v
        signals.append(_sig("OTM PCR", v, val, note))

        # 3) FRESH OI - who added contracts in the last window?
        fr = fresh_oi(new, old)
        if new["ts"].time() < OPEN_REF_TIME:
            v, note, val = 0, "OI still settling before 09:30 - not voting yet", "-"
        elif fr is None:
            v, note, val = 0, "No OTM OI data yet", "-"
        else:
            val = f"Puts {_fmt_qty(fr['put_chg'])} / Calls {_fmt_qty(fr['call_chg'])}"
            if fr["moved_pct"] < FRESH_MIN_PCT:
                v, note = 0, f"Little change ({fr['moved_pct']:.1f}% of OTM OI in {win} min)"
            elif fr["share"] >= FRESH_SHARE:
                v, note = 1, f"Puts gaining on calls in {win} min (put OI building or call OI unwinding)"
            elif fr["share"] <= -FRESH_SHARE:
                v, note = -1, f"Calls gaining on puts in {win} min (call OI building or put OI unwinding)"
            else:
                v, note = 0, f"Both sides moving together in {win} min"
        score += v
        signals.append(_sig("Fresh OI", v, val, note))

        # info only: max pain does not vote
        mp = compute_max_pain(new["strikes"])
        signals.append(_sig("Max Pain", 0, str(mp) if mp else "-", "Info only - does not vote"))

        proposed = label_for(score)
        self._update_bias(proposed, new["ts"])

        sigs = strike_oi_changes(new, old)
        readings = {
            "support": sup[0] if sup else None, "resistance": res_[0] if res_ else None,
            "pcr": pcr, "pcr_open": pcr_open, "pcr_chg_open": pcr_chg,
            "fresh_put_chg": fr["put_chg"] if fr else None,
            "fresh_call_chg": fr["call_chg"] if fr else None,
        }
        out = {
            "warming_up": False, "message": None,
            "score": score, "raw_bias": proposed, "bias": self.bias,
            "confidence": bias_confidence(score),
            "pending_bias": self.pending, "pending_count": self.pending_count,
            "confirm_cycles": CONFIRM_CYCLES,
            "bias_since": self.bias_since.isoformat() if self.bias_since else None,
            "spot": spot, "expiry": new["expiry"],
            "pcr": pcr, "max_pain": mp, "iv_skew": None, "atm_iv": None, "expected_move": None,
            "signals": signals, "flags": [],
            "strike_signals": {str(k): v for k, v in sigs.items()},
            "evaluated_at": new["ts"].isoformat(),
            "window_min": win,
            "history_minutes": self.store.minutes_of_data(),
            "readings": readings,
        }
        self.result = out
        self.last_metrics = {"spot": spot, "pcr": pcr, "max_pain": mp}
        return out


# One shared engine for the whole app.
engine = GuidanceEngine(history)
