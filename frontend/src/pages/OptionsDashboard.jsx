/**
 * OptionsDashboard — main page component.
 * Route: /options
 */

import MetricsStrip  from "../components/options/MetricsStrip";
import OptionChain   from "../components/options/OptionChain";
import GuidanceEngine from "../components/options/GuidanceEngine";
import { useOptionStream, WIDTH_OPTIONS } from "../components/options/useOptionStream";

const LEGEND = [
  ["trap", "TRAP", "Call writers adding - resistance building (bearish)"],
  ["bull", "BULL", "Call buyers adding (bullish)"],
  ["scov", "SCOV", "Call writers covering (bullish)"],
  ["bull", "SUPT", "Put writers adding - support building (bullish)"],
  ["bear", "BEAR", "Put buyers adding (bearish)"],
  ["bear", "PCOV", "Put writers covering (bearish)"],
];

export default function OptionsDashboard({ onOpenOi }) {
  const { chainData, metrics, guidance, isConnected, error, width, setWidth } = useOptionStream();

  const spot = metrics?.spot;

  return (
    <div className="opt-dashboard">
      {/* Phone-only header: live NIFTY price is always the first thing you see */}
      <div className="opt-phonehead">
        <div className="opt-phonehead__spot">
          <span className="opt-phonehead__name">NIFTY</span>
          <span className="opt-phonehead__price">
            {spot ? spot.toLocaleString("en-IN", { maximumFractionDigits: 2 }) : "—"}
          </span>
        </div>
        <div className="opt-phonehead__meta">
          <span className="opt-live-pill">
            <span className={`opt-conn-dot ${isConnected ? "opt-conn-dot--on" : "opt-conn-dot--off"}`} />
            {isConnected ? "Live" : error ? "Error" : "Connecting…"}
          </span>
          {chainData.expiry && <span className="opt-phonehead__expiry">Expiry {chainData.expiry}</span>}
        </div>
      </div>

      <div className="opt-topbar">
        <span className="opt-topbar__title opt-desk-only">Option Dashboard · NIFTY</span>
        <div className="opt-topbar__right">
          {onOpenOi && (
            <button type="button" className="oi-open-btn" onClick={onOpenOi}>
              <svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M3 15V9M7.5 15V3M12 15V7M16 15H2" /></svg>
              OI Dashboard
            </button>
          )}
          <label className="opt-width-picker" title="Strikes shown above and below ATM">
            <span>Strikes ± ATM</span>
            <select value={width} onChange={(e) => setWidth(Number(e.target.value))}>
              {WIDTH_OPTIONS.map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </label>
          <span className="opt-desk-only opt-conn-dot-wrap">
            <span className={`opt-conn-dot ${isConnected ? "opt-conn-dot--on" : "opt-conn-dot--off"}`} />
          </span>
          <span className="opt-conn-label opt-desk-only">
            {isConnected ? "Live" : error ? "Error" : "Connecting…"}
          </span>
          {chainData.expiry && (
            <span className="opt-expiry-chip opt-desk-only">Expiry: {chainData.expiry}</span>
          )}
        </div>
      </div>

      <MetricsStrip metrics={metrics} guidance={guidance} isConnected={isConnected} />

      <div className="opt-main-grid">
        <section className="opt-guidance-col">
          <GuidanceEngine guidance={guidance} />
        </section>

        <section className="opt-chain-col">
          <div className="opt-chain-header">
            <div className="opt-chain-legend">
              <span className="opt-legend-ce">■ CE</span>
              <span className="opt-legend-pe">■ PE</span>
              {guidance && !guidance.warmingUp && guidance.windowMin && (
                <span className="muted small" style={{ marginLeft: 8 }}>
                  Signals compare with {guidance.windowMin} min ago
                  {guidance.evaluatedAt ? ` · updated ${guidance.evaluatedAt.slice(11, 16)}` : ""}
                </span>
              )}
            </div>
            <div className="opt-chain-badges opt-desk-only">
              {LEGEND.map(([cls, label, tip]) => (
                <span key={label} className={`opt-badge opt-badge--${cls}`} title={tip}>{label}</span>
              ))}
            </div>
          </div>
          <OptionChain chainData={chainData} guidance={guidance} />
        </section>
      </div>
    </div>
  );
}
