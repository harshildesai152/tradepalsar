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

  return { fromTime, toTime, isMarketOpen };
}

/* ---------- Data structures & constants ---------- */
export const INDICES = {
  'NIFTY 50': { spot: 23428.3, step: 50, oi: 1, seed: 11 },
  'BANK NIFTY': { spot: 52340.6, step: 100, oi: 0.55, seed: 23 },
  'FIN NIFTY': { spot: 24610.2, step: 50, oi: 0.35, seed: 41 },
  'SENSEX': { spot: 76412.4, step: 100, oi: 0.7, seed: 37 },
};

export const EXPIRIES = ['22 SEP 2026', '29 SEP 2026', '06 OCT 2026'];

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

export function mulberry(a) {
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/**
 * Synthetic snapshot builder (Default demo data generator).
 * A live API snapshot maps directly to this exact dataset object layout.
 */
export function build(cfg, seed) {
  const rnd = mulberry(seed);
  const randn = () => {
    let u = 0,
      v = 0;
    while (!u) u = rnd();
    while (!v) v = rnd();
    return Math.sqrt(-2 * Math.log(u)) * Math.cos(6.2831853 * v);
  };
  const S0 = cfg.spot,
    st = cfg.step,
    NB = 69,
    HALF = 22;
  const atm0 = Math.round(S0 / st) * st;
  const K = [];
  for (let i = -HALF; i <= HALF; i++) K.push(atm0 + i * st);
  const n = K.length;
  const g = (k, c, w) => Math.exp(-Math.pow((k - c) / w, 2));
  const rp = (x) => Math.round((S0 * x) / st) * st;
  const cp = rp(1.0244),
    pp = rp(0.9817),
    cm = rp(1.0064),
    pm = rp(0.9983);
  let c0 = K.map(
    (k) =>
      (0.3 + 0.7 * g(k, cp, 7 * st) + 0.35 * g(k, cm, 3 * st)) *
      (k < S0 ? 0.55 : 1) *
      (0.85 + 0.3 * rnd())
  );
  let p0 = K.map(
    (k) =>
      (0.14 + 0.86 * g(k, pp, 7 * st) + 0.4 * g(k, pm, 3 * st)) *
      (k > S0 ? 0.55 : 1) *
      (0.85 + 0.3 * rnd())
  );
  const cmax = Math.max(...c0.filter((_, i) => K[i] >= S0)),
    pmax = Math.max(...p0.filter((_, i) => K[i] <= S0));
  c0 = c0.map((x) => (x / cmax) * 1.46e7 * cfg.oi);
  p0 = p0.map((x) => (x / pmax) * 1.16e7 * cfg.oi);
  const spot = [S0 * 1.0009];
  for (let b = 1; b < NB; b++)
    spot.push(spot[b - 1] + (S0 * 0.9999 - spot[b - 1]) * 0.04 + randn() * S0 * 0.00028);
  const sh = S0 - spot[NB - 1];
  for (let b = 0; b < NB; b++) spot[b] = Math.round((spot[b] + sh) * 20) / 20;
  const ph = K.map(() => rnd() * 6.28),
    base = 1.4e5 * cfg.oi;
  const zero = () => new Array(n).fill(0);
  const dC = [zero()],
    dP = [zero()],
    oiC = [c0.slice()],
    oiP = [p0.slice()];
  for (let b = 1; b < NB; b++) {
    const sp = spot[b],
      burst = b === 17 || b === 18 ? 3 : b === 41 ? 2.2 : 1;
    const rc = [],
      rq = [],
      lc = [],
      lp = [];
    for (let i = 0; i < n; i++) {
      const dist = (K[i] - sp) / st,
        gg = Math.exp(-Math.pow(dist / 8, 2));
      const gc = Math.sin(b / 9 + 0.6),
        gp = Math.sin(b / 11 + 2.4);
      const mc =
        (K[i] >= sp ? 0.2 : 0.05) +
        0.9 * Math.sin(b / 7 + ph[i]) * (K[i] >= sp ? 1 : 0.5) +
        0.55 * gc * (K[i] >= sp ? 1 : 0.4);
      const mp =
        (K[i] <= sp ? 0.2 : 0.05) +
        0.9 * Math.sin(b / 8 + ph[i] + 1.3) * (K[i] <= sp ? 1 : 0.5) +
        0.55 * gp * (K[i] <= sp ? 1 : 0.4);
      let c = (mc * base * gg + randn() * base * 0.9 * gg) * burst,
        p = (mp * base * gg + randn() * base * 0.9 * gg) * burst;
      if (K[i] === cp) c += 0.12 * base;
      if (K[i] === pp) p += 0.1 * base;
      const nc = Math.max(0, oiC[b - 1][i] + c),
        np = Math.max(0, oiP[b - 1][i] + p);
      rc.push(Math.round((nc - oiC[b - 1][i]) / 25) * 25);
      rq.push(Math.round((np - oiP[b - 1][i]) / 25) * 25);
      lc.push(oiC[b - 1][i] + rc[i]);
      lp.push(oiP[b - 1][i] + rq[i]);
    }
    dC.push(rc);
    dP.push(rq);
    oiC.push(lc);
    oiP.push(lp);
  }
  const fut = spot.map(
    (x, b) =>
      Math.round(
        (x + S0 * 0.0029 + S0 * 0.00008 * Math.sin(b / 9 + 1) + S0 * 0.00005 * Math.sin(b / 3.7)) * 20
      ) / 20
  );
  const cum = (d) => {
    const o = [d[0].slice()];
    for (let b = 1; b < NB; b++) o.push(o[b - 1].map((x, i) => x + d[b][i]));
    return o;
  };
  const cC = cum(dC),
    cP = cum(dP);
  const sum = (a) => a.reduce((x, y) => x + y, 0);
  const totC = oiC.map(sum),
    totP = oiP.map(sum),
    pcr = totP.map((p, b) => p / totC[b]);
  const maxPain = [],
    callWall = [],
    putWall = [];
  for (let b = 0; b < NB; b++) {
    let best = 0,
      bv = Infinity;
    for (let j = 0; j < n; j++) {
      let s = 0;
      for (let i = 0; i < n; i++) {
        s += oiC[b][i] * Math.max(K[j] - K[i], 0) + oiP[b][i] * Math.max(K[i] - K[j], 0);
      }
      if (s < bv) {
        bv = s;
        best = K[j];
      }
    }
    maxPain.push(best);
    let cw = -1,
      pw = -1;
    for (let i = 0; i < n; i++) {
      if (K[i] >= spot[b] && (cw < 0 || oiC[b][i] > oiC[b][cw])) cw = i;
      if (K[i] <= spot[b] && (pw < 0 || oiP[b][i] > oiP[b][pw])) pw = i;
    }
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
    for (let j = b - 2; j <= b; j++) d += sum(dC[j]) + sum(dP[j]);
    const ds = spot[b] - spot[b - 3];
    if (Math.abs(ds) < S0 * 0.00003) {
      regime.push({ k: 'flat', d, ds });
      continue;
    }
    const k = d >= 0 ? (ds > 0 ? 'lb' : 'sb') : ds > 0 ? 'sc' : 'lu';
    regime.push({ k, d, ds });
  }
  const timestamps = Array.from({ length: NB }, (_, b) => timeOf(b));
  return {
    K,
    n,
    NB,
    step: st,
    S0,
    timestamps,
    spot,
    fut,
    dC,
    dP,
    oiC,
    oiP,
    cC,
    cP,
    totC,
    totP,
    pcr,
    maxPain,
    callWall,
    putWall,
    regime,
  };
}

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
 * FUTURE API INTEGRATION MAPPER:
 * Pass live response payload to map into the exact `D` schema.
 */
export function mapApiToBuildupData(apiPayload) {
  if (!apiPayload) return null;
  return {
    K: apiPayload.K || [],
    n: apiPayload.K?.length || 0,
    NB: apiPayload.spot?.length || 0,
    step: apiPayload.step || 50,
    S0: apiPayload.S0 || apiPayload.spot?.[0] || 0,
    spot: apiPayload.spot || [],
    fut: apiPayload.fut || [],
    dC: apiPayload.dC || [],
    dP: apiPayload.dP || [],
    oiC: apiPayload.oiC || [],
    oiP: apiPayload.oiP || [],
    cC: apiPayload.cC || [],
    cP: apiPayload.cP || [],
    totC: apiPayload.totC || [],
    totP: apiPayload.totP || [],
    pcr: apiPayload.pcr || [],
    maxPain: apiPayload.maxPain || [],
    callWall: apiPayload.callWall || [],
    putWall: apiPayload.putWall || [],
    regime: apiPayload.regime || [],
  };
}

/**
 * Transforms real FastAPI `/api/oi/index/{index}/history` response
 * and optional live snapshot into the `D` dataset shape expected by the UI.
 */
export function transformHistoryToBuildupData(historyData, snapshotData) {
  if (!historyData || !historyData.summary || historyData.summary.length === 0) {
    return null;
  }

  const summary = historyData.summary;
  const rawStrikes = historyData.strikes || [];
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

  let lastKnownSpot = defaultSpot;
  summary.forEach((s) => {
    const sp = Number(s.spot) || Number(s.atm_strike) || 0;
    if (sp > 0) lastKnownSpot = sp;
  });

  const rawSpot = summary.map((s) => Number(s.spot) || Number(s.atm_strike) || 0);

  let currentSpot = lastKnownSpot;
  const spot = rawSpot.map((sp) => {
    if (sp > 0) {
      currentSpot = sp;
      return sp;
    }
    return currentSpot;
  });

  let firstValidSpot = spot.find((sp) => sp > 0) || defaultSpot;
  for (let b = 0; b < spot.length; b++) {
    if (spot[b] <= 0) {
      spot[b] = firstValidSpot;
    } else {
      firstValidSpot = spot[b];
    }
  }

  const S0 = spot[0] || defaultSpot || 23200;
  const fut = summary.map((s) => Number(s.fut || s.spot) || 0);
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

  rawStrikes.forEach((r) => {
    const b = bucketMap.get(r.bucket);
    const i = strikeMap.get(Number(r.strike));
    if (b !== undefined && i !== undefined) {
      oiCsparse[b][i] = Number(r.call_oi) || 0;
      oiPsparse[b][i] = Number(r.put_oi) || 0;
      dCsparse[b][i] = Number(r.call_oi_change) || 0;
      dPsparse[b][i] = Number(r.put_oi_change) || 0;
    }
  });

  /* -------------------------------------------------------------------------
   * Re-index the stored (potentially sparse) buckets onto a DENSE, evenly
   * spaced intraday grid starting at 09:15. The heatmap draws one time column
   * per grid slot, so holes in the feed would otherwise collapse the axis
   * (e.g. 15M showing a single 10:42 column). Missing slots are carried
   * forward at the last known OI with a zero delta, which keeps the time axis
   * continuous without inventing OI changes.
   * ---------------------------------------------------------------------- */
  const intervalMin = Number(historyData.interval) || 3;
  const OPEN_MIN = 9 * 60 + 15;
  const toMin = (t) => {
    const [h, m] = String(t).split(":").map(Number);
    return (h || 0) * 60 + (m || 0);
  };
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

  const denseMatrix = (src, carryForward) => {
    const out = [];
    let prev = new Array(n).fill(0);
    let started = false;
    for (let slot = 0; slot < slotCount; slot++) {
      const si = slotToSparse[slot];
      if (si >= 0) {
        prev = src[si].slice();
        started = true;
        out.push(src[si].slice());
      } else if (carryForward && started) {
        out.push(prev.slice());
      } else {
        out.push(new Array(n).fill(0));
      }
    }
    return out;
  };

  const denseSeries = (src, fallback) => {
    const out = [];
    let prev = fallback;
    let started = false;
    for (let slot = 0; slot < slotCount; slot++) {
      const si = slotToSparse[slot];
      if (si >= 0) {
        prev = src[si];
        started = true;
        out.push(prev);
      } else {
        out.push(started ? prev : fallback);
      }
    }
    return out;
  };

  const oiC = denseMatrix(oiCsparse, true);
  const oiP = denseMatrix(oiPsparse, true);
  const dC = denseMatrix(dCsparse, false);
  const dP = denseMatrix(dPsparse, false);
  const spotDense = denseSeries(spot, defaultSpot || S0);
  const futDense = denseSeries(fut, 0);
  const totCDense = denseSeries(totC, 0);
  const totPDense = denseSeries(totP, 0);
  const pcrDense = denseSeries(pcr, 1);
  const maxPainDense = denseSeries(maxPain, S0);
  const NB = slotCount;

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

  const sumArr = (arr) => arr.reduce((x, y) => x + y, 0);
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
  };
}

