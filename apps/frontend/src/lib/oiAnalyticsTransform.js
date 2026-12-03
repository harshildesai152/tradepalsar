// Transformation layer for the OI Analytics page.
//
// Every value here is derived from REAL API payloads only:
//   * `/api/oi/index/{index}`          -> live snapshot (atm, active expiry, spot)
//   * `/api/oi/index/{index}/history?from=&to=&strikes=true`
//                                      -> the persisted 3-min time series
//
// Nothing is interpolated, extrapolated, or back-filled. If a window has no
// stored data the functions return empty / null so the UI can show an honest
// empty state instead of fabricated zeros.

// Read the IST wall-clock HH:MM out of a bucket ISO string
// (e.g. "...T13:45:00+05:30"). Buckets are stored in IST, so the embedded
// local time is already the clock the user sees -- no TZ math needed.
function bucketToClock(bucket) {
  if (!bucket || typeof bucket !== "string") return null;
  const m = bucket.match(/T(\d{2}):(\d{2})/);
  return m ? `${m[1]}:${m[2]}` : null;
}

export function toNum(v) {
  if (v == null) return null;
  const n = Number(typeof v === "string" ? String(v).replace(/,/g, "") : v);
  return Number.isNaN(n) ? null : n;
}

// Minutes-before-end for each "Last X" preset. `null` means the full day
// (no bounds). Both the slider presets and the time-filter fetch use this so a
// preset label always maps to the same real window the API returns.
export const INTRADAY_PRESET_MINUTES = {
  "Last 5 mins": 5,
  "Last 10 mins": 10,
  "Last 15 mins": 15,
  "Last 30 mins": 30,
  "Last 1 Hr": 60,
  "Last 2 Hrs": 120,
  "Last 3 Hrs": 180,
  "Full Day": null,
};

export const PRESET_ORDER = [
  "Last 5 mins", "Last 10 mins", "Last 15 mins", "Last 30 mins",
  "Last 1 Hr", "Last 2 Hrs", "Last 3 Hrs", "Full Day",
];

// Index a raw history payload by clock time. Returns:
//   labels        : sorted ["09:15", "09:18", ...]
//   summaryByTime : time -> normalized summary row (includes expiry)
//   strikesByTime : time -> [strike rows] (each strike row includes expiry)
//   expiries      : array of expiries present in the data
//   expiry        : the first expiry (for backward compatibility)
export function normalizeHistory(history) {
  if (!history || !Array.isArray(history.summary)) {
    return { labels: [], summaryByTime: {}, strikesByTime: {}, expiries: [], expiry: null };
  }

  const summaryByTime = {};
  const strikesByTime = {};
  const expiriesSet = new Set();

  history.summary.forEach((s) => {
    const t = bucketToClock(s.bucket);
    if (!t) return;
    if (s.expiry) expiriesSet.add(s.expiry);
    const callOi = toNum(s.total_call_oi) || 0;
    const putOi = toNum(s.total_put_oi) || 0;
    const callChg = toNum(s.total_call_oi_change) || 0;
    const putChg = toNum(s.total_put_oi_change) || 0;

    if (summaryByTime[t]) {
      const existing = summaryByTime[t];
      existing.total_call_oi = (existing.total_call_oi || 0) + callOi;
      existing.total_put_oi = (existing.total_put_oi || 0) + putOi;
      existing.total_call_oi_change = (existing.total_call_oi_change || 0) + callChg;
      existing.total_put_oi_change = (existing.total_put_oi_change || 0) + putChg;
      existing.pcr_oi = existing.total_call_oi > 0 ? Number((existing.total_put_oi / existing.total_call_oi).toFixed(2)) : 0;
    } else {
      summaryByTime[t] = {
        time: t,
        spot: toNum(s.spot),
        atm_strike: toNum(s.atm_strike),
        total_call_oi: callOi,
        total_put_oi: putOi,
        total_call_oi_change: callChg,
        total_put_oi_change: putChg,
        pcr_oi: toNum(s.pcr_oi ?? s.pcr),
        pcr_volume: toNum(s.pcr_volume),
        max_pain: toNum(s.max_pain),
        expiry: s.expiry || null,
      };
    }
  });

  (history.strikes || []).forEach((s) => {
    const t = bucketToClock(s.bucket);
    if (!t) return;
    if (!strikesByTime[t]) strikesByTime[t] = [];
    if (s.expiry) expiriesSet.add(s.expiry);
    strikesByTime[t].push({
      strike: toNum(s.strike),
      call_oi: toNum(s.call_oi),
      put_oi: toNum(s.put_oi),
      call_oi_change: toNum(s.call_oi_change),
      put_oi_change: toNum(s.put_oi_change),
      call_ltp: toNum(s.call_ltp),
      put_ltp: toNum(s.put_ltp),
      call_volume: toNum(s.call_volume),
      put_volume: toNum(s.put_volume),
      expiry: s.expiry || null,
    });
  });

  const expiries = Array.from(expiriesSet);
  return {
    labels: Object.keys(summaryByTime).sort(),
    summaryByTime,
    strikesByTime,
    expiries,
    expiry: expiries[0] || null,
  };
}

