// Shared sector metadata + sector aggregation helpers.
// Used by SectorScope and SP-Structure dashboards (previously duplicated inline).

// Maps API sector names to icon/colour metadata
export const SECTOR_META = {
  "IT": { id: "it", icon: "monitor", color: "emerald" },
  "PHARMA": { id: "pharma", icon: "briefcase", color: "blue" },
  "BANKING": { id: "banking", icon: "bank", color: "emerald" },
  "BANK": { id: "banking", icon: "bank", color: "emerald" },
  "POWER": { id: "power", icon: "lightning", color: "orange" },
  "AUTO": { id: "auto", icon: "car", color: "purple" },
  "FMCG": { id: "fmcg", icon: "cart", color: "amber" },
  "METAL": { id: "metal", icon: "building", color: "red" },
  "OIL & GAS": { id: "oilgas", icon: "drop", color: "red" },
};

export const LOGO_COLORS = ["bg-blue-600", "bg-indigo-600", "bg-emerald-600", "bg-red-600", "bg-amber-600", "bg-teal-600", "bg-purple-600", "bg-sky-600"];

export const getLogoBg = (sym) =>
  LOGO_COLORS[sym.split("").reduce((s, c) => s + c.charCodeAt(0), 0) % LOGO_COLORS.length];

// Aggregates the flat /api/stocks array into a per-sector map with counts,
// average % change, and per-stock rows. Also preserves top-level metadata
// (active_timeframe, sp_finalized, updated_at, count) from the API response.
export function buildSectorsFromStocks(stocks, meta = {}) {
  const map = {};
  stocks.forEach((stock) => {
    const sectorName = (stock.sector || "OTHER").toUpperCase();
    const sectorMeta = SECTOR_META[sectorName] || { id: sectorName.toLowerCase().replace(/\s+/g, ""), icon: "chart", color: "slate" };
    const key = sectorMeta.id;
    if (!map[key]) {
      map[key] = {
        id: sectorMeta.id, name: sectorName,
        pct: 0, up: 0, down: 0,
        icon: sectorMeta.icon, color: sectorMeta.color,
        stocks: []
      };
    }
    map[key].stocks.push({
      rank: stock.sector_rank || map[key].stocks.length + 1,
      symbol: stock.symbol,
      name: stock.name,
      ltp: stock.last_price,
      chg: stock.pct_change,
      sp: stock.sp,
      category: stock.category,
      bias: stock.bias,
      breakout_time: stock.breakout_time,
      breakdown_time: stock.breakdown_time,
      // 1H SP Breakout Panel (computed by the backend from the breakout_event row)
      one_hour_high: stock.one_hour_high ?? null,
      one_hour_low: stock.one_hour_low ?? null,
      one_hour_range_pct: stock.one_hour_range_pct ?? null,
      sp_panel_eligible: stock.sp_panel_eligible === true,
      initials: stock.symbol.slice(0, 2).toUpperCase(),
      logoBg: getLogoBg(stock.symbol)
    });
    if (stock.pct_change > 0) map[key].up++;
    else if (stock.pct_change < 0) map[key].down++;
  });
  Object.values(map).forEach((sec) => {
    if (sec.stocks.length) {
      sec.pct = parseFloat((sec.stocks.reduce((s, st) => s + (st.chg || 0), 0) / sec.stocks.length).toFixed(2));
      sec.stocks.sort((a, b) => a.rank - b.rank);
    }
  });
  // Attach metadata to the returned object for downstream consumers
  return Object.assign(map, {
    active_timeframe: meta.active_timeframe,
    sp_finalized: meta.sp_finalized,
    updated_at: meta.updated_at,
    count: meta.count,
  });
}