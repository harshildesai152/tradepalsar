/* ---------- helpers ---------- */
export const pad = (n) => String(n).padStart(2, '0');

export const timeOf = (b, timestamps) => {
  if (timestamps && timestamps[b]) return timestamps[b];
  const m = 9 * 60 + 15 + 3 * b;
  return pad(Math.floor(m / 60)) + ':' + pad(m % 60);
};

export const num = (v, d = 0) =>
  Number(v).toLocaleString('en-IN', {
    minimumFractionDigits: d,
    maximumFractionDigits: d,
  });

export function fmt(v, signed) {
  const a = Math.abs(v);
  let s;
  if (a >= 1e7) s = (a / 1e7).toFixed(2) + 'Cr';
  else if (a >= 1e5) s = (a / 1e5).toFixed(2) + 'L';
  else if (a >= 1e3) s = (a / 1e3).toFixed(1) + 'K';
  else s = String(Math.round(a));
  return (v < 0 ? '−' : signed && v > 0 ? '+' : '') + s;
}

export const clamp = (x, a, b) => Math.max(a, Math.min(b, x));

export const cssv = (n) => {
  if (typeof document === 'undefined') return '';
  return getComputedStyle(document.documentElement).getPropertyValue(n).trim();
};

/**
 * Helper to compute IST market hours status and window bounds (`from` & `to`).
 * Defaults `from` = "09:15".
 * During market hours (Mon-Fri 09:15-15:40 IST), `to` = current IST HH:MM.
 * Outside market hours (after 15:40 IST or weekends), `to` = "15:40".
 */
export function getMarketWindowTimes() {
  const now = new Date();
  const utc = now.getTime() + now.getTimezoneOffset() * 60000;
  const istOffset = 5.5 * 3600000; // IST is UTC+5:30
  const istDate = new Date(utc + istOffset);

  const day = istDate.getDay(); // 0 = Sun, 6 = Sat
  const hours = istDate.getHours();
  const minutes = istDate.getMinutes();
  const currentMins = hours * 60 + minutes;

  const openMins = 9 * 60 + 15;   // 09:15 IST
  const closeMins = 15 * 60 + 40; // 15:40 IST

  const isWeekday = day >= 1 && day <= 5;
  const isMarketOpen = isWeekday && currentMins >= openMins && currentMins <= closeMins;

  const fromTime = "09:15";
  let toTime = "15:40";

  if (isMarketOpen) {
    const hh = String(hours).padStart(2, "0");
    const mm = String(minutes).padStart(2, "0");
    toTime = `${hh}:${mm}`;
  } else {
    toTime = "15:40";
  }

  const secIntoBucket = ((currentMins - openMins) * 60 + istDate.getSeconds()) % 180;
  return { fromTime, toTime, isMarketOpen, nowMin: currentMins, secIntoBucket: (secIntoBucket + 180) % 180 };
}

/* ---------- Data structures & constants ---------- */
export const REG = {
  lb: {
    n: 'Long Buildup',
    c: 'Price ↑ + OI ↑',
    v: '--r-lb',
    ic: '<path d="M12 19V5M5.5 11.5 12 5l6.5 6.5"/>',
  },
  sb: {
    n: 'Short Buildup',
    c: 'Price ↓ + OI ↑',
    v: '--r-sb',
    ic: '<path d="M12 5v14M5.5 12.5 12 19l6.5-6.5"/>',
  },
  sc: {
    n: 'Short Covering',
    c: 'Price ↑ + OI ↓',
    v: '--r-sc',
    ic: '<path d="M7 17 17 7M9 7h8v8"/>',
  },
  lu: {
    n: 'Long Unwinding',
    c: 'Price ↓ + OI ↓',
    v: '--r-lu',
    ic: '<path d="M7 7l10 10M17 9v8H9"/>',
  },
};

/* ---------- Index/Atm helpers ---------- */
export const atmIdx = (D, b) => {
  if (!D || !D.K || !D.K.length) return 0;
  const safeB = Math.max(0, Math.min(b || 0, (D.NB || 1) - 1));
  const spotVal = D.spot?.[safeB] || D.spot?.find((x) => x > 0) || D.S0 || 0;
  if (!spotVal) return 0;

  let bestIdx = 0;
  let minDiff = Infinity;
  for (let i = 0; i < D.K.length; i++) {
    const diff = Math.abs(D.K[i] - spotVal);
    if (diff < minDiff) {
      minDiff = diff;
      bestIdx = i;
    }
  }
  return bestIdx;
};

