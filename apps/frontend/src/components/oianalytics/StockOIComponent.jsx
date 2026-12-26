"use client";
import { useFollowSession } from "@/hooks/useFollowSession";
import { apiClient } from "@/lib/api";
import { latestTradingDate } from "@/lib/market";
import { useEffect, useMemo, useRef, useState } from "react";

/* ==========================================================================
   TRADE PULSAR · STOCK OI
   One stock at a time: STOCK SEARCH -> ANALYSE -> aggregate CALL / PUT OI for the
   expiries and time range you choose. Not connected to the sector screens.

   On screen
     1. Stock search (logo + symbol) and the "Expiries Included" checkboxes
     2. Time range: slider and quick ranges (click the bar to move the end time)
     3. Net Position & Distribution: PUT OI change | donut with totals | CALL OI change
     4. Stock OI Overview: Put OI, Call OI, stock price and futures price as % change
        from the previous close, the OI phase timeline and the summary tiles

   Configuration (right below)
     STOCK_EXPIRIES_API_URL, STOCK_OI_API_URL, STOCK_SERIES_API_URL  data endpoints
     STOCK_LOGO_URL  logo per symbol      PHASE_DEFAULTS  phase dead-zone
     POLL_MS         refresh interval     DEMO_AUTO_ANALYSE  preview switch (false in production)
   While the three API URLs are null the page runs on TEST DATA (marked in the code).
   Production values must come from the API. Only the analysed stock is refreshed.
   ========================================================================== */

/* ---------- CONFIG ------------------------------------------------------- */

// Search list until /api/fno-stocks has answered with today's full F&O list.
export const FNO_STOCKS = [
  ["RELIANCE", "Reliance Industries"], ["TCS", "Tata Consultancy Services"], ["INFY", "Infosys"], ["HDFCBANK", "HDFC Bank"],
  ["ICICIBANK", "ICICI Bank"], ["SBIN", "State Bank of India"], ["AXISBANK", "Axis Bank"], ["KOTAKBANK", "Kotak Mahindra Bank"],
  ["LT", "Larsen & Toubro"], ["ITC", "ITC"], ["HINDUNILVR", "Hindustan Unilever"], ["BHARTIARTL", "Bharti Airtel"],
  ["MARUTI", "Maruti Suzuki"], ["TMPV", "Tata Motors Passenger Vehicles"], ["SUNPHARMA", "Sun Pharmaceutical"], ["WIPRO", "Wipro"],
  ["HCLTECH", "HCL Technologies"], ["BAJFINANCE", "Bajaj Finance"], ["ASIANPAINT", "Asian Paints"], ["ONGC", "Oil & Natural Gas Corp"],
  ["NTPC", "NTPC"], ["POWERGRID", "Power Grid Corporation"], ["TATASTEEL", "Tata Steel"], ["ADANIENT", "Adani Enterprises"],
  ["TITAN", "Titan Company"], ["ULTRACEMCO", "UltraTech Cement"], ["INDUSINDBK", "IndusInd Bank"], ["HINDALCO", "Hindalco Industries"],
  ["COALINDIA", "Coal India"], ["TECHM", "Tech Mahindra"],
].map(([symbol, name]) => ({ symbol, name }));
const STOCK_OI_API_URL = "/api/stock-oi"; // e.g. "/api/stock-oi" -> GET ?symbol=RELIANCE
const OPEN_MIN = 9 * 60 + 15, CLOSE_MIN = 15 * 60 + 30; // OI session 09:15 - 15:30 (exchange close; never later)
const BUCKET_MIN = 1; // rows are stamped with the IST minute their quotes arrived (focused stock: every minute)
const PRESETS = [[5, "Last 5 mins"], [10, "Last 10 mins"], [15, "Last 15 mins"], [30, "Last 30 mins"], [60, "Last 1 Hr"], [120, "Last 2 Hrs"], [180, "Last 3 Hrs"]];
const FULL = { preset: "full" };
// Logo for each symbol: the same files as on every other page. A symbol without a file shows the coloured symbol badge.
const STOCK_LOGO_URL = "/logos/{symbol}.png";
const stockLogo = (symbol) => (STOCK_LOGO_URL ? STOCK_LOGO_URL.replace("{symbol}", encodeURIComponent(symbol)) : null);
const POLL_MS = 30_000;        // the stock open here is refreshed every minute by the backend; check twice a minute
const DEMO_AUTO_ANALYSE = true; // preview only: loads RELIANCE on open. Set false for production (loads only after ANALYSE).

/* ---------- DATA LAYER --------------------------------------------------- */
/* Contract: the backend aggregates EVERY strike of the stock (no strike filter) for the chosen expiries. The frontend
   only ever receives final stock-level values, in contracts:
   { selectedStock, call: { totalOI, buildUp, unwinding, prevTotalOI }, put: { totalOI, buildUp, unwinding, prevTotalOI } }
   prevTotalOI = aggregate OI at the previous trading day close (the base for all % figures). Optional: if absent, the
   Step 4 series' prevClose is used.
   Request: ?symbol=RELIANCE&from=09:15&to=15:40. Build-up / unwinding = OI added / removed inside [from, to];
   totalOI = aggregate OI at the end of the range.
   Use the existing build-up / unwinding classification. Do not redefine it here.
   HTTP 404 (or an empty body) means "OI data unavailable for this stock". */

const hhmm = (m) => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
const t12 = (m) => `${Math.floor(m / 60) % 12 || 12}:${String(m % 60).padStart(2, "0")} ${m >= 720 ? "PM" : "AM"}`;
// "Last N mins" ends at the current time (clamped to the session) and slides forward on every refresh.
const IST = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
function istMinutes(now = new Date()) { // the session runs on IST, whatever the viewer's time zone is
  const p = IST.formatToParts(now);
  return Number(p.find((x) => x.type === "hour").value) * 60 + Number(p.find((x) => x.type === "minute").value);
}
// Latest bucket that can exist right now (09:15-anchored, never past 15:30).
const bucketFloor = (m) => Math.min(CLOSE_MIN, OPEN_MIN + Math.max(0, Math.floor((m - OPEN_MIN) / BUCKET_MIN) * BUCKET_MIN));
// The right end of the timeline. Live: the newest snapshot actually stored (dataEnd), else the current bucket;
// never a future time and never later than 15:30. Past days: 15:30.
function sessionEnd(live, dataEnd, now = new Date()) {
  if (!live) return CLOSE_MIN;
  const clock = bucketFloor(istMinutes(now));
  return Math.max(OPEN_MIN, Math.min(clock, dataEnd != null ? dataEnd : clock));
}
// live = viewing today. On a past date "Last N mins" counts back from the close.
function resolveRange(sel, now = new Date(), live = true, dataEnd = null) {
  const end = sessionEnd(live, dataEnd, now);
  if (sel.preset === "full") return { from: OPEN_MIN, to: end };
  if (sel.preset) {
    const to = Math.max(end, Math.min(CLOSE_MIN, OPEN_MIN + sel.preset));
    return { from: Math.max(OPEN_MIN, to - sel.preset), to };
  }
  return { from: Math.min(sel.from, end), to: Math.min(sel.to, Math.max(end, sel.from + 1)) };
}
// Default range: Full Day (09:15 -> latest snapshot while live, -> 15:30 after the close).
function getInitialMarketRange() {
  return FULL;
}
// The backend's closing pass (from 15:45) replaces the 15:30 snapshot with the exchange's final OI.
const FINAL_BY_MIN = 17 * 60, POST_CLOSE_POLL_MS = 5 * 60_000;
// Trading date as YYYY-MM-DD in IST.
const istISO = (d = new Date()) => new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(d);
const hashStr = (s) => [...s].reduce((h, c) => Math.imul(h ^ c.charCodeAt(0), 16777619) >>> 0, 2166136261);

// TEST DATA ONLY. Build-up / unwinding are cumulative through the day, so any range gives the OI added or removed
// inside it; total OI is the OI at the END of the range.
function mockStockOI(symbol, from, to, expiries) {
  const d = mockDay(symbol), idx = selIdx(expiries), pts = d.points;
  const toE = Math.max(OPEN_MIN + 1, Math.min(to, mockLastMin())), fromE = Math.max(OPEN_MIN, Math.min(from, toE - 1));
  const iTo = toE - OPEN_MIN, iFrom = fromE - OPEN_MIN;
  const one = (key) => {
    let B = 0, U = 0;
    for (const j of idx) {
      // a range that starts at the open also contains the opening gap against the previous close
      for (let i = iFrom === 0 ? 0 : iFrom + 1; i <= iTo; i++) {
        const dl = pts[i].oi[j][key] - (i === 0 ? d.prevE[j][key] : pts[i - 1].oi[j][key]);
        if (dl > 0) B += dl; else U += dl;
      }
    }
    return { totalOI: sumKey(pts[iTo].oi, idx, key), prevTotalOI: sumKey(d.prevE, idx, key), buildUp: B, unwinding: U };
  };
  return { selectedStock: symbol, call: one("call"), put: one("put") };
}

// Unwinding is always shown negative and build-up positive; anything non-numeric means "unavailable".
const side = (s) => {
  const t = Number(s?.totalOI), b = Number(s?.buildUp), u = Number(s?.unwinding);
  const pv = Number(s?.prevTotalOI);
  return [t, b, u].every(Number.isFinite) ? { totalOI: t, buildUp: Math.abs(b), unwinding: -Math.abs(u), prevTotalOI: pv > 0 ? pv : null } : null;
};

async function fetchStockOI(symbol, signal, { from, to }, expiries, date) {
  try {
    const res = await apiClient.get(`${STOCK_OI_API_URL}?symbol=${encodeURIComponent(symbol)}&from=${hhmm(from)}&to=${hhmm(to)}${expQ(expiries)}${date ? `&date=${date}` : ""}`, { signal });
    const raw = res.data;
    const call = side(raw?.call), put = side(raw?.put);
    // The day has snapshots, just none inside the chosen range.
    if (raw && !raw.asOf && Number(raw.snapshots) > 0) return { emptyRange: true };
    // The API answers "no stored data" with all zeros (200, not 404): that is unavailable, not real zero OI.
    if (call && put && !call.totalOI && !put.totalOI && !call.prevTotalOI && !put.prevTotalOI) return null;
    // asOf = the snapshot bucket the numbers come from (never the browser / server clock)
    return call && put ? {
      selectedStock: symbol, call, put, tradeDate: raw?.tradeDate ?? null, asOf: raw?.asOf ?? null, pcr: raw?.pcr ?? null,
      baselineSource: raw?.baselineSource ?? null, snapshots: Number(raw?.snapshots) || 0, updateMode: raw?.updateMode ?? null,
    } : null;
  } catch (e) {
    if (e.response?.status === 404) return null;
    throw e;
  }
}

/* ---------- STEP 4 DATA: intraday OI + price series ---------------------- */
/* Contract: GET ?symbol=RELIANCE[&since=11:30]  (since = last minute already held; the API returns only newer points)
   { symbol, futContract?: "2026-10-27",           // the current-month futures contract that futPrice belongs to
     priceSource: "futures" | "stock",
     prevClose: { callOI, putOI, price, futPrice? },                // previous trading day close: aggregate OI (contracts, every strike) and the stock price / current-month futures price
     points: [ { t: "09:15", price, futPrice?, callOI, putOI }, ...],   // time ascending; callOI / putOI = aggregate stock OI at t
     phaseConfig?: { pricePct, oiPct, dominance } }      // optional override of the thresholds below, per stock
   Same aggregation as Step 3 (no strikes). 404 or empty = unavailable. Never invent observations. */
const STOCK_SERIES_API_URL = "/api/stock-series";
// Dead-zone: a move smaller than this % (price) or % of that side's OI is noise and counts as NEUTRAL.
// dominance: when two phases fire at once, the stronger OI move must be this many times larger or the interval is NEUTRAL.
// Defaults match the backend (stock_oi_analytics.PHASE_CONFIG / DAY_PHASE_CONFIG), which overrides them per response.
const PHASE_DEFAULTS = { pricePct: 0.03, oiPct: 0.1, dominance: 1.5 };       // one 3-min interval
const DAY_PHASE_DEFAULTS = { pricePct: 0.1, oiPct: 0.5, dominance: 1.2 };    // previous close -> now

const toMin = (t) => { const [h, m] = t.split(":").map(Number); return h * 60 + m; };
const rng = (seed) => {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
};

// TEST DATA ONLY: a full session of 1-minute observations per symbol, released up to "now" (or the close when the market is shut).
const REG = [{ p: 1, c: 1, u: 0 }, { p: -1, c: -1, u: 0 }, { p: -1, c: 0, u: 1 }, { p: 1, c: 0, u: -1 }, { p: 0, c: 0, u: 0 }, { p: 1, c: 1, u: 1 }];
const dayCache = {};
function mockDay(symbol) {
  const exps = mockExpiries(), nE = exps.length, ck = `${symbol}|${exps.map((e) => e.date).join(",")}`;
  if (dayCache[ck]) return dayCache[ck];
  const h = hashStr(symbol), r = rng(h ^ 0x9e3779b9);
  let price = 200 + (h % 3300) + 0.5;
  const callBase = (1.2 + (h % 97) / 12) * 1e7, putBase = (1.2 + ((h >>> 7) % 97) / 12) * 1e7;
  // each expiry has its own opening OI, its own previous close and its own stream of moves
  const E = exps.map((_, j) => {
    const call = callBase * expShare(h, 0, j, nE, 0), put = putBase * expShare(h, 1, j, nE, 0);
    return {
      rj: rng(h ^ (0x51ed270b + j * 7919)), call, put, reg: REG[0], mag: 1 - 0.25 * j,
      prevCall: Math.round(call * (1 + (((h >>> (j * 5 + 1)) % 9) - 4) / 100)),
      prevPut: Math.round(put * (1 + (((h >>> (j * 5 + 3)) % 9) - 4) / 100)),
    };
  });
  const prevPrice = Math.round(price * (1 + (((h >>> 5) % 7) - 3) / 400) * 20) / 20;
  const points = [];
  let left = 0, reg = REG[0];
  for (let m = OPEN_MIN; m <= CLOSE_MIN; m++) {
    if (left <= 0) {
      reg = REG[Math.floor(r() * REG.length)];
      left = 5 + Math.floor(r() * 18);
      E.forEach((e) => { e.reg = e.rj() < 0.65 ? reg : REG[Math.floor(e.rj() * REG.length)]; }); // most expiries follow the market, some do their own thing
    }
    left--;
    if (m > OPEN_MIN) {
      price *= 1 + reg.p * 0.00016 * (0.5 + r()) + (r() - 0.5) * 0.00005;
      E.forEach((e) => {
        e.call *= 1 + e.reg.c * 0.0016 * e.mag * (0.5 + e.rj()) + (e.rj() - 0.5) * 0.0003;
        e.put *= 1 + e.reg.u * 0.0016 * e.mag * (0.5 + e.rj()) + (e.rj() - 0.5) * 0.0003;
      });
    }
    points.push({
      t: hhmm(m), price: Math.round(price * 20) / 20,
      futPrice: Math.round(price * (1.0035 + 0.0006 * Math.sin(m / 37 + (h % 5))) * 20) / 20,
      oi: E.map((e) => ({ call: Math.round(e.call), put: Math.round(e.put) })),
    });
  }
  return (dayCache[ck] = {
    symbol, priceSource: h % 2 ? "futures" : "stock", points,
    prevE: E.map((e) => ({ call: e.prevCall, put: e.prevPut })),
    prevPrice, prevFut: Math.round(prevPrice * 1.0035 * 20) / 20,
  });
}
const selIdx = (expiries) => mockExpiries().map((e, j) => (!Array.isArray(expiries) || expiries.includes(e.date) ? j : -1)).filter((j) => j >= 0);
const sumKey = (arr, idx, key) => idx.reduce((a, j) => a + arr[j][key], 0);
function mockLastMin() { // latest observation: now while the market is open, otherwise the close
  const nm = istMinutes();
  return nm >= OPEN_MIN && nm < CLOSE_MIN ? nm : CLOSE_MIN;
}

