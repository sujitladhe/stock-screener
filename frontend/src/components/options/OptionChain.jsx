/**
 * OptionChain — 9-column option chain table.
 * Columns: CE Signal | CE OI bar | CE Vol+VOI | CE LTP | STRIKE | PE LTP | PE Vol+VOI | PE OI bar | PE Signal
 *
 * Prices / OI / volume are live. The signal badges and the OI-change % come
 * from the server engine (per-strike price-vs-OI change over the look-back
 * window) so they stay stable between 5-minute decisions.
 *
 * Props: { chainData, guidance }
 */

import { useEffect, useMemo, useRef, useState } from "react";

/** true on phones (≤720px wide) */
function useIsMobile() {
  const q = "(max-width: 720px)";
  const [m, setM] = useState(() => typeof window !== "undefined" && window.matchMedia(q).matches);
  useEffect(() => {
    const mq = window.matchMedia(q);
    const on = () => setM(mq.matches);
    on();
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  return m;
}

function chgText(sig) {
  if (sig?.oi_chg_pct == null) return null;
  return `${sig.oi_chg_pct > 0 ? "+" : ""}${sig.oi_chg_pct.toFixed(1)}%`;
}


function OIBar({ oi, maxOI, side }) {
  const pct = maxOI > 0 ? (oi / maxOI) * 100 : 0;
  return (
    <div className="opt-oi-wrap">
      <span className="opt-oi-num">{fmtOI(oi)}</span>
      <div className={`opt-oi-bar opt-oi-bar--${side}`} style={{ "--pct": `${pct}%` }} />
    </div>
  );
}

function SignalBadge({ cls, label }) {
  if (!cls || !label) return <span className="opt-sig opt-sig--empty">—</span>;
  return <span className={`opt-sig opt-sig--${cls}`}>{label}</span>;
}

function fmtOI(v) {
  if (!v) return "—";
  if (v >= 1_00_00_000) return `${(v / 1_00_00_000).toFixed(1)}Cr`;
  if (v >= 1_00_000)    return `${(v / 1_00_000).toFixed(1)}L`;
  if (v >= 1_000)       return `${(v / 1_000).toFixed(0)}K`;
  return String(v);
}

function fmtLTP(v) {
  if (!v) return "—";
  return v.toFixed(2);
}

function fmtVOI(v) {
  if (v == null) return null;
  return v.toFixed(2);
}

export default function OptionChain({ chainData, guidance }) {
  const { strikes = {}, atm = 0 } = chainData;
  const strikeSignals = guidance?.strikeSignals || {};
  const isMobile = useIsMobile();
  const [expanded, setExpanded] = useState(null);
  const bodyRef = useRef(null);
  const centered = useRef(false);

  const sortedStrikes = useMemo(
    () => Object.keys(strikes).map(Number).sort((a, b) => b - a),
    [strikes]
  );

  const maxCeOI = useMemo(
    () => Math.max(...sortedStrikes.map((s) => strikes[s]?.ce?.oi || 0), 1),
    [sortedStrikes, strikes]
  );
  const maxPeOI = useMemo(
    () => Math.max(...sortedStrikes.map((s) => strikes[s]?.pe?.oi || 0), 1),
    [sortedStrikes, strikes]
  );

  // On phones, scroll the ATM row into the middle once when data first arrives
  const hasRows = sortedStrikes.length > 0;
  useEffect(() => {
    if (!isMobile || !hasRows || centered.current) return;
    const body = bodyRef.current;
    const row = body?.querySelector(".opt-mrow--atm");
    if (!body || !row) return;
    body.scrollTop = row.offsetTop - body.clientHeight / 2 + row.offsetHeight / 2;
    centered.current = true;
  }, [isMobile, hasRows, atm]);

  if (sortedStrikes.length === 0) {
    return <div className="opt-chain-empty">Waiting for option chain data…</div>;
  }

  if (isMobile) {
    return (
      <div className="opt-chain-wrap opt-chain-wrap--m">
        <div className="opt-mhdr">
          <span className="opt-mhdr__ce">Calls (CE)</span>
          <span className="opt-mhdr__k">Strike</span>
          <span className="opt-mhdr__pe">Puts (PE)</span>
        </div>
        <div className="opt-mbody" ref={bodyRef}>
          {sortedStrikes.map((strike) => {
            const ce = strikes[strike]?.ce;
            const pe = strikes[strike]?.pe;
            const ceSig = strikeSignals[strike]?.ce;
            const peSig = strikeSignals[strike]?.pe;
            const isAtm = strike === atm;
            const open = expanded === strike;
            const cePct = maxCeOI > 0 ? ((ce?.oi || 0) / maxCeOI) * 100 : 0;
            const pePct = maxPeOI > 0 ? ((pe?.oi || 0) / maxPeOI) * 100 : 0;
            const ceC = chgText(ceSig), peC = chgText(peSig);
            return (
              <div key={strike} className={`opt-mrow${isAtm ? " opt-mrow--atm" : ""}${open ? " opt-mrow--open" : ""}`}>
                <button
                  type="button"
                  className="opt-mrow__main"
                  aria-expanded={open}
                  aria-label={`Strike ${strike}. Tap for details`}
                  onClick={() => setExpanded(open ? null : strike)}
                >
                  <span className="opt-m-oi opt-m-oi--ce" style={{ "--pct": `${cePct}%` }}>
                    <span className="opt-m-oi__num">{fmtOI(ce?.oi)}</span>
                    {ceC && <span className={`opt-oi-chg ${ceSig.oi_chg_pct >= 0 ? "up" : "dn"}`}>{ceC}</span>}
                  </span>
                  <span className="opt-m-ltp opt-m-ltp--ce">{fmtLTP(ce?.ltp)}</span>
                  <span className="opt-m-strike">
                    {strike}
                    {isAtm && <span className="opt-atm-tag">ATM</span>}
                  </span>
                  <span className="opt-m-ltp opt-m-ltp--pe">{fmtLTP(pe?.ltp)}</span>
                  <span className="opt-m-oi opt-m-oi--pe" style={{ "--pct": `${pePct}%` }}>
                    <span className="opt-m-oi__num">{fmtOI(pe?.oi)}</span>
                    {peC && <span className={`opt-oi-chg ${peSig.oi_chg_pct >= 0 ? "up" : "dn"}`}>{peC}</span>}
                  </span>
                </button>
                {open && (
                  <div className="opt-mdetail">
                    <div className="opt-mdetail__col">
                      <span className="opt-mdetail__side opt-mdetail__side--ce">Call</span>
                      <span>Volume <b>{fmtOI(ce?.volume)}</b></span>
                      <span>Volume / OI <b className={ce?.voi > 0.5 ? "opt-voi--hot" : ""}>{fmtVOI(ce?.voi) ?? "—"}</b></span>
                      {ceSig?.label && <SignalBadge cls={ceSig.css} label={ceSig.label} />}
                    </div>
                    <div className="opt-mdetail__col">
                      <span className="opt-mdetail__side opt-mdetail__side--pe">Put</span>
                      <span>Volume <b>{fmtOI(pe?.volume)}</b></span>
                      <span>Volume / OI <b className={pe?.voi > 0.5 ? "opt-voi--hot" : ""}>{fmtVOI(pe?.voi) ?? "—"}</b></span>
                      {peSig?.label && <SignalBadge cls={peSig.css} label={peSig.label} />}
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>
    );
  }

  return (
    <div className="opt-chain-wrap">
      <div className="opt-chain-hdr opt-crow">
        <span>CE Signal</span>
        <span>CE OI</span>
        <span>Vol / V:OI</span>
        <span>CE LTP</span>
        <span className="opt-strike-col">STRIKE</span>
        <span>PE LTP</span>
        <span>Vol / V:OI</span>
        <span>PE OI</span>
        <span>PE Signal</span>
      </div>

      <div className="opt-chain-body">
        {sortedStrikes.map((strike) => {
          const ce = strikes[strike]?.ce;
          const pe = strikes[strike]?.pe;
          const ceSig = strikeSignals[strike]?.ce;
          const peSig = strikeSignals[strike]?.pe;

          const isAtm = strike === atm;

          return (
            <div
              key={strike}
              className={["opt-crow", isAtm ? "opt-crow--atm" : ""].filter(Boolean).join(" ")}
            >
              <span className="opt-cell opt-cell--signal">
                <SignalBadge cls={ceSig?.css} label={ceSig?.label} />
                {ceSig?.oi_chg_pct != null && (
                  <span className={`opt-oi-chg ${ceSig.oi_chg_pct >= 0 ? "up" : "dn"}`}>
                    {ceSig.oi_chg_pct > 0 ? "+" : ""}{ceSig.oi_chg_pct.toFixed(1)}%
                  </span>
                )}
              </span>

              <span className="opt-cell opt-cell--oi">
                <OIBar oi={ce?.oi || 0} maxOI={maxCeOI} side="ce" />
              </span>

              <span className="opt-cell opt-cell--vol">
                <span>{fmtOI(ce?.volume)}</span>
                {ce?.voi != null && (
                  <span className={`opt-voi ${ce.voi > 0.5 ? "opt-voi--hot" : ""}`}>
                    V:OI {fmtVOI(ce.voi)}
                  </span>
                )}
              </span>

              <span className="opt-cell opt-cell--ltp opt-cell--ce-ltp">{fmtLTP(ce?.ltp)}</span>

              <span className={`opt-cell opt-strike-col ${isAtm ? "opt-atm-label" : ""}`}>
                {strike}
                {isAtm && <span className="opt-atm-tag">ATM</span>}
              </span>

              <span className="opt-cell opt-cell--ltp opt-cell--pe-ltp">{fmtLTP(pe?.ltp)}</span>

              <span className="opt-cell opt-cell--vol">
                <span>{fmtOI(pe?.volume)}</span>
                {pe?.voi != null && (
                  <span className={`opt-voi ${pe.voi > 0.5 ? "opt-voi--hot" : ""}`}>
                    V:OI {fmtVOI(pe.voi)}
                  </span>
                )}
              </span>

              <span className="opt-cell opt-cell--oi">
                <OIBar oi={pe?.oi || 0} maxOI={maxPeOI} side="pe" />
              </span>

              <span className="opt-cell opt-cell--signal">
                <SignalBadge cls={peSig?.css} label={peSig?.label} />
                {peSig?.oi_chg_pct != null && (
                  <span className={`opt-oi-chg ${peSig.oi_chg_pct >= 0 ? "up" : "dn"}`}>
                    {peSig.oi_chg_pct > 0 ? "+" : ""}{peSig.oi_chg_pct.toFixed(1)}%
                  </span>
                )}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}
