/**
 * OiDashboard — NIFTY open interest and OI change by strike.
 * Opened from the "OI Dashboard" button on the Option Dashboard.
 *
 * Data: GET /options/oi-window (polled every 10 s). "Last N mins" always
 * counts back from the current time; the slider picks an exact start time.
 * Every figure (totals, PCR, OI walls) is for ATM +/- the chosen strikes only.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { optionsApi } from "../api";

const WIDTHS = [5, 10, 15, 20];
const WIDTH_KEY = "opt.strikeWidth";          // shared with the Option Dashboard
const POLL_MS = 10_000;
const STEP = 50;

const CHIPS = [
  { id: "5",    label: "Last 5 mins",  short: "5 min",  minutes: 5 },
  { id: "10",   label: "Last 10 mins", short: "10 min", minutes: 10 },
  { id: "15",   label: "Last 15 mins", short: "15 min", minutes: 15 },
  { id: "30",   label: "Last 30 mins", short: "30 min", minutes: 30 },
  { id: "60",   label: "Last 1 hr",    short: "1 hr",   minutes: 60 },
  { id: "120",  label: "Last 2 hrs",   short: "2 hrs",  minutes: 120 },
  { id: "180",  label: "Last 3 hrs",   short: "3 hrs",  minutes: 180 },
  { id: "full", label: "Full day",     short: "Full day", minutes: null },
];

function loadWidth() {
  try {
    const v = Number(localStorage.getItem(WIDTH_KEY));
    return WIDTHS.includes(v) ? v : 10;
  } catch (_) { return 10; }
}

/* ---------- formatting ---------- */

function fmtQty(v) {                           // 13.47L, 1.24Cr, 45K
  const a = Math.abs(v);
  if (a >= 1e7) return `${(a / 1e7).toFixed(2)}Cr`;
  if (a >= 1e5) return `${(a / 1e5).toFixed(a >= 1e6 ? 1 : 2)}L`;
  if (a >= 1e3) return `${(a / 1e3).toFixed(0)}K`;
  return String(Math.round(a));
}
const fmtSigned = (v) => `${v < 0 ? "-" : "+"}${fmtQty(v)}`;

function fmtAxis(v) {
  if (v === 0) return "0";
  if (v >= 1e7) return `${+(v / 1e7).toFixed(2)}Cr`;
  if (v >= 1e5) return `${+(v / 1e5).toFixed(1)}L`;
  return `${+(v / 1e3).toFixed(0)}K`;
}

function clock(iso) {                          // "2026-12-07T13:00:00" -> "1:00 PM"
  if (!iso) return "";
  const h = Number(iso.slice(11, 13)), m = iso.slice(14, 16);
  return `${h % 12 || 12}:${m} ${h >= 12 ? "PM" : "AM"}`;
}
const minOfDay = (iso) => Number(iso.slice(11, 13)) * 60 + Number(iso.slice(14, 16));
const hhmm = (min) => `${Math.floor(min / 60)}:${String(min % 60).padStart(2, "0")}`;

/** Smallest "round" number >= x (1.2 / 2 / 2.4 / 4 / 6 / 8 / 10 x power of ten), quarters stay tidy. */
function niceCeil(x) {
  if (x <= 0) return 1;
  const exp = Math.pow(10, Math.floor(Math.log10(x)));
  for (const m of [1.2, 2, 2.4, 4, 6, 8, 10]) if (m * exp >= x) return m * exp;
  return 10 * exp;
}

/* ---------- page ---------- */

