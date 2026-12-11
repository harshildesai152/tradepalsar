/* /api/sector-flux -> the page's props.
   data   [{ name, series, advancing, declining }]   % vs previous close per 5-minute slot
   stocks (sector, slot) => [{ symbol, name, change, ltp, volume, avgVolume, spark }] */
export function toPageData(res) {
  if (!res || !Array.isArray(res.sectors)) return { data: null, stocks: null };
  const data = res.sectors.map((s) => ({
    name: s.name,
    series: s.series,
    advancing: s.advancing,
    declining: s.declining,
  }));
  const bySector = res.stocks || {};
  const stocks = (name, slot) =>
    (bySector[name] || [])
      .filter((st) => st.change[slot] != null)
      .map((st) => {
        const spark = [];
        for (let j = 0; j <= slot; j++) {
          if ((j % 3 === 0 || j === slot) && st.change[j] != null) spark.push(st.change[j]);
        }
        return {
          symbol: st.symbol,
          name: st.name || undefined,
          change: st.change[slot],
          ltp: st.ltp[slot],
          volume: st.volume[slot],
          avgVolume: st.avg_volume || undefined,
          spark,
        };
      });
  return { data, stocks };
}

/* Put the live point (/api/sector-flux/live: every stock and sector right now, computed by the backend) on the
   newest 5-minute slot of the day's history. Returns the same object when there is nothing to change.
   Only when the live point belongs to that slot: a live point for a newer slot means the history must be
   reloaded first (the caller does that). */
export function withLive(res, live) {
  if (!res || !live || !live.live || live.trade_date !== res.trade_date || live.slot !== res.latest_slot) return res;
  const n = res.latest_slot;
  if (n == null || n < 0) return res;
  let changed = false;
  const sectors = (res.sectors || []).map((s) => {
    const l = live.sectors && live.sectors[s.name];
    if (!l || (s.series[n] === l.change && s.advancing?.[n] === l.advancing && s.declining?.[n] === l.declining)) return s;
    changed = true;
    const series = s.series.slice(); series[n] = l.change;
    const advancing = s.advancing ? s.advancing.slice() : s.advancing;
    const declining = s.declining ? s.declining.slice() : s.declining;
    if (advancing) advancing[n] = l.advancing;
    if (declining) declining[n] = l.declining;
    return { ...s, series, advancing, declining };
  });
  const stocks = {};
  Object.entries(res.stocks || {}).forEach(([sec, list]) => {
    stocks[sec] = list.map((st) => {
      const l = live.stocks && live.stocks[st.symbol];
      if (!l || (st.ltp[n] === l.ltp && st.change[n] === l.change)) return st;
      changed = true;
      const ltp = st.ltp.slice(); ltp[n] = l.ltp;
      const change = st.change.slice(); change[n] = l.change;
      return { ...st, ltp, change };
    });
  });
  return changed ? { ...res, sectors, stocks, live_as_of: live.as_of } : res;
}