async function fetchStockSeries(symbol, signal, since, expiries, date) {
  try {
    const q = `symbol=${encodeURIComponent(symbol)}${since != null ? `&since=${hhmm(since)}` : ""}${expQ(expiries)}${date ? `&date=${date}` : ""}`;
    const res = await apiClient.get(`${STOCK_SERIES_API_URL}?${q}`, { signal });
    const raw = res.data;
    const num = (x) => (x != null && Number.isFinite(Number(x)) && Number(x) > 0 ? Number(x) : null); // spot / futures may be missing: null, never 0
    const points = (raw?.points ?? [])
      .map((p) => ({ m: toMin(String(p.t)), price: num(p.price), call: Number(p.callOI), put: Number(p.putOI), fut: num(p.futPrice) }))
      .filter((p) => [p.m, p.call, p.put].every(Number.isFinite));
    if (!raw) return null;
    const pc = raw.prevClose || {}, base = (x) => (x != null && Number.isFinite(Number(x)) && Number(x) > 0 ? Number(x) : null);
    const fc = raw.futContract ? new Date(`${raw.futContract}T00:00:00`) : null;
    return {
      futLabel: fc && !Number.isNaN(fc.getTime()) ? fc.toLocaleString("en-US", { month: "short" }) : null,
      points, prevClose: { call: base(pc.callOI), put: base(pc.putOI), price: pc.price != null && Number.isFinite(Number(pc.price)) ? Number(pc.price) : null, fut: pc.futPrice != null && Number.isFinite(Number(pc.futPrice)) ? Number(pc.futPrice) : null },
      priceSource: raw.priceSource === "futures" ? "futures" : "stock",
      phaseConfig: { ...PHASE_DEFAULTS, ...(raw.phaseConfig || {}) },
      dayPhaseConfig: { ...DAY_PHASE_DEFAULTS, ...(raw.dayPhaseConfig || {}) },
      bucket: Number(raw.bucketMinutes) > 0 ? Number(raw.bucketMinutes) : BUCKET_MIN,
      tradeDate: raw.tradeDate ?? null, // differs from the requested date when the backend fell back to the last session
      baselineSource: raw.baselineSource ?? null,
      updateMode: raw.updateMode ?? null,
      snapshots: Number.isFinite(Number(raw.snapshots)) ? Number(raw.snapshots) : null, // all stored snapshots of the day
    };
  } catch (e) {
    if (e.response?.status === 404) return null;
    throw e;
  }
}

/* One request per minute for the selected stock only: the first call loads the session so far, then only newer
   observations are fetched and appended. Polling stops once the session is complete. */
function useStockSeries(symbol, expiries, date, live) {
  const expKey = expiries === undefined ? "x" : expiries === null ? "all" : expiries.join(",");
  const [st, setSt] = useState({ status: "idle", series: null });
  useEffect(() => {
    if (!symbol || expiries === undefined) { setSt({ status: "idle", series: null }); return undefined; } // wait until the expiries are known
    const ac = new AbortController();
    let alive = true, timer = null, series = null, known = 0; // known: server snapshots already accounted for
    setSt({ status: "loading", series: null });
    let lastRun = 0;
    const stop = () => { if (timer) { clearInterval(timer); timer = null; } };
    const run = async () => {
      lastRun = Date.now();
      try {
        let last = series && series.points.length ? series.points[series.points.length - 1].m : null;
        // The 15:30 snapshot is rewritten with the final OI after the close: ask for it again, not only for newer ones.
        const reread = last != null && last >= CLOSE_MIN;
        const held = reread ? known - 1 : known;
        if (reread) last = CLOSE_MIN - 1;
        let r = await fetchStockSeries(symbol, ac.signal, last, expiries, date);
        if (!alive) return;
        // The backend fills minutes nobody collected (before the first view, an outage) behind the polling cursor:
        // when the day now holds more snapshots than this page has, reload the whole day once.
        if (r && series && last != null && r.snapshots != null && r.snapshots > held + r.points.length) {
          r = await fetchStockSeries(symbol, ac.signal, null, expiries, date);
          if (!alive) return;
          if (r) series = null;
        }
        if (r) known = last == null || !series ? (r.snapshots ?? r.points.length) : held + r.points.length;
        if (!r || (!series && !r.points.length)) { setSt({ status: "na", series: null }); return; }
        const byMin = new Map((series?.points ?? []).map((p) => [p.m, p]));
        r.points.forEach((p) => byMin.set(p.m, p));
        series = { ...r, points: [...byMin.values()].sort((a, b) => a.m - b.m) };
        setSt({ status: "ok", series });
        if (series.points[series.points.length - 1].m >= CLOSE_MIN && istMinutes() >= FINAL_BY_MIN) stop();
      } catch (e) {
        if (alive && e.name !== "AbortError") setSt((s) => ({ ...s, status: "retry" }));
      }
    };
    run();
    // a past day never changes; after the close only the final OI is still to come, so check less often
    if (live) timer = setInterval(() => {
      if (!document.hidden && (istMinutes() < CLOSE_MIN || Date.now() - lastRun >= POST_CLOSE_POLL_MS)) run();
    }, POLL_MS);
    const vis = () => { if (!document.hidden && timer) run(); };
    document.addEventListener("visibilitychange", vis);
    return () => { alive = false; ac.abort(); stop(); document.removeEventListener("visibilitychange", vis); };
  }, [symbol, expKey, date, live]);
  return st;
}

/* ---------- STEP 4 LOGIC: phase of each interval ------------------------- */
/* Uses the CHANGE in price and the CHANGE in each side's OI over the interval, never absolute OI.
   CALL BUILD-UP: price up + CALL OI up     CALL UNWINDING: price down + CALL OI down
   PUT BUILD-UP : price down + PUT OI up    PUT UNWINDING : price up + PUT OI down
   Anything inside the dead-zone, flat, conflicting, or without a previous observation is NEUTRAL. */
const PHASES = {
  CALL_BU: { label: "CALL BUILD-UP", color: "#E5405E" },
  CALL_UW: { label: "CALL UNWINDING", color: "#F5A623" },
  PUT_BU: { label: "PUT BUILD-UP", color: "#2E9E6B" },
  PUT_UW: { label: "PUT UNWINDING", color: "#2EA8E8" },
  NEUTRAL: { label: "NEUTRAL PHASE", color: "#A9B3C5" },
};
export function classifyInterval(p, c, cfg) {
  if (p.price == null || c.price == null) return { phase: "NEUTRAL", sP: 0, sC: 0, sU: 0 }; // no price: no phase
  const dP = c.price - p.price, dC = c.call - p.call, dU = c.put - p.put;
  const dir = (d, base, minPct) => (base > 0 && Math.abs(d) / base * 100 >= minPct ? Math.sign(d) : 0);
  const sP = dir(dP, p.price, cfg.pricePct), sC = dir(dC, p.call, cfg.oiPct), sU = dir(dU, p.put, cfg.oiPct);
  const rel = (d, base) => (base > 0 ? Math.abs(d) / base : 0);
  const hits = [];
  if (sP > 0 && sC > 0) hits.push(["CALL_BU", rel(dC, p.call)]);
  if (sP < 0 && sC < 0) hits.push(["CALL_UW", rel(dC, p.call)]);
  if (sP < 0 && sU > 0) hits.push(["PUT_BU", rel(dU, p.put)]);
  if (sP > 0 && sU < 0) hits.push(["PUT_UW", rel(dU, p.put)]);
  hits.sort((a, b) => b[1] - a[1]);
  const phase = !hits.length ? "NEUTRAL" : hits.length === 1 || hits[0][1] >= hits[1][1] * cfg.dominance ? hits[0][0] : "NEUTRAL";
  return { phase, sP, sC, sU };
}
function deriveRows(points, cfg) {
  // the price that drives the phase is the futures price when both observations have one, otherwise the stock price
  return points.map((p, i) => {
    if (!i) return { ...p, i, prevM: null, dPrice: null, dFut: null, dCall: null, dPut: null, phase: "NEUTRAL", sP: 0, sC: 0, sU: 0 };
    const q = points[i - 1];
    // a missing bucket between two observations is a gap: no phase is inferred across it
    if (p.m - q.m > Math.max(BUCKET_MIN * 1.5, MAX_JOIN_MIN)) return { ...p, i, prevM: q.m, gap: true, dPrice: null, dFut: null, dCall: null, dPut: null, phase: "NEUTRAL", sP: 0, sC: 0, sU: 0 };
    return { ...p, i, prevM: q.m, dPrice: p.price != null && q.price != null ? p.price - q.price : null, dFut: p.fut != null && q.fut != null ? p.fut - q.fut : null, dCall: p.call - q.call, dPut: p.put - q.put, ...classifyInterval(...(p.fut != null && q.fut != null ? [{ ...q, price: q.fut }, { ...p, price: p.fut }] : [q, p]), cfg) };
  });
}

/* ---------- EXPIRIES ------------------------------------------------------ */
/* Every OI figure depends on which expiries are included. Contract: GET ?symbol=RELIANCE
   -> { expiries: [ { date: "2026-10-27", days: 14 }, ... ] }   (days optional; counted from today when missing)
   Step 3 and Step 4 requests then carry &expiries=2026-10-27,2026-11-24 and the backend aggregates only those expiries.
   When the list cannot be loaded, OI is requested without an expiry filter. */
const STOCK_EXPIRIES_API_URL = "/api/expiries";
const expQ = (e) => (Array.isArray(e) && e.length ? `&expiries=${e.join(",")}` : "");

// TEST DATA ONLY: the last Tuesday of this and next month; the near expiry holds more of the OI.
const EXP_BASE = [0.62, 0.38, 0.22, 0.12];
function mockExpiries() {
  const now = new Date(), today = new Date(now.getFullYear(), now.getMonth(), now.getDate()), out = [];
  const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  for (let k = 0; out.length < 2 && k < 6; k++) {
    const d = new Date(today.getFullYear(), today.getMonth() + k + 1, 0); // last day of the month
    while (d.getDay() !== 2) d.setDate(d.getDate() - 1);                   // back to the last Tuesday
    if (d >= today) out.push({ date: iso(d), days: Math.round((d - today) / 86400000) });
  }
  return out;
}
// Metrics: 0 call OI, 1 put OI, 2 call build-up, 3 call unwinding, 4 put build-up, 5 put unwinding.
// expShare = the share of the all-expiry figure that expiry j holds at day fraction u (shares of all expiries add up to 1).
// Each metric tilts differently and OI rolls from the near expiry to the next through the day, so the build-up / unwinding
// mix, and therefore every % change, is different for each expiry and for each combination of expiries.
function expShare(h, metric, j, n, u) {
  const raw = (i) => {
    const tilt = (((h >>> ((metric * 3) % 27)) % 41) - 20) / 100;
    const roll = (0.02 + ((h >>> ((2 + metric) % 27)) % 4) / 100) * u;
    const wig = 0.05 * Math.sin(u * 9 + ((h >>> ((4 + metric * 5 + i * 3) % 27)) % 100) / 16);
    return Math.max(0.03, (EXP_BASE[i] ?? 0.08) * (1 + (i === 0 ? tilt - roll : -tilt * 0.6 + roll) + wig));
  };
  let tot = 0;
  for (let i = 0; i < n; i++) tot += raw(i);
  return raw(j) / tot;
}
async function fetchExpiries(symbol, signal) {
  try {
    const res = await apiClient.get(`${STOCK_EXPIRIES_API_URL}?symbol=${encodeURIComponent(symbol)}`, { signal });
    const raw = res.data;
    const today = new Date(); today.setHours(0, 0, 0, 0);
    return (raw?.expiries ?? []).filter((e) => e && e.date).map((e) => {
      const d = new Date(`${e.date}T00:00:00`);
      return { date: e.date, label: `${d.getDate()} ${d.toLocaleString("en-US", { month: "short" })}`, days: Number.isFinite(Number(e.days)) ? Number(e.days) : Math.round((d - today) / 86400000) };
    }).sort((a, b) => (a.date < b.date ? -1 : 1));
  } catch (e) {
    if (e.response?.status === 404 || e.name === "AbortError" || signal?.aborted) return [];
    throw e;
  }
}

/* ---------- FORMATTING --------------------------------------------------- */

const trim = (n, d) => String(Number(n.toFixed(d)));
// OI is a number of SHARES (as on Sensibull / NSE quantity). Automatic Cr / L / K: 1.23 Cr, 74.88 L, 5.3 K
export function fmt(v, { sign = false } = {}) {
  if (typeof v !== "number" || !Number.isFinite(v)) return "n/a";
  const a = Math.abs(v);
  const body = a >= 1e7 || Number((a / 1e5).toFixed(2)) >= 100 ? `${(a / 1e7).toFixed(2)} Cr`
    : a >= 1e5 || Number((a / 1e3).toFixed(1)) >= 100 ? `${(a / 1e5).toFixed(2)} L`
    : a >= 1e3 || Math.round(a) >= 1000 ? `${trim(a / 1e3, 1)} K` : trim(a, 0);
  return `${v < 0 ? "-" : sign && v > 0 ? "+" : ""}${body}`;
}
const clockIST = (iso) => (iso ? new Date(iso).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hour12: true }) : "n/a");
// Full value for tooltips: 1,23,45,678 shares
const fullOI = (v) => (typeof v === "number" && Number.isFinite(v) ? `${v < 0 ? "-" : ""}${Math.abs(Math.round(v)).toLocaleString("en-IN")} shares` : "n/a");
// SVG path through real observations only: straight segments, broken where the feed really stopped or a value is null.
// A stock is refreshed every minute while it is open on this page and every ~15 min (the all-stocks sweep) otherwise,
// so one series can mix both spacings: only a gap well beyond both (feed outage) breaks the line.
const MAX_JOIN_MIN = 35;
function gapPath(pts, x, y, step = BUCKET_MIN) {
  let d = "", prev = null;
  for (const p of pts) {
    const yv = y(p);
    if (yv == null || !Number.isFinite(yv)) { prev = null; continue; }
    const jump = !prev || p.m - prev.m > Math.max(step * 1.5, MAX_JOIN_MIN);
    d += `${jump ? "M" : "L"}${x(p.m).toFixed(1)},${yv.toFixed(1)}`;
    prev = p;
  }
  return d;
}

/* ---------- UI ----------------------------------------------------------- */

const BLUE = "#1F5FD6";
const C = { green: "#0F9D58", red: "#D93025", ink: "#14213D", mute: "#6B7585", line: "#E3E7EE", bg: "#F6F8FB" };

