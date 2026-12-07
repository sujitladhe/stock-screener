/**
 * MetricsStrip — top row of stat cards.
 * Props: { metrics, guidance, isConnected }
 *
 * All OI figures, PCR, max pain and OI walls use only the selected ATM ± N strikes.
 */

function fmtOI(v) {
  if (!v) return "—";
  if (v >= 1_00_00_000) return `${(v / 1_00_00_000).toFixed(2)}Cr`;
  if (v >= 1_00_000)    return `${(v / 1_00_000).toFixed(2)}L`;
  return v.toLocaleString("en-IN");
}

export default function MetricsStrip({ metrics, guidance, isConnected }) {
  if (!metrics) return (
    <div className="opt-metrics-strip">
      {Array.from({ length: 6 }, (_, i) => (
        <div key={i} className="opt-mc opt-mc--loading" />
      ))}
    </div>
  );

  const {
    spot, pcr,
    maxCeStrike, maxPeStrike,
    totalCeOI, totalPeOI, maxPain, width,
  } = metrics;

  const pcrR = Math.round(pcr * 100) / 100;   // PCR shown to 2 decimals (0.889 -> 0.89)
  const pcrClass =
    pcrR < 0.85 ? "opt-mc--dn" : pcrR > 1.15 ? "opt-mc--up" : "";

  const bandLabel = `ATM ±${width} strikes`;
  // Which side is heavier inside the band (highlights the card border)
  const ceClass = totalCeOI > totalPeOI ? "opt-mc--dn" : "";   // more calls = resistance
  const peClass = totalPeOI > totalCeOI ? "opt-mc--up" : "";   // more puts = support

  const cards = [
    {
      label: "NIFTY SPOT",
      value: spot ? spot.toLocaleString("en-IN", { maximumFractionDigits: 2 }) : "—",
      sub:   isConnected ? "● Live" : "○ Offline",
      cls:   isConnected ? "opt-mc--live" : "opt-mc--offline",
    },
    {
      label: `CE OI (ATM±${width})`,
      value: fmtOI(totalCeOI),
      sub:   bandLabel,
      cls:   ceClass,
    },
    {
      label: `PE OI (ATM±${width})`,
      value: fmtOI(totalPeOI),
      sub:   bandLabel,
      cls:   peClass,
    },
    {
      label: "PCR",
      value: pcrR.toFixed(2),
      sub:   `${pcrR < 0.85 ? "Bearish" : pcrR > 1.15 ? "Bullish" : "Neutral"} · ±${width} strikes`,
      cls:   pcrClass,
    },
    {
      label: "MAX PAIN",
      value: maxPain ? maxPain.toLocaleString("en-IN") : "—",
      sub:   maxPain && spot
        ? `Spot ${spot > maxPain ? "↑" : "↓"} ${Math.abs(spot - maxPain).toFixed(0)}pts`
        : "",
      cls: "",
    },
    {
      label: "OI WALLS",
      value: maxCeStrike ? `${maxCeStrike} / ${maxPeStrike}` : "—",
      sub:   `Max CE / PE OI · ±${width} strikes`,
      cls:   "",
    },
  ];

  return (
    <div className="opt-metrics-strip">
      {cards.map((c) => (
        <div key={c.label} className={`opt-mc ${c.cls || ""}`}>
          <span className="opt-mc__label">{c.label}</span>
          <span className="opt-mc__value">{c.value}</span>
          {c.sub && <span className="opt-mc__sub">{c.sub}</span>}
        </div>
      ))}
    </div>
  );
}