export const sumWin = (D, side, i, a, b) => {
  if (!D) return 0;
  const c = side === 'c' ? D.cC : D.cP;
  if (!c || !c.length) return 0;
  const safeB = Math.max(0, Math.min(b || 0, D.NB - 1));
  const safeA = Math.max(0, Math.min(a || 0, D.NB - 1));
  const safeI = i !== undefined && i !== null ? Math.max(0, Math.min(i, D.n - 1)) : 0;
  const valB = c[safeB]?.[safeI] ?? 0;
  const valA = a > 0 && c[safeA - 1] ? c[safeA - 1][safeI] ?? 0 : 0;
  return valB - valA;
};

export const totWin = (D, side, a, b) => {
  if (!D || !D.n) return 0;
  let s = 0;
  for (let i = 0; i < D.n; i++) s += sumWin(D, side, i, a, b);
  return s;
};

export function wallState(side, i, D, t) {
  if (!D || !D.oiC) return 'hold';
  const safeT = Math.max(0, Math.min(t || 0, D.NB - 1));
  const safeI = i !== undefined && i !== null ? Math.max(0, Math.min(i, D.n - 1)) : 0;
  const a = Math.max(1, safeT - 4);
  const oiArr = side === 'c' ? D.oiC : D.oiP;
  const oi = oiArr?.[safeT]?.[safeI] ?? 0;
  const d = sumWin(D, side, safeI, a, safeT);
  return d > oi * 0.004 ? 'build' : d < -oi * 0.004 ? 'unwind' : 'hold';
}