function getHHMM(val) {
  if (!val) return "";
  const p = String(val).split("T");
  return (p.length > 1 ? p[1] : p[0]).substring(0, 5);
}

// Per-strike OI change vs the previous day's close at bucket `endIdx`, summed
// across expiries: strike -> { call, put }. Buckets stored while the backend had
// no prev-close baseline carry all-zero changes; the baseline is constant for
// the day, so it is recovered from the latest earlier bucket that has one
// (prev = oi - change) instead of reporting a flat zero. `known` is false when
// no bucket today has a baseline: callers then report prev as 0, not today's OI.
function changesVsPrevClose(labels, strikesByTime, endIdx) {
  const sumByStrike = (rows, fn) => {
    const m = new Map();
    rows.forEach((r) => {
      const [c, p] = fn(r);
      const cur = m.get(r.strike) || { call: 0, put: 0 };
      m.set(r.strike, { call: cur.call + c, put: cur.put + p });
    });
    return m;
  };
  const hasChange = (rows) => rows.some((r) => (r.call_oi_change || 0) !== 0 || (r.put_oi_change || 0) !== 0);
  const endRows = strikesByTime[labels[endIdx]] || [];
  if (endRows.length === 0 || hasChange(endRows)) {
    return { byStrike: sumByStrike(endRows, (r) => [r.call_oi_change || 0, r.put_oi_change || 0]), known: hasChange(endRows) };
  }
  for (let i = endIdx - 1; i >= 0; i--) {
    const rows = strikesByTime[labels[i]] || [];
    if (!hasChange(rows)) continue;
    const prev = sumByStrike(rows, (r) => [(r.call_oi || 0) - (r.call_oi_change || 0), (r.put_oi || 0) - (r.put_oi_change || 0)]);
    const end = sumByStrike(endRows, (r) => [r.call_oi || 0, r.put_oi || 0]);
    const out = new Map();
    // A strike missing from the baseline bucket has no known prev: change 0.
    end.forEach((v, k) => {
      const b = prev.get(k);
      out.set(k, b ? { call: v.call - b.call, put: v.put - b.put } : { call: 0, put: 0 });
    });
    return { byStrike: out, known: true };
  }
  return { byStrike: sumByStrike(endRows, () => [0, 0]), known: false }; // no baseline anywhere today
}

function resolveWindowIndices(labels, startIndex, endIndex, intradayTimes) {
  if (!labels || labels.length === 0) return { s: 0, e: 0 };

  const times = intradayTimes && intradayTimes.length > 0 ? intradayTimes : labels;
  const startClock = getHHMM(times[startIndex] || times[0]);
  const endClock = getHHMM(times[endIndex] || times[times.length - 1]);

  const [sH, sM] = startClock.split(":").map(Number);
  const startMins = (sH || 0) * 60 + (sM || 0);

  const [eH, eM] = endClock.split(":").map(Number);
  const endMins = (eH || 0) * 60 + (eM || 0);

  let s = 0;
  let minSDiff = Infinity;

  let e = labels.length - 1;
  let minEDiff = Infinity;

  for (let i = 0; i < labels.length; i++) {
    const clock = getHHMM(labels[i]);
    const [h, m] = clock.split(":").map(Number);
    const mins = (h || 0) * 60 + (m || 0);

    const sDiff = Math.abs(mins - startMins);
    if (sDiff < minSDiff) {
      minSDiff = sDiff;
      s = i;
    }

    if (mins <= endMins) {
      const eDiff = endMins - mins;
      if (eDiff < minEDiff) {
        minEDiff = eDiff;
        e = i;
      }
    }
  }

  if (s > e) s = e;
  return { s, e };
}