export default function OiDashboard({ onBack }) {
  const [width, setWidthState] = useState(loadWidth);
  const [mode, setMode] = useState({ kind: "chip", id: "full" });   // or { kind: "custom", start: "10:30" }
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [sel, setSel] = useState(null);
  const [slider, setSlider] = useState(null);       // live value while dragging

  const setWidth = (w) => {
    setWidthState(w);
    try { localStorage.setItem(WIDTH_KEY, String(w)); } catch (_) {}
  };

  /* fetch now, then every 10 s; the debounce keeps slider drags from flooding the API */
  const modeRef = useRef(mode);
  modeRef.current = mode;
  useEffect(() => {
    let alive = true;
    let ctrl = null;
    const load = () => {
      ctrl?.abort();
      ctrl = new AbortController();
      const m = modeRef.current;
      const args = { width };
      if (m.kind === "custom") args.start = m.start;
      else args.minutes = CHIPS.find((c) => c.id === m.id)?.minutes || null;
      optionsApi.getOiWindow(args, ctrl.signal)
        .then((d) => { if (alive) { setData(d); setError(null); } })
        .catch((e) => { if (alive && e.name !== "AbortError") setError(e.message); });
    };
    const first = setTimeout(load, 250);
    const timer = setInterval(load, POLL_MS);
    return () => { alive = false; clearTimeout(first); clearInterval(timer); ctrl?.abort(); };
  }, [width, mode]);

  const view = useMemo(() => buildView(data), [data]);

  /* phones: the two charts scroll sideways together, and start centred on the spot price */
  const scrollA = useRef(null);
  const scrollB = useRef(null);
  const centred = useRef(false);
  const syncing = useRef(false);
  const hasView = !!view;
  useEffect(() => {
    if (!hasView || centred.current) return;
    const a = scrollA.current;
    if (!a) return;
    const x = (view.spotLeft / 100) * a.scrollWidth - a.clientWidth / 2;
    a.scrollLeft = Math.max(0, x);
    if (scrollB.current) scrollB.current.scrollLeft = a.scrollLeft;
    centred.current = true;
  }, [hasView, view]);
  const syncScroll = (from, to) => () => {
    if (syncing.current) { syncing.current = false; return; }
    if (to.current && from.current && to.current.scrollLeft !== from.current.scrollLeft) {
      syncing.current = true;
      to.current.scrollLeft = from.current.scrollLeft;
    }
  };
  const selStrike = view && view.rows.some((r) => r.strike === sel) ? sel : view?.callWall;
  const selRow = view?.rows.find((r) => r.strike === selStrike);

  /* slider: value = minutes after the first snapshot of the day */
  const openMin = data && !data.empty ? minOfDay(data.open_ts) : 0;
  const nowMin = data && !data.empty ? minOfDay(data.end_ts) : 0;
  const startMin = data && !data.empty ? minOfDay(data.start_ts) : 0;
  const maxOffset = Math.max(1, nowMin - openMin - 1);
  const offset = slider ?? Math.min(startMin - openMin, maxOffset);
  const fillPct = (offset / maxOffset) * 100;

  const commitSlider = () => {
    if (slider != null) setMode({ kind: "custom", start: hhmm(openMin + slider) });
    setSlider(null);
  };

  return (
    <div className="opt-dashboard oi-page">
      <div className="oi-top">
        <div className="oi-top__left">
          <button type="button" className="oi-back" onClick={onBack}>
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M10 3L5 8l5 5" /></svg>
            Option Dashboard
          </button>
          <h1 className="oi-title">NIFTY OI change</h1>
          {data && !data.empty && (
            <span className="muted small">{dayLabel(data.end_ts)} · expiry {data.expiry}</span>
          )}
        </div>
        <div className="oi-top__right">
          <label className="opt-width-picker" title="Strikes shown above and below ATM">
            <span>Strikes above and below ATM</span>
            <select value={width} onChange={(e) => setWidth(Number(e.target.value))}>
              {WIDTHS.map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </label>
          <span className="oi-live"><span className="oi-live__dot" />Live</span>
        </div>
      </div>

      {error && <div className="oi-note oi-note--err">Could not load OI data: {error}</div>}
      {!view && !error && <div className="oi-note">Loading OI data…</div>}
      {data?.empty && <div className="oi-note">{data.message} Start the option stream during market hours to see OI here.</div>}

      {view && (
        <>
          <div className="oi-ledger">
            <Stat label="Call OI change" value={fmtSigned(data.totals.ce_chg)} tone="call" sub={`ATM ±${width} strikes`} />
            <Stat label="Put OI change" value={fmtSigned(data.totals.pe_chg)} tone="put" sub={`ATM ±${width} strikes`} />
            <Stat
              label="Net build"
              value={fmtSigned(data.totals.pe_chg - data.totals.ce_chg)}
              tone={data.totals.pe_chg - data.totals.ce_chg >= 0 ? "put" : "call"}
              sub={data.totals.pe_chg - data.totals.ce_chg >= 0 ? "Puts ahead of calls" : "Calls ahead of puts"}
            />
            <Stat
              label="PCR"
              value={data.pcr != null ? data.pcr.toFixed(2) : "—"}
              sub={data.pcr == null ? "" : data.pcr < 0.85 ? "Bearish" : data.pcr > 1.15 ? "Bullish" : "Neutral"}
            />
            <Stat label="OI walls" value={`${data.call_wall} / ${data.put_wall}`} sub="Call wall / put wall" />
          </div>

          <section className="oi-card">
            <h2 className="oi-card__title">Open interest by strike</h2>
            <div className="oi-legend">
              <span><i className="oi-sw oi-sw--put" />Put OI</span>
              <span><i className="oi-sw oi-sw--call" />Call OI</span>
              <span><i className="oi-sw oi-sw--add" />Added in this window</span>
              <span><i className="oi-sw oi-sw--rem" />Removed in this window</span>
              <span><i className="oi-sw oi-sw--spot" />NIFTY spot</span>
            </div>

            <div className="oi-chartrow">
             <div className="oi-yaxis" aria-hidden="true">
               <div className="oi-yaxis__plot">
                 {view.ticks.map((t) => (
                   <span key={t.pos} className="oi-yaxis__lbl" style={{ bottom: `${t.pos}%` }}>{t.label}</span>
                 ))}
               </div>
             </div>
             <div className="oi-scroll" ref={scrollA} onScroll={syncScroll(scrollA, scrollB)}>
              <div className="oi-plotwrap" style={{ "--n": view.rows.length }}>
                <div className="oi-plot">
                  {view.ticks.map((t) => (
                    <div key={t.pos} className="oi-grid" style={{ bottom: `${t.pos}%` }} />
                  ))}
                  <div className="oi-cols">
                    {view.rows.map((r) => (
                      <button
                        key={r.strike}
                        type="button"
                        className={`oi-col${r.strike === selStrike ? " oi-col--sel" : ""}`}
                        onClick={() => setSel(r.strike)}
                        aria-pressed={r.strike === selStrike}
                        aria-label={`${r.strike} strike. Call OI ${fmtQty(r.ce_oi)}, put OI ${fmtQty(r.pe_oi)}`}
                      >
                        <Bar side="call" b={r.ceBar} />
                        <Bar side="put" b={r.peBar} />
                      </button>
                    ))}
                  </div>
                  <div className="oi-spot" style={{ left: `${view.spotLeft}%` }}>
                    <span className="oi-spot__tag">NIFTY {data.spot.toLocaleString("en-IN", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}</span>
                  </div>
                </div>
                <div className="oi-axis">
                  {view.rows.map((r, i) => (
                    <div key={r.strike} className="oi-axis__cell">
                      <span className={r.strike === data.atm ? "oi-axis__lbl oi-axis__lbl--atm" : "oi-axis__lbl"}>
                        {i % view.every === 0 || r.strike === data.atm ? r.strike : ""}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
             </div>
            </div>

            <div className="oi-range">
              <span className="oi-range__time">{clock(data.start_ts)}</span>
              <span className="oi-range__cap">Start time</span>
              <input
                type="range"
                className="oi-slider"
                min={0}
                max={maxOffset}
                step={1}
                value={offset}
                style={{ "--fill": `${fillPct}%` }}
                aria-label="Start time of the change window"
                onChange={(e) => setSlider(Number(e.target.value))}
                onPointerUp={commitSlider}
                onKeyUp={commitSlider}
                onBlur={commitSlider}
              />
              <span className="oi-range__time oi-range__time--end">{clock(data.end_ts)} (now)</span>
            </div>
            <div className="oi-chips">
              {CHIPS.map((c) => {
                const active = mode.kind === "chip" && mode.id === c.id;
                return (
                  <button
                    key={c.id}
                    type="button"
                    className={`oi-chip${active ? " oi-chip--on" : ""}`}
                    aria-pressed={active}
                    onClick={() => { setSlider(null); setMode({ kind: "chip", id: c.id }); }}
                  >
                    <span className="oi-chip__long">{c.label}</span>
                    <span className="oi-chip__short">{c.short}</span>
                  </button>
                );
              })}
            </div>
          </section>

          <section className="oi-card">
            <div className="oi-card__head">
              <h2 className="oi-card__title">What changed at each strike</h2>
              <span className="muted small">Change from {clock(data.start_ts)} to {clock(data.end_ts)}</span>
            </div>
            <div className="oi-chartrow oi-chartrow--div">
             <div className="oi-yaxis" aria-hidden="true">
               <div className="oi-yaxis__plot oi-yaxis__plot--div">
                 <span className="oi-yaxis__lbl oi-yaxis__lbl--top">{fmtAxis(view.divMax)}</span>
                 <span className="oi-yaxis__lbl oi-yaxis__lbl--bot">-{fmtAxis(view.divMax)}</span>
               </div>
             </div>
             <div className="oi-scroll" ref={scrollB} onScroll={syncScroll(scrollB, scrollA)}>
              <div className="oi-plotwrap" style={{ "--n": view.rows.length }}>
                <div className="oi-plot oi-plot--div">
                  <div className="oi-zero" />
                  <div className="oi-cols">
                    {view.rows.map((r) => (
                      <div key={r.strike} className={`oi-col oi-col--static${r.strike === selStrike ? " oi-col--sel" : ""}`}>
                        <DivBar side="call" up={r.ceDiv.up} down={r.ceDiv.down} />
                        <DivBar side="put" up={r.peDiv.up} down={r.peDiv.down} />
                      </div>
                    ))}
                  </div>
                </div>
              </div>
             </div>
            </div>
            <p className="oi-swipehint">Swipe the chart sideways to see more strikes. Tap a bar for its numbers.</p>

            {selRow && (
              <div className="oi-readout">
                <span className="oi-readout__strike">{selRow.strike}</span>
                <span><b className="oi-call">Call OI</b> {fmtQty(selRow.ce_oi)} <span className="muted">({fmtSigned(selRow.ce_chg)})</span></span>
                <span><b className="oi-put">Put OI</b> {fmtQty(selRow.pe_oi)} <span className="muted">({fmtSigned(selRow.pe_chg)})</span></span>
                <span className="muted small">{readoutNote(selRow)}</span>
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
}

/* ---------- pieces ---------- */

function Stat({ label, value, sub, tone }) {
  return (
    <div className="oi-stat">
      <span className="oi-stat__label">{label}</span>
      <span className={`oi-stat__value${tone ? ` oi-${tone}` : ""}`}>{value}</span>
      {sub ? <span className="oi-stat__sub">{sub}</span> : null}
    </div>
  );
}

function Bar({ side, b }) {
  return (
    <div className="oi-bar">
      <div className={`oi-seg oi-seg--${side}`} style={{ height: `${b.solid}%` }} />
      <div className={`oi-seg oi-seg--${side}-add`} style={{ height: `${b.inc}%` }} />
      <div className={`oi-seg oi-seg--${side}-rem`} style={{ height: `${b.dec}%` }} />
    </div>
  );
}

function DivBar({ side, up, down }) {
  return (
    <div className="oi-dbar">
      <div className={`oi-dbar__up oi-seg--${side}-add`} style={{ height: `${up}%` }} />
      <div className={`oi-dbar__down oi-seg--${side}-rem`} style={{ height: `${down}%` }} />
    </div>
  );
}

/* ---------- derived chart numbers ---------- */

function dayLabel(iso) {
  try {
    return new Date(iso.slice(0, 10) + "T00:00:00").toLocaleDateString("en-IN", {
      weekday: "long", day: "numeric", month: "long",
    });
  } catch (_) { return ""; }
}

function readoutNote(r) {
  if (r.ce_chg + r.pe_chg <= 0) return "Positions are being closed at this strike.";
  return r.ce_chg > r.pe_chg
    ? "Calls are being added faster than puts here."
    : "Puts are being added faster than calls here.";
}

function buildView(d) {
  if (!d || d.empty || !d.strikes?.length) return null;
  const rows = d.strikes;

  let top = 0, divTop = 0;
  rows.forEach((r) => {
    top = Math.max(top, r.ce_oi + Math.max(-r.ce_chg, 0), r.pe_oi + Math.max(-r.pe_chg, 0));
    divTop = Math.max(divTop, Math.abs(r.ce_chg), Math.abs(r.pe_chg));
  });
  const axisMax = niceCeil(top * 1.04);
  const divMax = niceCeil(Math.max(divTop, 1) * 1.04);

  const bar = (oi, chg) => {
    const inc = Math.max(chg, 0), dec = Math.max(-chg, 0);
    return {
      solid: ((oi - inc) / axisMax) * 100,
      inc: (inc / axisMax) * 100,
      dec: (dec / axisMax) * 100,
    };
  };
  const div = (chg) => ({
    up: (Math.max(chg, 0) / divMax) * 48,
    down: (Math.max(-chg, 0) / divMax) * 48,
  });

  const out = rows.map((r) => ({
    ...r,
    ceBar: bar(r.ce_oi, r.ce_chg),
    peBar: bar(r.pe_oi, r.pe_chg),
    ceDiv: div(r.ce_chg),
    peDiv: div(r.pe_chg),
  }));

  const first = rows[0].strike;
  const spotLeft = Math.min(100, Math.max(0, (((d.spot - first) / STEP + 0.5) / rows.length) * 100));

  return {
    rows: out,
    callWall: d.call_wall,
    divMax,
    spotLeft,
    every: rows.length > 21 ? 2 : 1,
    ticks: [0, 1, 2, 3, 4].map((n) => ({ pos: n * 25, label: fmtAxis((axisMax * n) / 4) })),
  };
}
