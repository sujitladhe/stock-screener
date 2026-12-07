/**
 * GuidanceEngine — shows the server-side engine's decision.
 * Props: { guidance }
 *
 * The engine decides every 5 minutes using smoothed data and a confirmation
 * rule, so what you see here is intentionally stable.
 */

const BIAS_COLORS = {
  "BEARISH": "#ef4444",
  "MILD BEARISH": "#f97316",
  "NEUTRAL": "#6b7280",
  "MILD BULLISH": "#84cc16",
  "BULLISH": "#22c55e",
};

function biasColor(bias) {
  return BIAS_COLORS[bias] || "#6b7280";
}

function hhmm(iso) {
  return iso ? iso.slice(11, 16) : "";
}

function SignalRow({ signal }) {
  const icon = signal.vote === "bull" ? "▲" : signal.vote === "bear" ? "▼" : "●";
  const cls  = signal.vote === "bull" ? "up" : signal.vote === "bear" ? "dn" : "neut";
  return (
    <div className="opt-signal-row">
      <span className={`opt-signal-vote opt-signal-vote--${cls}`}>{icon}</span>
      <span className="opt-signal-name">{signal.name}</span>
      <span className="opt-signal-val">{signal.value}</span>
      <span className="opt-signal-note">{signal.note}</span>
    </div>
  );
}

export default function GuidanceEngine({ guidance }) {
  if (!guidance) {
    return (
      <div className="opt-guidance-empty">
        <div className="opt-guidance-spinner" />
        <span>Guidance engine starting…</span>
      </div>
    );
  }

  if (guidance.warmingUp) {
    return (
      <div className="opt-guidance">
        <div className="opt-guidance__header">
          <h3 className="opt-guidance__title">Guidance Engine</h3>
          <span className="opt-guidance__refresh">↻ decides every 5 min</span>
        </div>
        <div className="opt-no-ops">{guidance.message || "Collecting data…"}</div>
      </div>
    );
  }

  const {
    score, bias, confidence, signals = [], flags = [],
    pendingBias, pendingCount, confirmCycles, biasSince, evaluatedAt, windowMin,
  } = guidance;

  const spectrumLeft = `${((score + 3) / 6) * 100}%`;   // score runs -3 .. +3
  const bColor = biasColor(bias);

  return (
    <div className="opt-guidance" style={{ "--bias-color": bColor }}>
      <div className="opt-guidance__header">
        <h3 className="opt-guidance__title">Guidance Engine</h3>
        <span className="opt-guidance__refresh">
          ↻ every 5 min{evaluatedAt ? ` · decided ${hhmm(evaluatedAt)}` : ""}
        </span>
      </div>

      <div className="opt-bias-panel">
        <div className="opt-bias-main">
          <span className="opt-bias-label" style={{ color: bColor }}>{bias}</span>
          <span className="opt-bias-conf">{confidence}% agreement</span>
        </div>
        <div className="muted small">
          {biasSince ? `Confirmed since ${hhmm(biasSince)}` : "Confirmed bias"}
          {pendingBias
            ? ` · possible shift to ${pendingBias} (${pendingCount}/${confirmCycles} confirmations)`
            : ""}
        </div>
        <div className="opt-spectrum">
          <span className="opt-spectrum__label opt-spectrum__label--bear">BEAR</span>
          <div className="opt-spectrum__track">
            <div className="opt-spectrum__cursor" style={{ left: spectrumLeft }} />
          </div>
          <span className="opt-spectrum__label opt-spectrum__label--bull">BULL</span>
          <span className="opt-spectrum__score">Score: {score > 0 ? "+" : ""}{score}</span>
        </div>
      </div>

      {flags.length > 0 && (
        <div className="opt-spikes">
          {flags.map((f, i) => (
            <div key={i} className="opt-spike-alert">
              <span className="opt-spike-alert__badge">{f.label}</span>
              <span className="opt-spike-alert__info">{f.note}</span>
            </div>
          ))}
        </div>
      )}

      {signals.length > 0 && (
        <div className="opt-signals">
          <div className="opt-signals__header">Why{windowMin ? ` (OI window ${windowMin} min)` : ""}</div>
          {signals.map((s, i) => <SignalRow key={i} signal={s} />)}
        </div>
      )}
    </div>
  );
}
