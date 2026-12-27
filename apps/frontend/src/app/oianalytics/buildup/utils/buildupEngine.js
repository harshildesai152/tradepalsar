/* ---------- display helpers ----------
 * Every figure on the page is calculated by the backend
 * (GET /api/oi/index/{index}/buildup, rules in app/engine/oi_buildup.py).
 * This file formats those figures and names the fields the components read.
 */
export const pad = (n) => String(n).padStart(2, '0');

export const SESSION_SLOTS = 129; // 09:15, 09:18 ... 15:36, 15:40
export const LAST_SLOT = SESSION_SLOTS - 1;

export const timeOf = (b, timestamps) => {
  if (timestamps && timestamps[b]) return timestamps[b];
  if (b >= LAST_SLOT) return '15:40';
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

/** Signed number; "—" when it is not known. */
export const sg = (v, d = 1) => (v == null ? '—' : (v >= 0 ? '+' : '−') + num(Math.abs(v), d));

/** Whole-number %, as everywhere on this page: 163.5 -> +164%. */
export const pctTxt = (p) => {
  if (p == null || Number.isNaN(p)) return '';
  const r = Math.round(p);
  return r === 0 ? '0%' : `${r > 0 ? '+' : '−'}${Math.abs(r)}%`;
};

export const clamp = (x, a, b) => Math.max(a, Math.min(b, x));

/** "2026-12-24" -> "Thu, 24 Dec". */
export const dayText = (iso) =>
  new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-IN', {
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    timeZone: 'UTC',
  });

/** "29DEC2026" -> "29 Dec 2026". */
export const expiryText = (e) =>
  e.replace(/^(\d{1,2})([A-Z])([A-Z]{2})(\d{4})$/, (_, d, a, b, y) => `${+d} ${a}${b.toLowerCase()} ${y}`);

/* ---------- regimes: names and colours ---------- */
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

/**
 * The API answer under the short names the components use. Arrays run from 09:15
 * (slot 0) to the newest slot; `oiC[slot][i]` is the call OI of strike `K[i]`.
 * null when the chain has no stored session yet.
 */
export function toDataset(p) {
  if (!p?.times?.length || !p.strikes?.length) return null;
  const at = new Map(p.strikes.map((k, i) => [k, i]));
  return {
    index: p.index,
    expiry: p.expiry,
    tradeDate: p.trade_date,
    state: p.state,
    asOf: p.as_of,
    openingFrom: p.opening_from,
    quotes: p.quotes, // the four indices: {index: {price, change, change_pct, high, low}}
    K: p.strikes,
    at, // strike -> its position in K
    n: p.strikes.length,
    NB: p.times.length,
    timestamps: p.times,
    real: p.real.map(Boolean),
    openKnown: p.open_known,
    liveSlot: p.live_slot,
    atm: p.atm.map((k) => at.get(k)),
    spot: p.spot,
    spotChange: p.spot_change,
    fut: p.futures,
    futChange: p.futures_change,
    premium: p.premium,
    pcr: p.pcr,
    pcrChange: p.pcr_change,
    maxPain: p.max_pain,
    callChange: p.call_change,
    callChangePct: p.call_change_pct,
    putChange: p.put_change,
    putChangePct: p.put_change_pct,
    callWall: p.call_wall, // {strike, oi, change, change_pct, state}, one entry per slot
    putWall: p.put_wall,
    regime: p.regime,
    oiC: p.call_oi,
    oiP: p.put_oi,
  };
}