// Range-filtered totals / changes / PCR / max-pain for the selected window.
// Changes are the engine's period-over-period value at `endIndex` minus the one
// at `startIndex`, which is exactly the OI added/unwound across the window.
// Supports multi-expiry: if multiple expiries exist, we sum across all of them.
export function windowSummary(normalized, startIndex, endIndex, intradayTimes) {
  const { labels, summaryByTime, strikesByTime, expiries, expiry } = normalized;
  if (labels.length === 0) return null;

  const { s, e } = resolveWindowIndices(labels, startIndex, endIndex, intradayTimes);
  const startRow = summaryByTime[labels[s]];

  let effectiveSummaryE = e;
  while (
    effectiveSummaryE >= 0 &&
    summaryByTime[labels[effectiveSummaryE]] &&
    (summaryByTime[labels[effectiveSummaryE]].total_call_oi === 0 && summaryByTime[labels[effectiveSummaryE]].total_put_oi === 0)
  ) {
    effectiveSummaryE--;
  }
  if (effectiveSummaryE < 0) effectiveSummaryE = e;

  const endRow = summaryByTime[labels[effectiveSummaryE]] || summaryByTime[labels[e]];
  if (!endRow) return null;

  // Window starting at the open = "vs previous day": use the backend's change,
  // which is current OI minus the previous trading day's closing OI.
  const sameBucket = s === e || startIndex === 0;

  const totalCall = endRow.total_call_oi ?? 0;
  const totalPut = endRow.total_put_oi ?? 0;
  const totalOi = totalCall + totalPut;

  // Both summary changes 0 = no prev-close baseline: prev unknown, show 0.
  const summaryKnown = (endRow.total_call_oi_change ?? 0) !== 0 || (endRow.total_put_oi_change ?? 0) !== 0;
  const prevTotalCall = sameBucket
    ? (summaryKnown ? Math.max(0, totalCall - (endRow.total_call_oi_change ?? 0)) : 0)
    : (startRow?.total_call_oi ?? Math.max(0, totalCall - (endRow.total_call_oi_change ?? 0)));
  const prevTotalPut = sameBucket
    ? (summaryKnown ? Math.max(0, totalPut - (endRow.total_put_oi_change ?? 0)) : 0)
    : (startRow?.total_put_oi ?? Math.max(0, totalPut - (endRow.total_put_oi_change ?? 0)));

  const callChange = sameBucket
    ? (endRow.total_call_oi_change ?? 0)
    : (totalCall - prevTotalCall);
  const putChange = sameBucket
    ? (endRow.total_put_oi_change ?? 0)
    : (totalPut - prevTotalPut);

  const oiChangePct = totalOi > 0
    ? Math.round(((callChange ?? 0) + (putChange ?? 0)) / totalOi * 10000) / 100
    : null;

  // Calculate Build Up and Unwinding per strike across window
  let callBuildUp = 0;
  let callUnwinding = 0;
  let putBuildUp = 0;
  let putUnwinding = 0;

  let effectiveE = e;
  while (effectiveE >= 0 && (!strikesByTime[labels[effectiveE]] || strikesByTime[labels[effectiveE]].length === 0)) {
    effectiveE--;
  }
  if (effectiveE < 0) {
    effectiveE = e;
    while (effectiveE < labels.length && (!strikesByTime[labels[effectiveE]] || strikesByTime[labels[effectiveE]].length === 0)) {
      effectiveE++;
    }
  }

  let effectiveS = s;
  if (effectiveS > effectiveE) effectiveS = effectiveE;
  while (effectiveS < effectiveE && (!strikesByTime[labels[effectiveS]] || strikesByTime[labels[effectiveS]].length === 0)) {
    effectiveS++;
  }

  const startRows = effectiveS >= 0 && effectiveS < labels.length ? (strikesByTime[labels[effectiveS]] || []) : [];
  const endRows = effectiveE >= 0 && effectiveE < labels.length ? (strikesByTime[labels[effectiveE]] || []) : [];

  if (endRows.length > 0) {
    if (sameBucket) {
      changesVsPrevClose(labels, strikesByTime, effectiveE).byStrike.forEach(({ call: cChg, put: pChg }) => {
        if (cChg > 0) callBuildUp += cChg;
        else callUnwinding += cChg;
        if (pChg > 0) putBuildUp += pChg;
        else putUnwinding += pChg;
      });
    } else {
      const startMap = new Map();
      startRows.forEach((r) => {
        const existing = startMap.get(r.strike) || { call_oi: 0, put_oi: 0 };
        startMap.set(r.strike, {
          call_oi: existing.call_oi + (r.call_oi || 0),
          put_oi: existing.put_oi + (r.put_oi || 0),
        });
      });
      const endMap = new Map();
      endRows.forEach((r) => {
        const existing = endMap.get(r.strike) || { call_oi: 0, put_oi: 0 };
        endMap.set(r.strike, {
          call_oi: existing.call_oi + (r.call_oi || 0),
          put_oi: existing.put_oi + (r.put_oi || 0),
        });
      });

      const allStrikes = new Set([...startMap.keys(), ...endMap.keys()]);
      allStrikes.forEach((strike) => {
        const sv = startMap.get(strike) || { call_oi: 0, put_oi: 0 };
        const ev = endMap.get(strike) || { call_oi: 0, put_oi: 0 };
        const cChg = ev.call_oi - sv.call_oi;
        const pChg = ev.put_oi - sv.put_oi;

        if (cChg > 0) callBuildUp += cChg;
        else callUnwinding += cChg;

        if (pChg > 0) putBuildUp += pChg;
        else putUnwinding += pChg;
      });
    }
  } else {
    // Fallback if strike-wise data is not loaded yet
    callBuildUp = callChange > 0 ? callChange : 0;
    callUnwinding = callChange < 0 ? callChange : 0;
    putBuildUp = putChange > 0 ? putChange : 0;
    putUnwinding = putChange < 0 ? putChange : 0;
  }

  const totalBullsOi = putBuildUp + Math.abs(callUnwinding);
  const totalBearsOi = callBuildUp + Math.abs(putUnwinding);

  const callBuildUpPct = prevTotalCall > 0 ? Number(((callBuildUp / prevTotalCall) * 100).toFixed(2)) : 0;
  const callUnwindingPct = prevTotalCall > 0 ? Number(((callUnwinding / prevTotalCall) * 100).toFixed(2)) : 0;
  const callChangePct = prevTotalCall > 0 ? Number(((callChange / prevTotalCall) * 100).toFixed(2)) : 0;

  const putBuildUpPct = prevTotalPut > 0 ? Number(((putBuildUp / prevTotalPut) * 100).toFixed(2)) : 0;
  const putUnwindingPct = prevTotalPut > 0 ? Number(((putUnwinding / prevTotalPut) * 100).toFixed(2)) : 0;
  const putChangePct = prevTotalPut > 0 ? Number(((putChange / prevTotalPut) * 100).toFixed(2)) : 0;

  return {
    expiry,
    expiries,
    // null start = baseline is the previous day's close, not a bucket.
    startTime: sameBucket ? null : labels[s],
    endTime: labels[e],
    spot: endRow.spot,
    atm_strike: endRow.atm_strike,
    total_call_oi: totalCall,
    total_put_oi: totalPut,
    prev_total_call_oi: prevTotalCall,
    prev_total_put_oi: prevTotalPut,
    total_oi: totalOi,
    total_call_oi_change: callChange,
    total_put_oi_change: putChange,
    call_buildup: callBuildUp,
    call_unwinding: callUnwinding,
    put_buildup: putBuildUp,
    put_unwinding: putUnwinding,
    total_bulls_oi: totalBullsOi,
    total_bears_oi: totalBearsOi,
    call_buildup_pct: callBuildUpPct,
    call_unwinding_pct: callUnwindingPct,
    call_change_pct: callChangePct,
    put_buildup_pct: putBuildUpPct,
    put_unwinding_pct: putUnwindingPct,
    put_change_pct: putChangePct,
    pcr_oi: endRow.pcr_oi,
    pcr: endRow.pcr_oi,
    pcr_volume: endRow.pcr_volume,
    max_pain: endRow.max_pain,
    oi_change_pct: oiChangePct,
  };
}

