"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useFollowSession } from "@/hooks/useFollowSession";
import { apiClient } from "@/lib/api";
import { latestTradingDate } from "@/lib/market";
import { MAX_JOIN_MIN, OiChangeCard, OiDistribution, OiMovement, SIDES, arrow, fmtOI, fmtPct, fullOI, gapPath, pcOf, useBox } from "./OiCards";
import { OiExpiryPicker, OiTimeline, expiryItem } from "./OiControls";
import { CLOSE_MIN, FINAL_BY_MIN, FULL, OPEN_MIN, hhmm, istISO, istMinutes, minuteOf, resolveRange, sessionEnd, t12, toMin } from "./oiSession";
import "./stockOi.css";

/* ==========================================================================
   TRADE PULSAR · STOCK OI PAGE · STOCK OI
   One stock at a time: search -> ANALYSE -> total CALL / PUT OI of the chosen expiries and time range.
     1. Stock search and expiries                2. Time range
     3. Net Position & Distribution              4. Intraday OI movement
     5. Stock OI Overview: Put OI, Call OI, spot and futures as % change from the previous close,
        the OI phase of every interval and the summary tiles
   Every figure comes from our own backend (/api/expiries, /api/stock-oi, /api/stock-series); all OI is in
   SHARES over the full chain. Only the analysed stock is refreshed.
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
const STOCK_LOGO_URL = "/logos/{symbol}.png"; // the same files as on every other page; without one a coloured badge is shown
const POLL_MS = 30_000;                // the stock open here is read every minute by the backend; check twice a minute
const POST_CLOSE_POLL_MS = 5 * 60_000; // after the close only the final OI is still to come (closing pass from 15:45)

/* ---------- DATA LAYER --------------------------------------------------- */

const params = (symbol, date, expiries, more) => ({ symbol, date, ...(expiries?.length ? { expiries: expiries.join(",") } : null), ...more });
const positive = (x) => (x != null && Number.isFinite(Number(x)) && Number(x) > 0 ? Number(x) : null); // missing stays null, never 0

// The stored expiries of that day. The day itself may have none yet (before its first snapshot):
// then the list is empty and the OI is requested without an expiry filter.
async function fetchExpiries(symbol, date, signal) {
  const { data } = await apiClient.get("/api/expiries", { params: { symbol, date }, signal });
  const own = !data?.tradeDate || data.tradeDate === date;
  return { tradeDate: data?.tradeDate ?? date, list: own ? (data?.expiries ?? []).filter((e) => e?.date).map((e) => expiryItem(e.date, date)) : [] };
}

// { totalOI, buildUp, unwinding, prevTotalOI } -> the figures of one side; null = unavailable
function sideOf(s) {
  const total = Number(s?.totalOI), buildup = Math.abs(Number(s?.buildUp)), unwinding = -Math.abs(Number(s?.unwinding));
  if (![total, buildup, unwinding].every(Number.isFinite)) return null;
  return { total, buildup, unwinding, net: buildup + unwinding, prev: positive(s?.prevTotalOI) };
}

// Build-up / unwinding = OI added / removed per strike inside [from, to]; totals = OI at the end of the range.
// null = nothing stored for this stock; { emptyRange } = the day has snapshots, just none for this range.
async function fetchStockOI(symbol, signal, { from, to }, expiries, date) {
  try {
    const { data: raw } = await apiClient.get("/api/stock-oi", { params: params(symbol, date, expiries, { from: hhmm(from), to: hhmm(to) }), signal });
    if (raw && !raw.asOf && Number(raw.snapshots) > 0) return { emptyRange: true };
    const call = sideOf(raw?.call), put = sideOf(raw?.put);
    if (!call || !put || !(call.total || put.total || call.prev || put.prev)) return null; // all zeros = no data, not zero OI
    return {
      call, put, tradeDate: raw.tradeDate ?? null, asOf: raw.asOf ?? null, pcr: raw.pcr ?? null,
      baselineSource: raw.baselineSource ?? null, snapshots: Number(raw.snapshots) || 0, updateMode: raw.updateMode ?? null,
    };
  } catch (e) {
    if (e.response?.status === 404) return null;
    throw e;
  }
}

// Thresholds of a phase (see PHASES): a move smaller than this % is noise. The backend sends the ones in use.
const PHASE_DEFAULTS = { pricePct: 0.03, oiPct: 0.1, dominance: 1.5 };    // one interval
const DAY_PHASE_DEFAULTS = { pricePct: 0.1, oiPct: 0.5, dominance: 1.2 }; // previous close -> now

