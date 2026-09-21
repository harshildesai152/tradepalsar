/* ---------- helpers ---------- */
export const pad = (n) => String(n).padStart(2, '0');

export const timeOf = (b) => {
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

/* ---------- Data structures & constants ---------- */
export const INDICES = {
  'NIFTY 50': { spot: 23428.3, step: 50, oi: 1, seed: 11 },
  'BANK NIFTY': { spot: 52340.6, step: 100, oi: 0.55, seed: 23 },
  'SENSEX': { spot: 76412.4, step: 100, oi: 0.7, seed: 37 },
  'FIN NIFTY': { spot: 24610.2, step: 50, oi: 0.35, seed: 41 },
  'MIDCPNIFTY': { spot: 12480.9, step: 25, oi: 0.3, seed: 53 },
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
  return {
    K,
    n,
    NB,
    step: st,
    S0,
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
export const atmIdx = (D, b) => Math.round((D.spot[b] - D.K[0]) / D.step);
export const sumWin = (D, side, i, a, b) => {
  const c = side === 'c' ? D.cC : D.cP;
  return c[b][i] - (a > 0 ? c[a - 1][i] : 0);
};
export const totWin = (D, side, a, b) => {
  let s = 0;
  for (let i = 0; i < D.n; i++) s += sumWin(D, side, i, a, b);
  return s;
};

export function wallState(side, i, D, t) {
  const a = Math.max(1, t - 4),
    oi = (side === 'c' ? D.oiC : D.oiP)[t][i];
  const d = sumWin(D, side, i, a, t);
  return d > oi * 0.004 ? 'build' : d < -oi * 0.004 ? 'unwind' : 'hold';
}

/* ---------- Analysis helper ---------- */
export function analyse(D, t) {
  const sp = D.spot[t],
    cw = D.callWall[t],
    pw = D.putWall[t],
    a5 = Math.max(1, t - 4),
    a10 = Math.max(1, t - 9);
  const cB = sumWin(D, 'c', cw, a5, t),
    pB = sumWin(D, 'p', pw, a5, t);
  const inside = sp > D.K[pw] && sp < D.K[cw];
  const pcr = D.pcr[t],
    mp = D.maxPain[t],
    mpd = ((mp - sp) / sp) * 100;
  const cN = totWin(D, 'c', a10, t),
    pN = totWin(D, 'p', a10, t),
    rg = D.regime[t];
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