const CSS = `
.s3{font-family:"IBM Plex Sans","Inter",system-ui,-apple-system,"Segoe UI",sans-serif;color:${C.ink};background:${C.bg};padding:24px;min-height:100%}
.s3 *{box-sizing:border-box}
.s3 .num{font-variant-numeric:tabular-nums}
.s3-card{background:#fff;border:1px solid ${C.line};border-radius:12px;padding:18px 20px}
.s3-pick{display:flex;flex-wrap:wrap;align-items:flex-end;gap:12px;margin-bottom:22px}
.s3-lbl{display:block;font-size:11px;font-weight:700;letter-spacing:.08em;color:${C.mute};margin-bottom:6px}
.s3-combo{position:relative;flex:1 1 260px;max-width:380px}
.s3-in{width:100%;font:inherit;font-size:15px;font-weight:600;letter-spacing:.02em;text-transform:uppercase;color:${C.ink};background:#fff;border:1px solid ${C.line};border-radius:8px;padding:10px 12px 10px 36px}
.s3-in:focus-visible, .s3-btn:focus-visible{outline:2px solid ${BLUE};outline-offset:2px}
.s3-in:focus{border-color:${BLUE}}
.s3-combo svg{position:absolute;left:11px;bottom:12px;pointer-events:none}
.s3-list{position:absolute;z-index:10;left:0;right:0;top:calc(100% + 4px);margin:0;padding:4px;list-style:none;background:#fff;border:1px solid ${C.line};border-radius:10px;box-shadow:0 12px 28px rgba(20,33,61,.14);max-height:260px;overflow:auto}
.s3-list li{padding:8px 10px;border-radius:6px;font-size:14px;font-weight:600;cursor:pointer}
.s3-list li[aria-selected=true]{background:#EAF1FE}
.s3-list li{display:flex;justify-content:space-between;gap:12px;align-items:baseline}
.s3-list li small{font-size:11.5px;font-weight:500;color:${C.mute};white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.s3-list li.none{color:${C.mute};font-weight:500;cursor:default}
.s3-list b{color:${BLUE}}
.s3-btn{font:inherit;font-size:13px;font-weight:700;letter-spacing:.08em;color:#fff;background:${BLUE};border:0;border-radius:8px;padding:11px 22px;cursor:pointer}
.s3-btn:disabled{opacity:.35;cursor:not-allowed}
.s3-head{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px 16px;margin-bottom:14px}
.s3-title{margin:0;font-size:22px;font-weight:700;letter-spacing:-.01em}
.s3-title span{color:${C.mute};font-weight:500;font-size:14px;margin-left:8px;letter-spacing:0}
.s3-live{font-size:12px;color:${C.mute};display:inline-flex;align-items:center;gap:7px}
.s3-live i{width:7px;height:7px;border-radius:50%;background:${C.green};animation:s3p 2s ease-in-out infinite}
.s3-live.err{color:${C.red}}
.s3-live.err i{background:${C.red};animation:none}
.s3-live.warn{color:#B26A00}
.s3-status{display:flex;flex-direction:column;align-items:flex-end;gap:4px;margin-left:auto;text-align:right}
.s3-banner{margin:0 0 14px;padding:10px 14px;border-radius:10px;background:#FFF6E5;border:1px solid #F5D9A8;color:#7A4B00;font-size:13px;line-height:1.45}
.tp2-empty{position:absolute;left:0;right:0;text-align:center;pointer-events:none}.tp2-empty span{display:inline-block;padding:6px 14px;border-radius:999px;background:#fff;border:1px solid #E3E7EE;font-size:13px;font-weight:600;color:${C.mute};box-shadow:0 2px 8px rgba(16,24,40,.06)}
@media (max-width:640px){.s3-status{align-items:flex-start;margin-left:0;text-align:left}}
@keyframes s3p{50%{opacity:.35}}
.s3-card h2{margin:0 0 14px;font-size:13px;font-weight:700;letter-spacing:.1em}
.s3-tl{font-size:11px;font-weight:700;letter-spacing:.08em;color:${C.mute}}
.s3-note{padding:56px 0;text-align:center;color:${C.mute};font-size:14px}
.s3-sec{background:#fff;border:1px solid ${C.line};border-radius:14px;padding:18px}
.s3-sh{margin:0 0 14px;padding-bottom:7px;border-bottom:1.5px solid ${C.ink};font-size:20px;font-weight:700;letter-spacing:-.01em}
.s3-panel{background:#F4F5F7;border-radius:14px;padding:12px 8px 8px}
.s3-leg{display:flex;flex-wrap:wrap;justify-content:center;gap:6px 16px;margin-bottom:6px;font-size:12px;color:${C.mute}}
.s3-leg span{display:inline-flex;align-items:center;gap:6px}
.s3-leg i{display:inline-block;width:22px;height:11px;border-radius:4px}
.s3-gw{position:relative}
.s3-gw svg{display:block}
.s3-tip{position:absolute;z-index:5;pointer-events:none;min-width:170px;background:#fff;border:1px solid ${C.line};border-radius:10px;box-shadow:0 10px 28px rgba(20,33,61,.16);padding:9px 12px;font-size:12px;line-height:1.5;color:${C.mute}}
.s3-tip b{display:block;font-size:12.5px}
.s3-tip strong{display:block;margin:2px 0;font-size:18px;letter-spacing:-.01em}
.s3-arc{transition:opacity .15s,stroke-width .15s}
.s3-tots{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:18px;text-align:center}
.s3-tots h3{margin:0;font-size:15px;font-weight:700}
.s3-tots small{display:block;margin-top:2px;font-size:11px;letter-spacing:.08em;color:${C.mute}}
.s3-pill{display:inline-block;max-width:100%;margin-top:10px;padding:9px 16px;border-radius:999px;background:#F3F5F8;font-size:clamp(14px,1.2vw,17px);font-weight:700;color:${C.ink};white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.s3-tl{background:#fff;border:1px solid ${C.line};border-radius:14px;padding:16px 20px 18px;margin-bottom:18px}
.s3-tl-row{display:flex;align-items:center;gap:18px}
.s3-tl-t{min-width:68px;font-size:14px;font-weight:600;white-space:nowrap}
.s3-tl-track{position:relative;flex:1;height:26px;margin:0 13px}
.s3-tl-rail{position:absolute;left:0;right:0;top:11px;height:4px;border-radius:2px;background:#D6E2FA}
.s3-tl-fill{position:absolute;top:11px;height:4px;border-radius:2px;background:${BLUE}}
.s3-tl-track input{position:absolute;left:-13px;width:calc(100% + 26px);top:0;height:26px;margin:0;background:none;pointer-events:none;-webkit-appearance:none;appearance:none}
.s3-tl-track input::-webkit-slider-runnable-track{background:transparent;height:26px}
.s3-tl-track input::-moz-range-track{background:transparent;height:26px}
.s3-tl-track input::-webkit-slider-thumb{-webkit-appearance:none;pointer-events:auto;width:26px;height:16px;margin-top:5px;border-radius:8px;background:${BLUE};border:2px solid #fff;box-shadow:0 1px 5px rgba(20,33,61,.4);cursor:grab}
.s3-tl-track input::-moz-range-thumb{pointer-events:auto;width:22px;height:12px;border-radius:8px;background:${BLUE};border:2px solid #fff;box-shadow:0 1px 5px rgba(20,33,61,.4);cursor:grab}
.s3-tl-track input:focus-visible::-webkit-slider-thumb{outline:2px solid ${C.ink};outline-offset:2px}
.s3-pre{display:flex;flex-wrap:wrap;gap:12px;margin-top:16px}
.s3-pre button{font:inherit;font-size:14px;font-weight:600;color:${C.ink};background:#fff;border:1px solid ${C.line};border-radius:8px;padding:10px 20px;cursor:pointer}
.s3-pre button[aria-pressed=true]{border-color:${BLUE};color:${BLUE}}
.s3-pre button:focus-visible{outline:2px solid ${BLUE};outline-offset:2px}
@media (max-width:600px){
  .s3-pre button{padding:8px 12px;font-size:13px}
  .s3-tl{padding:14px}
}
.s4-kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:16px 0 14px}
.s4-kpi{position:relative;padding:12px 14px 12px 18px;border:1px solid ${C.line};border-radius:12px;background:#fff;overflow:hidden}
.s4-kpi::before{content:"";position:absolute;left:0;top:0;bottom:0;width:4px;background:var(--k)}
.s4-kl{font-size:10.5px;font-weight:700;letter-spacing:.09em;color:${C.mute}}
.s4-kv{margin-top:4px;font-size:clamp(16px,1.4vw,21px);font-weight:700;letter-spacing:-.01em;color:${C.ink};white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.s4-ks{margin-top:3px;font-size:11.5px;color:${C.mute};line-height:1.4}
.s4-ks b{color:${C.ink};font-weight:700}
.s4-tools{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:10px}
.s4-tools button{display:inline-flex;align-items:center;gap:8px;font:inherit;font-size:12px;font-weight:600;color:${C.ink};background:#fff;border:1px solid ${C.line};border-radius:999px;padding:6px 14px;cursor:pointer}
.s4-tools button[aria-pressed=false]{opacity:.5;background:#F4F5F8;text-decoration:line-through}
.s4-tools.seg button[aria-pressed=false]{opacity:1;text-decoration:none;color:${C.mute}}
.s3-tl-future{position:absolute;top:10px;height:6px;border-radius:3px;background:repeating-linear-gradient(45deg,#EEF1F6 0 4px,#fff 4px 8px);pointer-events:none}
.s3-tl-asof{font-size:10px;font-weight:600;color:${C.mute};letter-spacing:.04em;text-transform:uppercase}
.s3-unit{font-size:11.5px;font-weight:500;color:${C.mute};margin-left:8px;letter-spacing:0;text-transform:none}
.s4-rule{margin:-4px 0 12px;font-size:11.5px;color:${C.mute};line-height:1.5}
.s4-tools button[aria-pressed=true]{border-color:var(--c);box-shadow:0 0 0 1px var(--c) inset}
.s4-tools i{display:inline-block;width:18px;height:3px;border-radius:2px}
.s4-tools i.dash{height:0;border-top:2px dashed;background:none}
.s4-tools button:focus-visible{outline:2px solid ${BLUE};outline-offset:2px}
.s4-chart{padding:10px 4px 4px;border:1px solid ${C.line};border-radius:14px;background:#fff}
.s4-ping{animation:s4ping 1.8s ease-out infinite;transform-box:fill-box;transform-origin:center}
@keyframes s4ping{from{transform:scale(.6);opacity:1}to{transform:scale(1.7);opacity:0}}
.s4-tip{min-width:250px;padding:12px 14px}
.s4-th b{display:block;font-size:13px;color:${C.ink}}
.s4-ph1{display:inline-block;margin:6px 0 8px;padding:3px 10px;border-radius:999px;color:#fff;font-size:10.5px;font-weight:700;letter-spacing:.06em}
.s4-g{display:grid;grid-template-columns:1fr auto auto;gap:4px 12px;align-items:center;padding:5px 0 5px 10px;border-left:3px solid var(--k);margin-bottom:5px;border-radius:2px}
.s4-g span{font-size:11px;color:${C.mute}}
.s4-g b{font-size:12.5px;color:${C.ink};text-align:right}
.s4-g em{font-style:normal;font-size:12px;font-weight:700;color:#fff;background:var(--k);padding:3px 11px;border-radius:999px;min-width:66px;text-align:center;white-space:nowrap}
.s4-g em.na{background:#E3E7EE;color:${C.mute};font-weight:600}
.s4-why{margin-top:6px;padding-top:7px;border-top:1px solid ${C.line};font-size:11px;white-space:pre}
.s4-ph{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}
.s4-ph span{display:inline-flex;align-items:center;gap:8px;padding:6px 12px;border:1px solid ${C.line};border-radius:999px;font-size:11px;font-weight:700;letter-spacing:.04em;color:${C.ink}}
.s4-ph i{width:11px;height:11px;border-radius:3px}
.s4-ph em{font-style:normal;font-weight:500;letter-spacing:0;color:${C.mute}}
@media (max-width:900px){
  .s4-kpis{grid-template-columns:repeat(2,minmax(0,1fr))}
}
@media (prefers-reduced-motion:reduce){
  .s4-ping{animation:none}
}
.s3-pcl{margin-top:8px;font-size:12px;font-weight:700}
.tp2-card{background:#fff;border:1.5px solid var(--edge);border-radius:16px;padding:18px 20px 18px;container-type:inline-size;box-shadow:0 1px 3px rgba(20,33,61,.05)}
.tp2-h{display:flex;justify-content:space-between;align-items:center;gap:12px}
.tp2-t{margin:0;display:flex;align-items:center;gap:10px;font-size:20px;font-weight:700;letter-spacing:-.01em;color:${C.ink}}
.tp2-t i{width:12px;height:12px;border-radius:50%;background:var(--acc)}
.tp2-p{font-size:30px;font-weight:800;letter-spacing:-.02em;line-height:1}
.tp2-panel{margin-top:14px;border:1px solid ${C.line};border-radius:18px;padding:12px 10px 4px;background:#fff}
.tp2-gw{position:relative}
.tp2-gw svg{display:block;overflow:visible}
.tp2-bar-g{transition:opacity .15s}
.tp2-grow{transform-box:fill-box;animation:tp2grow .6s cubic-bezier(.2,.8,.2,1) both}
@keyframes tp2grow{from{transform:scaleY(0)}to{transform:scaleY(1)}}
.tp2-tip{position:absolute;z-index:5;pointer-events:none;min-width:190px;background:#fff;border:1px solid ${C.line};border-radius:10px;box-shadow:0 10px 28px rgba(20,33,61,.16);padding:10px 12px;font-size:12px;line-height:1.55;color:${C.mute}}
.tp2-tip b{display:block;color:${C.ink};font-size:12.5px}
.tp2-tip strong{display:block;margin:2px 0;color:${C.ink};font-size:19px}
.tp2-mix{display:flex;justify-content:space-between;align-items:center;gap:10px;margin-top:18px;font-size:14px;color:${C.mute}}
.tp2-mix>span{display:inline-flex;align-items:center;gap:8px;white-space:nowrap}
.tp2-mix b{color:${C.ink};font-size:15px}
.tp2-dot{display:inline-block;width:10px;height:10px;border-radius:50%;background:var(--acc)}
.tp2-hdot{display:inline-block;width:10px;height:10px;border-radius:50%;background:repeating-linear-gradient(45deg,var(--sA) 0 2px,var(--sB) 2px 4px);border:1px solid var(--sA)}
.tp2-bar{display:flex;gap:4px;height:18px;margin-top:12px}
.tp2-bar span{display:block;height:100%;border-radius:9px;min-width:6px;transition:width .4s ease}
.tp2-bar .bu{background:linear-gradient(90deg,var(--g2),var(--g1))}
.tp2-bar .uw{background:repeating-linear-gradient(45deg,var(--sA) 0 5px,var(--sB) 5px 10px);box-shadow:inset 0 0 0 1.5px var(--sA)}
.tp2-strip{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));margin-top:16px;border:1px solid ${C.line};border-radius:14px;overflow:hidden;background:#fff}
.tp2-cell{padding:13px 12px;border-left:1px solid ${C.line};min-width:0}
.tp2-cell:first-child{border-left:0}
.tp2-cl{display:flex;align-items:center;gap:6px;font-size:clamp(12px,1vw,15px);color:${C.mute};white-space:nowrap}
.tp2-cv{margin-top:8px;font-size:clamp(15px,1.45vw,23px);font-weight:800;letter-spacing:-.01em;color:${C.ink};white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tp2-cell.net{background:${C.ink};box-shadow:inset 0 -3px 0 var(--acc)}
.tp2-cell.net .tp2-cl{color:rgba(255,255,255,.75)}
.tp2-cell.net .tp2-cv{color:#fff}
@container (max-width:440px){
  .tp2-strip{grid-template-columns:repeat(2,minmax(0,1fr))}
  .tp2-cell:nth-child(3){border-left:0}
  .tp2-cell:nth-child(n+3){border-top:1px solid ${C.line}}
  .tp2-cv{font-size:19px}
  .tp2-mix{flex-wrap:wrap}
  .tp2-p{font-size:24px}
}
@media (prefers-reduced-motion:reduce){
  .tp2-grow{animation:none}
  .tp2-bar-g, .tp2-bar span{transition:none}
}
.s3-stack{display:grid;gap:20px}
.s3-dist{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,380px) minmax(0,1fr);align-items:center;gap:20px}
.s3-dist .s3-panel{grid-column:2;grid-row:1}
.s3-dist .s3-tots{display:contents}
.s3-dist .s3-tots>div{text-align:center}
.s3-dist .s3-tots>div:first-child{grid-column:1;grid-row:1}
.s3-dist .s3-tots>div:last-child{grid-column:3;grid-row:1}
@media (max-width:900px){
  .s3-dist{grid-template-columns:1fr 1fr}
  .s3-dist .s3-panel{grid-column:1/-1}
  .s3-dist .s3-tots>div:first-child{grid-column:1;grid-row:2}
  .s3-dist .s3-tots>div:last-child{grid-column:2;grid-row:2}
}
.s3-sec{padding:12px 16px 14px}
.s3-sh{margin:0 0 10px;padding-bottom:5px;font-size:18px}
.s3-trio{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,340px) minmax(0,1fr);gap:16px;align-items:start}
.s3-trio > *{min-width:0}
.tp2-panel{overflow:hidden}
.s3-trio>.s3-dist{align-self:center}
@media (min-width:1101px){
  .s3-trio .s3-dist{display:block}
  .s3-trio .s3-dist .s3-tots{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:12px}
  .s3-trio .s3-dist .s3-tots>div:first-child, .s3-trio .s3-dist .s3-tots>div:last-child{grid-column:auto;grid-row:auto}
}
@media (max-width:1100px){
  .s3-trio{grid-template-columns:1fr}
  .s3-trio>.s3-dist{order:-1}
}
.s3-dist .s3-panel{padding:8px 6px 4px}
.s3-dist .s3-leg{margin-bottom:0;font-size:11.5px}
.s3-dist .s3-tots h3{font-size:13.5px}
.s3-dist .s3-tots small{font-size:10.5px}
.s3-dist .s3-pill{margin-top:6px;padding:6px 14px;font-size:15px}
.s3-dist .s3-pcl{margin-top:5px;font-size:11px}
.tp2-card{padding:12px 14px 10px;border-radius:14px}
.tp2-t{font-size:16px}
.tp2-t i{width:10px;height:10px}
.tp2-p{font-size:24px}
.tp2-panel{margin-top:8px;border-radius:14px;padding:6px 4px 0}
.tp2-mix{margin-top:8px;font-size:12.5px}
.tp2-mix b{font-size:13.5px}
.tp2-bar{height:12px;margin-top:6px}
.tp2-bar span{border-radius:6px}
.tp2-strip{margin-top:8px;border-radius:12px}
.tp2-cell{padding:8px 11px}
.tp2-cl{font-size:12.5px}
.tp2-cv{margin-top:3px;font-size:17px}
.s3-tl{padding:26px 20px 16px}
.s3-tl-hv{position:absolute;top:0;bottom:0;width:0;pointer-events:none;z-index:3}
.s3-tl-hv i{position:absolute;left:-1px;top:2px;bottom:2px;width:2px;border-radius:1px;background:${C.ink};opacity:.55}
.s3-tl-hv span{position:absolute;left:0;bottom:calc(100% + 7px);padding:3px 9px;border-radius:7px;background:${C.ink};color:#fff;font-size:12px;font-weight:700;white-space:nowrap;box-shadow:0 4px 12px rgba(20,33,61,.25);font-variant-numeric:tabular-nums}
.s3-tl-hv span small{margin-right:6px;font-size:9.5px;font-weight:600;letter-spacing:.07em;opacity:.7}
.s3-logo{flex:none;border-radius:50%;background:#fff;border:1px solid #DDE3EE;object-fit:contain;display:inline-flex;align-items:center;justify-content:center;font-weight:800;letter-spacing:-.02em}
.s3-logo.fb{border-color:transparent}
.s3-titlelogo{display:flex;align-items:center;gap:12px}
.s3-sl{position:absolute;left:9px;bottom:9px;pointer-events:none;display:flex}
.s3-list{display:flex;flex-wrap:wrap;gap:8px;padding:10px;width:max-content;min-width:100%;max-width:min(560px,92vw)}
.s3-list li{display:inline-flex;align-items:center;justify-content:flex-start;gap:9px;padding:5px 14px 5px 5px;border-radius:999px;background:#E8EEF7;border:1px solid #D3DDEC;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:13.5px;font-weight:700;color:${C.ink}}
.s3-list li[aria-selected=true]{background:#EAF2FF;border-color:${BLUE};color:${BLUE}}
.s3-list li.none{background:none;border:0;font-family:inherit;font-weight:500;color:${C.mute};padding:6px}
.s3-dh{display:flex;justify-content:space-between;align-items:baseline;gap:8px;padding-bottom:6px;border-bottom:1px solid ${C.ink};margin-bottom:10px}
.s3-dh h3{margin:0;font-size:18px;font-weight:700;letter-spacing:-.01em;color:${C.ink}}
.s3-dh span{font-size:11.5px;font-weight:600;color:${C.mute};text-align:right}
.s3-dist .s3-panel{background:#F9FAFC;border:1px solid ${C.line};border-radius:20px}
@media (min-width:1101px){
  .s3-trio{align-items:stretch;grid-template-columns:minmax(0,1fr) minmax(0,340px) minmax(0,1fr)}
  .s3-trio .s3-dist{display:flex;flex-direction:column;align-self:stretch}
  .s3-trio .s3-dist .s3-panel{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;padding:14px 8px}
  .s3-trio .s3-dist .s3-panel svg{width:100%}
  .s3-trio .s3-dist .s3-tots{margin-top:14px}
  .s3-trio .s3-dist .s3-tots h3{font-size:16px}
  .s3-trio .s3-dist .s3-pill{margin-top:8px;padding:9px 26px;font-size:20px}
  .s3-trio .s3-dist .s3-pcl{margin-top:7px;font-size:12.5px}
}
@media (max-width:1100px){
  .s3-dh{grid-column:1/-1}
}
.s3-dist .s3-pill{font-weight:800;letter-spacing:-.01em}
.s3-dist .s3-pill.g{background:linear-gradient(180deg,#F3FCF8,#DFF5EA);border:1.5px solid #2DC5A0;color:#0A6B47;box-shadow:0 6px 16px rgba(15,169,104,.18)}
.s3-dist .s3-pill.r{background:linear-gradient(180deg,#FFF5F7,#FCE3E8);border:1.5px solid #FF4D6A;color:#A3123A;box-shadow:0 6px 16px rgba(229,23,63,.16)}
.s3-dist .s3-pcl{display:inline-flex;align-items:center;gap:6px;margin-top:9px;padding:4px 13px;border-radius:999px;color:#fff;font-weight:800;box-shadow:0 3px 8px rgba(20,33,61,.16)}
@media (min-width:1101px){
  .s3-trio .s3-dist .s3-pill{padding:11px 30px;font-size:23px}
  .s3-trio .s3-dist .s3-pcl{font-size:13.5px}
}
.tp2-card{display:flex;flex-direction:column}
.tp2-panel{flex:1 1 auto;position:relative;min-height:292px;padding:0}
.tp2-gw{position:absolute;left:4px;right:4px;top:0;bottom:0}
.s4-kpi{padding:12px 16px 12px 16px;border:1px solid var(--e,#E3E7EE);border-radius:14px;background:var(--t,#fff)}
.s4-kpi::before{display:none}
.s4-kh{display:flex;justify-content:space-between;align-items:center;gap:8px;min-height:24px}
.s4-kl{display:flex;align-items:center;gap:7px}
.s4-kl i{width:8px;height:8px;border-radius:50%;background:var(--k)}
.s4-kb{display:inline-flex;align-items:center;gap:4px;padding:3px 10px;border-radius:999px;background:var(--k);color:#fff;font-size:12px;font-weight:800;white-space:nowrap;box-shadow:0 2px 6px rgba(20,33,61,.15)}
.s4-kb.soft{background:#fff;color:var(--k);border:1px solid var(--e);box-shadow:none;font-weight:700}
.s4-kv{margin-top:8px;font-size:24px;font-weight:800;line-height:1.15}
.s4-kpill{display:inline-block;padding:5px 14px;border-radius:999px;color:#fff;font-size:14.5px;font-weight:800;letter-spacing:.03em;box-shadow:0 3px 8px rgba(20,33,61,.18)}
.s4-ks{margin-top:6px}
.s4-kpis{margin:14px 0 0}
.s4-kpis.five{grid-template-columns:repeat(5,minmax(0,1fr))}
@media (max-width:1100px){
  .s4-kpis.five{grid-template-columns:repeat(2,minmax(0,1fr))}
}
.s4-tools{align-items:center}
.s4-kpis{gap:8px;margin:10px 0 0}
.s4-kpi{padding:7px 12px 8px}
.s4-kh{min-height:20px}
.s4-kl{font-size:10px;gap:6px}
.s4-kl i{width:7px;height:7px}
.s4-kb{padding:2px 8px;font-size:11px;gap:3px;box-shadow:none}
.s4-kv{margin-top:3px;font-size:19px}
.s4-kpill{padding:3px 11px;font-size:12px;box-shadow:none}
.s4-ks{margin-top:2px;font-size:10.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.s4-ph{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:8px}
.s4-ph span{justify-content:center;flex-wrap:wrap;gap:4px 8px;padding:7px 10px;text-align:center}
@media (max-width:1000px){
  .s4-ph{grid-template-columns:repeat(3,minmax(0,1fr))}
}
@media (max-width:640px){
  .s4-ph{grid-template-columns:repeat(2,minmax(0,1fr))}
}
.s3-pick{background:#fff;border:1px solid ${C.line};border-radius:14px;padding:12px 16px;margin-bottom:10px;box-shadow:0 1px 3px rgba(20,33,61,.05)}
.s3-lbl{margin-bottom:5px}
.s3-in{border-radius:10px;padding:10px 12px 10px 38px;background:#F8F9FC}
.s3-in:focus{background:#fff}
.s3-btn{border-radius:10px;padding:12px 26px;box-shadow:0 4px 12px rgba(31,95,214,.28)}
.s3-tl{padding:24px 18px 14px;margin-bottom:14px;box-shadow:0 1px 3px rgba(20,33,61,.05)}
.s3-tl-t{min-width:0;padding:5px 11px;border-radius:8px;background:#F2F5FB;font-size:13px;font-weight:700;color:${C.ink}}
.s3-tl-rail{top:10px;height:6px;border-radius:3px;background:#E3EAF8}
.s3-tl-fill{top:10px;height:6px;border-radius:3px;background:linear-gradient(90deg,#4B83F0,${BLUE})}
.s3-tl-track input::-webkit-slider-thumb{width:20px;height:20px;margin-top:3px;border-radius:50%;background:#fff;border:3px solid ${BLUE};box-shadow:0 2px 6px rgba(20,33,61,.35)}
.s3-tl-track input::-moz-range-thumb{width:14px;height:14px;border-radius:50%;background:#fff;border:3px solid ${BLUE};box-shadow:0 2px 6px rgba(20,33,61,.35)}
.s3-prerow{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-top:12px}
.s3-pre{display:inline-flex;flex-wrap:nowrap;gap:0;margin-top:0;border:1px solid ${C.line};border-radius:10px;background:#fff;overflow-x:auto;max-width:100%}
.s3-pre button{border:0;border-left:1px solid ${C.line};border-radius:0;padding:7px 15px;font-size:12.5px;font-weight:600;white-space:nowrap;background:#fff;color:${C.ink};transition:background .15s,color .15s}
.s3-pre button:first-child{border-left:0}
.s3-pre button:hover{background:#F2F5FB}
.s3-pre button[aria-pressed=true]{background:${BLUE};color:#fff;border-left-color:${BLUE}}
.s3-pre-sum{margin-left:auto;padding:6px 12px;border-radius:8px;background:#F2F5FB;font-size:12px;color:${C.mute};white-space:nowrap}
.s3-pre-sum b{color:${C.ink};font-size:13px;margin-left:4px}
.s3-chg{font-style:normal;font-size:19px;font-weight:700;letter-spacing:-.01em;margin-left:-2px}
.s3-exp{margin:0 0 0 auto;padding:0;border:0;min-width:0}
.s3-exp legend{padding:0;margin-bottom:6px;font-size:14px;color:${C.mute}}
.s3-exp-i{display:flex;align-items:center;gap:12px;margin-top:5px;font-size:15.5px;color:${C.ink};cursor:pointer;user-select:none}
.s3-exp-i input{position:absolute;opacity:0;width:0;height:0}
.s3-exp-i .bx{position:relative;flex:none;width:22px;height:22px;border:1.5px solid #D5DAE5;border-radius:6px;background:#fff;transition:background .12s,border-color .12s}
.s3-exp-i input:checked+.bx{background:${BLUE};border-color:${BLUE}}
.s3-exp-i input:checked+.bx::after{content:"";position:absolute;left:6px;top:2px;width:6px;height:11px;border:solid #fff;border-width:0 2.5px 2.5px 0;transform:rotate(45deg)}
.s3-exp-i input:focus-visible+.bx{outline:2px solid ${BLUE};outline-offset:2px}
@media (max-width:760px){
  .s3-exp{margin-left:0;flex-basis:100%}
}
@media (min-width:1101px){
  .s3-trio .s3-dist{align-items:stretch}
  /* Totals pills must fit the <=340px middle column: they overflowed into the CALL card. */
  .s3-trio .s3-dist{container-type:inline-size}
  .s3-trio .s3-dist .s3-tots>div{min-width:0}
  .s3-trio .s3-dist .s3-pill{display:block;box-sizing:border-box;width:100%;padding:9px 6px;font-size:clamp(13px,5.4cqi,22px)}
}
.s3-dh{width:100%}
.s3-exp-i{position:relative}
.s3-tl-track{cursor:pointer}
@media (max-width:760px){
  .s3{padding:14px}
  .s3-combo{max-width:none}
}
@media (prefers-reduced-motion:reduce){
  .s3-live i{animation:none}
}
.s3-date{display:flex;flex-direction:column;gap:4px;font-size:12px;font-weight:600;color:${C.mute}}
.s3-date input{font:inherit;font-size:14px;color:${C.ink};padding:8px 10px;border:1px solid ${C.line};border-radius:10px;background:#fff}
.s3-date input:focus-visible{outline:2px solid ${BLUE};outline-offset:1px}
.s4-tools button:disabled{cursor:not-allowed}
.s5-rbs{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:12px;margin-top:12px}
.s5-rb{border:1px solid ${C.line};border-radius:12px;padding:10px 14px}
.s5-rbh{display:flex;justify-content:space-between;align-items:center;font-size:13px;font-weight:600}
.s5-rbh span{display:inline-flex;align-items:center;gap:8px}
.s5-rbh i{width:10px;height:10px;border-radius:50%}
.s5-rbh b{font-size:16px}
.s5-rbt{position:relative;height:8px;margin:12px 0 6px;border-radius:4px;background:#EEF1F6}
.s5-rbf{position:absolute;left:0;top:0;bottom:0;border-radius:4px;opacity:.35}
.s5-rb0{position:absolute;top:-4px;bottom:-4px;width:2px;margin-left:-1px;background:${C.ink};opacity:.5}
.s5-rbm{position:absolute;top:-4px;width:16px;height:16px;margin-left:-8px;border-radius:50%;background:#fff;border:3px solid}
.s5-rbl{position:relative;display:flex;flex-wrap:wrap;justify-content:space-between;gap:2px 12px;font-size:11.5px;color:${C.mute};padding-top:18px}
.s5-rbl span{white-space:nowrap}
.s5-rbl b{color:${C.ink}}
.s5-rbl em{position:absolute;top:0;left:var(--lp);transform:translateX(var(--tx,-50%));white-space:nowrap;line-height:14px;font-style:normal;font-weight:600;color:${C.ink}}
`;