// Strike-wise distribution for the window, centered on ATM and trimmed to the
// selected strike count. `call`/`put` are in lakhs; `callChg`/`putChg` always
// carry the raw window change for the VerticalOiChangeChart.
// Supports multi-expiry: sums OI across all selected expiries for each strike.
// Per-instrument strike configuration — the single source of truth for the
// range selector, mirroring the chart's INSTRUMENTS config.
//   * `strikeStep`             → the base point gap for that instrument's real
//                                strike grid (NIFTY 50, BANKNIFTY 100).
//   * `rangeConfig[range].half`   → how many steps to plot on EACH side of ATM
//                                (left = ATM - half … ATM + half = right).
//   * `rangeConfig[range].labelStepPoints` → the DIFFERENCE between two plotted
//                                strikes for that range (e.g. Show All → 250:
//                                strikes 24050, 24300, 24550, …). Every plotted
//                                bar also carries that label, so on this chart
//                                it is both the bar-spacing and the label step.
// Range selection is resolved condition-wise against the selected instrument:
// NIFTY 15 → half 7 at 100pt, BANKNIFTY Show All → half 7 at 700pt,
// SENSEX Show All → half 8 at 600pt, etc. The previous instrument's values are
// never carried over.
const INSTRUMENT_STRIKE = {
  "NIFTY 50": {
    strikeStep: 50,
    rangeConfig: {
      "5": { half: 5, labelStepPoints: 50 },
      "10": { half: 10, labelStepPoints: 50 },
      "15": { half: 7, labelStepPoints: 100 },
      "Show All": { half: 10, labelStepPoints: 250 },
    },
  },
  "BANK NIFTY": {
    strikeStep: 100,
    rangeConfig: {
      "5": { half: 5, labelStepPoints: 100 },
      "10": { half: 10, labelStepPoints: 100 },
      "15": { half: 7, labelStepPoints: 200 },
      "Show All": { half: 7, labelStepPoints: 700 },
    },
  },
  SENSEX: {
    strikeStep: 100,
    rangeConfig: {
      "5": { half: 5, labelStepPoints: 100 },
      "10": { half: 10, labelStepPoints: 100 },
      "15": { half: 7, labelStepPoints: 200 },
      "Show All": { half: 8, labelStepPoints: 600 },
    },
  },
  FINNIFTY: {
    strikeStep: 50,
    rangeConfig: {
      "5": { half: 5, labelStepPoints: 50 },
      "10": { half: 10, labelStepPoints: 50 },
      "15": { half: 7, labelStepPoints: 100 },
      "Show All": { half: 10, labelStepPoints: 250 },
    },
  },
};

