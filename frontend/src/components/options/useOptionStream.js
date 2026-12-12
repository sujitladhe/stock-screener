/**
 * useOptionStream — React hook for the option chain WebSocket.
 *
 * Returns: { chainData, metrics, guidance, isConnected, error }
 *
 * The chain (prices / OI) updates live. The guidance (bias, signals,
 * per-strike OI change %) is produced by the server-side engine every
 * 5 minutes and is already smoothed and confirmed — the browser does not
 * recompute it.
 *
 * Strike window: the user picks 5 / 10 / 15 / 20 strikes above and below ATM.
 * The chain, PCR, max pain, OI walls and CE/PE OI totals are all computed on
 * that window only. Removed: spike alerts and selling opportunities.
 */

import { useEffect, useRef, useState, useCallback } from "react";

const WS_URL = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/options/ws`;
const RECONNECT_DELAY = 3000;
const PING_INTERVAL   = 20000;
const STRIKE_STEP = 50;
const FEED_FRESH_S = 60;      // spot tick older than this = feed treated as not live
const MSG_TIMEOUT_MS = 6000;  // no push from the server for this long = not live
export const WIDTH_OPTIONS = [5, 10, 15, 20];   // strikes above AND below ATM
const WIDTH_KEY = "opt.strikeWidth";

function loadWidth() {
  try {
    const v = Number(localStorage.getItem(WIDTH_KEY));
    return WIDTH_OPTIONS.includes(v) ? v : 10;
  } catch (_) { return 10; }
}

/** Keep only ATM +/- width strikes. */
function filterStrikes(strikes, atm, width) {
  if (!atm) return strikes;
  const maxDist = width * STRIKE_STEP;
  const out = {};
  Object.keys(strikes).forEach((k) => {
    if (Math.abs(Number(k) - atm) <= maxDist) out[k] = strikes[k];
  });
  return out;
}

/** Max pain over the given strikes only. */
function calcMaxPain(strikes) {
  const list = Object.keys(strikes).map(Number).sort((a, b) => a - b);
  let best = 0, bestPay = Infinity;
  list.forEach((K) => {
    let pay = 0;
    list.forEach((s) => {
      const e = strikes[s] || strikes[String(s)];
      pay += (e?.ce?.oi || 0) * Math.max(K - s, 0) + (e?.pe?.oi || 0) * Math.max(s - K, 0);
    });
    if (pay < bestPay) { bestPay = pay; best = K; }
  });
  return best;
}

/** All figures are computed on the (already filtered) strikes only. */
function computeMetrics(strikes, spot, width) {
  let totalCeOI = 0, totalPeOI = 0;
  let maxCeOI = 0, maxPeOI = 0;
  let maxCeStrike = 0, maxPeStrike = 0;

  Object.entries(strikes).forEach(([s, side]) => {
    const strike = Number(s);
    if (side.ce?.oi) {
      totalCeOI += side.ce.oi;
      if (side.ce.oi > maxCeOI) { maxCeOI = side.ce.oi; maxCeStrike = strike; }
    }
    if (side.pe?.oi) {
      totalPeOI += side.pe.oi;
      if (side.pe.oi > maxPeOI) { maxPeOI = side.pe.oi; maxPeStrike = strike; }
    }
  });

  const pcr = totalCeOI > 0 ? +(totalPeOI / totalCeOI).toFixed(3) : 1.0;

  return {
    spot, pcr, maxPain: calcMaxPain(strikes), atmIv: 0, ivSkew: 0, expectedMove: 0,
    totalCeOI, totalPeOI, maxCeStrike, maxPeStrike, maxCeOI, maxPeOI, width,
  };
}

function mapGuidance(g) {
  return {
    warmingUp:     !!g.warming_up,
    message:       g.message,
    score:         g.score ?? 0,
    bias:          g.bias,
    rawBias:       g.raw_bias,
    confidence:    g.confidence ?? 0,
    pendingBias:   g.pending_bias,
    pendingCount:  g.pending_count ?? 0,
    confirmCycles: g.confirm_cycles ?? 2,
    biasSince:     g.bias_since,
    signals:       g.signals       || [],
    flags:         g.flags         || [],
    strikeSignals: g.strike_signals || {},
    pcr:           g.pcr,
    maxPain:       g.max_pain,
    ivSkew:        g.iv_skew,
    atmIv:         g.atm_iv,
    expectedMove:  g.expected_move,
    evaluatedAt:   g.evaluated_at,
    windowMin:     g.window_min,
    historyMinutes: g.history_minutes ?? 0,
  };
}

export function useOptionStream() {
  const [width, setWidthState] = useState(loadWidth);
  const widthRef = useRef(width);
  const lastRef  = useRef(null);      // last raw WebSocket message, to re-filter instantly

  const [chainData,    setChainData]    = useState({ strikes: {}, expiry: null, atm: 0 });
  const [metrics,      setMetrics]      = useState(null);
  const [guidance,     setGuidance]     = useState(null);
  const [wsOpen,       setWsOpen]       = useState(false);   // browser <-> our server
  const [feedLive,     setFeedLive]     = useState(false);   // data is actually flowing
  const lastMsgRef = useRef(0);
  const [error,        setError]        = useState(null);

  const wsRef        = useRef(null);
  const pingRef      = useRef(null);
  const reconnectRef = useRef(null);

  const applyData = useCallback((data, w) => {
    // Live = the server says the Angel One feed is connected AND spot ticked recently.
    const age = data.timestamp ? (Date.now() - Date.parse(data.timestamp + "Z")) / 1000 : Infinity;
    setFeedLive(!!data.connected && age <= FEED_FRESH_S);

    const spot = data.spot || 0;
    const atm  = data.atm || (spot ? Math.round(spot / 50) * 50 : 0);
    const strikes = filterStrikes(data.strikes || {}, atm, w);

    setChainData({ strikes, expiry: data.expiry, atm, connected: data.connected });

    // PCR, max pain, OI walls and OI totals come from the selected strikes only.
    // ATM IV / skew / expected move are ATM-based, so they come from the engine.
    const base = computeMetrics(strikes, spot, w);
    const g = data.guidance;
    if (g && !g.warming_up) {
      if (g.atm_iv != null)        base.atmIv = g.atm_iv;
      if (g.iv_skew != null)       base.ivSkew = g.iv_skew;
      if (g.expected_move != null) base.expectedMove = g.expected_move;
    }
    base.freshOi = data.fresh_oi || null;   // live {put_chg, call_chg, window_min}
    setMetrics(base);
    if (g) setGuidance(mapGuidance(g));
  }, []);

  const setWidth = useCallback((w) => {
    if (!WIDTH_OPTIONS.includes(w)) return;
    widthRef.current = w;
    setWidthState(w);
    try { localStorage.setItem(WIDTH_KEY, String(w)); } catch (_) {}
    if (lastRef.current) applyData(lastRef.current, w);   // refresh immediately
  }, [applyData]);

  const connect = useCallback(() => {
    try {
      const ws = new WebSocket(WS_URL);
      wsRef.current = ws;

      ws.onopen = () => {
        setWsOpen(true);
        setError(null);
        pingRef.current = setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) ws.send("ping");
        }, PING_INTERVAL);
      };

      ws.onmessage = (evt) => {
        try {
          const data = JSON.parse(evt.data);
          lastMsgRef.current = Date.now();
          lastRef.current = data;
          applyData(data, widthRef.current);
        } catch (_) {}
      };

      ws.onerror = () => setError("Connection error");

      ws.onclose = () => {
        setWsOpen(false);
        clearInterval(pingRef.current);
        reconnectRef.current = setTimeout(connect, RECONNECT_DELAY);
      };
    } catch (err) {
      setError(String(err));
    }
  }, [applyData]);

  // If the server stops pushing, the light must go off by itself.
  useEffect(() => {
    const t = setInterval(() => {
      if (Date.now() - lastMsgRef.current > MSG_TIMEOUT_MS) setFeedLive(false);
    }, 2000);
    return () => clearInterval(t);
  }, []);

  useEffect(() => {
    connect();
    return () => {
      clearInterval(pingRef.current);
      clearTimeout(reconnectRef.current);
      wsRef.current?.close();
    };
  }, [connect]);

  // isConnected = data is really flowing (drives the green light).
  // wsOpen && !isConnected = our server is reachable but the Angel One feed is down or idle.
  return { chainData, metrics, guidance, isConnected: feedLive, wsOpen, error, width, setWidth };
}
