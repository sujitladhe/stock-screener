import { useState, useEffect, useMemo } from "react";
import { getMarketBreadth } from "../api";
import FilterInput from "../components/FilterInput";

const REFRESH_MS = 15000;

const fmtPct = (n) => `${n > 0 ? "+" : ""}${n.toFixed(2)}%`;

function fmtDate(iso) {
  if (!iso) return "—";
  return new Date(iso + "T00:00:00").toLocaleDateString("en-IN", {
    day: "2-digit", month: "short", year: "numeric",
  });
}

function StockTable({ title, rows, tone, emptyText, totalCount, searching }) {
  return (
    <div className="panel" style={{ overflow: "hidden" }}>
      <div className="mb-col-head">
        <span>{title}</span>
        <span className={`num ${tone}`}>
          {searching ? `${rows.length} / ${totalCount}` : totalCount}
        </span>
      </div>
      {rows.length === 0 ? (
        <div className="empty" style={{ padding: "28px 16px" }}>{emptyText}</div>
      ) : (
        <div style={{ overflowX: "auto" }}>
          <table className="mb-tbl">
            <thead>
              <tr>
                <th>Stock</th>
                <th className="r">LTP</th>
                <th className="r">{tone === "up" ? "Prev high" : "Prev low"}</th>
                <th className="r">{tone === "up" ? "Above high" : "Below low"}</th>
                <th className="r">Day %</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.symbol}>
                  <td><b>{r.symbol}</b></td>
                  <td className="r num">{r.ltp.toLocaleString("en-IN")}</td>
                  <td className="r num muted">
                    {(tone === "up" ? r.prev_high : r.prev_low).toLocaleString("en-IN")}
                  </td>
                  <td className={`r num ${tone}`}>{r.beyond_pct.toFixed(2)}%</td>
                  <td className={`r num ${r.change_pct >= 0 ? "up" : "down"}`}>{fmtPct(r.change_pct)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

export default function MarketBreadth() {
  const [data, setData]       = useState(null);
  const [error, setError]     = useState(null);
  const [loading, setLoading] = useState(true);
  const [query, setQuery]     = useState("");

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const d = await getMarketBreadth();
        if (!cancelled) { setData(d); setError(null); }
      } catch (e) {
        if (!cancelled) setError(e.message);
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    load();
    const id = setInterval(load, REFRESH_MS);
    return () => { cancelled = true; clearInterval(id); };
  }, []);

  const q = query.trim().toLowerCase();
  const filt = (rows) => (q ? rows.filter((r) => r.symbol.toLowerCase().includes(q)) : rows);
  const above = useMemo(() => filt(data?.above || []), [data, q]);
  const below = useMemo(() => filt(data?.below || []), [data, q]);

  const total = data ? data.advances + data.declines + data.unchanged : 0;
  const pct = (n) => (total ? (n / total) * 100 : 0);

  return (
    <div style={{ paddingTop: 8 }}>
      <div className="mb-stat-strip">
        <div className="mb-stat mb-stat--up">
          <span className="mb-stat-val">{data ? data.advances : "—"}</span>
          <span className="mb-stat-label">Advances</span>
        </div>
        <div className="mb-stat mb-stat--down">
          <span className="mb-stat-val">{data ? data.declines : "—"}</span>
          <span className="mb-stat-label">Declines</span>
        </div>
        <div className="mb-stat mb-stat--up">
          <span className="mb-stat-val">{data ? data.above_count : "—"}</span>
          <span className="mb-stat-label">Above yesterday's high</span>
        </div>
        <div className="mb-stat mb-stat--down">
          <span className="mb-stat-val">{data ? data.below_count : "—"}</span>
          <span className="mb-stat-label">Below yesterday's low</span>
        </div>
      </div>

      {data && total > 0 && (
        <div className="mb-bar" title={`${data.advances} up · ${data.unchanged} unchanged · ${data.declines} down`}>
          <i className="u" style={{ width: `${pct(data.advances)}%` }} />
          <i style={{ width: `${pct(data.unchanged)}%` }} />
          <i className="d" style={{ width: `${pct(data.declines)}%` }} />
        </div>
      )}

      <div className="page-tools">
        <div style={{ width: 280, maxWidth: "100%" }}>
          <FilterInput value={query} onChange={setQuery} placeholder="Search stock…" />
        </div>
        {data && (
          <span className="muted small" style={{ marginLeft: "auto" }}>
            F&amp;O stocks tracked: {data.tracked} · vs {fmtDate(data.prev_date)} · updated{" "}
            {new Date(data.as_of).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit" })}
          </span>
        )}
      </div>

      {loading && <p style={{ color: "var(--muted)", padding: "32px 0" }}>Loading…</p>}
      {error && <p style={{ color: "var(--down)", padding: "8px 0" }}>{error}</p>}

      {!loading && data && data.tracked === 0 && (
        <div className="empty">
          <b>No data yet</b>
          Run <code>python -m scripts.sync_fno_candles</code> first (after market close), then come back here.
        </div>
      )}

      {data && data.tracked > 0 && (
        <div className="mb-cols">
          <StockTable
            title="Above yesterday's high" rows={above} tone="up"
            totalCount={data.above_count} searching={!!q}
            emptyText={q ? "No match." : "No stock is above yesterday's high."}
          />
          <StockTable
            title="Below yesterday's low" rows={below} tone="down"
            totalCount={data.below_count} searching={!!q}
            emptyText={q ? "No match." : "No stock is below yesterday's low."}
          />
        </div>
      )}
    </div>
  );
}