export function getInstrumentConfig(key) {
  if (!key) return INSTRUMENT_STRIKE["NIFTY 50"];
  if (INSTRUMENT_STRIKE[key]) return INSTRUMENT_STRIKE[key];
  const s = String(key).toUpperCase().replace(/[-_]/g, " ").trim();
  if (s.includes("BANK")) return INSTRUMENT_STRIKE["BANK NIFTY"];
  if (s.includes("SENSEX")) return INSTRUMENT_STRIKE["SENSEX"];
  if (s.includes("FIN")) return INSTRUMENT_STRIKE["FINNIFTY"];
  if (s.includes("NIFTY")) return INSTRUMENT_STRIKE["NIFTY 50"];
  return INSTRUMENT_STRIKE["NIFTY 50"];
}

export function strikeDistribution(normalized, startIndex, endIndex, viewBy, centerStrike, strikeCount, instrumentKey, intradayTimes) {
  const { labels, summaryByTime, strikesByTime, expiries } = normalized;
  if (labels.length === 0) return [];

  const { s, e } = resolveWindowIndices(labels, startIndex, endIndex, intradayTimes);
  let effectiveE = e;
  while (effectiveE >= 0 && (!strikesByTime[labels[effectiveE]] || strikesByTime[labels[effectiveE]].length === 0)) {
    effectiveE--;
  }
  if (effectiveE < 0) {
    effectiveE = e;
    while (effectiveE < labels.length && (!strikesByTime[labels[effectiveE]] || strikesByTime[labels[effectiveE]].length === 0)) {
      effectiveE++;
    }
  }
  if (effectiveE < 0 || effectiveE >= labels.length) return [];

  const endRows = strikesByTime[labels[effectiveE]] || [];

  let effectiveS = s;
  if (effectiveS > effectiveE) effectiveS = effectiveE;
  while (effectiveS < effectiveE && (!strikesByTime[labels[effectiveS]] || strikesByTime[labels[effectiveS]].length === 0)) {
    effectiveS++;
  }
  const startRows = strikesByTime[labels[effectiveS]] || [];

  // Group by strike, summing across expiries
  const startMap = new Map();
  startRows.forEach((r) => {
    const existing = startMap.get(r.strike);
    if (existing) {
      existing.call_oi = (existing.call_oi || 0) + (r.call_oi || 0);
      existing.put_oi = (existing.put_oi || 0) + (r.put_oi || 0);
      existing.call_oi_change = (existing.call_oi_change || 0) + (r.call_oi_change || 0);
      existing.put_oi_change = (existing.put_oi_change || 0) + (r.put_oi_change || 0);
    } else {
      startMap.set(r.strike, { ...r });
    }
  });
  const endMap = new Map();
  endRows.forEach((r) => {
    const existing = endMap.get(r.strike);
    if (existing) {
      existing.call_oi = (existing.call_oi || 0) + (r.call_oi || 0);
      existing.put_oi = (existing.put_oi || 0) + (r.put_oi || 0);
      existing.call_oi_change = (existing.call_oi_change || 0) + (r.call_oi_change || 0);
      existing.put_oi_change = (existing.put_oi_change || 0) + (r.put_oi_change || 0);
    } else {
      endMap.set(r.strike, { ...r });
    }
  });

  const strikes = Array.from(new Set([...startMap.keys(), ...endMap.keys()])).sort((a, b) => a - b);
  const sameBucket = s === e || startIndex === 0;
  const isChange = viewBy === "Change in OI";
  const prevCloseChg = sameBucket ? changesVsPrevClose(labels, strikesByTime, effectiveE) : null;

  let rows = strikes.map((strike) => {
    const sv = startMap.get(strike);
    const ev = endMap.get(strike);
    const endCall = ev?.call_oi ?? 0;
    const endPut = ev?.put_oi ?? 0;
    const startCall = sv?.call_oi ?? 0;
    const startPut = sv?.put_oi ?? 0;

    const callChange = sameBucket ? (prevCloseChg.byStrike.get(strike)?.call ?? 0) : endCall - startCall;
    const putChange = sameBucket ? (prevCloseChg.byStrike.get(strike)?.put ?? 0) : endPut - startPut;

    return {
      strike,
      call: (isChange ? callChange : endCall) / 1e5,
      put: (isChange ? putChange : endPut) / 1e5,
      callAbs: endCall / 1e5,
      putAbs: endPut / 1e5,
      callChg: callChange / 1e5,
      putChg: putChange / 1e5,
    };
  });

  const atm = centerStrike != null
    ? centerStrike
    : (summaryByTime[labels[e]]?.atm_strike ?? rows[Math.floor(rows.length / 2)]?.strike);

  // Every listed strike: N strikes each side of ATM, or all of them. Labels may
  // be thinned by the chart, bars never are.
  const half = parseInt(String(strikeCount), 10);
  if (atm != null && Number.isFinite(half)) {
    const inst = getInstrumentConfig(instrumentKey);
    const roundedAtm = Math.round(atm / inst.strikeStep) * inst.strikeStep;
    const lo = roundedAtm - half * inst.strikeStep;
    const hi = roundedAtm + half * inst.strikeStep;
    rows = rows.filter((r) => r.strike >= lo && r.strike <= hi);
  }
  return rows;
}