/* ---------- Analysis helper ---------- */
export function analyse(D, t) {
  if (!D || !D.spot || D.spot.length === 0) return null;
  const safeT = Math.max(0, Math.min(t || 0, D.NB - 1));
  const sp = D.spot[safeT] ?? D.S0 ?? 0;
  const cw = D.callWall?.[safeT] ?? 0;
  const pw = D.putWall?.[safeT] ?? 0;
  const a5 = Math.max(1, safeT - 4);
  const a10 = Math.max(1, safeT - 9);

  const cB = sumWin(D, 'c', cw, a5, safeT);
  const pB = sumWin(D, 'p', pw, a5, safeT);
  const inside = sp > (D.K[pw] ?? sp) && sp < (D.K[cw] ?? sp);
  const pcr = D.pcr?.[safeT] ?? 1;
  const mp = D.maxPain?.[safeT] ?? sp;
  const mpd = sp ? ((mp - sp) / sp) * 100 : 0;
  const cN = totWin(D, 'c', a10, safeT);
  const pN = totWin(D, 'p', a10, safeT);
  const rg = D.regime?.[safeT] || { k: 'flat', d: 0, ds: 0 };
  let score = 0;
  const ev = [];
  ev.push(
    inside
      ? {
          tone: 'flat',
          h: 'Spot is between the walls',
          b: `${num(D.K[pw])} put wall and ${num(D.K[cw])} call wall both contain price.`,
        }
      : {
          tone: sp >= D.K[cw] ? 'bull' : 'bear',
          h: sp >= D.K[cw] ? 'Spot is above the call wall' : 'Spot is below the put wall',
          b: 'Price has moved outside the range the writers defended.',
        }
  );
  if (!inside) score += sp >= D.K[cw] ? 1.5 : -1.5;
  if (cB > 0 && pB > 0)
    ev.push({
      tone: 'flat',
      h: 'Both walls are adding OI',
      b: `Call wall ${fmt(cB, true)} and put wall ${fmt(pB, true)} in the last 15 min.`,
    });
  else if (cB > 0) {
    ev.push({
      tone: 'bear',
      h: 'Call wall is getting heavier',
      b: `${fmt(cB, true)} at ${num(D.K[cw])} while the put wall is flat.`,
    });
    score -= 1;
  } else if (pB > 0) {
    ev.push({
      tone: 'bull',
      h: 'Put wall is getting heavier',
      b: `${fmt(pB, true)} at ${num(D.K[pw])} while the call wall is flat.`,
    });
    score += 1;
  } else
    ev.push({
      tone: 'flat',
      h: 'Neither wall is adding',
      b: 'Writers are not defending either side right now.',
    });

  if (pcr < 0.7) {
    ev.push({
      tone: 'bear',
      h: 'Call-heavy positioning',
      b: `PCR ${pcr.toFixed(2)} means more call OI than put OI.`,
    });
    score -= 1;
  } else if (pcr > 1.2) {
    ev.push({
      tone: 'bull',
      h: 'Put-heavy positioning',
      b: `PCR ${pcr.toFixed(2)} means more put OI than call OI.`,
    });
    score += 1;
  } else
    ev.push({
      tone: 'flat',
      h: 'Balanced positioning',
      b: `PCR ${pcr.toFixed(2)} is close to even.`,
    });

  if (Math.abs(mpd) > 0.3) {
    ev.push({
      tone: mpd > 0 ? 'bull' : 'bear',
      h: `Max pain is ${mpd > 0 ? 'above' : 'below'} spot`,
      b: `${num(mp)} is ${num(Math.abs(mp - sp))} pts away, which pulls price ${
        mpd > 0 ? 'up' : 'down'
      }.`,
    });
    score += mpd > 0 ? 0.5 : -0.5;
  } else
    ev.push({
      tone: 'flat',
      h: 'Spot is near max pain',
      b: `${num(mp)} is within ${num(Math.abs(mp - sp))} pts of spot.`,
    });

  if (pN - cN > 0 && Math.abs(pN - cN) > 0) {
    ev.push({
      tone: pN > cN ? 'bull' : 'bear',
      h: `${pN > cN ? 'Puts' : 'Calls'} added more in 30 min`,
      b: `Put ${fmt(pN, true)} against call ${fmt(cN, true)}.`,
    });
    score += pN > cN ? 0.5 : -0.5;
  } else
    ev.push({
      tone: 'bear',
      h: 'Calls added more in 30 min',
      b: `Call ${fmt(cN, true)} against put ${fmt(pN, true)}.`,
    }),
      (score -= 0.5);

  let title = 'Range lean',
    color = 'var(--faint)';
  if (score >= 1.5) {
    title = 'Bullish lean';
    color = 'var(--put)';
  } else if (score <= -1.5) {
    title = 'Bearish lean';
    color = 'var(--call)';
  } else if (!inside) {
    title = sp >= D.K[cw] ? 'Breakout risk' : 'Breakdown risk';
    color = 'var(--amber)';
  }
  const conf = clamp(Math.round(38 + Math.abs(score) * 13 + (inside && Math.abs(score) < 1.5 ? 14 : 0)), 25, 92);
  const text = inside
    ? `Spot ${num(sp, 1)} sits between the ${num(D.K[pw])} put wall and the ${num(D.K[cw])} call wall. ${
        cB > 0 && pB > 0 ? 'Both walls are still adding OI.' : 'Writers are not adding on both sides.'
      }`
    : `Spot ${num(sp, 1)} is outside the ${num(D.K[pw])} to ${num(D.K[cw])} writer range.`;

  return { title, color, text, conf, ev, inside, cw, pw, cB, pB, mp, rg, sp, pcr, score };
}

/**
 * The forming (current) bucket, taken from the live snapshot.
 *
 * The history response is cached on the server per 3-min bucket, so within a
 * bucket every poll returned the same forming-bucket values: they were read
 * once at the start of the bucket and only refreshed after the collector
 * stored it, i.e. the page moved every ~3 min instead of every poll. The
 * snapshot endpoint (`/api/oi/index/{index}?expiry=`) is the backend's live,
 * uncached chain and is already fetched on every poll, so its strikes replace
 * the current bucket here (or add it when history does not have it yet).
 *
 * Only a `live` snapshot observed inside the current bucket, for the same
 * expiry, is used. Its *_change fields are set to 0 so the 09:15 baseline is
 * still taken from stored rows (the live change basis can differ).
 * Returns null when nothing should change.
 */