// One point per stored snapshot; `since` (minute) asks only for newer ones. Readings are never invented.
async function fetchStockSeries(symbol, signal, since, expiries, date) {
  try {
    const { data: raw } = await apiClient.get("/api/stock-series", { params: params(symbol, date, expiries, since != null ? { since: hhmm(since) } : null), signal });
    if (!raw) return null;
    const pc = raw.prevClose || {}, fut = raw.futContract ? expiryItem(raw.futContract, date) : null;
    return {
      points: (raw.points ?? [])
        .map((p) => ({ m: toMin(String(p.t)), price: positive(p.price), fut: positive(p.futPrice), call: Number(p.callOI), put: Number(p.putOI) }))
        .filter((p) => [p.m, p.call, p.put].every(Number.isFinite)),
      prevClose: { call: positive(pc.callOI), put: positive(pc.putOI), price: positive(pc.price), fut: positive(pc.futPrice) },
      futLabel: fut ? fut.label.split(" ")[1] : null,
      phaseConfig: { ...PHASE_DEFAULTS, ...raw.phaseConfig },
      dayPhaseConfig: { ...DAY_PHASE_DEFAULTS, ...raw.dayPhaseConfig },
      bucket: Number(raw.bucketMinutes) > 0 ? Number(raw.bucketMinutes) : 1,
      tradeDate: raw.tradeDate ?? null, // differs from the requested date when the backend fell back to the last session
      baselineSource: raw.baselineSource ?? null, // "first_snapshot": the previous close is not known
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
    let alive = true, timer = null, again = null, series = null, known = 0; // known: server snapshots already accounted for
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
      } catch {
        if (!alive) return;
        setSt((s) => ({ ...s, status: "retry" }));
        if (!timer) again = setTimeout(run, 15_000); // a past day has no timer of its own
      }
    };
    run();
    // a past day never changes; after the close only the final OI is still to come, so check less often
    if (live) timer = setInterval(() => {
      if (!document.hidden && (istMinutes() < CLOSE_MIN || Date.now() - lastRun >= POST_CLOSE_POLL_MS)) run();
    }, POLL_MS);
    const vis = () => { if (!document.hidden && timer) run(); };
    document.addEventListener("visibilitychange", vis);
    return () => { alive = false; ac.abort(); stop(); clearTimeout(again); document.removeEventListener("visibilitychange", vis); };
  }, [symbol, expKey, date, live]);
  return st;
}

/* ---------- PHASE OF EACH INTERVAL ---------------------------------------- */
/* Uses the CHANGE in price and the CHANGE in each side's OI over the interval, never absolute OI.
   CALL BUILD-UP: price up + CALL OI up     CALL UNWINDING: price down + CALL OI down
   PUT BUILD-UP : price down + PUT OI up    PUT UNWINDING : price up + PUT OI down
   Anything inside the dead-zone, flat, conflicting, or without a previous observation is NEUTRAL. */