export function getFilteredStrikeStats(normalized, startIndex, endIndex, strikeCount, instrumentKey, intradayTimes) {
  const { labels, summaryByTime, strikesByTime } = normalized;
  if (!labels || labels.length === 0) return null;

  const { s, e } = resolveWindowIndices(labels, startIndex, endIndex, intradayTimes);
  let effectiveE = e;
  while (effectiveE >= 0 && (!strikesByTime[labels[effectiveE]] || strikesByTime[labels[effectiveE]].length === 0)) {
    effectiveE--;
  }
  if (effectiveE < 0) {
    effectiveE = e;
    while (effectiveE < labels.length && (!strikesByTime[labels[effectiveE]] || strikesByTime[labels[effectiveE]].length === 0)) {
      effectiveE++;
    }
  }
  if (effectiveE < 0 || effectiveE >= labels.length) return null;

  const endRows = strikesByTime[labels[effectiveE]] || [];

  let effectiveS = s;
  if (effectiveS > effectiveE) effectiveS = effectiveE;
  while (effectiveS < effectiveE && (!strikesByTime[labels[effectiveS]] || strikesByTime[labels[effectiveS]].length === 0)) {
    effectiveS++;
  }
  const startRows = strikesByTime[labels[effectiveS]] || [];

  const startMap = new Map();
  startRows.forEach((r) => {
    const existing = startMap.get(r.strike) || { call_oi: 0, put_oi: 0 };
    startMap.set(r.strike, {
      call_oi: existing.call_oi + (r.call_oi || 0),
      put_oi: existing.put_oi + (r.put_oi || 0),
    });
  });

  const endMap = new Map();
  endRows.forEach((r) => {
    const existing = endMap.get(r.strike) || { call_oi: 0, put_oi: 0 };
    endMap.set(r.strike, {
      call_oi: existing.call_oi + (r.call_oi || 0),
      put_oi: existing.put_oi + (r.put_oi || 0),
    });
  });

  let strikes = Array.from(new Set([...startMap.keys(), ...endMap.keys()])).sort((a, b) => a - b);
  const strikeCountStr = String(strikeCount);

  if (strikeCountStr !== "Show All") {
    const atm = summaryByTime[labels[e]]?.atm_strike ?? strikes[Math.floor(strikes.length / 2)];
    if (atm != null) {
      const inst = getInstrumentConfig(instrumentKey);
      const halfCount = parseInt(strikeCountStr, 10) || 5;
      const roundedAtm = Math.round(atm / inst.strikeStep) * inst.strikeStep;
      const maxDiff = halfCount * inst.strikeStep;
      const minStrike = roundedAtm - maxDiff;
      const maxStrike = roundedAtm + maxDiff;

      strikes = strikes.filter((k) => k >= minStrike && k <= maxStrike);
    }
  }

  const sameBucket = s === e || startIndex === 0;
  let callOiSum = 0;
  let putOiSum = 0;
  let startCallSum = 0;
  let startPutSum = 0;
  let callChgSum = 0;
  let putChgSum = 0;
  let callBuildUpSum = 0;
  let callUnwindSum = 0;
  let putBuildUpSum = 0;
  let putUnwindSum = 0;

  const prevCloseChg = sameBucket ? changesVsPrevClose(labels, strikesByTime, effectiveE) : null;

  strikes.forEach((k) => {
    const ev = endMap.get(k) || { call_oi: 0, put_oi: 0 };
    const sv = startMap.get(k) || { call_oi: 0, put_oi: 0 };
    const endCall = ev.call_oi;
    const endPut = ev.put_oi;
    const startCall = sv.call_oi;
    const startPut = sv.put_oi;

    const callChg = sameBucket ? (prevCloseChg.byStrike.get(k)?.call ?? 0) : endCall - startCall;
    const putChg = sameBucket ? (prevCloseChg.byStrike.get(k)?.put ?? 0) : endPut - startPut;

    callOiSum += endCall;
    putOiSum += endPut;
    startCallSum += startCall;
    startPutSum += startPut;
    callChgSum += callChg;
    putChgSum += putChg;

    if (callChg > 0) callBuildUpSum += callChg;
    else callUnwindSum += callChg;

    if (putChg > 0) putBuildUpSum += putChg;
    else putUnwindSum += putChg;
  });

  const totalOiNum = callOiSum + putOiSum;
  const pcrVal = callOiSum > 0 ? Number((putOiSum / callOiSum).toFixed(2)) : 0;

  // Max Pain over selected strikes
  let rangeMaxPain = summaryByTime[labels[e]]?.max_pain || null;
  if (strikes.length > 0) {
    let bestK = strikes[0];
    let minPain = null;
    for (const expiryPrice of strikes) {
      let pain = 0;
      for (const k of strikes) {
        const ev = endMap.get(k) || { call_oi: 0, put_oi: 0 };
        if (expiryPrice > k) pain += (expiryPrice - k) * ev.call_oi;
        if (expiryPrice < k) pain += (k - expiryPrice) * ev.put_oi;
      }
      if (minPain === null || pain < minPain) {
        minPain = pain;
        bestK = expiryPrice;
      }
    }
    rangeMaxPain = bestK;
  }

  // No baseline today -> prev unknown: 0, never a copy of the current total.
  const prevCall = sameBucket ? (prevCloseChg.known ? Math.max(0, callOiSum - callChgSum) : 0) : startCallSum;
  const prevPut = sameBucket ? (prevCloseChg.known ? Math.max(0, putOiSum - putChgSum) : 0) : startPutSum;

  const totalBullsOi = putBuildUpSum + Math.abs(callUnwindSum);
  const totalBearsOi = callBuildUpSum + Math.abs(putUnwindSum);

  const callBuildUpPct = prevCall > 0 ? Number(((callBuildUpSum / prevCall) * 100).toFixed(2)) : 0;
  const callUnwindPct = prevCall > 0 ? Number(((callUnwindSum / prevCall) * 100).toFixed(2)) : 0;
  const callChgPct = prevCall > 0 ? Number(((callChgSum / prevCall) * 100).toFixed(2)) : 0;

  const putBuildUpPct = prevPut > 0 ? Number(((putBuildUpSum / prevPut) * 100).toFixed(2)) : 0;
  const putUnwindPct = prevPut > 0 ? Number(((putUnwindSum / prevPut) * 100).toFixed(2)) : 0;
  const putChgPct = prevPut > 0 ? Number(((putChgSum / prevPut) * 100).toFixed(2)) : 0;

  const oiChangePct = totalOiNum > 0 ? Number((((callChgSum + putChgSum) / totalOiNum) * 100).toFixed(2)) : 0;

  return {
    total_call_oi: callOiSum,
    total_put_oi: putOiSum,
    prev_total_call_oi: prevCall,
    prev_total_put_oi: prevPut,
    total_oi: Math.round(totalOiNum).toLocaleString("en-IN"),
    total_call_oi_change: callChgSum,
    total_put_oi_change: putChgSum,
    call_buildup: callBuildUpSum,
    call_unwinding: callUnwindSum,
    put_buildup: putBuildUpSum,
    put_unwinding: putUnwindSum,
    total_bulls_oi: totalBullsOi,
    total_bears_oi: totalBearsOi,
    call_buildup_pct: callBuildUpPct,
    call_unwinding_pct: callUnwindPct,
    call_change_pct: callChgPct,
    put_buildup_pct: putBuildUpPct,
    put_unwinding_pct: putUnwindPct,
    put_change_pct: putChgPct,
    oi_change_pct: oiChangePct,
    pcr: pcrVal,
    pcr_oi: pcrVal,
    max_pain: rangeMaxPain,
  };
}

// "25AUG2026" -> "25 Aug 2026"
export function formatAngelExpiry(expiry) {
  if (!expiry || typeof expiry !== "string") return "";
  const m = expiry.match(/^(\d{1,2})([A-Z]{3})(\d{4})$/i);
  if (!m) return expiry;
  const months = {
    JAN: "Jan", FEB: "Feb", MAR: "Mar", APR: "Apr", MAY: "May", JUN: "Jun",
    JUL: "Jul", AUG: "Aug", SEP: "Sep", OCT: "Oct", NOV: "Nov", DEC: "Dec"
  };
  return `${m[1]} ${months[m[2].toUpperCase()] || m[2].toUpperCase()} ${m[3]}`;
}