function liveBucketFromSnapshot(historyData, snapshotData, nowMin) {
  if (nowMin == null || !snapshotData || snapshotData.source !== 'live') return null;
  const rows = Array.isArray(snapshotData.strikes) ? snapshotData.strikes : [];
  const asOf = String(snapshotData.as_of || '');
  if (!rows.length || asOf.length < 16) return null;
  const hExp = String(historyData.expiry || '').toUpperCase();
  const sExp = String(snapshotData.expiry || '').toUpperCase();
  if (hExp && sExp && hExp !== sExp) return null;

  const interval = Number(historyData.interval) || 3;
  const OPEN = 9 * 60 + 15;
  const slot = Math.floor((nowMin - OPEN) / interval);
  if (slot < 1) return null; // 09:15 is the open baseline, never overwritten
  const slotMin = OPEN + slot * interval;
  const asMin = Number(asOf.slice(11, 13)) * 60 + Number(asOf.slice(14, 16));
  // Observed before this bucket began (stale chain) or in the future: skip.
  if (!(asMin >= slotMin && asMin < slotMin + interval)) return null;

  const pad = (x) => String(x).padStart(2, '0');
  const hhmm = `${pad(Math.floor(slotMin / 60))}:${pad(slotMin % 60)}`;
  const summary = historyData.summary || [];
  const lastBucket = String(summary[summary.length - 1]?.bucket || '');
  const day = lastBucket.slice(0, 10) || asOf.slice(0, 10);
  if (day !== asOf.slice(0, 10)) return null; // history is another session
  const tz = lastBucket.length > 19 ? lastBucket.slice(19).replace(/^\.\d+/, '') : '+05:30';
  const bucket = `${day}T${hhmm}:00${tz || '+05:30'}`;

  // Drop whatever history holds for this bucket (the early, frozen read).
  const sameSlot = (b) => String(b || '').slice(11, 16) === hhmm && String(b || '').slice(0, 10) === day;
  const keptSummary = summary.filter((s) => !sameSlot(s.bucket));
  const keptStrikes = (historyData.strikes || []).filter((r) => !sameSlot(r.bucket));

  const liveSummary = {
    bucket,
    spot: Number(snapshotData.spot) || undefined,
    total_call_oi: Number(snapshotData.total_call_oi) || 0,
    total_put_oi: Number(snapshotData.total_put_oi) || 0,
    max_pain: Number(snapshotData.max_pain) || undefined,
    atm_strike: Number(snapshotData.atm_strike) || undefined,
  };
  if (Number(snapshotData.pcr_oi) > 0) liveSummary.pcr_oi = Number(snapshotData.pcr_oi);
  const liveStrikes = rows.map((r) => ({
    bucket,
    strike: r.strike,
    call_oi: Number(r.call_oi) || 0,
    put_oi: Number(r.put_oi) || 0,
    call_oi_change: 0,
    put_oi_change: 0,
  }));
  return { summary: [...keptSummary, liveSummary], strikes: [...keptStrikes, ...liveStrikes] };
}

/**
 * Transforms real FastAPI `/api/oi/index/{index}/history` response
 * and optional live snapshot into the `D` dataset shape expected by the UI.
 */