const COLORS = { ...C, greenSoft: "#E7F6EE", redSoft: "#FDECEA" };
const fmtOI = fmt;
const sideDetail = (s) => ({ total: s.totalOI, buildup: s.buildUp, unwinding: s.unwinding, net: s.buildUp + s.unwinding, prev: s.prevTotalOI ?? null });
// % of the PREVIOUS DAY TOTAL OI (never of the current total)
const pcOf = (v, base) => (base > 0 ? (v / base) * 100 : null);
const fmtP = (v) => { if (v == null) return "n/a"; const r = Number(v.toFixed(2)); return r === 0 ? "0.00%" : `${r > 0 ? "+" : ""}${r.toFixed(2)}%`; };

function niceStep(raw) {
  const p = Math.pow(10, Math.floor(Math.log10(raw)));
  const f = raw / p;
  return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * p;
}
function useWidth() {
  const ref = useRef(null);
  const [w, setW] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    setW(el.clientWidth);
    const ro = new ResizeObserver(([e]) => setW(Math.round(e.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}
function useBox() {
  const ref = useRef(null);
  const [b, setB] = useState([0, 0]);
  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    setB([el.clientWidth, el.clientHeight]);
    const ro = new ResizeObserver(([e]) => setB([Math.round(e.contentRect.width), Math.round(e.contentRect.height)]));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, b[0], b[1]];
}
function barPath(x, y, w, h, tl, tr, br, bl) {
  return `M${x + tl},${y}H${x + w - tr}Q${x + w},${y} ${x + w},${y + tr}V${y + h - br}Q${x + w},${y + h} ${x + w - br},${y + h}H${x + bl}Q${x},${y + h} ${x},${y + h - bl}V${y + tl}Q${x},${y} ${x + tl},${y}Z`;
}

const fmtPct = (v) => { if (v == null) return "n/a"; const r = Number(v.toFixed(1)); return r === 0 ? "0.0%" : `${r > 0 ? "+" : ""}${r.toFixed(1)}%`; };
// every % in these cards is of the PREVIOUS DAY TOTAL OI (d.prev), never of the current total
const wfDetail = (d) => ({ prev: d.prev, buildup: d.buildup, unwinding: d.unwinding, net: d.net, pct: pcOf(d.net, d.prev) });

/* ---------- NET POSITION: PUT OI change and CALL OI change (build-up - unwinding = net) ---------- */
const THEME = {
  put: { acc: "#0FA968", g1: "#00E0A0", g2: "#00B27A", tint: "#EAF8F3", soft: "#DDF5EB", sA: "#33D6A1", sB: "#C8F3E3", edge: "#2DC5A0", d1: "#0E7A52", d2: "#0A5C3D", dk: "#0A6B47" },
  call: { acc: "#E5173F", g1: "#FF5A78", g2: "#E5173F", tint: "#FDF1F3", soft: "#FDE3E8", sA: "#FF6F88", sB: "#FFD0D8", edge: "#FF4D6A", d1: "#B3163B", d2: "#7A0F2B", dk: "#A3123A" },
};

function Waterfall({ side, d, stock }) {
  const T = THEME[side], kind = side === "put" ? "PUT" : "CALL";
  const [wrapRef, measured, boxH] = useBox();
  const [tip, setTip] = useState(null);
  const W = measured || 460, MR = 10, plotTop = 6, plotH = Math.max(232, Math.round((boxH || 0) - 40)), plotBot = plotTop + plotH, topPad = 60, botPad = 58;
  // No change at all (e.g. only one snapshot so far): keep the zero line in the middle instead of pinning it to the
  // top with an empty grey area below, and say so on the chart.
  const flat = !d.buildup && !d.unwinding && !d.net;
  const hi = flat ? 1 : Math.max(0, d.buildup, d.net), lo = flat ? -1 : Math.min(0, d.unwinding, d.net), span = hi - lo || 1;
  const k = (plotH - topPad - botPad) / span;
  const y = (v) => plotTop + topPad + (hi - v) * k, y0 = y(0);
  const step = niceStep(span / 4), ticks = [];
  if (!flat) for (let i = Math.ceil(lo / step - 1e-9); i * step <= hi + 1e-9; i++) if (i) ticks.push(i * step);
  const ML = Math.max(44, 14 + 7 * Math.max(1, ...ticks.map((t) => fmtOI(t).length))); // y labels never clipped
  const plotW = W - ML - MR, colW = plotW / 3, bw = Math.min(100, colW * 0.52);
  const pct = (v) => pcOf(v, d.prev);
  const bars = [
    { key: "buildup", cap: "Build-up", name: `${kind} OI build-up`, v: d.buildup, cx: ML + colW * 0.5 },
    { key: "unwinding", cap: "Unwinding", name: `${kind} OI unwinding`, v: d.unwinding, cx: ML + colW * 1.5 },
    { key: "net", cap: "Net", name: `Net ${kind} OI`, v: d.net, cx: ML + colW * 2.5 },
  ];
  const hOf = (b) => Math.max(Math.abs(y(b.v) - y0), b.key === "unwinding" ? 12 : 7); // tiny values stay visible
  const show = (e, b) => {
    const box = wrapRef.current.getBoundingClientRect();
    setTip({ b, x: e.clientX - box.left, y: e.clientY - box.top, w: box.width });
  };
  const fv = colW < 150 ? 13 : 14.5; // slightly smaller type in narrow cards
  const label = (b) => {
    const up = b.v >= 0, edge = up ? y0 - hOf(b) : y0 + hOf(b);
    const valY = up ? edge - 33 : edge + 45, pillY = up ? edge - 16 : edge + 17;
    const net = b.key === "net";
    const tone = b.key === "buildup" || b.key === "unwinding" ? T.acc : T.dk; // net uses the dark theme colour
    const arrow = net ? (d.net > 0 ? "\u25B2 " : d.net < 0 ? "\u25BC " : "") : "";
    const ptxt = fmtPct(pct(b.v)), pw = ptxt.length * 6.3 + 14;
    return (
      <g key={`l-${b.key}`} pointerEvents="none">
        <text x={b.cx} y={valY} textAnchor="middle" fontSize={fv} fontWeight="800" fill={tone}>{arrow}{fmtOI(b.v, { sign: true })}</text>
        <rect x={b.cx - pw / 2} y={pillY - 9.5} width={pw} height="19" rx="9.5" fill={T.soft} />
        <text x={b.cx} y={pillY + 4} textAnchor="middle" fontSize="11" fontWeight="700" fill={tone}>{ptxt}</text>
      </g>
    );
  };
  return (
    <div className="tp2-panel">
      <div className="tp2-gw" ref={wrapRef} onMouseLeave={() => setTip(null)}>
        <svg width={W} height={plotBot + 32} viewBox={`0 0 ${W} ${plotBot + 32}`} role="img"
          aria-label={`${kind} OI for ${stock}: build-up ${fmtOI(d.buildup, { sign: true })}, unwinding ${fmtOI(d.unwinding)}, net ${fmtOI(d.net, { sign: true })}`}>
          <defs>
            <linearGradient id={`bu-${side}`} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={T.g1} /><stop offset="1" stopColor={T.g2} /></linearGradient>
            <linearGradient id={`nt-${side}`} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={T.d1} /><stop offset="1" stopColor={T.d2} /></linearGradient>
            <pattern id={`hc-${side}`} width="9" height="9" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <rect width="9" height="9" fill={T.sB} /><rect width="4.5" height="9" fill={T.sA} />
            </pattern>
            <pattern id={`hn-${side}`} width="9" height="9" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <rect width="9" height="9" fill={T.sB} /><rect width="5" height="9" fill={T.acc} />
            </pattern>
            <filter id={`gl-${side}`} x="-30%" y="-10%" width="160%" height="150%"><feDropShadow dx="0" dy="7" stdDeviation="7" floodColor={T.acc} floodOpacity="0.28" /></filter>
          </defs>
          <rect x={ML} y={plotTop} width={plotW} height={y0 - plotTop} fill={T.tint} />
          <rect x={ML} y={y0} width={plotW} height={plotBot - y0} fill="#F0F1F5" />
          {ticks.map((t) => (
            <g key={t}>
              <line x1={ML} x2={ML + plotW} y1={y(t)} y2={y(t)} stroke="#CFD5E0" strokeDasharray="2 5" />
              <text x={ML - 10} y={y(t) + 4} textAnchor="end" fontSize="12" fill={COLORS.mute}>{fmtOI(t)}</text>
            </g>
          ))}
          {!flat && bars.map((b, i) => {
            const h = hOf(b), up = b.v >= 0, r = Math.min(10, h / 2, bw / 2), x = b.cx - bw / 2;
            const dd = up ? barPath(x, y0 - h, bw, h, r, r, 0, 0) : barPath(x, y0, bw, h, 0, 0, r, r);
            const negNet = b.key === "net" && b.v < 0;
            const fill = b.key === "buildup" ? `url(#bu-${side})` : b.key === "unwinding" ? `url(#hc-${side})` : negNet ? `url(#hn-${side})` : `url(#nt-${side})`;
            return (
              <g key={b.key} className="tp2-bar-g" opacity={tip && tip.b.key !== b.key ? 0.5 : 1} onMouseEnter={(e) => show(e, { ...b, p: pct(b.v) })} onMouseMove={(e) => show(e, { ...b, p: pct(b.v) })}>
                <g className="tp2-grow" style={{ transformOrigin: `50% ${up ? "100%" : "0%"}`, animationDelay: `${i * 0.1}s` }}>
                  <path d={dd} fill={fill} stroke={b.key === "unwinding" ? T.sA : negNet ? T.acc : "none"} strokeWidth={negNet ? 2 : 1} strokeOpacity={negNet ? 1 : 0.7} filter={b.key === "buildup" || negNet ? `url(#gl-${side})` : undefined} />
                  
                </g>
                <rect x={b.cx - colW / 2} y={plotTop} width={colW} height={plotH} fill="transparent" />
              </g>
            );
          })}
          <line x1={ML} x2={ML + plotW} y1={y0} y2={y0} stroke={COLORS.ink} strokeWidth="2" />
          <text x={ML - 10} y={y0 + 4} textAnchor="end" fontSize="12" fontWeight="700" fill={COLORS.ink}>0</text>
          {!flat && bars.map(label)}
          {bars.map((b) => <text key={`c-${b.key}`} x={b.cx} y={plotBot + 23} textAnchor="middle" fontSize="13.5" fontWeight="700" fill={COLORS.ink}>{b.cap}</text>)}
        </svg>
        {flat && <div className="tp2-empty" style={{ top: y0 - 44 }}><span>No {kind} OI change in this range yet</span></div>}
        {tip && (
          <div className="tp2-tip" style={{ left: tip.x, top: tip.y, transform: `translate(${tip.x > tip.w * 0.55 ? "calc(-100% - 14px)" : "14px"}, 12px)` }}>
            <b>{tip.b.name}</b>
            <strong className="num">{fmtOI(tip.b.v, { sign: true })}</strong>
            <span className="num">{fullOI(tip.b.v)}</span>
            <span className="num">{fmtP(tip.b.p)} of previous day total OI</span>
            <div>{stock} stock OI</div>
          </div>
        )}
      </div>
    </div>
  );
}

function OICard({ side, d, stock }) {
  const T = THEME[side], kind = side === "put" ? "PUT" : "CALL";
  const gross = d.buildup + Math.abs(d.unwinding), bShare = gross > 0 ? (d.buildup / gross) * 100 : 0;
  const arrow = d.pct > 0 ? "\u25B2 " : d.pct < 0 ? "\u25BC " : "";
  return (
    <section className="tp2-card" style={{ "--acc": T.acc, "--edge": T.edge, "--g1": T.g1, "--g2": T.g2, "--soft": T.soft, "--sA": T.sA, "--sB": T.sB }} aria-label={`${kind} OI change`}>
      <div className="tp2-h">
        <h2 className="tp2-t"><i />{kind} OI change</h2>
        <div className="tp2-p num" style={{ color: T.acc }}>{arrow}{fmtPct(d.pct)}</div>
      </div>
      <Waterfall side={side} d={d} stock={stock} />
      {gross > 0 && (
        <>
          <div className="tp2-mix num">
            <span><i className="tp2-dot" />Build-up <b>{bShare.toFixed(1)}%</b></span>
            <span>Unwinding <b>{(100 - bShare).toFixed(1)}%</b><i className="tp2-hdot" /></span>
          </div>
          <div className="tp2-bar" aria-hidden="true"><span className="bu" style={{ width: `${bShare}%` }} /><span className="uw" style={{ width: `${100 - bShare}%` }} /></div>
        </>
      )}
      <div className="tp2-strip num">
        <div className="tp2-cell" title={fullOI(d.buildup)}><div className="tp2-cl"><i className="tp2-dot" />Build-up</div><div className="tp2-cv">{fmtOI(d.buildup, { sign: true })}</div></div>
        <div className="tp2-cell" title={fullOI(d.unwinding)}><div className="tp2-cl"><i className="tp2-hdot" />Unwinding</div><div className="tp2-cv">{fmtOI(d.unwinding, { sign: true })}</div></div>
        <div className="tp2-cell net" title={fullOI(d.net)}><div className="tp2-cl">Net</div><div className="tp2-cv">{fmtOI(d.net, { sign: true })}</div></div>
        <div className="tp2-cell"><div className="tp2-cl">Change</div><div className="tp2-cv" style={{ color: T.acc }}>{arrow}{fmtPct(d.pct)}</div></div>
      </div>
    </section>
  );
}


/* ---------- DISTRIBUTION: total Bulls (PUT) vs Bears (CALL) OI ----------- */
function Distribution({ stock, put, call, putPrev, callPrev, pcr }) {
  const [hot, setHot] = useState(null);
  const total = put + call, pShare = total > 0 ? put / total : 0;
  const chg = (v, prev, bull) => { const d = pcOf(v - prev, prev); return d == null ? null : { d, c: (bull ? d >= 0 : d < 0) ? COLORS.green : COLORS.red }; };
  const pb = chg(put, putPrev, true), pr = chg(call, callPrev, false); // PUT OI up = bullish (green), CALL OI up = bearish (red)
  const DW = 340, DH = 230, cx = 170, cy = 115, R = 70, SW = 36, Cc = 2 * Math.PI * R;
  const gap = put > 0 && call > 0 ? 2 : 0;
  const segs = [
    { key: "put", name: "Bulls Total OI", val: put, share: pShare, color: COLORS.green, start: 0 },
    { key: "call", name: "Bears Total OI", val: call, share: total > 0 ? call / total : 0, color: COLORS.red, start: pShare },
  ];
  const active = segs.find((g) => g.key === hot);
  const leader = (g) => {
    if (g.share <= 0) return null;
    const th = (g.start + g.share / 2) * 2 * Math.PI, sx = -Math.sin(th), sy = -Math.cos(th);
    const r1 = R + SW / 2 + 2, r2 = R + SW / 2 + 16, dir = sx >= 0 ? 1 : -1;
    const p2 = [cx + r2 * sx, cy + r2 * sy], p3 = [p2[0] + dir * 16, p2[1]];
    return (
      <g key={`ld-${g.key}`}>
        <polyline fill="none" stroke={g.color} strokeOpacity="0.7" points={`${cx + r1 * sx},${cy + r1 * sy} ${p2[0]},${p2[1]} ${p3[0]},${p3[1]}`} />
        <text x={p3[0] + dir * 5} y={p3[1] + 4} fontSize="12" fill={COLORS.mute} textAnchor={dir > 0 ? "start" : "end"}>{(g.share * 100).toFixed(2)}%</text>
      </g>
    );
  };
  return (
    <div className="s3-dist">
      <div className="s3-dh"><h3>Distribution<span className="s3-unit">OI (shares){pcr != null ? ` · PCR ${pcr.toFixed(2)}` : ""}</span></h3></div>
      <div className="s3-panel">
        <div className="s3-leg">
          <span><i style={{ background: COLORS.green }} />Bulls Total OI</span>
          <span><i style={{ background: COLORS.red }} />Bears Total OI</span>
        </div>
        <svg width="100%" viewBox={`0 0 ${DW} ${DH}`} role="img" aria-label={`${stock}: Bulls total OI ${fmtOI(put)} versus Bears total OI ${fmtOI(call)}`} onMouseLeave={() => setHot(null)} style={{ display: "block", maxHeight: 260 }}>
          <circle cx={cx} cy={cy} r={R} fill="none" stroke={COLORS.line} strokeWidth={SW} />
          {segs.map((g) => {
            const len = Math.max(0, Cc * g.share - gap);
            return <circle key={g.key} className="s3-arc" cx={cx} cy={cy} r={R} fill="none" stroke={g.color} strokeWidth={hot === g.key ? SW + 6 : SW}
              strokeDasharray={`${len} ${Cc - len}`} strokeDashoffset={-(g.start * Cc + gap / 2)} transform={`translate(${2 * cx} 0) scale(-1 1) rotate(-90 ${cx} ${cy})`}
              opacity={hot && hot !== g.key ? 0.5 : 1} onMouseEnter={() => setHot(g.key)} />;
          })}
          {segs.map(leader)}
          <text x={cx} y={cy - 5} textAnchor="middle" fontSize="12" fill={COLORS.mute}>{active ? active.name : "Total OI"}</text>
          {(() => { const t = fmtOI(active ? active.val : total); return (
            <text x={cx} y={cy + 18} textAnchor="middle" fontSize={t.length > 9 ? 14 : t.length > 7 ? 16 : 18} fontWeight="700" fill={active ? active.color : COLORS.ink}><title>{fullOI(active ? active.val : total)}</title>{t}</text>); })()}
        </svg>
      </div>
      <div className="s3-tots num">
        <div><h3 style={{ color: COLORS.green }}>Total Bulls OI</h3><small>PUT OI</small><span className="s3-pill g" title={fullOI(put)}>{fmtOI(put)}</span>{pb && <div className="s3-pcl" style={{ background: pb.c }}>{arrow(pb.d)} {fmtP(pb.d)}</div>}</div>
        <div><h3 style={{ color: COLORS.red }}>Total Bears OI</h3><small>CALL OI</small><span className="s3-pill r" title={fullOI(call)}>{fmtOI(call)}</span>{pr && <div className="s3-pcl" style={{ background: pr.c }}>{arrow(pr.d)} {fmtP(pr.d)}</div>}</div>
      </div>
    </div>
  );
}

/* ---------- TIMELINE: every OI value follows the selected range --------- */
function Timeline({ sel, onChange, live, dataEnd }) {
  const r = resolveRange(sel, new Date(), live, dataEnd);
  const end = sessionEnd(live, dataEnd); // the right end: newest snapshot, never a future time
  const [hv, setHv] = useState(null); // minute under the cursor
  const pos = (t) => `${((t - OPEN_MIN) / (CLOSE_MIN - OPEN_MIN)) * 100}%`;
  const dm = r.to - r.from, durTxt = dm >= 60 ? `${Math.floor(dm / 60)}h${dm % 60 ? ` ${dm % 60}m` : ""}` : `${dm}m`;
  const isFull = sel.preset === "full" || (!sel.preset && r.from === OPEN_MIN && r.to === end);
  // click / tap anywhere on the track: the END time jumps to that minute; a click at or before the start resets the start to 09:15
  const at = (e) => {
    const box = e.currentTarget.getBoundingClientRect();
    const m = Math.round(OPEN_MIN + Math.min(1, Math.max(0, (e.clientX - box.left) / box.width)) * (CLOSE_MIN - OPEN_MIN));
    return Math.min(m, end);
  };
  const seek = (e) => {
    if (e.target.tagName === "INPUT") return; // dragging a handle is handled by the slider itself
    const m = at(e);
    if (m >= end) onChange(r.from === OPEN_MIN ? FULL : { from: r.from, to: end });
    else if (m > r.from) onChange({ from: r.from, to: m });
    else onChange({ from: OPEN_MIN, to: Math.max(m, OPEN_MIN + 1) });
  };
  // Quick ranges end at the current END point. While the end follows the live clock they keep sliding with it.
  const followsLive = live && r.to >= end;
  const quick = (n) => onChange(followsLive ? { preset: n } : { from: Math.max(OPEN_MIN, r.to - n), to: r.to });
  const isOn = (n) => sel.preset === n || (!sel.preset && r.to - r.from === n);
  return (
    <section className="s3-tl" aria-label="Time range">
      <div className="s3-tl-row num">
        <span className="s3-tl-t" aria-live="polite">{t12(r.from)}</span>
        <div className="s3-tl-track" onClick={seek} onPointerMove={(e) => setHv(at(e))} onPointerLeave={() => setHv(null)}>
          <div className="s3-tl-rail" />
          {hv != null && (
            <div className="s3-tl-hv" style={{ left: pos(hv) }}>
              <i />
              <span style={{ transform: `translateX(${hv < OPEN_MIN + 20 ? "-20%" : hv > CLOSE_MIN - 20 ? "-80%" : "-50%"})` }}>{t12(hv)}</span>
            </div>
          )}
          <div className="s3-tl-fill" style={{ left: pos(r.from), width: `${((r.to - r.from) / (CLOSE_MIN - OPEN_MIN)) * 100}%` }} />
          {end < CLOSE_MIN && <div className="s3-tl-future" style={{ left: pos(end), right: 0 }} title="No data yet" />}
          {/* both handles share the track's full scale; the end is clamped to the newest snapshot */}
          <input type="range" aria-label="Start time" min={OPEN_MIN} max={CLOSE_MIN} step={1} value={r.from}
            onChange={(e) => onChange({ from: Math.min(+e.target.value, r.to - 1), to: r.to })} />
          <input type="range" aria-label="End time" min={OPEN_MIN} max={CLOSE_MIN} step={1} value={r.to}
            onChange={(e) => { const v = Math.min(+e.target.value, end); onChange(v >= end && r.from === OPEN_MIN ? FULL : { from: r.from, to: Math.max(v, r.from + 1) }); }} />
        </div>
        <span className="s3-tl-t" style={{ textAlign: "right" }}>{t12(r.to)}{live && r.to === end ? <small className="s3-tl-asof"> latest</small> : null}</span>
      </div>
      <div className="s3-prerow">
        <div className="s3-pre" role="group" aria-label="Quick ranges">
          {PRESETS.map(([m, label]) => <button key={m} aria-pressed={isOn(m)} onClick={() => quick(m)}>{label}</button>)}
          <button aria-pressed={isFull} onClick={() => onChange(FULL)}>Full Day</button>
        </div>
        <span className="s3-pre-sum num">Window <b>{durTxt}</b></span>
      </div>
    </section>
  );
}


/* ---------- STEP 3: INTRADAY OI MOVEMENT ---------------------------------- */
/* PUT and CALL OI change through the selected range, from the same minute series as the overview (no extra request).
   Change at minute m = OI(m) - base. base = previous-day close OI when the range starts at 09:15 (so the last point
   equals the Net on the cards), otherwise the last observation at or before the range start (first point = 0).
   Change % = change / previous-day close OI x 100. */
function RangeBlock({ name, color, vals, times, fmtV }) {
  const n = vals.length;
  let mx = n > 1 ? 1 : 0, mn = mx; // index 0 is the baseline, so it never wins peak / low
  for (let i = mx; i < n; i++) { if (vals[i] > vals[mx]) mx = i; if (vals[i] < vals[mn]) mn = i; }
  const hi = vals[mx], lo = vals[mn], last = vals[n - 1];
  const pos = (v) => (hi === lo ? 50 : ((v - lo) / (hi - lo)) * 100);
  const lp = Math.min(100, Math.max(0, pos(last)));
  // keep the "at HH:MM" tag inside the card: centred on the marker, pinned to the edge near either end
  const tx = lp > 82 ? "-100%" : lp < 18 ? "0%" : "-50%";
  return (
    <div className="s5-rb">
      <div className="s5-rbh"><span><i style={{ background: color }} />{name}</span><b className="num" style={{ color }}>{fmtV(last)}</b></div>
      <div className="s5-rbt">
        <div className="s5-rbf" style={{ width: `${pos(last)}%`, background: color }} />
        {lo < 0 && hi > 0 && <div className="s5-rb0" style={{ left: `${pos(0)}%` }} title="0" />}
        <div className="s5-rbm" style={{ left: `${pos(last)}%`, borderColor: color }} />
      </div>
      <div className="s5-rbl num" style={{ "--lp": `${lp}%`, "--tx": tx }}>
        <span>Low <b>{fmtV(lo)}</b> {hhmm(times[mn])}</span>
        <em>at {hhmm(times[n - 1])}</em>
        <span>Peak <b>{fmtV(hi)}</b> {hhmm(times[mx])}</span>
      </div>
    </div>
  );
}

function IntradayChange({ st, range, prev }) {
  const [ref, mw] = useWidth();
  const hasPrev = prev.put > 0 || prev.call > 0;
  const [modeSel, setMode] = useState("pct");
  const mode = hasPrev ? modeSel : "oi"; // % needs the previous-day OI
  const [hov, setHov] = useState(null);
  const pts = st.series ? st.series.points : [];
  const inR = pts.filter((p) => p.m >= range.from && p.m <= range.to);
  let body;
  if (!inR.length) {
    body = <div className="s3-note">{st.status === "na" ? "OI data unavailable for this stock." : st.status === "retry" ? "Unable to fetch OI data. Retrying..." : st.status === "ok" ? "No OI observations in this time range." : "Fetching OI data..."}</div>;
  } else if (inR.length < 2 && !pts.some((p) => p.m < inR[0].m)) {
    body = <div className="s3-note">One OI snapshot in this range ({hhmm(inR[0].m)}). The movement chart needs at least two; it draws itself as new snapshots arrive.</div>;
  } else {
    const before = pts.filter((p) => p.m < inR[0].m).pop();
    const baseOf = (k) => (range.from === OPEN_MIN && prev[k] > 0 ? prev[k] : before ? before[k] : inR[0][k]);
    const bP = baseOf("put"), bC = baseOf("call");
    const conv = (v, k) => (mode === "pct" ? (prev[k] > 0 ? (v / prev[k]) * 100 : 0) : v);
    const rows = inR.map((p) => ({ m: p.m, put: p.put - bP, call: p.call - bC }));
    const vP = rows.map((r) => conv(r.put, "put")), vC = rows.map((r) => conv(r.call, "call"));
    const fmtV = (v) => (mode === "pct" ? fmtPct(v) : fmtOI(v, { sign: true }));
    const fmtAx = (v) => (mode === "pct" ? `${Number(v.toFixed(2))}%` : fmtOI(v));

    const W = mw || 900, MR = W < 560 ? 78 : 96, MT = 16, MB = 32, H = 340;
    let hi = Math.max(0, ...vP, ...vC), lo = Math.min(0, ...vP, ...vC);
    const span0 = hi - lo || 1;
    hi += span0 * 0.08; lo -= span0 * 0.08;
    const ML = Math.max(52, 16 + 7 * Math.max(fmtAx(hi).length, fmtAx(lo).length)); // labels never cut ("000.00 Cr")
    const plotW = W - ML - MR, plotH = H - MT - MB;
    const yy = (v) => MT + ((hi - v) / (hi - lo)) * plotH;
    const t1 = Math.max(range.to, range.from + 1);
    const xx = (m) => ML + ((m - range.from) / (t1 - range.from)) * plotW;
    // one straight segment per pair of consecutive 3-min snapshots; a missing bucket breaks the line (no interpolation)
    const line = (a) => gapPath(rows.map((r, i) => ({ m: r.m, v: a[i] })), xx, (q) => yy(q.v));
    const segs = (a) => { // contiguous runs, for the shaded areas
      const out = []; let cur = [];
      rows.forEach((r, i) => { if (cur.length && r.m - rows[i - 1].m > Math.max(BUCKET_MIN * 1.5, MAX_JOIN_MIN)) { out.push(cur); cur = []; } cur.push(i); });
      if (cur.length) out.push(cur);
      return out.map((ix) => `M${xx(rows[ix[0]].m).toFixed(1)},${yy(0).toFixed(1)}${ix.map((i) => `L${xx(rows[i].m).toFixed(1)},${yy(a[i]).toFixed(1)}`).join("")}L${xx(rows[ix[ix.length - 1]].m).toFixed(1)},${yy(0).toFixed(1)}Z`).join("");
    };
    const area = segs;
    const ystep = niceStep((hi - lo) / 4), yT = [];
    for (let v = Math.ceil(lo / ystep) * ystep; v <= hi + 1e-9; v += ystep) yT.push(Math.abs(v) < 1e-9 ? 0 : v);
    const dm = t1 - range.from, xstep = dm >= 180 ? 60 : dm >= 90 ? 30 : 15, xT = [];
    for (let m = range.from; m <= t1; m += xstep) xT.push(m);
    const n = rows.length, last = n - 1;
    // end chips: never closer than 24 px
    const chips = [{ k: "put", v: vP[last], y: yy(vP[last]), c: COLORS.green }, { k: "call", v: vC[last], y: yy(vC[last]), c: COLORS.red }].sort((a, b) => a.y - b.y);
    if (chips[1].y - chips[0].y < 24) { const mid = (chips[0].y + chips[1].y) / 2; chips[0].y = mid - 12; chips[1].y = mid + 12; }
    const onMove = (e) => {
      const box = e.currentTarget.getBoundingClientRect();
      const m = range.from + ((e.clientX - box.left) / box.width) * (t1 - range.from);
      let i = 0;
      for (let k = 1; k < n; k++) if (Math.abs(rows[k].m - m) < Math.abs(rows[i].m - m)) i = k;
      const sb = e.currentTarget.ownerSVGElement.getBoundingClientRect();
      setHov({ i, x: e.clientX - sb.left, y: e.clientY - sb.top, w: sb.width });
    };
    const h = hov && hov.i < n ? hov : null, hr = h && rows[h.i];
    const pctOf = (v, k) => fmtPct(pcOf(v, prev[k]));
    const times = rows.map((r) => r.m);
    body = (
      <>
        <div className="s4-tools seg" role="group" aria-label="Value shown">
          <button aria-pressed={mode === "pct"} disabled={!hasPrev} onClick={() => setMode("pct")} style={{ "--c": BLUE }} title={hasPrev ? "OI change as % of the previous-day total" : "Previous-day OI not available"}>Change %</button>
          <button aria-pressed={mode === "oi"} onClick={() => setMode("oi")} style={{ "--c": BLUE }} title="OI change in shares">OI change (shares)</button>
        </div>
        <div className="s3-gw" onMouseLeave={() => setHov(null)}>
          <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`PUT OI change ${fmtV(vP[last])} and CALL OI change ${fmtV(vC[last])} from ${hhmm(range.from)} to ${hhmm(rows[last].m)}`}>
            {yT.map((v) => (
              <g key={v}>
                <line x1={ML} x2={ML + plotW} y1={yy(v)} y2={yy(v)} stroke={v === 0 ? COLORS.ink : "#EDF0F5"} strokeWidth={v === 0 ? 1.5 : 1} />
                <text x={ML - 10} y={yy(v) + 4} textAnchor="end" fontSize="11.5" fill={COLORS.mute}>{fmtAx(v)}</text>
              </g>
            ))}
            {xT.map((m) => <text key={m} x={xx(m)} y={H - 10} textAnchor={m === range.from ? "start" : "middle"} fontSize="11.5" fill={COLORS.mute}>{hhmm(m)}</text>)}
            <path d={area(vC)} fill={COLORS.red} fillOpacity="0.08" />
            <path d={area(vP)} fill={COLORS.green} fillOpacity="0.08" />
            <path d={line(vC)} fill="none" stroke={COLORS.red} strokeWidth="2.2" strokeLinejoin="round" />
            <path d={line(vP)} fill="none" stroke={COLORS.green} strokeWidth="2.2" strokeLinejoin="round" />
            {chips.map((q) => (
              <g key={q.k} pointerEvents="none">
                <rect x={ML + plotW + 6} y={q.y - 9} width={MR - 10} height="18" rx="9" fill={q.c} />
                <text x={ML + plotW + 6 + (MR - 10) / 2} y={q.y + 4} textAnchor="middle" fontSize="10.5" fontWeight="700" fill="#fff">{fmtV(q.v)}</text>
              </g>
            ))}
            {hr && (
              <g pointerEvents="none">
                <line x1={xx(hr.m)} x2={xx(hr.m)} y1={MT} y2={MT + plotH} stroke={COLORS.ink} strokeOpacity="0.4" strokeDasharray="3 3" />
                <circle cx={xx(hr.m)} cy={yy(vP[h.i])} r="4.5" fill="#fff" stroke={COLORS.green} strokeWidth="2.2" />
                <circle cx={xx(hr.m)} cy={yy(vC[h.i])} r="4.5" fill="#fff" stroke={COLORS.red} strokeWidth="2.2" />
              </g>
            )}
            <rect x={ML} y={MT} width={plotW} height={plotH} fill="transparent" onMouseMove={onMove} onMouseEnter={onMove} />
          </svg>
          {hr && (
            <div className="s3-tip num" style={{ left: h.x, top: Math.max(8, Math.min(h.y, H - 120)), transform: `translate(${h.x > h.w * 0.6 ? "calc(-100% - 14px)" : "14px"}, 0)` }}>
              <b style={{ color: COLORS.ink }}>{hhmm(hr.m)}</b>
              <div style={{ color: COLORS.green }} title={fullOI(hr.put)}>PUT {fmtOI(hr.put, { sign: true })} ({pctOf(hr.put, "put")})</div>
              <div style={{ color: COLORS.red }} title={fullOI(hr.call)}>CALL {fmtOI(hr.call, { sign: true })} ({pctOf(hr.call, "call")})</div>
            </div>
          )}
        </div>
        <div className="s5-rbs">
          <RangeBlock name="PUT OI change" color={COLORS.green} vals={vP} times={times} fmtV={fmtV} />
          <RangeBlock name="CALL OI change" color={COLORS.red} vals={vC} times={times} fmtV={fmtV} />
        </div>
      </>
    );
  }
  return <div ref={ref}>{body}</div>;
}

/* ---------- STEP 4 UI: STOCK OI OVERVIEW --------------------------------- */
const fmtPx = (v, d = 2) => v.toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d });
const arrow = (s) => (s > 0 ? "\u25B2" : s < 0 ? "\u25BC" : "\u2013");

