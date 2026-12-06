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