export function transformHistoryToBuildupData(historyData, snapshotData, futuresData = null, nowMin = null) {
  if (!historyData || !historyData.summary || historyData.summary.length === 0) {
    return null;
  }

  const live = liveBucketFromSnapshot(historyData, snapshotData, nowMin);
  const summary = live ? live.summary : historyData.summary;
  const rawStrikes = live ? live.strikes : historyData.strikes || [];
  const sparseNB = summary.length;

  // Extract bucket timestamps formatted HH:MM (one per stored, possibly sparse,
  // bucket). The stored feed can have holes (collector rate limits / restarts),
  // so these are NOT assumed to be evenly spaced.
  const sparseTimestamps = summary.map((s) => {
    if (!s.bucket) return "09:15";
    const dt = new Date(s.bucket);
    if (isNaN(dt.getTime())) {
      return String(s.bucket).slice(11, 16) || "09:15";
    }
    const hh = String(dt.getHours()).padStart(2, "0");
    const mm = String(dt.getMinutes()).padStart(2, "0");
    return `${hh}:${mm}`;
  });

  // Collect unique strikes sorted ascending
  const strikeSet = new Set();
  rawStrikes.forEach((r) => {
    if (r.strike !== undefined && r.strike !== null) {
      strikeSet.add(Number(r.strike));
    }
  });

  if (strikeSet.size === 0 && snapshotData?.strikes) {
    snapshotData.strikes.forEach((r) => {
      if (r.strike !== undefined && r.strike !== null) {
        strikeSet.add(Number(r.strike));
      }
    });
  }

  let K = Array.from(strikeSet).sort((a, b) => a - b);
  if (K.length === 0) {
    const spot0 = summary[0]?.spot || 23000;
    const baseAtm = Math.round(spot0 / 50) * 50;
    K = Array.from({ length: 21 }, (_, i) => baseAtm + (i - 10) * 50);
  }

  const n = K.length;
  const step = n > 1 ? K[1] - K[0] : 50;
  const strikeMap = new Map();
  K.forEach((k, i) => strikeMap.set(k, i));

  const bucketMap = new Map();
  summary.forEach((s, b) => {
    if (s.bucket) bucketMap.set(s.bucket, b);
  });

  const defaultSpot = Number(snapshotData?.spot) || Number(snapshotData?.atm_strike) || 0;

  // Spot is never 0: a bucket stored without spot carries the previous one,
  // leading gaps take the first real spot (else the snapshot's).
  const rawSpot = summary.map((s) => Number(s.spot) || 0);
  let currentSpot = rawSpot.find((sp) => sp > 0) || defaultSpot;
  const spot = rawSpot.map((sp) => (sp > 0 ? (currentSpot = sp) : currentSpot));

  const S0 = spot[0] || defaultSpot || 23200;
  const totC = summary.map((s) => Number(s.total_call_oi) || 0);
  const totP = summary.map((s) => Number(s.total_put_oi) || 0);
  const pcr = summary.map((s, b) =>
    s.pcr_oi !== undefined && s.pcr_oi !== null
      ? Number(s.pcr_oi)
      : totC[b] > 0
      ? totP[b] / totC[b]
      : 1
  );
  const maxPain = summary.map((s) => Number(s.max_pain || s.atm_strike) || S0);

  const zeroMatrix = () => Array.from({ length: sparseNB }, () => new Array(n).fill(0));
  const oiCsparse = zeroMatrix();
  const oiPsparse = zeroMatrix();
  const dCsparse = zeroMatrix();
  const dPsparse = zeroMatrix();
  const seen = Array.from({ length: sparseNB }, () => new Array(n).fill(false));

  rawStrikes.forEach((r) => {
    const b = bucketMap.get(r.bucket);
    const i = strikeMap.get(Number(r.strike));
    if (b !== undefined && i !== undefined) {
      oiCsparse[b][i] = Number(r.call_oi) || 0;
      oiPsparse[b][i] = Number(r.put_oi) || 0;
      dCsparse[b][i] = Number(r.call_oi_change) || 0;
      dPsparse[b][i] = Number(r.put_oi_change) || 0;
      seen[b][i] = true;
    }
  });

  /* -------------------------------------------------------------------------
   * Opening (09:15) OI per strike = the previous session's closing OI: OI
   * cannot move before the first trade. Every stored row carries
   * change = OI - prev close, so prev close = OI - change from any bucket
   * stored with a baseline (a bucket saved without one has all-zero changes
   * and is skipped). A stored 09:15 row is the fallback. If neither exists the
   * baseline is unavailable: `openKnown` is false and the UI shows "—".
   * ---------------------------------------------------------------------- */
  const openC = new Array(n).fill(null);
  const openP = new Array(n).fill(null);
  for (let b = 0; b < sparseNB; b++) {
    if (!dCsparse[b].some((v) => v !== 0) && !dPsparse[b].some((v) => v !== 0)) continue;
    for (let i = 0; i < n; i++) {
      if (openC[i] !== null || !seen[b][i]) continue;
      openC[i] = Math.max(0, oiCsparse[b][i] - dCsparse[b][i]);
      openP[i] = Math.max(0, oiPsparse[b][i] - dPsparse[b][i]);
    }
  }
  const intervalMin = Number(historyData.interval) || 3;
  const OPEN_MIN = 9 * 60 + 15;
  const toMin = (t) => {
    const [h, m] = String(t).split(":").map(Number);
    return (h || 0) * 60 + (m || 0);
  };
  const openSparse = sparseTimestamps.findIndex((t) => toMin(t) === OPEN_MIN);
  const openKnown = openC.some((v) => v !== null) || openSparse >= 0;
  // First stored row of each strike: baseline for strikes the rule above missed.
  const firstSeen = (src, i) => {
    for (let b = 0; b < sparseNB; b++) if (seen[b][i]) return src[b][i];
    return 0;
  };
  for (let i = 0; i < n; i++) {
    if (openC[i] !== null) continue;
    const useOpen = openSparse >= 0 && seen[openSparse][i];
    openC[i] = useOpen ? oiCsparse[openSparse][i] : firstSeen(oiCsparse, i);
    openP[i] = useOpen ? oiPsparse[openSparse][i] : firstSeen(oiPsparse, i);
  }

  /* -------------------------------------------------------------------------
   * Dense, evenly spaced 3-min grid from 09:15 (slot 0 = the open). A label is
   * the bucket START; the collector stores each bucket once, from its first
   * fetch inside it (START + ~15s), so the label is ~the as-of time. The
   * current bucket is served from the live chain and updates every poll. Slots with no stored bucket carry the last
   * value forward so the math stays continuous, and `real[slot]` is false so
   * charts skip them instead of drawing a fake flat segment.
   * ---------------------------------------------------------------------- */
  const lastMin = sparseTimestamps.reduce(
    (mx, t) => Math.max(mx, toMin(t)),
    OPEN_MIN
  );
  const slotCount =
    Math.max(0, Math.floor((lastMin - OPEN_MIN) / intervalMin)) + 1;

  const timestamps = [];
  const slotToSparse = new Array(slotCount).fill(-1);
  for (let slot = 0; slot < slotCount; slot++) {
    const mins = OPEN_MIN + slot * intervalMin;
    const hh = String(Math.floor(mins / 60)).padStart(2, "0");
    const mm = String(mins % 60).padStart(2, "0");
    timestamps.push(`${hh}:${mm}`);
  }
  sparseTimestamps.forEach((t, i) => {
    const slot = Math.round((toMin(t) - OPEN_MIN) / intervalMin);
    if (slot >= 0 && slot < slotCount && slotToSparse[slot] === -1) {
      slotToSparse[slot] = i;
    }
  });

  const real = slotToSparse.map((si, slot) => si >= 0 || (slot === 0 && openKnown));
  // Slot 0 is the open baseline; later slots are stored rows or carried forward.
  // A strike with no row in a stored bucket carries its last value (never 0).
  const denseMatrix = (src, open) => {
    const out = [open.slice()];
    for (let slot = 1; slot < slotCount; slot++) {
      const si = slotToSparse[slot];
      const prev = out[slot - 1];
      out.push(si >= 0 ? src[si].map((v, i) => (seen[si][i] ? v : prev[i])) : prev.slice());
    }
    return out;
  };
  // Series: missing slots carry the last value; leading gaps take the first real one.
  const denseSeries = (src, slot0) => {
    const firstReal = slotToSparse.find((si) => si >= 0);
    const out = [slot0 ?? (firstReal !== undefined ? src[firstReal] : 0)];
    for (let slot = 1; slot < slotCount; slot++) {
      const si = slotToSparse[slot];
      out.push(si >= 0 ? src[si] : out[slot - 1]);
    }
    return out;
  };
  const sumArr = (arr) => arr.reduce((x, y) => x + y, 0);
  const painAt = (c, p) => {
    let best = K[0], min = Infinity;
    for (const x of K) {
      let pain = 0;
      for (let i = 0; i < n; i++) pain += (x > K[i] ? (x - K[i]) * c[i] : 0) + (x < K[i] ? (K[i] - x) * p[i] : 0);
      if (pain < min) { min = pain; best = x; }
    }
    return best;
  };

  const oiC = denseMatrix(oiCsparse, openC);
  const oiP = denseMatrix(oiPsparse, openP);
  // Slot-0 aggregates come from the same opening strikes as oiC[0]/oiP[0], so
  // 09:15 total + every period change == current total.
  const totC0 = sumArr(openC), totP0 = sumArr(openP);
  const spotDense = denseSeries(spot, null);
  const spotReal = slotToSparse.map((si) => si >= 0);
  const totCDense = denseSeries(totC, openKnown ? totC0 : null);
  const totPDense = denseSeries(totP, openKnown ? totP0 : null);
  const pcrDense = denseSeries(pcr, openKnown && totC0 > 0 ? totP0 / totC0 : null);
  const maxPainDense = denseSeries(maxPain, openKnown ? painAt(openC, openP) : null);
  const NB = slotCount;

  // Futures: own contract's 3-min closes mapped onto the grid (never spot).
  const futBySlot = new Map();
  (futuresData?.series || []).forEach((r) => {
    const slot = Math.round((toMin(r.t) - OPEN_MIN) / intervalMin);
    if (slot >= 0 && slot < slotCount && Number(r.ltp) > 0) futBySlot.set(slot, Number(r.ltp));
  });
  // The live quote fills the newest slot: the 3-min candle of a forming
  // bucket is often not published yet, and when the series call failed the
  // quote is the only futures price there is.
  const futLtp = Number(futuresData?.ltp) || 0;
  const lastSlot = slotCount - 1;
  const liveNow = nowMin != null && Math.floor((nowMin - OPEN_MIN) / intervalMin) === lastSlot;
  const seriesFut = futBySlot.size > 0;
  if (futLtp > 0 && (liveNow || !seriesFut)) futBySlot.set(lastSlot, futLtp);
  // The forming bucket's spot follows the streamed index price (the option
  // chain's spot refreshes only every ~30s). Stored buckets are never touched.
  const spotLive = Number(futuresData?.spot_ltp) || 0;
  if (liveNow && futuresData?.live && spotLive > 0) spotDense[lastSlot] = spotLive;
  let futDense = null, futReal = null;
  if (futBySlot.size) {
    futReal = [];
    futDense = [];
    const firstSlot = Math.min(...futBySlot.keys());
    const firstFut = futBySlot.get(firstSlot);
    for (let slot = 0; slot < slotCount; slot++) {
      futReal.push(futBySlot.has(slot));
      // Series present: leading gap takes the first candle. Quote only: no
      // price is known before the quote's slot, so earlier slots stay null.
      const carry = slot ? futDense[slot - 1] : seriesFut ? firstFut : null;
      futDense.push(futBySlot.get(slot) ?? (slot < firstSlot && !seriesFut ? null : carry));
    }
  }

  // Per-bucket change (bucket minus the previous slot); 0 at the open.
  const perBucket = (oi) => oi.map((row, b) => (b ? row.map((v, i) => v - oi[b - 1][i]) : new Array(n).fill(0)));
  const dC = perBucket(oiC);
  const dP = perBucket(oiP);

  const cC = Array.from({ length: NB }, () => new Array(n).fill(0));
  const cP = Array.from({ length: NB }, () => new Array(n).fill(0));
  for (let b = 0; b < NB; b++) {
    for (let i = 0; i < n; i++) {
      cC[b][i] = oiC[b][i] - oiC[0][i];
      cP[b][i] = oiP[b][i] - oiP[0][i];
    }
  }

  const callWall = [];
  const putWall = [];
  for (let b = 0; b < NB; b++) {
    const sp = spotDense[b];
    let cw = -1,
      pw = -1;
    for (let i = 0; i < n; i++) {
      if (K[i] >= sp && (cw < 0 || oiC[b][i] > oiC[b][cw])) cw = i;
      if (K[i] <= sp && (pw < 0 || oiP[b][i] > oiP[b][pw])) pw = i;
    }
    if (cw < 0) cw = 0;
    if (pw < 0) pw = 0;
    callWall.push(cw);
    putWall.push(pw);
  }

  const regime = [];
  for (let b = 0; b < NB; b++) {
    if (b < 3) {
      regime.push(null);
      continue;
    }
    let d = 0;
    for (let j = b - 2; j <= b; j++) {
      d += sumArr(dC[j]) + sumArr(dP[j]);
    }
    const ds = spotDense[b] - spotDense[b - 3];
    if (Math.abs(ds) < S0 * 0.00003) {
      regime.push({ k: "flat", d, ds });
      continue;
    }
    const k = d >= 0 ? (ds > 0 ? "lb" : "sb") : ds > 0 ? "sc" : "lu";
    regime.push({ k, d, ds });
  }

  return {
    K,
    n,
    NB,
    step,
    S0,
    timestamps,
    spot: spotDense,
    fut: futDense,
    dC,
    dP,
    oiC,
    oiP,
    cC,
    cP,
    totC: totCDense,
    totP: totPDense,
    pcr: pcrDense,
    maxPain: maxPainDense,
    callWall,
    putWall,
    regime,
    openKnown,
    real,
    spotReal,
    futReal,
    spotPrev: Number(futuresData?.spot_prev_close) || null,
    futPrev: Number(futuresData?.prev_close) || null,
    // The bucket still forming right now (its values update every poll).
    liveSlot: nowMin != null && Math.floor((nowMin - OPEN_MIN) / intervalMin) === NB - 1 ? NB - 1 : -1,
    asOf: snapshotData?.as_of || null,
  };
}