// Axis with exactly N equal intervals and a "nice" step, so left and right gridlines line up.
function niceAxis(lo, hi, N = 5) {
  const span = hi - lo || Math.abs(hi) * 0.02 || 1;
  lo -= span * 0.06; hi += span * 0.06;
  const base = Math.pow(10, Math.floor(Math.log10((hi - lo) / N)));
  for (const f of [1, 2, 2.5, 5, 10, 20, 25, 50, 100]) {
    const step = f * base, start = Math.floor(lo / step + 1e-9) * step;
    if (start + N * step >= hi - 1e-9) return { lo: start, hi: start + N * step, step };
  }
  return { lo, hi, step: (hi - lo) / N };
}
const sgn = (v) => (v > 0 ? "+" : "");
const pctTxt = (d, b) => (b > 0 ? fmtP((d / b) * 100) : "n/a");

function Overview({ st }) {
  const [ref, mw] = useWidth();
  const [hov, setHov] = useState(null);
  const [show, setShow] = useState({ put: true, call: true, prev: true, px: true, fut: true });
  const series = st.series;
  const rows = useMemo(() => (series ? deriveRows(series.points, series.phaseConfig) : []), [series]);
  let body;

  if (!rows.length) {
    body = <div className="s3-note">{st.status === "na" ? "OI data unavailable for this stock." : st.status === "retry" ? "Unable to fetch OI data. Retrying..." : "Fetching OI data..."}</div>;
  } else {
    const prev = series.prevClose, first = rows[0], last = rows[rows.length - 1], hasFut = rows.some((r) => r.fut != null);
    const pxName = "Stock Price";
    const live = last.m < CLOSE_MIN;
    const narrow = (mw || 900) < 640;
    const W = mw || 900, ML = narrow ? 56 : 74, MR = narrow ? 52 : 66, MT = 34, PH = narrow ? 250 : 310, pw = W - ML - MR;
    const x0 = OPEN_MIN, x1 = Math.max(last.m, OPEN_MIN + 5);
    const xs = (m) => ML + ((m - x0) / (x1 - x0)) * pw;

    // ONE axis: Put OI, Call OI and price are all % change from the previous trading day close (0% = previous close).
    const pc = (v, base) => (v != null && base > 0 ? (v / base - 1) * 100 : null);
    const futBase = prev.fut != null ? prev.fut : (rows.find((r) => r.fut != null) || {}).fut; // first futures observation only if no previous close was sent
    const callBase = prev.call > 0 ? prev.call : first.call, putBase = prev.put > 0 ? prev.put : first.put; // first observation only when no previous-day OI exists
    const pxBase = prev.price != null ? prev.price : (rows.find((r) => r.price != null) || {}).price;
    const allPct = [0, ...rows.flatMap((r) => [show.call && pc(r.call, callBase), show.put && pc(r.put, putBase), show.px && pc(r.price, pxBase), show.fut && pc(r.fut, futBase)].filter((v) => v !== false && v != null))];
    const oi = niceAxis(Math.min(...allPct), Math.max(...allPct));
    const y1 = (v) => MT + ((oi.hi - v) / (oi.hi - oi.lo)) * PH;
    // Spot and futures are drawn exactly where their values are (no display offset): they come from separate instruments.
    const yOf = (v) => (v == null ? null : y1(v));
    const yC = (r) => yOf(pc(r.call, callBase)), yU = (r) => yOf(pc(r.put, putBase)), yX = (r) => yOf(pc(r.price, pxBase)), yF = (r) => yOf(pc(r.fut, futBase));
    const gridK = [0, 1, 2, 3, 4, 5];
    const sp = (v) => fmtP(v);
    const axP = (v) => (Math.abs(v) < 1e-9 ? "0%" : `${v > 0 ? "+" : ""}${Number(v.toFixed(2))}%`);
    const step = series.bucket || BUCKET_MIN;
    // Straight segments between real snapshots only; no curve smoothing (it draws values that never existed), gaps stay gaps.
    const callPath = gapPath(rows, xs, yC, step), putPath = gapPath(rows, xs, yU, step);
    const futPath = gapPath(rows, xs, yF, step);
    const pricePath = gapPath(rows, xs, yX, step);
    const span = x1 - x0, xstep = span >= 240 ? 60 : span >= 120 ? 30 : span >= 40 ? 15 : 5;
    const xt = [];
    for (let m = x0; m <= x1; m += xstep) xt.push(m);

    const yB = MT + PH, barY = yB + 54, barH = 22, H = barY + barH + 32;

    // consecutive intervals with the same phase form one block
    // (a missing snapshot breaks the bar and is not counted in any phase)
    const runs = [];
    let brk = true;
    rows.slice(1).forEach((r) => {
      if (r.gap) { brk = true; return; }
      const l = runs[runs.length - 1];
      if (!brk && l && l.phase === r.phase) { l.m1 = r.m; l.i1 = r.i; } else runs.push({ phase: r.phase, m0: r.prevM, m1: r.m, i0: r.i, i1: r.i });
      brk = false;
    });
    const mins = Object.fromEntries(Object.keys(PHASES).map((k) => [k, 0]));
    rows.slice(1).forEach((r) => { if (!r.gap) mins[r.phase] += r.m - r.prevM; });
    // Day phase: the same rule applied to previous close -> latest snapshot, so it agrees with the % cards.
    const pxOf = (o) => (o.fut != null ? o.fut : o.price);
    const day = prev.call > 0 && prev.put > 0 && pxOf(prev) != null && pxOf(last) != null
      ? classifyInterval({ price: pxOf(prev), call: prev.call, put: prev.put }, { price: pxOf(last), call: last.call, put: last.put }, series.dayPhaseConfig || DAY_PHASE_DEFAULTS)
      : null;
    const dayPh = day ? PHASES[day.phase] : null;
    const totalMin = Object.values(mins).reduce((a, b) => a + b, 0) || 1;
    const curRun = runs[runs.length - 1];
    const cur = curRun ? PHASES[curRun.phase] : null;

    const at = (e, interval) => {
      const box = e.currentTarget.ownerSVGElement.getBoundingClientRect();
      const m = x0 + ((e.clientX - box.left - ML) / pw) * (x1 - x0);
      let i = 0;
      if (interval) { i = rows.findIndex((r, k) => k >= 1 && r.m >= m); i = Math.max(1, i < 0 ? rows.length - 1 : i); }
      else for (let k = 1; k < rows.length; k++) if (Math.abs(rows[k].m - m) < Math.abs(rows[i].m - m)) i = k;
      setHov({ i, x: e.clientX - box.left, y: e.clientY - box.top, w: box.width });
    };
    const hr = hov && rows[Math.min(hov.i, rows.length - 1)];
    const toggle = (k) => setShow((s) => {
      const keys = hasFut ? ["put", "call", "px", "fut"] : ["put", "call", "px"], on = keys.filter((x) => s[x]);
      if (on.length === keys.length) return { ...s, put: k === "put", call: k === "call", px: k === "px", fut: k === "fut" }; // all on: show only the tapped line
      if (s[k]) return on.length === 1 ? { ...s, put: true, call: true, px: true, fut: true } : { ...s, [k]: false };  // tapped again: hide it (or back to all if it was the last)
      return { ...s, [k]: true };                                                                         // add another line
    });
    const kpi = (label, k, tint, val, badge, sub) => (
      <div className="s4-kpi" style={{ "--k": k, "--t": tint, "--e": `${k}55` }}>
        <div className="s4-kh"><span className="s4-kl"><i />{label}</span>{badge}</div>
        <div className="s4-kv num">{val}</div>
        <div className="s4-ks num">{sub}</div>
      </div>
    );
    // change badge takes the tile's own colour (Put OI green, Call OI red, stock price blue, futures violet); the arrow shows up or down
    const chg = (d, base) => (base > 0 ? <span className="s4-kb">{arrow(d)} {pctTxt(d, base)}</span> : null);
    const phCol = dayPh ? dayPh.color : cur ? cur.color : "#A9B3C5";

    body = (
      <>
        <div className="s4-tools" role="group" aria-label="Show or hide series">
          {[["put", "Put OI", COLORS.green, ""], ["call", "Call OI", COLORS.red, ""], ["px", pxName, "#2563EB", "dash"], ...(hasFut ? [["fut", `Futures Price${series.futLabel ? ` (${series.futLabel})` : ""}`, "#7C3AED", "dash"]] : [])].map(([k, l, c, cls]) => (
            <button key={k} aria-pressed={show[k]} onClick={() => toggle(k)} style={{ "--c": c }} title="Tap to show only this line"><i className={cls} style={{ background: cls ? undefined : c, borderColor: c }} />{l}</button>
          ))}
        </div>

        <div className="s4-chart s3-gw" onMouseLeave={() => setHov(null)}>
          <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img"
            aria-label={`${pxName} with total PUT and CALL OI through the day, and the OI phase of each interval`}>
            <defs><clipPath id="s4-clip"><rect x={ML} y={barY} width={pw} height={barH} rx="6" /></clipPath></defs>
            {gridK.map((k) => {
              const v = oi.lo + k * oi.step;
              return (
                <g key={k}>
                  <line x1={ML} x2={ML + pw} y1={y1(v)} y2={y1(v)} stroke="#EDF0F5" />
                  <text x={ML - 10} y={y1(v) + 4} textAnchor="end" fontSize="11.5" fill={COLORS.mute}>{axP(v)}</text>
                </g>
              );
            })}
            {xt.map((m) => (
              <g key={m}>
                <line x1={xs(m)} x2={xs(m)} y1={yB} y2={yB + 5} stroke="#C9CFDB" />
                <text x={xs(m)} y={yB + 22} textAnchor={m === x0 ? "start" : "middle"} fontSize="11.5" fill={COLORS.mute}>{hhmm(m)}</text>
              </g>
            ))}

            {show.px && (
              <g>
                <path d={pricePath} fill="none" stroke="#2563EB" strokeWidth="1.9" strokeDasharray="7 5" strokeLinejoin="round" strokeLinecap="butt" />
              </g>
            )}
            {show.fut && hasFut && (
              <g>
                <path d={futPath} fill="none" stroke="#7C3AED" strokeWidth="1.9" strokeDasharray="10 4 2 4" strokeLinejoin="round" strokeLinecap="butt" />
              </g>
            )}
            {show.call && <><path d={callPath} fill="none" stroke="#fff" strokeWidth="5" strokeLinejoin="round" strokeOpacity="0.9" /><path d={callPath} fill="none" stroke={COLORS.red} strokeWidth="2.4" strokeLinejoin="round" /></>}
            {show.put && <><path d={putPath} fill="none" stroke="#fff" strokeWidth="5" strokeLinejoin="round" strokeOpacity="0.9" /><path d={putPath} fill="none" stroke={COLORS.green} strokeWidth="2.4" strokeLinejoin="round" /></>}

            {show.call && <circle cx={xs(last.m)} cy={yC(last)} r="4.5" fill={COLORS.red} stroke="#fff" strokeWidth="1.5" />}
            {show.put && <circle cx={xs(last.m)} cy={yU(last)} r="4.5" fill={COLORS.green} stroke="#fff" strokeWidth="1.5" />}
            {show.px && last.price != null && <circle cx={xs(last.m)} cy={yX(last)} r="4" fill="#2563EB" stroke="#fff" strokeWidth="1.5" />}
            {show.fut && last.fut != null && <circle cx={xs(last.m)} cy={yF(last)} r="4" fill="#7C3AED" stroke="#fff" strokeWidth="1.5" />}
            {live && show.put && <circle cx={xs(last.m)} cy={yU(last)} r="9" fill="none" stroke={COLORS.green} strokeOpacity="0.4" className="s4-ping" />}
            {(() => {
              const t = [
                { k: "put", v: pc(last.put, putBase), y: yU(last), c: COLORS.green },
                { k: "call", v: pc(last.call, callBase), y: yC(last), c: COLORS.red },
                ...(last.price != null ? [{ k: "px", v: pc(last.price, pxBase), y: yX(last), c: "#2563EB" }] : []),
                ...(last.fut != null ? [{ k: "fut", v: pc(last.fut, futBase), y: yF(last), c: "#7C3AED" }] : []),
              ].filter((q) => show[q.k]).sort((a, b) => a.y - b.y);
              for (let i = 1; i < t.length; i++) if (t[i].y - t[i - 1].y < 20) t[i].y = t[i - 1].y + 20;
              return t.map((q) => (
                <g key={q.k} pointerEvents="none">
                  <rect x={ML + pw + 6} y={q.y - 9} width={MR - 8} height="18" rx="9" fill={q.c} />
                  <text x={ML + pw + 6 + (MR - 8) / 2} y={q.y + 4} textAnchor="middle" fontSize={narrow ? 10 : 11} fontWeight="700" fill="#fff">{sp(q.v)}</text>
                </g>
              ));
            })()}
            {hov && (
              <g pointerEvents="none">
                <line x1={xs(hr.m)} x2={xs(hr.m)} y1={MT} y2={barY + barH} stroke={COLORS.ink} strokeOpacity="0.4" strokeDasharray="3 3" />
                {show.call && <circle cx={xs(hr.m)} cy={yC(hr)} r="5" fill="#fff" stroke={COLORS.red} strokeWidth="2.4" />}
                {show.put && <circle cx={xs(hr.m)} cy={yU(hr)} r="5" fill="#fff" stroke={COLORS.green} strokeWidth="2.4" />}
                {show.px && hr.price != null && <circle cx={xs(hr.m)} cy={yX(hr)} r="4.5" fill="#fff" stroke="#2563EB" strokeWidth="2.2" />}
                {show.fut && hr.fut != null && <circle cx={xs(hr.m)} cy={yF(hr)} r="4.5" fill="#fff" stroke="#7C3AED" strokeWidth="2.2" />}
                <rect x={Math.min(Math.max(xs(hr.m) - 25, ML), ML + pw - 50)} y={yB + 6} width="50" height="20" rx="10" fill={COLORS.ink} />
                <text x={Math.min(Math.max(xs(hr.m), ML + 25), ML + pw - 25)} y={yB + 20} textAnchor="middle" fontSize="11.5" fontWeight="700" fill="#fff">{hhmm(hr.m)}</text>
              </g>
            )}
            <rect x={ML} y={MT} width={pw} height={PH} fill="transparent" onMouseMove={(e) => at(e, false)} onMouseEnter={(e) => at(e, false)} />
            <rect x={ML} y={barY} width={pw} height={barH} rx="6" fill="#EEF1F6" />
            <g clipPath="url(#s4-clip)">
              {runs.map((r) => (
                <rect key={r.m0} x={xs(r.m0) + 0.75} y={barY} width={Math.max(xs(r.m1) - xs(r.m0) - 1.5, 1)} height={barH} rx="3" fill={PHASES[r.phase].color}
                  opacity={hov && !(hov.i >= r.i0 && hov.i <= r.i1) ? 0.45 : 1} style={{ transition: "opacity .12s" }} />
              ))}
            </g>
            <rect x={ML} y={barY - 4} width={pw} height={barH + 8} fill="transparent" onMouseMove={(e) => at(e, true)} onMouseEnter={(e) => at(e, true)} />
            <text x={ML} y={barY + barH + 20} fontSize="11" fontWeight="600" fill={COLORS.mute}>{hhmm(OPEN_MIN)}</text>
            <text x={ML + pw} y={barY + barH + 20} textAnchor="end" fontSize="11" fontWeight="600" fill={live ? COLORS.ink : COLORS.mute}>{live ? `LATEST ${hhmm(last.m)}` : `CLOSE ${hhmm(last.m)}`}</text>
          </svg>

          {hov && (
            <div className="s3-tip s4-tip num" style={{ left: hov.x, top: Math.max(8, Math.min(hov.y, PH - 190)), transform: `translate(${hov.x > hov.w * 0.55 ? "calc(-100% - 16px)" : "16px"}, 0)` }}>
              <div className="s4-th"><b>{hr.prevM == null ? `${hhmm(hr.m)} \u00B7 first observation` : `${hhmm(hr.prevM)} \u2013 ${hhmm(hr.m)}`}</b></div>
              <span className="s4-ph1" style={{ background: PHASES[hr.phase].color }}>{PHASES[hr.phase].label}</span>
              {show.px && hr.price != null && (<div className="s4-g" style={{ "--k": "#2563EB" }}><span>{hasFut ? "Stock price" : "Price"}</span><b>{"\u20B9"}{fmtPx(hr.price)}</b><em className={hr.dPrice == null ? "na" : undefined}>{hr.dPrice == null ? "n/a" : `${sgn(hr.dPrice)}${fmtPx(hr.dPrice)}`}</em></div>)}
              {show.fut && hr.fut != null && (<div className="s4-g" style={{ "--k": "#7C3AED" }}><span>Futures price</span><b>{"\u20B9"}{fmtPx(hr.fut)}</b><em className={hr.dFut == null ? "na" : undefined}>{hr.dFut == null ? "n/a" : `${hr.dFut > 0 ? "+" : ""}${fmtPx(hr.dFut)}`}</em></div>)}
              {show.call && (<div className="s4-g" style={{ "--k": COLORS.red }}><span>Total Call OI</span><b>{fmtOI(hr.call)}</b><em className={hr.dCall == null ? "na" : undefined}>{hr.dCall == null ? "n/a" : fmtOI(hr.dCall, { sign: true })}</em></div>)}
              {show.put && (<div className="s4-g" style={{ "--k": COLORS.green }}><span>Total Put OI</span><b>{fmtOI(hr.put)}</b><em className={hr.dPut == null ? "na" : undefined}>{hr.dPut == null ? "n/a" : fmtOI(hr.dPut, { sign: true })}</em></div>)}
              <div className="s4-why">{hr.prevM == null ? "Needs a previous observation" : hr.gap ? "Missing snapshot(s) before this point: no phase" : `Futures ${arrow(hr.sP)}  Call OI ${arrow(hr.sC)}  Put OI ${arrow(hr.sU)}`}</div>
            </div>
          )}
        </div>

        <p className="s4-rule">
          Phase of each {step}-min interval, from the change in futures price and in each side's OI:
          Call build-up = price {"\u2191"} & Call OI {"\u2191"}; Call unwinding = price {"\u2193"} & Call OI {"\u2193"};
          Put build-up = price {"\u2193"} & Put OI {"\u2191"}; Put unwinding = price {"\u2191"} & Put OI {"\u2193"}.
          Moves under {series.phaseConfig.pricePct}% (price) or {series.phaseConfig.oiPct}% (OI), or two conflicting phases of similar size, are Neutral.
          Day phase applies the same rule from the previous close to {hhmm(last.m)}.
        </p>
        <div className="s4-ph">
          {Object.entries(PHASES).map(([k, v]) => (
            <span key={k}><i style={{ background: v.color }} />{v.label}<em className="num">{mins[k]} min · {Math.round((mins[k] / totalMin) * 100)}%</em></span>
          ))}
        </div>

        <div className={`s4-kpis${hasFut ? " five" : ""}`}>
          {kpi("PUT OI (SHARES)", COLORS.green, "#F3FCF8", <span title={fullOI(last.put)}>{fmtOI(last.put)}</span>, chg(last.put - prev.put, prev.put), prev.put > 0 ? <>vs prev close <b>{fmtOI(last.put - prev.put, { sign: true })}</b></> : <>prev close n/a</>)}
          {kpi("CALL OI (SHARES)", COLORS.red, "#FFF5F7", <span title={fullOI(last.call)}>{fmtOI(last.call)}</span>, chg(last.call - prev.call, prev.call), prev.call > 0 ? <>vs prev close <b>{fmtOI(last.call - prev.call, { sign: true })}</b></> : <>prev close n/a</>)}
          {kpi("STOCK PRICE (SPOT)", "#2563EB", "#F3F7FF", last.price != null ? `\u20B9${fmtPx(last.price)}` : "n/a", last.price != null && prev.price != null ? chg(last.price - prev.price, prev.price) : null,
            last.price != null && prev.price != null ? <>prev day close <b>{"\u20B9"}{fmtPx(prev.price)}</b> ({sgn(last.price - prev.price)}{fmtPx(last.price - prev.price)})</> : last.price != null ? <>prev day close n/a</> : <>spot unavailable</>)}
          {hasFut && last.fut != null && kpi(`FUTURES PRICE${series.futLabel ? ` \u00B7 ${series.futLabel.toUpperCase()}` : ""}`, "#7C3AED", "#F7F3FF", `\u20B9${fmtPx(last.fut)}`, prev.fut != null ? chg(last.fut - prev.fut, prev.fut) : null,
            prev.fut != null ? <>prev day close <b>{"\u20B9"}{fmtPx(prev.fut)}</b> ({sgn(last.fut - prev.fut)}{fmtPx(last.fut - prev.fut)})</> : <>since {hhmm(first.m)}</>)}
          {kpi("DAY PHASE \u00B7 VS PREV CLOSE", phCol, `${phCol}14`, <span className="s4-kpill" style={{ background: phCol }}>{dayPh ? dayPh.label : "N/A"}</span>,
            null, cur && curRun ? <>last interval <b style={{ color: cur.color }}>{cur.label.toLowerCase()}</b> since <b>{hhmm(curRun.m0)}</b></> : "Needs a previous observation")}
        </div>
      </>
    );
  }
  return <div ref={ref}>{body}</div>;
}

