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

/** +45.5L / -22.4L / +12K style signed quantity */
function fmtSigned(n) {
  if (n == null) return "—";
  const sign = n < 0 ? "-" : "+";
  const a = Math.abs(n);
  if (a >= 1_00_000) return `${sign}${(a / 1_00_000).toFixed(1)}L`;
  if (a >= 1_000)    return `${sign}${(a / 1_000).toFixed(0)}K`;
  return `${sign}${a.toFixed(0)}`;
}

export default function MetricsStrip({ metrics, guidance, isConnected }) {
  if (!metrics) return (
    <div className="opt-metrics-strip">
      {Array.from({ length: 8 }, (_, i) => (
        <div key={i} className="opt-mc opt-mc--loading" />
      ))}
    </div>
  );

  const {
    spot, pcr,
    maxCeStrike, maxPeStrike,
    totalCeOI, totalPeOI, maxPain, width, freshOi,
  } = metrics;

  const pcrR = Math.round(pcr * 100) / 100;   // PCR shown to 2 decimals (0.889 -> 0.89)
  const pcrClass =
    pcrR < 0.85 ? "opt-mc--dn" : pcrR > 1.15 ? "opt-mc--up" : "";

  const bandLabel = `ATM ±${width} strikes`;
  // Which side is heavier inside the band (highlights the card border)
  const ceClass = totalCeOI > totalPeOI ? "opt-mc--dn" : "";   // more calls = resistance
  const peClass = totalPeOI > totalCeOI ? "opt-mc--up" : "";   // more puts = support

  const fWin = freshOi?.window_min ? `last ${freshOi.window_min} min` : "building history…";
  // puts added = support (green); calls added = resistance (red)
  const fpCls = !freshOi || !freshOi.put_chg ? "" : freshOi.put_chg > 0 ? "opt-mc--up" : "opt-mc--dn";
  const fcCls = !freshOi || !freshOi.call_chg ? "" : freshOi.call_chg > 0 ? "opt-mc--dn" : "opt-mc--up";

  const cards = [
    {
      label: "NIFTY SPOT",
      value: spot ? spot.toLocaleString("en-IN", { maximumFractionDigits: 2 }) : "—",
      sub:   isConnected ? "● Live" : "○ Offline",
      cls:   `opt-mc--spot ${isConnected ? "opt-mc--live" : "opt-mc--offline"}`,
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
      label: "FRESH PUT OI",
      value: freshOi ? `Puts ${fmtSigned(freshOi.put_chg)}` : "—",
      sub:   `OTM puts · ${fWin}`,
      cls:   fpCls,
    },
    {
      label: "FRESH CALL OI",
      value: freshOi ? `Calls ${fmtSigned(freshOi.call_chg)}` : "—",
      sub:   `OTM calls · ${fWin}`,
      cls:   fcCls,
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