const PHASES = {
  CALL_BU: { label: "CALL BUILD-UP", color: "#E5405E" },
  CALL_UW: { label: "CALL UNWINDING", color: "#F5A623" },
  PUT_BU: { label: "PUT BUILD-UP", color: "#2E9E6B" },
  PUT_UW: { label: "PUT UNWINDING", color: "#2EA8E8" },
  NEUTRAL: { label: "NEUTRAL PHASE", color: "var(--so-neutral)" },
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
// Change and phase of every interval. The price that drives a phase is the futures price when both readings have one.
function deriveRows(points, cfg) {
  const diff = (a, b) => (a != null && b != null ? a - b : null);
  return points.map((p, i) => {
    const q = points[i - 1];
    // the first reading, or the first one after the feed stopped: nothing to compare with
    const gap = Boolean(q) && p.m - q.m > MAX_JOIN_MIN;
    if (!q || gap) return { ...p, i, prevM: q ? q.m : null, gap, dPrice: null, dFut: null, dCall: null, dPut: null, phase: "NEUTRAL", sP: 0, sC: 0, sU: 0 };
    const fut = p.fut != null && q.fut != null;
    return {
      ...p, i, prevM: q.m, gap: false,
      dPrice: diff(p.price, q.price), dFut: diff(p.fut, q.fut), dCall: p.call - q.call, dPut: p.put - q.put,
      ...classifyInterval(fut ? { ...q, price: q.fut } : q, fut ? { ...p, price: p.fut } : p, cfg),
    };
  });
}

/* ---------- STOCK OI OVERVIEW --------------------------------------------- */
const fmtPx = (v) => `\u20B9${v.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const signedPx = (v) => `${v > 0 ? "+" : v < 0 ? "-" : ""}${Math.abs(v).toFixed(2)}`;
const LINES = {
  put: { label: "Put OI", color: SIDES.put.line, chip: SIDES.put.chip },
  call: { label: "Call OI", color: SIDES.call.line, chip: SIDES.call.chip },
  price: { label: "Stock Price", color: "var(--so-spot)", chip: "#2563eb", dash: "7 5" },
  fut: { label: "Futures Price", color: "var(--so-fut)", chip: "#7c3aed", dash: "10 4 2 4" },
};

// Axis with exactly N equal intervals and a "nice" step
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

const seriesNote = (status) => (status === "na" ? "OI data unavailable for this stock." : status === "retry" ? "Unable to fetch OI data. Retrying..." : "Fetching OI data...");

function Overview({ st }) {
  const [ref, mw] = useBox();
  const [hov, setHov] = useState(null);
  const [show, setShow] = useState({ put: true, call: true, price: true, fut: true });
  const series = st.series;
  const rows = useMemo(() => (series ? deriveRows(series.points, series.phaseConfig) : []), [series]);
  if (!rows.length) return <div ref={ref} className="oic-note">{seriesNote(st.status)}</div>;

  const prev = series.prevClose, first = rows[0], last = rows[rows.length - 1];
  const keys = rows.some((r) => r.fut != null) ? ["put", "call", "price", "fut"] : ["put", "call", "price"];
  const labelOf = (k) => (k === "fut" && series.futLabel ? `Futures Price (${series.futLabel})` : LINES[k].label);
  const running = last.m < CLOSE_MIN;
  const oiBase = series.baselineSource === "first_snapshot" ? "the day's first reading" : "prev close";
  const W = mw || 900, narrow = W < 640;
  const left = narrow ? 52 : 64, right = narrow ? 66 : 78, top = 20, PH = narrow ? 250 : 310, pw = W - left - right;
  const x0 = OPEN_MIN, x1 = Math.max(last.m, OPEN_MIN + 5), xs = (m) => left + ((m - x0) / (x1 - x0)) * pw;

  // ONE axis: everything is % change from the previous close (0%). Without one, from the day's first reading.
  const base = Object.fromEntries(keys.map((k) => [k, prev[k] ?? rows.find((r) => r[k] != null)?.[k]]));
  const pct = (r, k) => (r[k] != null && base[k] > 0 ? (r[k] / base[k] - 1) * 100 : null);
  const shown = keys.filter((k) => show[k]);
  const all = [0, ...rows.flatMap((r) => shown.map((k) => pct(r, k)).filter((v) => v != null))];
  const ax = niceAxis(Math.min(...all), Math.max(...all));
  const y = (v) => top + ((ax.hi - v) / (ax.hi - ax.lo)) * PH;
  const yOf = (r, k) => { const v = pct(r, k); return v == null ? null : y(v); };
  const axis = (v) => (Math.abs(v) < 1e-9 ? "0%" : `${v > 0 ? "+" : ""}${Number(v.toFixed(2))}%`);

  const span = x1 - x0, xstep = (span >= 240 ? 60 : span >= 120 ? 30 : span >= 40 ? 15 : 5) * (narrow ? 2 : 1), xt = [];
  for (let m = x0; m <= x1; m += xstep) xt.push(m);
  const yB = top + PH, barY = yB + 40, barH = 22, H = barY + barH + 28;

  // Consecutive intervals with the same phase form one block; a feed gap breaks the bar and counts in no phase.
  const runs = [], mins = Object.fromEntries(Object.keys(PHASES).map((k) => [k, 0]));
  rows.slice(1).forEach((r) => {
    if (r.gap) return;
    mins[r.phase] += r.m - r.prevM;
    const l = runs[runs.length - 1];
    if (l && l.phase === r.phase && l.m1 === r.prevM) { l.m1 = r.m; l.i1 = r.i; } else runs.push({ phase: r.phase, m0: r.prevM, m1: r.m, i0: r.i, i1: r.i });
  });
  const totalMin = Object.values(mins).reduce((a, b) => a + b, 0) || 1;
  // Day phase: the same rule applied to previous close -> newest reading, so it agrees with the % tiles.
  const pxOf = (o) => (o.fut != null ? o.fut : o.price);
  const day = prev.call > 0 && prev.put > 0 && pxOf(prev) != null && pxOf(last) != null
    ? PHASES[classifyInterval({ price: pxOf(prev), call: prev.call, put: prev.put }, { price: pxOf(last), call: last.call, put: last.put }, series.dayPhaseConfig).phase]
    : null;
  const curRun = runs[runs.length - 1], cur = curRun && PHASES[curRun.phase];

  const at = (interval) => (e) => {
    const box = e.currentTarget.ownerSVGElement.getBoundingClientRect(), px = e.clientX - box.left;
    const m = x0 + ((px - left) / pw) * (x1 - x0);
    let i = 0;
    if (interval) { i = rows.findIndex((r, k) => k >= 1 && r.m >= m); i = Math.max(0, i < 0 ? rows.length - 1 : i); }
    else for (let k = 1; k < rows.length; k++) if (Math.abs(rows[k].m - m) < Math.abs(rows[i].m - m)) i = k;
    setHov({ i, x: px, y: e.clientY - box.top });
  };
  const hr = hov && rows[Math.min(hov.i, rows.length - 1)];
  const toggle = (k) => setShow((s) => {
    const on = keys.filter((x) => s[x]);
    if (on.length === keys.length) return Object.fromEntries(Object.keys(s).map((x) => [x, x === k])); // all on: show only the tapped line
    if (s[k]) return on.length === 1 ? { put: true, call: true, price: true, fut: true } : { ...s, [k]: false }; // tapped again: hide it (or back to all)
    return { ...s, [k]: true };
  });

  const chips = shown.filter((k) => last[k] != null).map((k) => ({ k, v: pct(last, k), y: yOf(last, k) })).filter((c) => c.v != null).sort((a, b) => a.y - b.y);
  for (let i = 1; i < chips.length; i++) chips[i].y = Math.max(chips[i].y, chips[i - 1].y + 21);
  const under = chips.length ? chips[chips.length - 1].y - (yB + 6) : 0; // pushed below the plot: move the stack up
  if (under > 0) chips.forEach((c) => { c.y -= under; });

  const tile = (label, k, color, value, badge, sub) => (
    <div className="s4-kpi" key={k} style={{ "--k": color, "--b": LINES[k]?.chip }}>
      <div className="s4-kl"><i />{label}</div>
      <div className="s4-kv num"><span>{value}</span>{badge}</div>
      <div className="s4-ks num">{sub}</div>
    </div>
  );
  const change = (k) => (last[k] != null && prev[k] > 0 ? <span className="s4-kb num">{arrow(last[k] - prev[k])} {fmtPct(((last[k] - prev[k]) / prev[k]) * 100, 2)}</span> : null);
  const oiTile = (k, label) => tile(label, k, LINES[k].color, <span title={fullOI(last[k])}>{fmtOI(last[k])}</span>, change(k),
    prev[k] > 0 ? <>vs {oiBase} <b>{fmtOI(last[k] - prev[k], { sign: true })}</b></> : "prev close n/a");
  const pxTile = (k, label) => tile(label, k, LINES[k].color, last[k] != null ? fmtPx(last[k]) : "n/a", change(k),
    last[k] == null ? "price unavailable" : prev[k] > 0 ? <>prev close <b>{fmtPx(prev[k])}</b> ({signedPx(last[k] - prev[k])})</> : "prev close n/a");

  return (
    <div ref={ref}>
      <div className="s4-tools" role="group" aria-label="Show or hide series">
        {keys.map((k) => (
          <button type="button" key={k} aria-pressed={show[k]} onClick={() => toggle(k)} style={{ "--c": LINES[k].color }} title="Tap to show only this line"><i className={LINES[k].dash ? "dash" : undefined} />{labelOf(k)}</button>
        ))}
      </div>

      <div className="s4-chart s3-gw" onMouseLeave={() => setHov(null)}>
        <svg width={W - 10} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Stock price, futures price and total PUT and CALL OI through the day, and the OI phase of each interval">
          <defs><clipPath id="s4-clip"><rect x={left} y={barY} width={pw} height={barH} rx="6" /></clipPath></defs>
          {[0, 1, 2, 3, 4, 5].map((k) => {
            const v = ax.lo + k * ax.step, zero = Math.abs(v) < 1e-9;
            return (
              <g key={k}>
                <line x1={left} x2={left + pw} y1={y(v)} y2={y(v)} stroke={zero ? "var(--so-zero)" : "var(--so-grid)"} />
                <text x={left - 10} y={y(v) + 4} textAnchor="end" fontSize="11.5" fontWeight={zero ? 700 : 500} fill={zero ? "var(--so-ink)" : "var(--so-mute)"}>{axis(v)}</text>
              </g>
            );
          })}
          {xt.map((m) => (
            <g key={m}>
              <line x1={xs(m)} x2={xs(m)} y1={yB} y2={yB + 5} stroke="var(--so-mute)" />
              <text x={xs(m)} y={yB + 22} textAnchor={m === x0 ? "start" : "middle"} fontSize="11.5" fill="var(--so-mute)">{hhmm(m)}</text>
            </g>
          ))}

          {["price", "fut", "call", "put"].filter((k) => shown.includes(k)).map((k) => {
            const d = gapPath(rows, xs, (r) => yOf(r, k)), L = LINES[k];
            return (
              <g key={k}>
                {!L.dash && <path d={d} fill="none" stroke="var(--so-raise)" strokeWidth="5" strokeLinejoin="round" />}
                <path d={d} fill="none" stroke={L.color} strokeWidth={L.dash ? 1.9 : 2.4} strokeDasharray={L.dash} strokeLinejoin="round" />
              </g>
            );
          })}
          {shown.map((k) => last[k] != null && <circle key={k} cx={xs(last.m)} cy={yOf(last, k)} r="4.5" fill={LINES[k].color} stroke="var(--so-raise)" strokeWidth="1.5" />)}
          {running && show.put && <circle cx={xs(last.m)} cy={yOf(last, "put")} r="9" fill="none" stroke={LINES.put.color} strokeOpacity="0.4" className="s4-ping" />}
          {chips.map((c) => (
            <g key={c.k} pointerEvents="none">
              <rect x={left + pw + 10} y={c.y - 9.5} width={right - 14} height="19" rx="9.5" fill={LINES[c.k].chip} />
              <text x={left + pw + 10 + (right - 14) / 2} y={c.y + 4} textAnchor="middle" fontSize={narrow ? 10 : 11} fontWeight="700" fill="#fff">{fmtPct(c.v, 2)}</text>
            </g>
          ))}
          <rect x={left} y={top} width={pw} height={PH} fill="transparent" onMouseMove={at(false)} onMouseEnter={at(false)} />

          <rect x={left} y={barY} width={pw} height={barH} rx="6" fill="var(--so-rail)" />
          <g clipPath="url(#s4-clip)">
            {runs.map((r) => (
              <rect key={r.m0} x={xs(r.m0)} y={barY} width={Math.max(xs(r.m1) - xs(r.m0), 1)} height={barH} fill={PHASES[r.phase].color}
                opacity={hov && !(hov.i >= r.i0 && hov.i <= r.i1) ? 0.45 : 1} style={{ transition: "opacity .12s" }} />
            ))}
          </g>
          <rect x={left} y={barY - 4} width={pw} height={barH + 8} fill="transparent" onMouseMove={at(true)} onMouseEnter={at(true)} />
          <text x={left} y={barY + barH + 18} fontSize="11" fontWeight="600" fill="var(--so-mute)">{hhmm(OPEN_MIN)}</text>
          <text x={left + pw} y={barY + barH + 18} textAnchor="end" fontSize="11" fontWeight="600" fill="var(--so-mute)">{running ? "LATEST" : "CLOSE"} {hhmm(last.m)}</text>

          {hr && (
            <g pointerEvents="none">
              <line x1={xs(hr.m)} x2={xs(hr.m)} y1={top} y2={barY + barH} stroke="var(--so-ink)" strokeOpacity="0.45" strokeDasharray="3 3" />
              {shown.map((k) => hr[k] != null && <circle key={k} cx={xs(hr.m)} cy={yOf(hr, k)} r="4.5" fill="var(--so-card)" stroke={LINES[k].color} strokeWidth="2.4" />)}
              <rect x={Math.min(Math.max(xs(hr.m) - 25, left), left + pw - 50)} y={yB + 8} width="50" height="20" rx="10" fill="var(--so-inv)" />
              <text x={Math.min(Math.max(xs(hr.m), left + 25), left + pw - 25)} y={yB + 22} textAnchor="middle" fontSize="11.5" fontWeight="700" fill="#fff">{hhmm(hr.m)}</text>
            </g>
          )}
        </svg>

        {hr && (
          <div className="oic-tooltip s4-tip num" style={{ left: hov.x, top: Math.max(8, Math.min(hov.y, PH - 170)), transform: `translateX(${hov.x > W * 0.55 ? "calc(-100% - 16px)" : "16px"})` }}>
            <b>{hr.prevM == null ? `${hhmm(hr.m)} \u00B7 first reading` : `${hhmm(hr.prevM)} \u2013 ${hhmm(hr.m)}`}</b><br />
            <span className="s4-ph1" style={{ background: hr.phase === "NEUTRAL" ? "var(--so-inv)" : PHASES[hr.phase].color }}>{PHASES[hr.phase].label}</span>
            {shown.filter((k) => hr[k] != null).map((k) => {
              const d = hr[{ put: "dPut", call: "dCall", price: "dPrice", fut: "dFut" }[k]], px = k === "price" || k === "fut";
              return (
                <div className="s4-g" key={k} style={{ "--k": LINES[k].color }}>
                  <span>{px ? labelOf(k) : `Total ${LINES[k].label}`}</span><b>{px ? fmtPx(hr[k]) : fmtOI(hr[k])}</b>
                  <em className={d == null ? "na" : undefined}>{d == null ? "n/a" : px ? signedPx(d) : fmtOI(d, { sign: true })}</em>
                </div>
              );
            })}
            <div className="s4-why">{hr.prevM == null ? "Needs a previous reading" : hr.gap ? "Missing readings before this point: no phase" : `Futures ${arrow(hr.sP)}  Call OI ${arrow(hr.sC)}  Put OI ${arrow(hr.sU)}`}</div>
          </div>
        )}
      </div>

      <p className="s4-rule">
        Phase of each {series.bucket}-min interval, from the change in futures price and in each side&apos;s OI:
        Call build-up = price {"\u2191"} &amp; Call OI {"\u2191"}; Call unwinding = price {"\u2193"} &amp; Call OI {"\u2193"};
        Put build-up = price {"\u2193"} &amp; Put OI {"\u2191"}; Put unwinding = price {"\u2191"} &amp; Put OI {"\u2193"}.
        Moves under {series.phaseConfig.pricePct}% (price) or {series.phaseConfig.oiPct}% (OI), or two conflicting phases of similar size, are Neutral.
        Day phase applies the same rule from the previous close to {hhmm(last.m)}.
      </p>
      <div className="s4-ph">
        {Object.entries(PHASES).map(([k, v]) => (
          <span key={k}><i style={{ background: v.color }} />{v.label}<em className="num">{mins[k]} min &middot; {Math.round((mins[k] / totalMin) * 100)}%</em></span>
        ))}
      </div>

      <div className="s4-kpis">
        {oiTile("put", "PUT OI (SHARES)")}
        {oiTile("call", "CALL OI (SHARES)")}
        {pxTile("price", "STOCK PRICE (SPOT)")}
        {keys.includes("fut") && pxTile("fut", `FUTURES PRICE${series.futLabel ? ` \u00B7 ${series.futLabel.toUpperCase()}` : ""}`)}
        {tile("DAY PHASE \u00B7 VS PREV CLOSE", "day", (day || cur || PHASES.NEUTRAL).color,
          <span className="s4-kpill" style={{ background: day && day !== PHASES.NEUTRAL ? day.color : "var(--so-inv)" }}>{day ? day.label : "N/A"}</span>, null,
          cur ? <>last interval <b>{cur.label.toLowerCase()}</b> since <b>{hhmm(curRun.m0)}</b></> : `first reading at ${hhmm(first.m)}`)}
      </div>
    </div>
  );
}

/* ---------- INTRADAY OI MOVEMENT ------------------------------------------ */
/* PUT and CALL OI change through the selected range, from the same readings as the overview (no extra request).
   The base is the previous-day close when the range starts at 09:15 (so the last point equals the Net on the
   cards), otherwise the last reading before the range. */
function Movement({ st, range, prev, name }) {
  const pts = st.series ? st.series.points : [];
  const inside = pts.filter((p) => p.m >= range.from && p.m <= range.to);
  const before = pts.filter((p) => p.m < range.from).pop();
  if (!pts.length) return <div className="oic-note">{seriesNote(st.status)}</div>;
  if (!inside.length || (inside.length < 2 && !before)) {
    return <div className="oic-note">{inside.length ? `One OI reading so far (${t12(inside[0].m)}). This chart needs at least two and draws itself as new ones arrive.` : `No new OI reading between ${t12(range.from)} and ${t12(range.to)}. Choose a wider time range.`}</div>;
  }
  const base = (k) => (range.from === OPEN_MIN && prev[k] > 0 ? prev[k] : (before ?? inside[0])[k]);
  const put = base("put"), call = base("call");
  return <OiMovement rows={inside.map((p) => ({ m: p.m, put: p.put - put, call: p.call - call }))} prev={prev} range={range} name={name} />;
}

/* ---------- PAGE SECTION -------------------------------------------------- */

const hashOf = (s) => [...s].reduce((h, c) => Math.imul(h ^ c.charCodeAt(0), 16777619) >>> 0, 2166136261);
function StockLogo({ symbol, size = 24 }) {
  const [bad, setBad] = useState(null); // the symbol whose file is missing
  if (bad !== symbol) {
    // eslint-disable-next-line @next/next/no-img-element -- small local file, no next/image loader needed
    return <img className="s3-logo" src={STOCK_LOGO_URL.replace("{symbol}", encodeURIComponent(symbol))} alt="" width={size} height={size} style={{ width: size, height: size }} loading="lazy" onError={() => setBad(symbol)} />;
  }
  const h = hashOf(symbol) % 360; // same colour for the same symbol every time
  return <span className="s3-logo" aria-hidden="true" style={{ width: size, height: size, background: `hsl(${h} 70% 94%)`, color: `hsl(${h} 55% 30%)`, fontSize: Math.round(size * 0.4) }}>{symbol.slice(0, 2)}</span>;
}

function StockSearch({ stocks, text, setText, found, onAnalyse }) {
  const [open, setOpen] = useState(false);
  const [hi, setHi] = useState(0);
  const q = text.trim().toUpperCase();
  const matches = useMemo(() => {
    if (!q) return stocks.slice(0, 12);
    const rank = (x) => {
      const nm = x.name.toUpperCase();
      return x.symbol.startsWith(q) ? 0 : nm.split(/[\s&-]+/).some((w) => w.startsWith(q)) ? 1 : x.symbol.includes(q) || nm.includes(q) ? 2 : 3;
    };
    return stocks.filter((x) => rank(x) < 3).sort((a, b) => rank(a) - rank(b)).slice(0, 12);
  }, [q, stocks]);
  const pick = (x) => { setText(x.symbol); setOpen(false); };
  const onKey = (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setOpen(true); setHi((i) => Math.min(i + 1, matches.length - 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setHi((i) => Math.max(i - 1, 0)); }
    else if (e.key === "Escape") setOpen(false);
    else if (e.key === "Enter") {
      e.preventDefault();
      if (open && matches[hi] && matches[hi].symbol !== q) pick(matches[hi]);
      else { setOpen(false); onAnalyse(); }
    }
  };
  return (
    <div className="s3-field s3-combo">
      <label className="oic-lbl" htmlFor="s3-stock">Stock</label>
      <span className="s3-sl">{found ? <StockLogo symbol={found.symbol} size={22} /> : <svg width="20" height="20" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" aria-hidden="true"><circle cx="7" cy="7" r="4.5" /><path d="M10.5 10.5l3 3" /></svg>}</span>
      <input
        id="s3-stock" className="s3-in" value={text} autoComplete="off" spellCheck={false} placeholder="Search symbol or name"
        role="combobox" aria-expanded={open} aria-controls="s3-list" aria-autocomplete="list"
        aria-activedescendant={open && matches[hi] ? `s3-o-${matches[hi].symbol}` : undefined}
        onChange={(e) => { setText(e.target.value); setOpen(true); setHi(0); }}
        onFocus={(e) => { e.target.select(); setOpen(true); }} onBlur={() => setOpen(false)} onKeyDown={onKey}
      />
      {open && (
        <ul className="s3-list" id="s3-list" role="listbox">
          {matches.length ? matches.map((x, i) => (
            <li key={x.symbol} id={`s3-o-${x.symbol}`} role="option" aria-selected={i === hi} title={x.name}
              onMouseDown={(e) => { e.preventDefault(); pick(x); }} onMouseEnter={() => setHi(i)}>
              <StockLogo symbol={x.symbol} size={22} /><span>{q && x.symbol.startsWith(q) ? <><b>{x.symbol.slice(0, q.length)}</b>{x.symbol.slice(q.length)}</> : x.symbol}</span>
            </li>
          )) : <li className="none">No supported F&amp;O stock matches</li>}
        </ul>
      )}
    </div>
  );
}

export default function StockOI() {
  const [text, setText] = useState("RELIANCE");
  const [stocks, setStocks] = useState(FNO_STOCKS);
  const [req, setReq] = useState({ symbol: "RELIANCE", n: 1 }); // the analysed stock; n counts ANALYSE clicks
  const [data, setData] = useState(null);
  const [status, setStatus] = useState("loading"); // loading | ok | retry | na | norange
  const [sel, setSel] = useState(FULL);         // what the timeline shows
  const [applied, setApplied] = useState(FULL); // what the data uses (a moment later, while dragging)
  const [busy, setBusy] = useState(false);
  const [date, setDate] = useState(latestTradingDate);
  const [exp, setExp] = useState(null); // { symbol, date, tradeDate, list, chosen } from /api/expiries
  const shownRef = useRef(null);    // the stock whose cards are on screen
  const firstLoadRef = useRef(null); // the stock whose cards have been requested once
  const live = date === istISO(); // only today's data changes and is polled

  useEffect(() => {
    let alive = true;
    apiClient.get("/api/fno-stocks")
      .then((r) => { if (alive && r.data?.stocks?.length) setStocks(r.data.stocks); })
      .catch(() => {}); // the short list stays
    return () => { alive = false; };
  }, []);

  // The day is never picked: only the last session is stored, and the page moves to a new one by itself
  const showDate = (v) => { setDate(v); setSel(FULL); setApplied(FULL); };
  useFollowSession(date, showDate);
  useEffect(() => { const id = setTimeout(() => setApplied(sel), 250); return () => clearTimeout(id); }, [sel]);

  const expReady = exp && exp.symbol === req.symbol && exp.date === date ? exp : null;
  const expChosen = expReady ? (expReady.chosen.length ? expReady.chosen : null) : undefined; // undefined = not known yet, null = no filter
  const expKey = expChosen === undefined ? "x" : expChosen === null ? "all" : expChosen.join(",");
  const series = useStockSeries(req.symbol, expChosen, date, live);
  const points = series.series?.points ?? [], lastPt = points[points.length - 1] ?? null;
  // ONE "data as of" for this section: the newest reading in the series. Cards, charts and timeline are all cut there.
  const dataEnd = lastPt ? lastPt.m : null;
  // Changes when the newest reading is rewritten in place (final OI after the close), so the cards follow the charts.
  const lastSig = lastPt && lastPt.m >= CLOSE_MIN ? `${lastPt.call}|${lastPt.put}` : "";
  const seriesDay = series.series?.tradeDate ?? null;
  // Showing an earlier session (no data yet today) is not live: its timeline is the full 09:15 - 15:30 day.
  const viewLive = live && !(seriesDay && seriesDay !== date);
  const range = resolveRange(applied, viewLive, dataEnd);

  // Opened before the day's first reading, the list was empty: ask again once the day has rows.
  const expLate = Boolean(expReady && expReady.tradeDate !== date && seriesDay === date);
  useEffect(() => {
    const ac = new AbortController();
    fetchExpiries(req.symbol, date, ac.signal)
      .then((r) => { if (!ac.signal.aborted) setExp({ symbol: req.symbol, date, ...r, chosen: r.list.map((x) => x.date) }); }) // all expiries included by default
      .catch(() => { if (!ac.signal.aborted) setExp({ symbol: req.symbol, date, tradeDate: date, list: [], chosen: [] }); }); // no list: no expiry filter
    return () => ac.abort();
  }, [req.symbol, date, expLate]);
  const toggleExp = (d) => setExp((e) => {
    if (e.chosen.includes(d) && e.chosen.length === 1) return e; // at least one expiry stays included
    return { ...e, chosen: e.list.map((x) => x.date).filter((x) => (x === d ? !e.chosen.includes(x) : e.chosen.includes(x))) };
  });

  const q = text.trim().toUpperCase();
  const found = stocks.find((x) => x.symbol === q || x.name.toUpperCase() === q);
  const analyse = () => { if (found) { setText(found.symbol); setReq((r) => ({ symbol: found.symbol, n: r.n + 1 })); } };

  /* The cards of the analysed stock for the applied range. It has no timer of its own: it runs again when the series
     brings a newer reading (range.to moves with it), so the cards are always cut at the same minute as the charts.
     Only the first load of a stock does not wait for the series, so the page fills sooner. */
  const seriesKnown = dataEnd != null || series.status === "na";
  useEffect(() => {
    if (shownRef.current !== req.symbol) { shownRef.current = req.symbol; setData(null); setStatus("loading"); }
    if (expKey === "x") return undefined; // wait until the expiries are known
    if (!seriesKnown && live && firstLoadRef.current === req.symbol) return undefined;
    firstLoadRef.current = req.symbol;
    const ac = new AbortController();
    setBusy(true);
    fetchStockOI(req.symbol, ac.signal, { from: range.from, to: range.to }, expKey === "all" ? null : expKey.split(","), date)
      .then((r) => {
        if (ac.signal.aborted) return;
        setData(r && !r.emptyRange ? r : null);
        setStatus(!r ? "na" : r.emptyRange ? "norange" : "ok");
      })
      .catch(() => { if (!ac.signal.aborted) setStatus("retry"); }) // the last values stay
      .finally(() => { if (!ac.signal.aborted) setBusy(false); });
    return () => ac.abort();
  }, [req, range.from, range.to, expKey, date, live, seriesKnown, lastSig]);
  // A failed request is repeated by itself.
  useEffect(() => {
    if (status !== "retry") return undefined;
    const id = setTimeout(() => setReq((r) => ({ ...r, n: r.n + 1 })), 15_000);
    return () => clearTimeout(id);
  }, [status, req]);

  // Day move of the stock price against the previous close, from the same readings as the overview
  const prev = series.series?.prevClose ?? null;
  const dayChg = lastPt?.price != null && prev.price > 0 ? (lastPt.price / prev.price - 1) * 100 : null;
  const det = useMemo(() => {
    if (!data) return null;
    // the previous-day OI also comes with the series; used when the cards' answer has none
    const one = (k) => { const s = data[k], base = s.prev ?? prev?.[k] ?? null; return { ...s, prev: base, pct: pcOf(s.net, base), dayPct: base > 0 ? pcOf(s.total - base, base) : null }; };
    return { put: one("put"), call: one("call") };
  }, [data, prev]);

  const um = data?.updateMode || series.series?.updateMode || null;
  const every = um ? (um.focus ? `Updates every ${Math.max(1, Math.round((um.focusSeconds || 60) / 60))} min` : `Updates every ~${um.sweepMinutes || 5} min`) : null;
  const lagMin = viewLive && dataEnd != null ? Math.min(istMinutes(), CLOSE_MIN) - dataEnd : 0;
  const closed = viewLive && istMinutes() > CLOSE_MIN; // today's session is over: nothing is "live" any more
  const otherDay = data?.tradeDate && data.tradeDate !== date ? data.tradeDate : null; // the backend fell back to its newest session
  let notice = null;
  if (status === "ok" && viewLive && dataEnd != null) {
    if (points.length <= 1) notice = `Only one OI reading is stored so far (${t12(dataEnd)} IST). Changes and charts fill in from the next one${um?.focus ? " (about 1 minute)" : ""}.`;
    else if (lagMin > (um?.focus ? 8 : 3 * (um?.sweepMinutes || 5))) notice = `The newest OI reading of ${req.symbol} is from ${t12(dataEnd)} IST (${lagMin} min ago). The data feed is running behind; this page updates by itself when new data arrives.`;
  }
  const past = range.to < sessionEnd(viewLive, dataEnd); // an earlier time was picked: not live, even on a trading day
  const asOf = data?.asOf ? `${t12(minuteOf(data.asOf))} IST` : "n/a";
  const statusLine = status === "retry" || (series.status === "retry" && series.series) ? <span className="s3-live err" role="status">Unable to fetch OI data. Retrying...</span>
    : status !== "ok" || !data ? null
    : otherDay ? <span className="s3-live warn num" role="status">No data stored for {date}. Showing {otherDay}</span>
    : <span className="s3-live num" role="status">{live && !closed && !past ? <><i />Live &middot; </> : closed ? "Market closed \u00b7 " : ""}Data as of {asOf}{!live ? ` \u00b7 ${date}` : !closed && !past && every ? ` \u00b7 ${every}` : ""}</span>;

  return (
    <section className="soi s3" aria-label="Stock OI">
      <div className="oic-head" style={{ marginBottom: 12 }}><h2 className="oic-title">Stock OI</h2></div>
      <div className="oic-card s3-pick">
        <StockSearch stocks={stocks} text={text} setText={setText} found={found} onAnalyse={analyse} />
        <button type="button" className="s3-btn" onClick={analyse} disabled={!found}>ANALYSE</button>
        <OiExpiryPicker list={expReady ? expReady.list : []} active={expReady ? expReady.chosen : []} onToggle={toggleExp} />
      </div>

      <OiTimeline sel={sel} onChange={setSel} live={viewLive} dataEnd={dataEnd} busy={busy && data != null} />

      <div className="s3-head">
        <h2 className="s3-title"><StockLogo symbol={req.symbol} size={34} />{req.symbol}{dayChg != null && <i className="s3-chg num" style={{ color: dayChg > 0 ? SIDES.put.text : dayChg < 0 ? SIDES.call.text : "var(--so-mute)" }}>{fmtPct(dayChg, 2)}</i>}</h2>
        <div className="s3-status">
          {statusLine}
          {status === "ok" && data?.baselineSource === "first_snapshot" && (
            <span className="s3-live warn" role="status" title="The previous day's closing OI for this expiry was not captured, so changes are measured from the day's first reading.">Changes vs the day&apos;s first reading (prev close n/a)</span>
          )}
        </div>
      </div>
      {notice && <div className="oic-banner" role="status">{notice}</div>}

      {det ? (
        <>
          <section className="oic-card s3-sec" style={{ opacity: busy ? 0.6 : 1, transition: "opacity .15s" }}>
            <h3 className="s3-sh">Net Position &amp; Distribution<span className="s3-unit">OI in shares &middot; full chain &middot; nearest expiry</span></h3>
            <div className="s3-trio">
              <OiChangeCard side="put" d={det.put} name={req.symbol} />
              <div className="s3-dist">
                <div className="s3-dh"><h3>Distribution</h3></div>
                <OiDistribution name={req.symbol} put={{ total: det.put.total, pct: det.put.dayPct }} call={{ total: det.call.total, pct: det.call.dayPct }} pcr={data.pcr} />
              </div>
              <OiChangeCard side="call" d={det.call} name={req.symbol} />
            </div>
          </section>
          <section className="oic-card s3-sec">
            <h3 className="s3-sh">Intraday OI Movement</h3>
            <Movement st={series} range={range} prev={{ put: det.put.prev, call: det.call.prev }} name={req.symbol} />
          </section>
        </>
      ) : (
        <div className="oic-card oic-note" style={{ marginBottom: 14 }}>
          {status === "loading" ? "Fetching OI data..."
            : status === "norange" ? `No OI reading is stored between ${t12(range.from)} and ${t12(range.to)} IST. Choose a wider time range.`
            : status === "na" ? "OI data unavailable for this stock."
            : "Unable to fetch OI data. Retrying..."}
        </div>
      )}
      <section className="oic-card s3-sec">
        <h3 className="s3-sh">Stock OI Overview<span className="s3-unit">% change from the previous close</span></h3>
        <Overview key={req.symbol} st={series} />
      </section>
    </section>
  );
}