function StockLogo({ symbol, size = 24 }) {
  const [bad, setBad] = useState(false);
  useEffect(() => { setBad(false); }, [symbol]);
  const url = stockLogo(symbol);
  if (url && !bad) return <img className="s3-logo" src={url} alt="" width={size} height={size} loading="lazy" onError={() => setBad(true)} />;
  const h = hashStr(symbol) % 360; // same colour for the same symbol every time
  return <span className="s3-logo fb" aria-hidden="true" style={{ width: size, height: size, background: `hsl(${h} 70% 94%)`, color: `hsl(${h} 55% 30%)`, fontSize: Math.round(size * 0.4) }}>{symbol.slice(0, 2)}</span>;
}

export default function StockOI() {
  const [text, setText] = useState("RELIANCE");
  const [open, setOpen] = useState(false);
  const [hi, setHi] = useState(0);
  const [stocks, setStocks] = useState(FNO_STOCKS);
  useEffect(() => {
    let alive = true;
    apiClient.get("/api/fno-stocks")
      .then((r) => { if (alive && r.data?.stocks?.length) setStocks(r.data.stocks); })
      .catch(() => {}); // the short list stays
    return () => { alive = false; };
  }, []);
  const [req, setReq] = useState(DEMO_AUTO_ANALYSE ? { symbol: "RELIANCE", n: 1 } : null); // { symbol, n }, set by ANALYSE
  const [data, setData] = useState(null);
  const [status, setStatus] = useState("idle"); // idle | loading | ok | retry | na
  const [sel, setSel] = useState(getInitialMarketRange);        // what the timeline shows
  const [applied, setApplied] = useState(getInitialMarketRange); // what the data uses (debounced while dragging)
  const [busy, setBusy] = useState(false);
  const firstLoadRef = useRef(null); // symbol whose cards have already been requested once
  const [date, setDate] = useState(latestTradingDate);
  const live = date === istISO(); // only today's data changes and is polled
  const symRef = useRef(null);
  const [exp, setExp] = useState(null); // { symbol, list, chosen } for the analysed stock, from /api/expiries

  // Full Day and the quick ranges resolve against the newest stored snapshot (dataEnd), so they move forward by
  // themselves; a custom range the user dragged stays where it was put.
  const pickDate = (v) => {
    if (!v || v > istISO()) return;
    setDate(v);
    const r = v === istISO() ? getInitialMarketRange() : FULL;
    setSel(r); setApplied(r);
  };
  useFollowSession(date, pickDate);
  const expReady = req && exp && exp.symbol === req.symbol ? exp : null;
  const expChosen = expReady ? (expReady.chosen.length ? expReady.chosen : null) : undefined; // undefined = not loaded yet, null = no filter
  const expKey = expChosen === undefined ? "x" : expChosen === null ? "all" : expChosen.join(",");
  const series = useStockSeries(req ? req.symbol : null, expChosen, date, live);
  // ONE "data as of" for the whole page: the newest snapshot in the series. Every request and every section
  // (cards, distribution, charts, phase bar, timeline) is cut at this bucket, so a metric never shows two values.
  const dataEnd = series.series && series.series.points.length ? series.series.points[series.series.points.length - 1].m : null;
  // Changes when the newest snapshot is rewritten in place (final OI after the close), so the cards follow the charts.
  const lastSnap = dataEnd != null ? series.series.points[series.series.points.length - 1] : null;
  const lastSig = lastSnap && lastSnap.m >= CLOSE_MIN ? `${lastSnap.call}|${lastSnap.put}` : "";
  // Showing an earlier session (no data yet today) is not live: its timeline is the full 09:15 - 15:30 day.
  const viewLive = live && !(series.series && series.series.tradeDate && series.series.tradeDate !== date);
  const range = resolveRange(applied, new Date(), viewLive, dataEnd);
  useEffect(() => {
    if (!req) return undefined;
    const ac = new AbortController();
    let alive = true;
    fetchExpiries(req.symbol, ac.signal)
      .then((list) => { if (alive) setExp({ symbol: req.symbol, list, chosen: list.map((x) => x.date) }); }) // all expiries included by default
      .catch((e) => { if (alive && e.name !== "AbortError") setExp({ symbol: req.symbol, list: [], chosen: [] }); }); // no list: OI is requested without a filter
    return () => { alive = false; ac.abort(); };
  }, [req ? req.symbol : null]);
  const toggleExp = (date) => setExp((e) => {
    if (!e) return e;
    const has = e.chosen.includes(date);
    if (has && e.chosen.length === 1) return e; // at least one expiry stays included
    return { ...e, chosen: e.list.map((x) => x.date).filter((d) => (d === date ? !has : e.chosen.includes(d))) };
  });
  const inputRef = useRef(null);

  useEffect(() => { const id = setTimeout(() => setApplied(sel), 300); return () => clearTimeout(id); }, [sel]);

  const q = text.trim().toUpperCase();
  const found = stocks.find((x) => x.symbol === q || x.name.toUpperCase() === q);
  const valid = !!found;
  const matches = useMemo(() => {
    if (!q) return stocks.slice(0, 12);
    const rank = (x) => {
      const nm = x.name.toUpperCase();
      return x.symbol.startsWith(q) ? 0 : nm.split(/[\s&-]+/).some((w) => w.startsWith(q)) ? 1 : x.symbol.includes(q) || nm.includes(q) ? 2 : 3;
    };
    return stocks.filter((x) => rank(x) < 3).sort((a, b) => rank(a) - rank(b)).slice(0, 12);
  }, [q, stocks]);

  const pick = (x) => { setText(x.symbol); setOpen(false); };
  const analyse = () => { if (found) { setOpen(false); setReq((r) => ({ symbol: found.symbol, n: (r?.n ?? 0) + 1 })); } };

  // Poll only the analysed stock, for the applied time range. A new stock, range or ANALYSE aborts and replaces the
  // previous request and timer. A range change keeps the current values on screen (dimmed) until the new ones arrive.
  useEffect(() => {
    if (!req) return undefined;
    if (symRef.current !== req.symbol) { symRef.current = req.symbol; setData(null); setStatus("loading"); }
    if (expChosen === undefined) { setBusy(false); return undefined; } // wait until the expiries are known
    const ac = new AbortController();
    let alive = true;
    const run = async () => {
      setBusy(true);
      try {
        const r = await fetchStockOI(req.symbol, ac.signal, range, expChosen, date);
        if (!alive) return;
        if (r?.emptyRange) { setData(null); setStatus("norange"); return; }
        setData(r);
        setStatus(r ? "ok" : "na");
      } catch (e) {
        if (alive && e.name !== "AbortError") setStatus("retry"); // keep the last values; the next cycle retries
      } finally {
        if (alive) setBusy(false);
      }
    };
    // No timer of its own: it re-runs when the series brings a new snapshot (range.to moves with dataEnd),
    // so the cards are always cut at the same bucket as the charts.
    //
    // Exception on the FIRST load of a stock: waiting for dataEnd meant the two
    // slow requests ran one after the other and the page showed nothing but
    // "Fetching OI data..." for as long as both took together. Fire the cards
    // request immediately instead, cut at the current clock bucket; the normal
    // dataEnd-driven run replaces it moments later and from then on the cards
    // stay cut at exactly the same bucket as the charts.
    if (dataEnd != null || !live || series.status === "na") {
      firstLoadRef.current = req.symbol;
      run();
    } else if (firstLoadRef.current !== req.symbol) {
      firstLoadRef.current = req.symbol;
      run();
    }
    return () => { alive = false; ac.abort(); };
  }, [req, range.from, range.to, expKey, date, live, dataEnd != null || series.status === "na", lastSig]);

  const onKey = (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setOpen(true); setHi((i) => Math.min(i + 1, matches.length - 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setHi((i) => Math.max(i - 1, 0)); }
    else if (e.key === "Escape") setOpen(false);
    else if (e.key === "Enter") {
      e.preventDefault();
      if (open && matches[hi] && matches[hi].symbol !== q) pick(matches[hi]);
      else analyse();
    }
  };

  // intraday move of the stock price against the previous day's close, from the same minute-by-minute series as the overview
  const sr = series.series, lastPt = sr && sr.points.length ? sr.points[sr.points.length - 1] : null;
  const dayChg = lastPt && lastPt.price != null && sr.prevClose.price > 0 ? (lastPt.price / sr.prevClose.price - 1) * 100 : null;
  const prevFb = series.series ? series.series.prevClose : null; // Step 4's previous-day close OI, already fetched; used if Step 3 sends no prevTotalOI
  const det = useMemo(() => (data ? {
    put: { ...sideDetail(data.put), prev: data.put.prevTotalOI ?? prevFb?.put ?? null },
    call: { ...sideDetail(data.call), prev: data.call.prevTotalOI ?? prevFb?.call ?? null },
  } : null), [data, prevFb]);

  // How often this stock is refreshed (backend: 1 min while it is open here, else the all-stocks sweep),
  // and a plain message when there is not enough data yet or the feed is behind.
  const um = data?.updateMode || series.series?.updateMode || null;
  const upd = um ? (um.focus ? `Updates every ${Math.max(1, Math.round((um.focusSeconds || 60) / 60))} min` : `Updates every ~${um.sweepMinutes || 15} min`) : null;
  const lagMin = viewLive && dataEnd != null ? Math.min(istMinutes(), CLOSE_MIN) - dataEnd : 0;
  const closed = viewLive && istMinutes() > CLOSE_MIN; // today's session is over: nothing is "live" any more
  const nPts = series.series ? series.series.points.length : 0;
  let notice = null;
  if (status === "ok" && data && viewLive) {
    if (Math.max(data.snapshots || 0, nPts) <= 1) {
      notice = `Only one OI snapshot is stored so far (${t12(dataEnd ?? OPEN_MIN)} IST). Change values and charts fill in from the next snapshot${um?.focus ? " (about 1 minute)" : ""}.`;
    } else if (lagMin > (um?.focus ? 5 : 2 * (um?.sweepMinutes || 15))) {
      notice = `Latest OI snapshot is from ${t12(dataEnd)} IST (${lagMin} min ago). The data feed is running behind (Angel API rate limit); this page updates by itself when new data arrives.`;
    }
  }

  return (
    <div className="s3">
      <style>{CSS}</style>

      <div className="s3-pick">
        <div className="s3-combo">
          <label className="s3-lbl" htmlFor="s3-stock">STOCK</label>
          {found ? <span className="s3-sl"><StockLogo symbol={found.symbol} size={22} /></span> : <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke={C.mute} strokeWidth="1.8" strokeLinecap="round" aria-hidden="true"><circle cx="7" cy="7" r="5" /><path d="M11 11l3.5 3.5" /></svg>}
          <input
            id="s3-stock" ref={inputRef} className="s3-in" value={text} autoComplete="off" spellCheck={false} placeholder="Search symbol or name"
            role="combobox" aria-expanded={open} aria-controls="s3-list" aria-autocomplete="list"
            aria-activedescendant={open && matches[hi] ? `s3-o-${matches[hi].symbol}` : undefined}
            onChange={(e) => { setText(e.target.value); setOpen(true); setHi(0); }}
            onFocus={() => setOpen(true)} onBlur={() => setOpen(false)} onKeyDown={onKey}
          />
          {open && (
            <ul className="s3-list" id="s3-list" role="listbox">
              {matches.length ? matches.map((x, i) => (
                <li key={x.symbol} id={`s3-o-${x.symbol}`} role="option" aria-selected={i === hi}
                  onMouseDown={(e) => { e.preventDefault(); pick(x); }} onMouseEnter={() => setHi(i)}>
                  <StockLogo symbol={x.symbol} size={22} /><span>{q && x.symbol.startsWith(q) ? <><b>{x.symbol.slice(0, q.length)}</b>{x.symbol.slice(q.length)}</> : x.symbol}</span>
                </li>
              )) : <li className="none">No supported F&amp;O stock matches</li>}
            </ul>
          )}
        </div>
        <button className="s3-btn" onClick={analyse} disabled={!valid}>ANALYSE</button>
        <label className="s3-date">DATE
          <input type="date" value={date} max={istISO()} onChange={(e) => pickDate(e.target.value)} />
        </label>
        {expReady && expReady.list.length > 0 && (
          <fieldset className="s3-exp">
            <legend>Expiries Included</legend>
            {expReady.list.map((e) => (
              <label key={e.date} className="s3-exp-i">
                <input type="checkbox" checked={expReady.chosen.includes(e.date)} onChange={() => toggleExp(e.date)} />
                <span className="bx" aria-hidden="true" />
                <span className="num">{e.label} ({e.days} {e.days === 1 ? "day" : "days"})</span>
              </label>
            ))}
          </fieldset>
        )}
      </div>

      {!req ? (
        <div className="s3-note">Select a stock and click ANALYSE.</div>
      ) : (
        <>
          <Timeline sel={sel} onChange={setSel} live={viewLive} dataEnd={dataEnd} />
          <div className="s3-head">
            <h1 className="s3-title s3-titlelogo"><StockLogo symbol={req.symbol} size={34} />{req.symbol}{dayChg != null && <i className="s3-chg num" style={{ color: dayChg > 0 ? COLORS.green : dayChg < 0 ? COLORS.red : COLORS.mute }}>({dayChg > 0 ? "+" : ""}{dayChg.toFixed(2)}%)</i>}</h1>
            <div className="s3-status">
              {status === "retry" ? <span className="s3-live err" role="status">Unable to fetch OI data. Retrying...</span>
                : status === "ok" && data && data.tradeDate && data.tradeDate !== date ? <span className="s3-live err num" role="status">No data for {date}. Showing {data.tradeDate}</span>
                : status === "ok" && data && !live ? <span className="s3-live num" role="status">Data for {date} · as of {clockIST(data.asOf)}</span>
                : status === "ok" && data && closed ? <span className="s3-live num" role="status">Market closed<span style={{ opacity: 0.5 }}>|</span>Data as of {clockIST(data.asOf)} IST</span>
                : status === "ok" && data ? <span className="s3-live num" role="status"><i />Live<span style={{ opacity: 0.5 }}>|</span>Data as of {clockIST(data.asOf)} IST{upd ? <><span style={{ opacity: 0.5 }}>|</span>{upd}</> : null}</span>
                : null}
              {status === "ok" && data && data.baselineSource === "first_snapshot" && (
                <span className="s3-live warn num" role="status" title="The previous day's closing OI for this expiry was not captured, so changes are measured from today's first snapshot.">Changes vs today&apos;s first snapshot (prev close n/a)</span>
              )}
            </div>
          </div>
          {notice && <div className="s3-banner" role="status">{notice}</div>}
          {status === "loading" || (status === "retry" && !data) ? (
            <div className="s3-card s3-note">{status === "loading" ? "Fetching OI data..." : "Unable to fetch OI data. Retrying..."}</div>
          ) : status === "norange" ? (
            <div className="s3-card s3-note">No OI snapshot is stored between {t12(range.from)} and {t12(range.to)} IST. Choose a wider time range.</div>
          ) : status === "na" ? (
            <div className="s3-card s3-note">OI data unavailable for this stock.</div>
          ) : data ? (
            <div className="s3-stack" style={{ opacity: busy ? 0.6 : 1, transition: "opacity .15s" }}>
              <section className="s3-sec">
                <h2 className="s3-sh">Net Position &amp; Distribution<span className="s3-unit">OI in shares · full chain · nearest expiry</span></h2>
                <div className="s3-trio">
                  <OICard side="put" d={wfDetail(det.put)} stock={req.symbol} />
                  {/* no snapshot stored for the picked date: backend fell back to an older session, so show 0 instead of that day's totals */}
                  {(() => { const stale = !!data.tradeDate && data.tradeDate !== date; return (
                    <Distribution put={stale ? 0 : det.put.total} call={stale ? 0 : det.call.total} putPrev={stale ? null : det.put.prev} callPrev={stale ? null : det.call.prev} pcr={stale ? null : data.pcr} stock={req.symbol} />); })()}
                  <OICard side="call" d={wfDetail(det.call)} stock={req.symbol} />
                </div>
              </section>
            </div>
          ) : null}
          {data && det && (
            <section className="s3-sec" style={{ marginTop: 20 }}>
              <h2 className="s3-sh">Intraday OI Movement</h2>
              <IntradayChange st={series} range={range} prev={{ put: det.put.prev, call: det.call.prev }} />
            </section>
          )}
          <section className="s3-sec" style={{ marginTop: 20 }}>
            <h2 className="s3-sh">Stock OI Overview</h2>
            <Overview key={req.symbol} st={series} />
          </section>
        </>
      )}
    </div>
  );
}
