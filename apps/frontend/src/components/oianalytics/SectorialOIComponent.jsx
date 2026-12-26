"use client";
import { useFollowSession } from "@/hooks/useFollowSession";
import { SectorLogo } from "@/components/ui/SectorLogo";
import { apiClient } from "@/lib/api";
import { latestTradingDate } from "@/lib/market";
// React is imported by name so the file also works with the classic JSX runtime.
// eslint-disable-next-line no-unused-vars
import React, { useEffect, useMemo, useRef, useState } from "react";

/* ==========================================================================
   TRADE PULSAR  ·  STOCKS & SECTORIAL OI  ·  SECTORIAL OI
   One self-contained file. Default export: <SectorialOI />.

   USAGE
     <SectorialOI
       apiUrl="/api/sectorial-oi"                    // sector overview
       detailApiUrl="/api/sectorial-oi/detail"       // one sector, aggregated
       intradayApiUrl="/api/sectorial-oi/intraday"   // one sector, through the day
     />
   Leave a prop out and that part runs on the built-in TEST DATA (see DUMMY_SET below).

   EVERY REQUEST carries   from=HH:MM  to=HH:MM  date=YYYY-MM-DD  expiries=id,id
   (the expiries the user ticked; sum the OI over exactly those expiries).

   RESPONSES (all OI values in SHARES = the sum of the sector stocks' own OI, the same
   numbers the Stock OI page shows; only the sectors in the backend's STOCK_OI_SECTORS
   are returned; no stock-level rows ever reach this component)
     apiUrl        -> [ { sector, putPrev, putCur, callPrev, callCur }, ... ]
                      prev = previous-day total OI, cur = current total OI
     detailApiUrl  -> { sector, putPrev, putBuildup, putUnwinding,
                                 callPrev, callBuildup, callUnwinding }       (+ ?sector=IT)
     intradayApiUrl-> { sector, points: [ { t: "09:15", put, call }, ... ] }   (+ ?sector=IT)
                      put / call = net OI change in shares since the start of the range

   LAYERS, top to bottom
     1. CONFIG      sectors, expiries, market hours, chart sizes
     2. DATA LAYER  three fetch functions + the test-data generator
     3. CORE LOGIC  pure functions (% change, ranking, grouping); keep these unchanged
     4. UI          timeline, sector chart, sector panel (OI cards, distribution, intraday)
   ========================================================================== */

/* ---------- 1. CONFIG ---------------------------------------------------- */

// Test data only. The live sectors come with the API response.
export const SECTORS = [
  "IT", "INFRA", "POWER", "AUTO", "REALTY",
  "METAL", "FMCG", "TELECOM", "CHEMICAL", "ENERGY",
  "BANK", "CEMENT", "PHARMA", "CONSUMER", "TEXTILE",
];

// Default endpoints. null = use the built-in test data. The component props override these.
const API_URL = "/api/sectorial-oi";
const DETAIL_API_URL = "/api/sectorial-oi/detail";
const INTRADAY_API_URL = "/api/sectorial-oi/intraday";

// F&O expiries offered by the "Expiries Included" filter. Replace with the live list from your feed.
// Days to expiry are counted from the selected trading date.
export const EXPIRIES = [{ id: "2026-10-27" }, { id: "2026-11-23" }];
const ALL_EXP = EXPIRIES.map((e) => e.id);

const MARKET_OPEN = "09:15";
const MARKET_CLOSE = "15:30"; // exchange close: the timeline never goes past it
const BUCKET_MIN = 1;          // rows are stamped with the IST minute their quotes arrived (all-stocks sweep every ~15 min)
const MAX_JOIN_MIN = 35;       // a longer gap between two chart points means the feed stopped: break the line
const BAR_MAX_PX = 176; // pixel height of the largest bar on either side
const MIN_PLOT_PX = 30; // smallest plot area a side keeps, so the 0% line never sits on the labels
const LAB_PX = 52;      // room for the sector name + percentage pill at each bar tip
const GUTTER_PX = 54;   // left gutter for the % axis
const NAME_ROW_PX = 49; // row under the plot that holds every sector logo and name (same position for all)
const LOGO_PX = 22;     // the sector's logo, above its name

const toMin = (t) => {
  const [h, m] = t.split(":").map(Number);
  return h * 60 + m;
};
const toLabel = (t) => {
  const [h, m] = t.split(":").map(Number);
  const ap = h >= 12 ? "PM" : "AM";
  return `${String(h % 12 || 12).padStart(2, "0")}:${String(m).padStart(2, "0")} ${ap}`;
};
const minToTime = (t) =>
  `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`;
const OPEN_MIN = toMin(MARKET_OPEN);
const CLOSE_MIN = toMin(MARKET_CLOSE);
const FINAL_BY_MIN = 17 * 60; // the closing pass (from 15:45) has stored the final OI by then
// Hourly tick marks along the timeline (10:00 AM ... 03:00 PM)
const TICKS = [];
for (let t = 600; t < CLOSE_MIN; t += 60) TICKS.push(t);

/* ---------- 2. DATA LAYER ------------------------------------------------ */
/* Contract (Step 1): resolve to an array of raw OI totals (shares), one per sector:
   { sector, putPrev, putCur, callPrev, callCur }
   No percentages come from the source; they are calculated in section 3. */

// TEST DATA ONLY. Targets reproduce the spec's dummy table at the full range.
// "all15"  : 15 sectors that exercise EVERY case on purpose (see DUMMY_ALL15 below)
// "table"  : your 10-sector rank table (IT ... BANK)
// "screen" : your three screenshots (15 sectors)
// "spec"   : your original 10-sector table
const DUMMY_SET = "all15";
const DUMMY_SPEC = {
  IT: [32, -4], INFRA: [28, 3], POWER: [24, -6], AUTO: [20, -12],
  REALTY: [17, -15], METAL: [14, -18], FMCG: [9, -8],
  CHEMICAL: [8, -10], ENERGY: [6, -25], BANK: [4, -28],
};
//             [PUT %, CALL %]
const DUMMY_SCREEN = {
  IT: [30, -10], INFRA: [25, -5], POWER: [20, 0], AUTO: [15, 5], REALTY: [8, 12],
  METAL: [-6, 15], FMCG: [-8, -20], TELECOM: [0, 10], CHEMICAL: [10, 10], ENERGY: [12, -25],
  BANK: [-12, -4], CEMENT: [0, -15], PHARMA: [-15, 20], CONSUMER: [-9, 0], TEXTILE: [-4, 3],
};
const DUMMY_TABLE = {
  IT: [30, -10], INFRA: [25, -5], POWER: [20, 0], PHARMA: [-15, 20], METAL: [-6, 15],
  AUTO: [15, 5], TELECOM: [8, 12], FMCG: [-8, -20], REALTY: [0, -15], BANK: [-12, -4],
};
/* Every conditional case, on purpose.  [PUT %, CALL %]
   +/-  IT, INFRA          one column, PUT above and CALL below
   +/0  POWER              PUT bar only (CALL has no change, not drawn)
   -/+  PHARMA, METAL      one column, CALL above and PUT below
   +/+  AUTO               pair above, PUT taller      TELECOM  pair above, CALL taller
        CHEMICAL           pair above, equal heights   (PUT left, CALL right)
   0/+  TEXTILE            CALL bar only (ties CHEMICAL at 10%)
   -/-  FMCG               pair below, CALL deeper     BANK     pair below, PUT deeper
        ENERGY             pair below, equal depth
   0/-  REALTY             CALL unwinding bar only     -/0  CONSUMER  PUT unwinding bar only
   0/0  CEMENT             nothing to draw (appears in no view)
   Equal build-up ties: POWER = PHARMA (20%), METAL = AUTO (15%), CHEMICAL = TEXTILE (10%). */
const DUMMY_ALL15 = {
  IT: [30, -10], INFRA: [25, -5], POWER: [20, 0], PHARMA: [-15, 20], METAL: [-6, 15],
  AUTO: [15, 5], TELECOM: [8, 12], CHEMICAL: [10, 10], TEXTILE: [0, 10],
  FMCG: [-8, -20], BANK: [-12, -4], ENERGY: [-7, -7], REALTY: [0, -15], CONSUMER: [-9, 0],
  CEMENT: [0, 0],
};
const DUMMY_TARGETS = { spec: DUMMY_SPEC, screen: DUMMY_SCREEN, table: DUMMY_TABLE, all15: DUMMY_ALL15 }[DUMMY_SET];

/* TEST DATA ONLY. One deterministic full-day path per sector and side
   (INR change, 0 at 09:15, ending at the dummy target at 15:40). Step 1,
   Step 2 and Step 3 are all sliced from the same path, so they always agree. */
const GRID_MIN = 5;
const hashStr = (str) => [...str].reduce((h, c) => Math.imul(h ^ c.charCodeAt(0), 16777619) >>> 0, 2166136261);
function rng(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const pathCache = {};
function mockPath(sector, side, prev, targetPct) {
  const key = `${sector}:${side}`;
  if (pathCache[key]) return pathCache[key];
  const n = (toMin(MARKET_CLOSE) - toMin(MARKET_OPEN)) / GRID_MIN;
  const T = (prev * targetPct) / 100;
  if (targetPct === 0) return (pathCache[key] = Array.from({ length: n + 1 }, () => 0));
  const r = rng(hashStr(key));
  const noise = [0];
  let v = 0, drift = 0;
  for (let i = 1; i <= n; i++) { drift = drift * 0.85 + (r() - 0.5) * 0.9; v += drift; noise.push(v); }
  const nrm = Math.max(...noise.map(Math.abs)) || 1;
  const A = Math.max(Math.abs(T) * 0.5, prev * 0.012);
  return (pathCache[key] = noise.map((x, i) => {
    const u = i / n;
    return T * (0.15 * u + 0.85 * Math.pow(u, 1.2)) + A * ((x - u * noise[n]) / nrm);
  }));
}
const pathAt = (path, min) => {
  const i = (min - toMin(MARKET_OPEN)) / GRID_MIN;
  const lo = Math.floor(i), hi = Math.min(path.length - 1, Math.ceil(i));
  return path[lo] + (path[hi] - path[lo]) * (i - lo);
};
// TEST DATA ONLY. Share of each sector's OI held in each expiry (w) and how strongly that expiry
// moved (f). 0.6 x 1.2 + 0.4 x 0.7 = 1, so including every expiry reproduces the dummy table exactly.
const MOCK_EXP = { "2026-10-27": { w: 0.6, f: 1.2 }, "2026-11-23": { w: 0.4, f: 0.7 } };
const expMix = (ids) =>
  ids.reduce((a, id) => {
    const m = MOCK_EXP[id] || { w: 0, f: 0 };
    return { w: a.w + m.w, wf: a.wf + m.w * m.f };
  }, { w: 0, wf: 0 });

const sectorBase = (sector, ids = ALL_EXP) => {
  const i = Math.max(0, SECTORS.indexOf(sector));
  const [p, c] = DUMMY_TARGETS[sector] ?? [0, 0];
  const putPrev = 30_000_000 + i * 6_500_000; // shares, all expiries (test data)
  const callPrev = 50_000_000 + i * 4_800_000; // shares, all expiries (test data)
  const mix = expMix(ids);
  return {
    putPrev: Math.round(putPrev * mix.w),
    callPrev: Math.round(callPrev * mix.w),
    k: mix.wf, // how much of the full-day OI change belongs to the chosen expiries
    putPath: mockPath(sector, "put", putPrev, p),
    callPath: mockPath(sector, "call", callPrev, c),
  };
};

function mockRaw({ from, to, expiries }) {
  const f = toMin(from), t = toMin(to);
  return SECTORS.filter((s) => s in DUMMY_TARGETS).map((sector) => {
    const b = sectorBase(sector, expiries);
    return {
      sector,
      putPrev: b.putPrev,
      putCur: Math.round(b.putPrev + b.k * (pathAt(b.putPath, t) - pathAt(b.putPath, f))),
      callPrev: b.callPrev,
      callCur: Math.round(b.callPrev + b.k * (pathAt(b.callPath, t) - pathAt(b.callPath, f))),
    };
  });
}

async function fetchSectorOI({ from, to, date, expiries }, url = API_URL) {
  const targetUrl = url || API_URL;
  const res = await apiClient.get(`${targetUrl}?from=${from}&to=${to}&date=${date}&expiries=${(expiries || ALL_EXP).join(",")}`);
  return res.data;
}

/* Contract (Step 2): ONE sector, already aggregated by the backend across its
   constituent F&O stocks. No stock-level rows ever reach the frontend.
   {
     sector, putPrev, putBuildup, putUnwinding,
             callPrev, callBuildup, callUnwinding
   }   all values in shares; unwinding is sent negative (the UI enforces it anyway). */
async function fetchSectorDetail({ sector, from, to, date, expiries }, url = DETAIL_API_URL) {
  const targetUrl = url || DETAIL_API_URL;
  const q = `sector=${encodeURIComponent(sector)}&from=${from}&to=${to}&date=${date}&expiries=${(expiries || ALL_EXP).join(",")}`;
  const res = await apiClient.get(`${targetUrl}?${q}`);
  return res.data;
}

/* Contract (Step 3): intraday movement for ONE sector, aggregated by the backend.
   {
     sector,
     points: [ { t: "09:15", put: shares, call: shares }, ... ]   // time ascending
   }
   put / call = net OI change in shares from the start of the selected range up to t,
   so the first point is 0 and the last point equals the Step 2 net PUT / CALL OI.
   The UI converts to % using Step 2's aggregated previous-day OI. No stock rows. */
async function fetchSectorIntraday({ sector, from, to, date, expiries }, url = INTRADAY_API_URL) {
  const targetUrl = url || INTRADAY_API_URL;
  const q = `sector=${encodeURIComponent(sector)}&from=${from}&to=${to}&date=${date}&expiries=${(expiries || ALL_EXP).join(",")}`;
  const res = await apiClient.get(`${targetUrl}?${q}`);
  return res.data;
}

/* ---------- 3. CORE LOGIC (frozen) -------------------------------------- */

// (CURRENT - PREVIOUS_DAY) / PREVIOUS_DAY x 100. Null when no base exists.
const pctChange = (cur, prev) => (prev > 0 ? ((cur - prev) / prev) * 100 : null);

// PUT and CALL are calculated independently. Never mix them.
const status = (pct, side) => {
  if (pct == null || pct === 0) return "Flat";
  if (side === "PUT") return pct > 0 ? "Build-up" : "Unwinding";
  return pct > 0 ? "Build-up" : "Unwinding";
};

export function computeSectors(raw) {
  return raw.map((r) => {
    const putPct = pctChange(r.putCur, r.putPrev);
    const callPct = pctChange(r.callCur, r.callPrev);
    return {
      ...r,
      putPct,
      callPct,
      putStatus: status(putPct, "PUT"),
      callStatus: status(callPct, "CALL"),
    };
  });
}

// GREEN: PUT change > 0 only. Highest -> lowest. (0 and negatives excluded.)
export const buildGreen = (rows) =>
  rows
    .filter((r) => r.putPct != null && r.putPct > 0)
    .sort((a, b) => b.putPct - a.putPct);

// RED: CALL change < 0 only. Most negative -> least negative. (0 and positives excluded.)
export const buildRed = (rows) =>
  rows
    .filter((r) => r.callPct != null && r.callPct < 0)
    .sort((a, b) => a.callPct - b.callPct);

/* STEP 2 core: aggregated absolute OI first, percentage after.
   Never average stock percentages. net = build-up + unwinding (unwinding < 0).
   current = previous + net, so the % always equals the net movement shown. */
function sideDetail(prev, build, unwind) {
  const buildup = Math.abs(build);
  const unwinding = -Math.abs(unwind);
  const net = buildup + unwinding;
  const cur = prev + net;
  return { prev, cur, buildup, unwinding, net, pct: pctChange(cur, prev) };
}

export function computeSectorDetail(a) {
  return {
    sector: a.sector,
    put: sideDetail(a.putPrev, a.putBuildup, a.putUnwinding),
    call: sideDetail(a.callPrev, a.callBuildup, a.callUnwinding),
  };
}

// SECOND SCENARIO (mirror of the one above; same rules, independent of it):
// PUT unwinding: PUT change < 0 only. Most negative -> least negative. (0 and positives excluded.)
export const buildPutUnwind = (rows) =>
  rows
    .filter((r) => r.putPct != null && r.putPct < 0)
    .sort((a, b) => a.putPct - b.putPct);

// CALL build-up: CALL change > 0 only. Highest -> lowest. (0 and negatives excluded.)
export const buildCallBuild = (rows) =>
  rows
    .filter((r) => r.callPct != null && r.callPct > 0)
    .sort((a, b) => b.callPct - a.callPct);

// What goes above / below the 0% neckline in each view.
//  bull : PUT OI + above, CALL OI - below   (the original view)
//  bear : CALL OI + above, PUT OI - below
// Positive values always sit above the neckline, negative values below it.
export const VIEWS = {
  bull: { up: "put", down: "call" },
  bear: { up: "call", down: "put" },
};

// Bar order only. Rank itself is internal and never rendered.
// Every layout is ranked by build-up (strongest first, from the left).
//  order "ranked"     (By strength) : LONG / SHORT rank the top and bottom bars independently.
//  order "configured" (Fixed order) : LONG / SHORT put each sector's own bars in one column.
//  LONG + SHORT is always sector-aligned, so the two buttons look the same there.
// Every column is { up, down, note?, nameDown }; up / down are { row, kind } or null.
export function buildColumns(rows, order, view = "bull") {
  if (view === "mix") return buildMixed(rows, order, "both");
  // Fixed order: one SECTOR per column, each sector's own two signals together, ranked by build-up.
  if (order === "configured") return buildMixed(rows, "ranked", view === "bear" ? "short" : "long");
  // By strength: the top bars and the bottom bars are ranked INDEPENDENTLY, each from the
  // strongest to the weakest (+30, +25, +20 ... above; -20, -15, -10 ... below).
  const k = VIEWS[view];
  const upList = view === "bear" ? buildCallBuild([...rows]) : buildGreen([...rows]);
  const downList = view === "bear" ? buildPutUnwind([...rows]) : buildRed([...rows]);
  const col = (u, d) => ({ up: u ? { row: u, kind: k.up } : null, down: d ? { row: d, kind: k.down } : null, nameDown: true });
  const n = Math.max(MIN_SLOTS, upList.length, downList.length);
  return Array.from({ length: n }, (_, i) => col(upList[i], downList[i]));
}

const MIN_SLOTS = 10; // keeps the chart width steady when only a few sectors qualify

/* LONG + SHORT (combined only). Every sector is one GROUP; its PUT and CALL are joined.
   - one positive, one negative : ONE column, positive bar above the 0% line, negative bar just below
   - both positive              : two adjacent bars above, PUT on the LEFT, CALL on the RIGHT
   - both negative              : two adjacent bars below, PUT on the LEFT, CALL on the RIGHT
   - only one side has a change : one bar; the side with no change is not drawn
   Group order is decided by the sector's highest BUILD-UP % (highest positive change):
   sectors with a build-up come first, highest first; unwinding-only sectors follow, deepest first.
   Equal build-up %: a sector with fewer build-up sides first, then the smaller unwinding, then list order. */
export function buildMixed(rows, order, mode = "both") {
  const idx = (s) => rows.findIndex((r) => r.sector === s); // the server's sector order
  const groups = [];
  rows.forEach((r) => {
    const item = (kind) => ({ row: r, kind });
    const bars = [];
    const eligible = (kind, pct) => {
      if (pct == null || pct === 0) return false;
      if (mode === "long") return kind === "put" ? pct > 0 : pct < 0;
      if (mode === "short") return kind === "call" ? pct > 0 : pct < 0;
      return true;
    };
    if (eligible("put", r.putPct)) bars.push({ kind: "put", pct: r.putPct });
    if (eligible("call", r.callPct)) bars.push({ kind: "call", pct: r.callPct });
    if (!bars.length) return;
    const pos = bars.filter((b) => b.pct > 0);
    const neg = bars.filter((b) => b.pct < 0);
    const place = (b) => (b.pct > 0 ? { up: item(b.kind), down: null } : { up: null, down: item(b.kind) });
    let slots;
    if (pos.length && neg.length) slots = [{ up: item(pos[0].kind), down: item(neg[0].kind) }];
    else slots = bars.map(place); // bars are built PUT first, so PUT is left and CALL is right
    groups.push({
      sector: r.sector,
      slots,
      nPos: pos.length,
      maxPos: pos.length ? Math.max(...pos.map((b) => b.pct)) : null,
      minNeg: neg.length ? Math.min(...neg.map((b) => b.pct)) : null,
    });
  });
  groups.sort((a, b) => {
    const ap = a.maxPos != null, bp = b.maxPos != null;
    if (ap !== bp) return ap ? -1 : 1;
    if (ap) {
      if (a.maxPos !== b.maxPos) return b.maxPos - a.maxPos;
      if (a.nPos !== b.nPos) return a.nPos - b.nPos;
      const ua = Math.abs(a.minNeg ?? 0), ub = Math.abs(b.minNeg ?? 0);
      if (ua !== ub) return ua - ub;
    } else if (a.minNeg !== b.minNeg) return a.minNeg - b.minNeg;
    return idx(a.sector) - idx(b.sector);
  });
  let n = groups.reduce((t, g) => t + g.slots.length, 0);
  while (n < MIN_SLOTS) { groups.push({ sector: null, slots: [{ up: null, down: null }] }); n += 1; }
  return groups;
}

export const pctOfItem = (it) => (it.kind === "put" ? it.row.putPct : it.row.callPct);

// The biggest bar above the 0% line and the biggest one below it, separately.
// ONE shared scale (the larger of the two) still sets every bar's height, so the
// two sides stay directly comparable; the halves are only given the room their
// own side actually uses, instead of both reserving the full scale. Without this
// a day like "+3.1% above, -0.3% below" leaves the whole lower half empty.
export function sideMagnitudes(columns) {
  let up = 0, down = 0;
  columns.flatMap((c) => c.slots || [c]).forEach((s) => {
    if (s.up) up = Math.max(up, Math.abs(pctOfItem(s.up)));
    if (s.down) down = Math.max(down, Math.abs(pctOfItem(s.down)));
  });
  return { up, down, max: Math.max(up, down) || 1 };
}

// One shared scale so bar heights are comparable across both sides.
export function maxMagnitude(columns) {
  return sideMagnitudes(columns).max;
}

/* ---------- formatting -------------------------------------------------- */

const fmtPct = (v) => {
  if (v == null) return "n/a";
  const r = Number(v.toFixed(1));
  return r === 0 ? "0.0%" : `${r > 0 ? "+" : ""}${r.toFixed(1)}%`;
};
const trimNum = (n, d) => String(Number(n.toFixed(d)));

// OI in SHARES with automatic Cr / L / K units: 1.25 Cr, 90 L, 75.5 L, 8.5 K (no ₹: it is not money).
// The name fmtINR is kept so existing imports keep working.
export function fmtINR(v, { sign = false } = {}) {
  if (v == null || Number.isNaN(v)) return "n/a";
  const a = Math.abs(v);
  const r1 = (x) => Number(x.toFixed(1));
  let body;
  if (a >= 1e7 || r1(a / 1e5) >= 100) body = `${(a / 1e7).toFixed(2)} Cr`;
  else if (a >= 1e5 || r1(a / 1e3) >= 100) body = `${trimNum(a / 1e5, 1)} L`;
  else if (a >= 1e3 || Math.round(a) >= 1000) body = `${trimNum(a / 1e3, 1)} K`;
  else body = trimNum(a, 0);
  const sg = body === "0" ? "" : v < 0 ? "-" : sign && v > 0 ? "+" : "";
  return `${sg}${body}`;
}
export const fmtOI = fmtINR;

const toISO = (d) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
// Market dates are IST whatever the viewer's (or server's) time zone is.
const todayISO = () => new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
const istNowMin = () => {
  const p = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(new Date());
  return Number(p.find((x) => x.type === "hour").value) * 60 + Number(p.find((x) => x.type === "minute").value);
};
// Newest bucket that can exist now: 09:15-anchored 3-min grid, never past 15:30.
const bucketNow = () => Math.min(CLOSE_MIN, Math.max(OPEN_MIN, OPEN_MIN + Math.floor((istNowMin() - OPEN_MIN) / BUCKET_MIN) * BUCKET_MIN));
const daysTo = (expIso, dateIso) => {
  const [a, b, c] = expIso.split("-").map(Number);
  const [x, y, z] = dateIso.split("-").map(Number);
  return Math.round((new Date(a, b - 1, c) - new Date(x, y - 1, z)) / 86400000);
};
const fmtExp = (iso) => {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
};
const rangeText = (r) => `${toLabel(r.from)} \u2192 ${toLabel(r.to)}`;

/* ---------- 4. UI -------------------------------------------------------- */

const COLORS = {
  green: "#0F9D58",
  greenSoft: "#E7F6EE",
  red: "#D93025",
  redSoft: "#FDECEA",
  ink: "#14213D",
  mute: "#6B7585",
  line: "#E3E7EE",
  bg: "#F6F8FB",
  card: "#FFFFFF",
};

// Sector overview (Step 1) palette: vivid bars on the plain card (putTrack / callTrack
// are the soft fills used by the sector detail cards, not by the overview chart).
const S1 = {
  put: "#00C48C", putText: "#00875A", putSoft: "#E3F8EE", putTrack: "#EAFBF4",
  call: "#FF3B63", callText: "#E0113F", callSoft: "#FFE8EC", callTrack: "#FFF1F4",
  putHatchA: "#8DEBC6", putHatchB: "#4FD9A5", callHatchA: "#FFA3B5", callHatchB: "#FF6F8C",
};
// Net bar theme. Net above 0: solid dark theme. Net below 0: same stripes as unwinding but deeper and glowing.
const NET = {
  put: { top: "#0D8A5E", base: "#075A3E", text: "#06603F", hatchA: "#7FE0B8", hatchB: "#00A66E", glow: "#00A66E" },
  call: { top: "#D4153C", base: "#8F0C25", text: "#A00D26", hatchA: "#FF9DB0", hatchB: "#E0113F", glow: "#E0113F" },
};

// Timeline accent, as in the reference timeline
const TL_BLUE = "#1D5FD1";

const CSS = `
.tp-so{font-family:"IBM Plex Sans","Inter",system-ui,-apple-system,"Segoe UI",sans-serif;color:${COLORS.ink};background:${COLORS.bg};min-height:100%;padding:24px;box-sizing:border-box}
.tp-so *{box-sizing:border-box}
.tp-so .num{font-variant-numeric:tabular-nums}
.tp-card{background:${COLORS.card};border:1px solid ${COLORS.line};border-radius:10px}
.tp-head{display:flex;flex-wrap:wrap;align-items:flex-end;justify-content:space-between;gap:16px;margin-bottom:16px}
.tp-title{margin:0;font-size:20px;font-weight:700;letter-spacing:-.01em}
.tp-controls{display:flex;flex-wrap:wrap;align-items:center;gap:10px}
.tp-field{display:flex;align-items:center;gap:6px;font-size:12px;color:${COLORS.mute}}
.tp-select{font:inherit;font-size:13px;color:${COLORS.ink};background:#fff;border:1px solid ${COLORS.line};border-radius:6px;padding:6px 8px;cursor:pointer}
.tp-select:focus-visible,.tp-seg button:focus-visible{outline:2px solid ${COLORS.ink};outline-offset:2px}
.tp-seg{display:inline-flex;border:1px solid ${COLORS.line};border-radius:6px;overflow:hidden}
.tp-seg button{font:inherit;font-size:12px;padding:6px 10px;border:0;background:#fff;color:${COLORS.mute};cursor:pointer}
.tp-seg button[aria-pressed="true"]{background:${COLORS.ink};color:#fff}
.tp-vtabs{display:flex;flex-wrap:wrap;gap:10px}
.tp-vtab{display:inline-flex;align-items:center;gap:10px;padding:9px 20px 9px 10px;border-radius:12px;border:1px solid ${COLORS.line};background:#fff;color:${COLORS.ink};font:inherit;font-size:13px;font-weight:800;letter-spacing:.03em;cursor:pointer;box-shadow:0 1px 2px rgba(20,33,61,.04);transition:transform .12s,box-shadow .12s,background .15s,color .15s,border-color .15s}
.tp-vtab .ic{display:inline-flex;align-items:center;justify-content:center;width:30px;height:30px;border-radius:9px;transition:background .15s,color .15s}
.tp-vtab .ic svg{width:18px;height:18px;fill:none;stroke:currentColor;stroke-width:2.2;stroke-linecap:round;stroke-linejoin:round}
.tp-vtab.bull .ic{background:#E3F8EE;color:#00875A}
.tp-vtab.bear .ic{background:#FFE8EC;color:#E0113F}
.tp-vtab.mix .ic{background:linear-gradient(135deg,#E3F8EE 50%,#FFE8EC 50%);color:${COLORS.ink}}
.tp-vtab:hover{transform:translateY(-1px);box-shadow:0 4px 12px rgba(20,33,61,.1)}
.tp-vtab:focus-visible{outline:2px solid ${COLORS.ink};outline-offset:2px}
.tp-vtab[aria-pressed="true"]{color:#fff;border-color:transparent;box-shadow:0 6px 16px rgba(20,33,61,.2)}
.tp-vtab[aria-pressed="true"] .ic{background:rgba(255,255,255,.22);color:#fff}
.tp-vtab.bull[aria-pressed="true"]{background:linear-gradient(135deg,#0B8F5E,#00B377)}
.tp-vtab.bear[aria-pressed="true"]{background:linear-gradient(135deg,#C8102E,#FF3B63)}
.tp-vtab.mix[aria-pressed="true"]{background:linear-gradient(100deg,#0B8F5E 0%,#1B2A4E 50%,#C8102E 100%)}
@media (max-width:640px){.tp-vtabs{width:100%}.tp-vtab{flex:1 1 calc(50% - 10px);justify-content:flex-start;padding-right:12px;font-size:12px}}
.tp-tg{font-size:9.5px;font-weight:800;letter-spacing:.07em;color:var(--c);white-space:nowrap}
.tp-viewbar{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px;margin-bottom:16px}
.tp-chart-card{padding:16px 16px 12px}
.tp-legend{display:flex;flex-wrap:wrap;gap:18px;margin-bottom:8px;font-size:12px;color:${COLORS.mute}}
.tp-legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px;vertical-align:-1px}
.tp-scroll{overflow-x:auto}
/* Readout under the sector chart. The numbers used to open in a card floating
   over the plot; the plot is only a few hundred pixels tall, so that card
   covered the bars it was describing. min-height is reserved for the empty
   state too, so the chart never shifts as the pointer enters and leaves. */
.tp-read{display:flex;flex-wrap:wrap;align-items:center;gap:8px 20px;min-height:48px;margin-top:12px;padding:9px 13px;border:1px solid ${COLORS.line};border-radius:10px;background:${COLORS.bg};transition:background .15s,border-color .15s}
.tp-read.is-on{background:#fff;border-color:#D4DBE8;box-shadow:0 1px 2px rgba(20,33,61,.05)}
.tp-read-h{display:inline-flex;align-items:center;gap:8px;font-size:13px;color:${COLORS.mute};white-space:nowrap}
.tp-read-h i{width:9px;height:9px;border-radius:50%;flex:none}
.tp-read-h b{color:${COLORS.ink};font-weight:700;letter-spacing:.03em}
.tp-read-h strong{font-size:19px;font-weight:800;letter-spacing:-.01em;margin-left:2px}
.tp-read-s{display:flex;flex-wrap:wrap;gap:6px 18px;font-size:12px;color:${COLORS.mute}}
.tp-read-s>span{display:inline-flex;align-items:baseline;gap:6px;white-space:nowrap}
.tp-read-s em{font-style:normal}
.tp-read-s b{color:${COLORS.ink};font-weight:700;font-size:12.5px}
.tp-read-n{margin-left:auto;font-size:11.5px;color:${COLORS.mute};opacity:.85}
@media (max-width:860px){.tp-read-n{margin-left:0;flex-basis:100%}}
.tp-plot{position:relative;min-width:720px;padding-left:${GUTTER_PX}px}
.tp-zone{position:absolute;left:${GUTTER_PX}px;right:0;pointer-events:none}
.tp-zone.up{top:0;background:linear-gradient(180deg,rgba(var(--z),.035),rgba(var(--z),0) 85%)}
.tp-zone.down{background:linear-gradient(0deg,rgba(var(--z),.035),rgba(var(--z),0) 85%)}
.tp-grid{position:absolute;left:${GUTTER_PX}px;right:0;height:0;border-top:1px dashed #D9DFEA;pointer-events:none}
.tp-grid span{position:absolute;right:100%;top:-7px;margin-right:8px;font-size:10.5px;color:${COLORS.mute};white-space:nowrap}
.tp-neck{position:absolute;left:${GUTTER_PX}px;right:0;height:0;border-top:2px solid ${COLORS.ink};z-index:2;pointer-events:none;box-shadow:0 1px 6px rgba(20,33,61,.18)}
.tp-neck span{position:absolute;right:100%;top:-10px;margin-right:6px;padding:2px 7px;border-radius:999px;background:${COLORS.ink};color:#fff;font-size:10.5px;font-weight:700}
.tp-cols{position:relative;z-index:1;display:flex}
.tp-col{position:relative;flex:1 1 0;min-width:64px;padding:0 6px;border-radius:10px;transition:background .15s}
.tp-slots{display:flex;gap:6px}
.tp-slot{flex:1 1 0;min-width:0}
.tp-pair .tp-slots{justify-content:center;gap:4px}
.tp-pair .tp-slot{flex:1 1 0;min-width:0}
.tp-pair .tp-bar{width:80%;max-width:30px}
.tp-pair .tp-pill{padding:2px 4px;font-size:10.5px}
.tp-gname{position:absolute;left:0;right:0;text-align:center;font-size:10.5px;font-weight:700;letter-spacing:.05em;color:${COLORS.ink};white-space:nowrap;pointer-events:none;transition:opacity .15s}
.tp-gname.tp-dim{opacity:.45}
.tp-chart-h{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:flex-start;gap:12px 24px;margin-bottom:4px}
.tp-ch-t{margin:0;font-size:16px;font-weight:700}
.tp-col:hover{background:rgba(20,33,61,.035)}
.tp-half{display:flex;flex-direction:column;align-items:center}
.tp-half.up{justify-content:flex-end}
.tp-half.down{justify-content:flex-start}
.tp-lab{display:flex;flex-direction:column;align-items:center;gap:4px;height:var(--lab,${LAB_PX}px);padding:0 0 6px}
.tp-half.down .tp-lab{padding:6px 0 0}
.tp-half.up .tp-lab{justify-content:flex-end}
.tp-half.down .tp-lab{justify-content:flex-start}
.tp-nm{font-size:10.5px;font-weight:700;letter-spacing:.05em;color:${COLORS.ink};white-space:nowrap}
.tp-pill{padding:2px 9px;border-radius:999px;background:var(--s);color:var(--c);font-size:12.5px;font-weight:800;letter-spacing:-.01em;transition:background .15s,color .15s}
.tp-half.down .tp-lab .tp-nm{order:2}
/* sector logos: above the name in the chart, where a column is only as wide as the name */
.tp-nm,.tp-gname{display:flex;flex-direction:column;align-items:center;gap:3px;line-height:13px}
.tp-nm img,.tp-gname img{width:${LOGO_PX}px;height:${LOGO_PX}px}
.tp-read-logo{width:22px;height:22px;margin:-2px -2px}
.tp-kpi-logo{width:24px;height:24px;flex:none}
/* a tile with a sector's name in it: everything on one line where it fits, else the label goes on top */
.tp-kpi.tp-kpi-s{container-type:inline-size;flex-wrap:wrap;align-content:center;gap:2px 10px;padding-top:9px;padding-bottom:9px}
.tp-kpi-s .tp-kpi-l{white-space:nowrap;line-height:14px}
.tp-kpi-s .tp-kpi-v{line-height:24px}.tp-kpi-s .tp-kpi-v small{line-height:18px}
@container (max-width:250px){.tp-kpi-s .tp-kpi-v{gap:3px 6px;font-size:16px}.tp-kpi-s .tp-kpi-logo{width:22px;height:22px}}
@container (max-width:215px){.tp-kpi-s .tp-kpi-v{flex-wrap:wrap}}
.tp-d-logo{display:inline-block;width:34px;height:34px;vertical-align:-7px;margin:-3px 10px -3px 0}
.tp-half{position:relative}
.tp-lab{position:relative;z-index:1}
/* No soft "track" behind the bars. It used to be a full ${BAR_MAX_PX}px block, so every
   bar - even a -0.0% one - painted a green or red column across the whole plot;
   with 15 sectors x 2 sides the chart read as a wall of shades and the real bars
   were lost in it. The dashed gridlines, the 0% line and the % pill already give
   the scale, so the bars now sit on the plain card. */
.tp-bar{position:relative;z-index:1;width:62%;max-width:52px;min-height:5px;transition:height .35s ease,filter .15s;animation:tpgrow .6s cubic-bezier(.2,.8,.2,1) both;animation-delay:var(--d,0s)}
.tp-bar.up{border-radius:12px 12px 0 0;transform-origin:50% 100%}
.tp-bar.down{border-radius:0 0 12px 12px;transform-origin:50% 0}
.tp-bar.put.up{background:linear-gradient(0deg,#00B377,#00DC96)}
.tp-bar.put.down{background:linear-gradient(180deg,#00B377,#00DC96)}
.tp-bar.call.up{background:linear-gradient(0deg,#FF1F4D,#FF6B87)}
.tp-bar.call.down{background:linear-gradient(180deg,#FF1F4D,#FF6B87)}
.tp-note{padding:40px 16px;text-align:center;color:${COLORS.mute};font-size:13px;line-height:1.5}
.tp-banner{margin:0 0 14px;padding:10px 14px;border-radius:10px;background:#FFF6E5;border:1px solid #F5D9A8;color:#7A4B00;font-size:13px;line-height:1.45}
.tp-err{color:${COLORS.red}}
.tp-exp{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px}
.tp-exp-l{font-size:12px;font-weight:700;color:${COLORS.mute}}
.tp-exp-c{display:flex;flex-wrap:wrap;gap:8px}
.tp-chk{display:inline-flex;align-items:center;gap:9px;padding:8px 13px 8px 10px;border:1px solid ${COLORS.line};border-radius:10px;background:#fff;color:${COLORS.ink};font:inherit;font-size:13px;cursor:pointer;transition:border-color .12s,background .12s}
.tp-chk b{font-weight:700}
.tp-chk span{color:${COLORS.mute}}
.tp-chk .box{display:inline-flex;align-items:center;justify-content:center;width:18px;height:18px;border-radius:5px;border:1.5px solid #B8C2D3;background:#fff;transition:background .12s,border-color .12s}
.tp-chk .box svg{width:12px;height:12px;fill:none;stroke:#fff;stroke-width:2.2;stroke-linecap:round;stroke-linejoin:round;opacity:0}
.tp-chk:hover{border-color:#B8C2D3}
.tp-chk.on{border-color:${TL_BLUE};background:#F3F8FF}
.tp-chk.on .box{background:${TL_BLUE};border-color:${TL_BLUE}}
.tp-chk.on .box svg{opacity:1}
.tp-chk:disabled{opacity:.5;cursor:not-allowed}
.tp-chk:focus-visible{outline:2px solid ${COLORS.ink};outline-offset:2px}
/* compact KPI strip */
.tp-kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));margin-bottom:16px;background:#fff;border:1px solid ${COLORS.line};border-radius:12px;overflow:hidden}
.tp-kpi{position:relative;display:flex;align-items:center;justify-content:space-between;gap:10px;min-width:0;padding:11px 16px 11px 18px;border-left:1px solid ${COLORS.line}}
.tp-kpi:first-child{border-left:0}
.tp-kpi::before{content:"";position:absolute;left:0;top:10px;bottom:10px;width:3px;border-radius:0 3px 3px 0;background:var(--k)}
.tp-kpi-l{font-size:11.5px;font-weight:600;letter-spacing:.03em;line-height:1.25;color:${COLORS.mute}}
.tp-kpi-v{display:flex;align-items:center;gap:8px;white-space:nowrap;font-size:20px;font-weight:800;letter-spacing:-.01em;color:${COLORS.ink}}
.tp-kpi-v small{padding:2px 9px;border-radius:999px;background:var(--s);color:var(--k);font-size:12px;font-weight:800;letter-spacing:0}
/* timeline */
.tp-tl{padding:28px 20px 16px;margin-bottom:16px}
.tp-tl-row{display:flex;align-items:center;gap:18px}
.tp-tl-lab{min-width:64px;font-size:13px;font-weight:600;color:${COLORS.mute};white-space:nowrap}
.tp-tl-lab.end{text-align:right}
.tp-tl-track{position:relative;flex:1;height:30px;cursor:pointer;touch-action:manipulation}
.tp-tl-rail{position:absolute;left:0;right:0;top:12px;height:6px;border-radius:3px;background:#D6E2F7}
.tp-tl-fill{position:absolute;top:12px;height:6px;border-radius:3px;background:${TL_BLUE}}
.tp-tl-future{position:absolute;top:12px;height:6px;border-radius:3px;background:repeating-linear-gradient(45deg,#EEF1F6 0 4px,#fff 4px 8px);pointer-events:none}
.tp-asof{font-size:12px;font-weight:600;color:${COLORS.mute}}
.tp-tl-hl{position:absolute;top:5px;width:2px;height:20px;margin-left:-1px;border-radius:1px;background:rgba(20,33,61,.3);pointer-events:none}
.tp-tl-hv{position:absolute;top:-27px;transform:translateX(-50%);padding:3px 9px;border-radius:6px;background:${COLORS.ink};color:#fff;font-size:11.5px;font-weight:600;white-space:nowrap;pointer-events:none}
.tp-tl-track input{position:absolute;left:-12px;width:calc(100% + 24px);top:0;height:30px;margin:0;background:none;pointer-events:none;-webkit-appearance:none;appearance:none}
.tp-tl-track input::-webkit-slider-runnable-track{background:transparent;height:30px}
.tp-tl-track input::-moz-range-track{background:transparent;height:30px}
.tp-tl-track input::-webkit-slider-thumb{-webkit-appearance:none;pointer-events:auto;width:24px;height:16px;margin-top:7px;border-radius:8px;background:${TL_BLUE};border:2px solid #fff;box-shadow:0 1px 5px rgba(29,95,209,.55);cursor:grab}
.tp-tl-track input::-moz-range-thumb{pointer-events:auto;width:20px;height:12px;border-radius:8px;background:${TL_BLUE};border:2px solid #fff;box-shadow:0 1px 5px rgba(29,95,209,.55);cursor:grab}
.tp-tl-track input:focus-visible::-webkit-slider-thumb{outline:2px solid ${COLORS.ink};outline-offset:2px}
.tp-tl-q{display:flex;flex-wrap:wrap;gap:12px;margin-top:14px}
.tp-tl-q button{font:inherit;font-size:13px;font-weight:600;color:${COLORS.ink};background:#fff;border:1px solid ${COLORS.line};border-radius:8px;padding:10px 20px;cursor:pointer;transition:background .12s,border-color .12s}
.tp-tl-q button:hover{background:#F4F7FD}
.tp-tl-q button[aria-pressed="true"]{color:${TL_BLUE};border-color:${TL_BLUE}}
.tp-tl-q button:focus-visible{outline:2px solid ${COLORS.ink};outline-offset:2px}
@media (max-width:640px){.tp-tl{padding:28px 14px 14px}.tp-tl-row{gap:18px}.tp-tl-lab{min-width:52px;font-size:12px}.tp-tl-q{gap:8px}.tp-tl-q button{padding:8px 12px;font-size:12px}}
/* step 1 interaction */
.tp-click{cursor:pointer}
.tp-click:hover .tp-bar{filter:brightness(1.08) saturate(1.1)}
.tp-dim{opacity:.45}
.tp-sel .tp-pill{background:var(--c);color:#fff}
.tp-detail{margin-top:20px;scroll-margin-top:12px}
.tp-click:focus-visible{outline:2px solid ${COLORS.ink};outline-offset:2px;border-radius:4px}
/* step 2 */
.tp-d-head{display:flex;flex-wrap:wrap;align-items:flex-end;justify-content:space-between;gap:16px;margin-bottom:16px}
.tp-d-title{margin:0;font-size:30px;font-weight:700;letter-spacing:-.02em;line-height:1.1}
.tp-d-title span{font-size:15px;font-weight:500;color:${COLORS.mute};letter-spacing:0;margin-left:10px}
.tp-oi{padding:16px;border-top:3px solid var(--accent);box-shadow:0 1px 2px rgba(20,33,61,.04)}
.tp-oi.is-focus{box-shadow:0 0 0 1px var(--accent),0 8px 24px rgba(20,33,61,.08)}
.tp-oi-h{display:flex;justify-content:space-between;align-items:center;gap:12px}
.tp-oi-t{margin:0;font-size:16px;font-weight:700}
.tp-oi-t i{display:inline-block;width:10px;height:10px;border-radius:50%;background:var(--accent);margin-right:8px}
.tp-oi-p{text-align:right;font-size:22px;font-weight:700;line-height:1.1}
.tp-panel{margin-top:10px;padding:10px 8px 8px;border:1px solid ${COLORS.line};border-radius:12px;background:linear-gradient(180deg,#FCFDFE 0%,#F5F7FB 100%)}
.tp-gwrap{position:relative}
.tp-gwrap svg{display:block;overflow:visible}
.tp-g-bar{transition:opacity .15s}
.tp-grow{transform-box:fill-box;animation:tpgrow .6s cubic-bezier(.2,.8,.2,1) both}
.tp-fade{animation:tpfade .4s ease both}
@keyframes tpgrow{from{transform:scaleY(0)}to{transform:scaleY(1)}}
@keyframes tpfade{from{opacity:0}to{opacity:1}}
.tp-tip{position:absolute;z-index:5;pointer-events:none;min-width:190px;background:#fff;border:1px solid ${COLORS.line};border-radius:10px;box-shadow:0 10px 28px rgba(20,33,61,.16);padding:10px 12px;font-size:12px;line-height:1.55;color:${COLORS.mute}}
.tp-tip b{display:flex;align-items:center;gap:7px;color:${COLORS.ink};font-size:12.5px}
.tp-tip b i{width:9px;height:9px;border-radius:50%;display:inline-block}
.tp-tip strong{display:block;margin:3px 0 1px;color:${COLORS.ink};font-size:19px;letter-spacing:-.01em}
.tp-tip hr{border:0;border-top:1px solid ${COLORS.line};margin:7px 0 5px}
/* composition bar + metric strip */
.tp-comp{margin-top:16px}
.tp-comp-t{display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:8px;font-size:12px;color:${COLORS.mute}}
.tp-comp-t span{display:inline-flex;align-items:center;gap:7px}
.tp-comp-t b{font-size:13px;font-weight:700;color:${COLORS.ink}}
.tp-comp-t .tp-gross{display:inline-flex;align-items:center;gap:10px;padding:7px 16px 7px 11px;border-radius:12px}
.tp-comp-t .tp-gross-t{display:flex;flex-direction:column;align-items:flex-start;gap:1px;line-height:1.15}
.tp-comp-t .tp-gross-t em{font-style:normal;font-size:10.5px;font-weight:600;letter-spacing:.07em;text-transform:uppercase;color:${COLORS.mute}}
.tp-comp-t .tp-gross-t b{font-size:18px;font-weight:800;letter-spacing:-.01em}
.tp-dot{display:inline-block;width:9px;height:9px;border-radius:50%;background:var(--mk)}
.tp-dot.ghost{background:repeating-linear-gradient(135deg,var(--mkb) 0 2px,var(--mka) 2px 4px)}
.tp-comp-bar{display:flex;gap:3px;height:14px}
.tp-comp-bar span{display:block;height:100%;min-width:5px;border-radius:7px;transition:width .4s ease}
.tp-strip{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));margin-top:14px;border:1px solid ${COLORS.line};border-radius:12px;overflow:hidden;background:#fff}
.tp-cell{min-width:0;padding:12px 14px;border-left:1px solid ${COLORS.line}}
.tp-cell:first-child{border-left:0}
.tp-cell-l{display:flex;align-items:center;gap:7px;font-size:12px;color:${COLORS.mute}}
.tp-cell-v{margin-top:6px;font-size:18px;font-weight:700;letter-spacing:-.01em;white-space:nowrap;color:${COLORS.ink}}
.tp-cell.net{background:linear-gradient(180deg,#2A3B66 0%,#14213D 100%);box-shadow:inset 0 -3px 0 var(--accent)}
.tp-cell.net .tp-cell-l{color:rgba(255,255,255,.72)}
.tp-cell.net .tp-cell-v{color:#fff}
.tp-oi{container-type:inline-size}
.tp-comp-t span{white-space:nowrap}
@container (max-width:500px){.tp-cell{padding:10px 10px}.tp-cell-l{gap:5px;font-size:11px}.tp-cell-v{margin-top:4px;font-size:14.5px}.tp-comp-t{flex-wrap:wrap}.tp-comp-t .tp-gross{order:-1;width:100%;justify-content:center;padding:5px 12px}.tp-comp-t .tp-gross-t b{font-size:16px}}
@container (max-width:420px){.tp-cell{padding:9px 8px}.tp-cell-v{font-size:13px}.tp-cell-l{font-size:10.5px;gap:4px}}
@container (max-width:340px){.tp-strip{grid-template-columns:repeat(2,minmax(0,1fr))}.tp-cell:nth-child(3){border-left:0}.tp-cell:nth-child(n+3){border-top:1px solid ${COLORS.line}}.tp-cell-v{font-size:16px}}
/* step 3: intraday movement */
.tp-ix{padding:16px 16px 18px;margin-top:16px}
.tp-ix-h{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px}
.tp-ix-t{margin:0;font-size:16px;font-weight:700}
.tp-ix-legend{display:flex;flex-wrap:wrap;gap:18px;margin:12px 0 0;font-size:12px;color:${COLORS.mute}}
.tp-ix-legend span{display:inline-flex;align-items:center;gap:7px}
.tp-ix-legend i{display:inline-block;width:20px;height:3px;border-radius:2px;background:var(--c)}
.tp-ix-stats{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;margin-top:14px}
.tp-rg{padding:14px 18px 14px;border:1px solid ${COLORS.line};border-radius:12px;background:#fff}
.tp-rg-h{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px 12px}
.tp-rg-t{display:flex;align-items:center;gap:7px;font-size:13.5px;font-weight:700}
.tp-rg-latest{padding:5px 14px;border-radius:999px;color:#fff;font-size:13px;font-weight:800}
.tp-rg-body{position:relative;height:66px;margin:4px 11px 0}
.tp-rg-mklab{position:absolute;top:8px;transform:translateX(-50%);font-size:11.5px;font-weight:700;white-space:nowrap}
.tp-rg-track{position:absolute;left:0;right:0;top:32px;height:14px;border-radius:7px;overflow:hidden}
.tp-rg-fill{position:absolute;left:0;top:0;bottom:0;border-radius:7px 0 0 7px}
.tp-rg-zero{position:absolute;top:0;bottom:0;width:2px;margin-left:-1px;background:rgba(20,33,61,.55)}
.tp-rg-mk{position:absolute;top:28px;width:22px;height:22px;margin-left:-11px;box-sizing:border-box;border-radius:50%;background:#fff;border:4px solid;box-shadow:0 1px 4px rgba(20,33,61,.3)}
.tp-rg-zl{position:absolute;top:52px;transform:translateX(-50%);font-size:10.5px;color:${COLORS.mute}}
.tp-rg-ends{display:flex;justify-content:space-between;gap:12px;font-size:12px;color:${COLORS.mute}}
.tp-rg-ends div{display:flex;flex-direction:column;gap:2px}
.tp-rg-ends div.r{align-items:flex-end;text-align:right}
.tp-rg-ends b{font-size:17px;font-weight:800;color:${COLORS.ink};letter-spacing:-.01em}
@media (max-width:900px){.tp-ix-stats{grid-template-columns:1fr}}
.tp-trio{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,.78fr) minmax(0,1fr);gap:16px;margin-bottom:16px;align-items:stretch}
@media (max-width:1359px){.tp-trio{grid-template-columns:repeat(2,minmax(0,1fr))}.tp-trio .tp-dist{order:3;grid-column:1/-1}}
@media (max-width:799px){.tp-trio{grid-template-columns:1fr}}
.tp-pc{padding:20px 22px;display:flex;flex-direction:column}
.tp-pc-t{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:baseline;gap:6px 12px;margin:0 0 16px;padding-bottom:12px;border-bottom:1px solid ${COLORS.ink};font-size:20px;font-weight:800;letter-spacing:-.01em}
.tp-pc-t small{font-size:12px;font-weight:500;color:${COLORS.mute};letter-spacing:0}
.tp-np-legend{display:flex;flex-wrap:wrap;justify-content:center;gap:8px 20px;margin-bottom:6px;font-size:12.5px;color:${COLORS.mute}}
.tp-np-legend .sw{display:inline-block;width:28px;height:12px;border-radius:6px;margin-right:7px;vertical-align:-2px}
.tp-np-legend .sw.hatch{background:repeating-linear-gradient(135deg,var(--a) 0 4px,var(--b) 4px 8px)}
.tp-dist-panel{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:10px;margin-top:0;padding:14px 10px 10px}
.tp-dist-sides{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:16px;text-align:center}
.tp-dist-t{font-size:16px;font-weight:800}
.tp-dist-s{margin:2px 0 12px;font-size:11px;font-weight:600;letter-spacing:.09em;color:${COLORS.mute}}
.tp-dist-pill{display:block;width:100%;max-width:230px;margin:0 auto;padding:14px 12px;border-radius:999px;border:1px solid;font-size:24px;font-weight:800;letter-spacing:-.01em;white-space:nowrap}
.tp-dist-pill.put{background:linear-gradient(135deg,#F2FBF6 0%,#DDF3E7 100%);border-color:#5BCB9B;color:#0B6B45}
.tp-dist-pill.call{background:linear-gradient(135deg,#FFF5F7 0%,#FFE3E9 100%);border-color:#FF8CA0;color:#9E0F2D}
.tp-dist-chg{display:inline-block;margin-top:12px;padding:7px 18px;border-radius:999px;color:#fff;font-size:15px;font-weight:800}
/* total OI donut */
.tp-cell{background:#fff;padding:12px 14px}
.tp-cell b{display:block;margin-top:6px;font-size:18px;font-weight:800;letter-spacing:-.01em;color:${COLORS.ink};white-space:nowrap}
.tp-cell b em{font-style:normal;font-size:11px;margin-right:5px;vertical-align:2px}
.tp-cell.net{background:${COLORS.ink}}
.tp-cell.net b{color:#fff}
.tp-seg-arc{transition:opacity .15s,stroke-width .15s;cursor:default}
@media (max-width:900px){.tp-kpis{grid-template-columns:repeat(2,minmax(0,1fr))}.tp-kpi:nth-child(odd){border-left:0}.tp-kpi:nth-child(n+3){border-top:1px solid ${COLORS.line}}.tp-so{padding:14px}}
@media (max-width:560px){.tp-kpis{grid-template-columns:1fr}.tp-kpi{border-left:0}.tp-kpi:nth-child(n+2){border-top:1px solid ${COLORS.line}}}
@media (prefers-reduced-motion:reduce){.tp-bar{animation:none}.tp-bar,.tp-g-bar,.tp-comp-bar span{transition:none}.tp-grow,.tp-fade{animation:none}}
`;

function Bar({ item, side, max, onSelect, selected, onHover, onLeave, idx, tag, showName }) {
  if (!item) return <div className="tp-half" aria-hidden="true" />;
  const { row, kind } = item;
  const isUp = side === "up";
  const isPut = kind === "put";
  const pct = pctOfItem(item);
  const h = (Math.abs(pct) / max) * BAR_MAX_PX;
  const color = isPut ? S1.putText : S1.callText;
  const name = isPut ? "PUT" : "CALL";
  const nm = showName ? <span className="tp-nm"><SectorLogo name={row.sector} />{row.sector}</span> : null;
  const tg = tag ? <span className="tp-tg" style={{ "--c": color }}>{name} {pct > 0 ? "+" : "\u2212"}</span> : null;
  const pill = (
    <span className="tp-pill num" style={{ "--c": color, "--s": isPut ? S1.putSoft : S1.callSoft }}>{fmtPct(pct)}</span>
  );
  const label = <div className="tp-lab">{isUp ? <>{nm}{tg}{pill}</> : <>{pill}{tg}{nm}</>}</div>;
  const open = () => { onLeave(); onSelect(row.sector, kind); };
  const isSel = selected && selected.sector === row.sector;
  return (
    <div
      className={`tp-half ${side} tp-click${isSel ? " tp-sel" : selected ? " tp-dim" : ""}`}
      role="button"
      tabIndex={0}
      aria-label={`Open ${row.sector} sector OI analytics. ${name} OI ${fmtPct(pct)}`}
      onClick={open}
      // onMouseMove is only a safety net for the cases where no mouseenter
      // arrives; onHover ignores a bar that is already the hovered one, so it
      // costs nothing while the pointer travels along a bar. Leaving is
      // handled once, by the plot, so sliding from one bar to the next is a
      // single update instead of a clear followed by a set.
      onMouseEnter={() => onHover(row, kind)}
      onMouseMove={() => onHover(row, kind)}
      onFocus={() => onHover(row, kind)}
      onBlur={onLeave}
      onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } }}
    >
      {isUp && label}
      <div className={`tp-bar ${side} ${kind}`} style={{ height: h, "--d": `${idx * 0.04}s` }} />
      {!isUp && label}
    </div>
  );
}

function MirrorChart({ columns, view, onSelect, selected }) {
  const [tip, setTip] = useState(null);
  const hotRef = useRef(null);
  const plotRef = useRef(null);
  const mix = view === "mix";
  const grouped = !!(columns[0] && columns[0].slots); // sector-aligned data comes as groups
  const mags = useMemo(() => sideMagnitudes(columns), [columns]);
  const max = mags.max;
  const px = (t) => (t / max) * BAR_MAX_PX;
  // Same pixels-per-% on both sides, but each side is only as tall as its own
  // biggest bar (plus the label row), so an all-positive day does not leave an
  // empty lower half. MIN_PLOT_PX keeps the 0% line off the labels.
  const upPlot = Math.max(px(mags.up), MIN_PLOT_PX);
  const downPlot = Math.max(px(mags.down), MIN_PLOT_PX);
  const lab = LAB_PX + (grouped ? 0 : LOGO_PX); // in groups the names stand under the plot, not at the bars
  const upHalf = upPlot + lab;
  const downHalf = downPlot + lab;
  const barH = (it) => (Math.abs(pctOfItem(it)) / max) * BAR_MAX_PX;
  const step = niceStep(max / 4);
  const ticks = [];
  for (let t = step; t <= max + 1e-9; t += step) ticks.push(Math.round(t * 100) / 100);
  const zone = (kind) => (mix ? "20,33,61" : kind === "put" ? "0,196,140" : "255,59,99");
  const kinds = mix ? { up: null, down: null } : VIEWS[view];
  const slotCount = columns.reduce((t, c) => t + (c.slots ? c.slots.length : 1), 0);

  // Hovering a bar fills the readout BELOW the plot instead of opening a card
  // over it. The plot is only a few hundred pixels tall, so any floating panel
  // big enough to hold these six numbers covered the bars it was describing -
  // including the one being pointed at. The readout keeps its height whether or
  // not anything is hovered, so the chart never shifts either.
  const hover = (row, kind) => {
    const key = `${row.sector}|${kind}`;
    if (hotRef.current === key) return; // already on this bar: nothing to redraw
    hotRef.current = key;
    setTip({ key, sector: row.sector, kind });
  };
  const leave = () => { hotRef.current = null; setTip(null); };

  // Read the row back out of the current columns, so a refresh that arrives
  // while the pointer rests on a bar updates the readout instead of leaving
  // the numbers it was opened with.
  const tr = tip && (columns.flatMap((c) => c.slots || [c])
    .map((s) => (s.up && s.up.row.sector === tip.sector && s.up.kind === tip.kind ? s.up
      : s.down && s.down.row.sector === tip.sector && s.down.kind === tip.kind ? s.down : null))
    .find(Boolean) || {}).row;
  const isPut = tip && tip.kind === "put";
  const prev = tr && (isPut ? tr.putPrev : tr.callPrev);
  const cur = tr && (isPut ? tr.putCur : tr.callCur);
  const pct = tr && (isPut ? tr.putPct : tr.callPct);

  return (
    <div className="tp-chart-body">
      <div className="tp-scroll">
      <div className="tp-plot" ref={plotRef}
        style={{ height: upHalf + downHalf + (grouped ? NAME_ROW_PX : 0), minWidth: Math.max(720, (grouped ? columns.length * 76 : slotCount * 68) + GUTTER_PX), "--lab": `${lab}px` }}
        onMouseLeave={leave}>
        <div className="tp-zone up" style={{ height: upHalf, "--z": zone(kinds.up) }} />
        <div className="tp-zone down" style={{ top: upHalf, height: downHalf, "--z": zone(kinds.down) }} />
        {ticks.map((v) => (
          // a gridline is drawn only on the side that reaches that far
          <div key={v}>
            {px(v) <= upPlot + 0.5 && (
              <div className="tp-grid" style={{ top: upHalf - px(v) }}><span className="num">+{v}%</span></div>
            )}
            {px(v) <= downPlot + 0.5 && (
              <div className="tp-grid" style={{ top: upHalf + px(v) }}><span className="num">-{v}%</span></div>
            )}
          </div>
        ))}
        <div className="tp-neck" style={{ top: upHalf }}><span>0%</span></div>
        <div className="tp-cols">
          {columns.map((c, i) => {
            const slots = grouped ? c.slots : [c];
            const dim = selected && c.sector && selected.sector !== c.sector ? " tp-dim" : "";
            return (
              // Every sector is ONE column of the same width; a sector with two same-sign bars draws them side by side inside it.
              <div className={`tp-col${grouped && slots.length === 2 ? " tp-pair" : ""}`} key={i} style={grouped ? { minWidth: 72 } : undefined}>
                <div className="tp-slots">
                  {slots.map((x, j) => (
                    <div className="tp-slot" key={j}>
                      <div style={{ height: upHalf, display: "flex", flexDirection: "column", justifyContent: "flex-end" }}>
                        {x.up
                          ? <Bar item={x.up} side="up" max={max} onSelect={onSelect} selected={selected} onHover={hover} onLeave={leave} idx={i} showName={!grouped} />
                          : <div className="tp-half" aria-hidden="true" />}
                      </div>
                      <div style={{ height: downHalf }}>
                        {x.down
                          ? <Bar item={x.down} side="down" max={max} onSelect={onSelect} selected={selected} onHover={hover} onLeave={leave} idx={i} showName={!grouped && x.nameDown !== false} />
                          : <div className="tp-half" aria-hidden="true" />}
                      </div>
                    </div>
                  ))}
                </div>
                {grouped && c.sector && (
                  // the sector name always sits in the same row, under the plot, for every sector
                  <div className={`tp-gname${dim}`} style={{ top: upHalf + downHalf + 6 }}><SectorLogo name={c.sector} />{c.sector}</div>
                )}
              </div>
            );
          })}
        </div>
      </div>
      </div>
      {/* One row, always present, so reading a bar never hides the bars. Its
          height does not change between the empty and the filled state, so the
          chart above it does not move as the pointer crosses the plot. */}
      <div className={`tp-read${tr ? " is-on" : ""}`} aria-live="polite">
        {tr ? (
          <>
            <span className="tp-read-h">
              <i style={{ background: isPut ? S1.put : S1.call }} />
              <SectorLogo name={tip.sector} className="tp-read-logo" />
              <b>{tip.sector}</b>
              <span>{isPut ? "PUT" : "CALL"} OI</span>
              <strong className="num" style={{ color: isPut ? S1.putText : S1.callText }}>{fmtPct(pct)}</strong>
            </span>
            <span className="tp-read-s">
              <span><em>Previous day</em><b className="num">{fmtINR(prev)}</b></span>
              <span><em>Current</em><b className="num">{fmtINR(cur)}</b></span>
              <span><em>Net change</em><b className="num">{fmtINR(cur - prev, { sign: true })}</b></span>
              {tr.priceChgPct != null && <span><em>Sector price</em><b className="num">{fmtPct(tr.priceChgPct)}</b></span>}
              {tr.bias && <span><em>Bias</em><b>{tr.bias}</b></span>}
            </span>
            <span className="tp-read-n">OI in shares, summed over the sector&apos;s stocks &middot; click the bar to open sector analytics</span>
          </>
        ) : (
          <span className="tp-read-n">Point at a bar to read its numbers here &middot; click it to open sector analytics</span>
        )}
      </div>
    </div>
  );
}

const MIN_GAP = BUCKET_MIN;
const QUICK = [
  ["Last 5 mins", 5], ["Last 10 mins", 10], ["Last 15 mins", 15], ["Last 30 mins", 30],
  ["Last 1 Hr", 60], ["Last 2 Hrs", 120], ["Last 3 Hrs", 180], ["Full Day", null],
];
const shortLabel = (m) => toLabel(minToTime(m)).replace(/^0/, "");

/* Timeline. Tap or click ANYWHERE on the track and the END point jumps straight to that
   time (the start stays where it is; if you tap before the start, the start returns to the open). Drag either handle for fine control. The quick
   buttons set a window that ends at the current end point; Full Day resets it. */
function Timeline({ range, onChange, maxMin = CLOSE_MIN }) {
  const a = toMin(range.from);
  const b = Math.min(toMin(range.to), maxMin); // never show a time with no data yet (or after 15:30)
  const span = CLOSE_MIN - OPEN_MIN;
  const trackRef = useRef(null);
  const [hover, setHover] = useState(null); // minutes under the cursor
  const pos = (t) => `${((t - OPEN_MIN) / span) * 100}%`;

  const minAt = (e) => {
    const r = trackRef.current.getBoundingClientRect();
    const f = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width));
    return OPEN_MIN + Math.round((f * span) / BUCKET_MIN) * BUCKET_MIN;
  };
  const setEnd = (m) => {
    const end = Math.max(OPEN_MIN + MIN_GAP, Math.min(maxMin, m));
    const start = a <= end - MIN_GAP ? a : OPEN_MIN; // tapping before the start reads the day so far
    onChange({ from: minToTime(start), to: minToTime(end) });
  };
  const quick = (n) =>
    n == null
      ? onChange({ from: MARKET_OPEN, to: minToTime(maxMin) })
      : onChange({ from: minToTime(Math.max(OPEN_MIN, b - n)), to: range.to });
  const isActive = (n) => (n == null ? a === OPEN_MIN && b === maxMin : b - a === n);

  return (
    <div className="tp-card tp-tl">
      <div className="tp-tl-row">
        <span className="tp-tl-lab num" aria-live="polite">{shortLabel(a)}</span>
        <div
          className="tp-tl-track"
          ref={trackRef}
          onClick={(e) => { if (e.target.tagName !== "INPUT") setEnd(minAt(e)); }}
          onMouseMove={(e) => setHover(minAt(e))}
          onMouseLeave={() => setHover(null)}
        >
          <div className="tp-tl-rail" />
          <div className="tp-tl-fill" style={{ left: pos(a), width: `${((b - a) / span) * 100}%` }} />
          {maxMin < CLOSE_MIN && <div className="tp-tl-future" style={{ left: pos(maxMin), right: 0 }} title="No data yet" />}
          {hover != null && (
            <>
              <div className="tp-tl-hl" style={{ left: pos(hover) }} />
              <div className="tp-tl-hv num" style={{ left: pos(hover) }}>{shortLabel(hover)}</div>
            </>
          )}
          <input
            type="range" aria-label="Start time"
            min={OPEN_MIN} max={CLOSE_MIN} step={BUCKET_MIN} value={a}
            onChange={(e) => onChange({ from: minToTime(Math.min(+e.target.value, b - MIN_GAP)), to: range.to })}
          />
          <input
            type="range" aria-label="End time"
            min={OPEN_MIN} max={CLOSE_MIN} step={BUCKET_MIN} value={b}
            onChange={(e) => onChange({ from: range.from, to: minToTime(Math.min(maxMin, Math.max(+e.target.value, a + MIN_GAP))) })}
          />
        </div>
        <span className="tp-tl-lab end num">{shortLabel(b)}</span>
      </div>
      <div className="tp-tl-q" role="group" aria-label="Quick time ranges">
        {QUICK.map(([label, n]) => (
          <button key={label} aria-pressed={isActive(n)} onClick={() => quick(n)}>{label}</button>
        ))}
      </div>
    </div>
  );
}

/* Expiries Included: tick which F&O expiries the OI is summed over. At least one stays ticked. */
function ExpiryPicker({ date, list, active, onToggle }) {
  return (
    <div className="tp-exp" role="group" aria-label="Expiries included">
      <span className="tp-exp-l">Expiries Included</span>
      <div className="tp-exp-c">
        {list.map((id) => {
          const dd = daysTo(id, date);
          const expired = dd < 0;
          const on = active.includes(id);
          return (
            <button
              key={id}
              type="button"
              role="checkbox"
              aria-checked={on}
              disabled={expired}
              className={`tp-chk${on ? " on" : ""}`}
              title={on && active.length === 1 ? "At least one expiry stays selected" : undefined}
              onClick={() => onToggle(id)}
            >
              <i className="box"><svg viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 6.5l2.2 2.2 4.8-5.2" /></svg></i>
              <b>{fmtExp(id)}</b>
              <span>({expired ? "expired" : `${dd} day${dd === 1 ? "" : "s"}`})</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

function DateField({ value, onChange }) {
  return (
    <label className="tp-field">Trading date
      <input
        type="date" className="tp-select num" value={value} max={todayISO()}
        onChange={(e) => e.target.value && onChange(e.target.value)}
      />
    </label>
  );
}

/* ---------- STEP 2: waterfall graph (one per side) ----------------------- */
/* Reads as an equation: build-up  -  unwinding  =  net.
   Build-up rises from 0, unwinding drops from the build-up level, and the
   level it lands on IS the net; the net bar is drawn from 0 to that level. */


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

// Rounded rectangle with independent corner radii (flat edge sits on the zero line).
function barPath(x, y, w, h, tl, tr, br, bl) {
  return `M${x + tl},${y}H${x + w - tr}Q${x + w},${y} ${x + w},${y + tr}V${y + h - br}Q${x + w},${y + h} ${x + w - br},${y + h}H${x + bl}Q${x},${y + h} ${x},${y + h - bl}V${y + tl}Q${x},${y} ${x + tl},${y}Z`;
}

/* ---------- STEP 2: PUT / CALL OI change cards + Total OI -------------------- */
/* Row of three: PUT OI change | Total OI (distribution) | CALL OI change. */

const GH = 322;                 // graph height in px
const GL = 62, GR = 16;         // left (axis labels) / right margin
const IN_TOP = 74;              // top of the value band; labels above the highest bar live above it
const IN_BOT = GH - 100;        // bottom of the value band; labels under the lowest bar and the captions live below it

/* OI change chart: build-up, unwinding and net as three bars on ONE zero line, side by side.
   Build-up rises above 0, unwinding hangs below 0 (it is a negative number), net goes up or
   down by its own sign. Same data as before; only the arrangement changed. */
function OIChangeChart({ kind, d, accent, deep, soft, track, gTop, gBot, hatchA, hatchB, sector, range }) {
  const [tip, setTip] = useState(null);
  const [wrapRef, measured] = useWidth();
  const W = measured || 480; // drawn at real pixel size so type stays crisp

  const levels = [0, d.buildup, d.unwinding, d.net];
  const hi = Math.max(...levels);
  const lo = Math.min(...levels);
  const span = hi - lo || 1;
  const y = (v) => IN_TOP + ((hi - v) / span) * (IN_BOT - IN_TOP);
  const y0 = y(0);
  const step = niceStep(span / 4);
  const ticks = [];
  for (let k = Math.ceil(lo / step - 1e-9); k * step <= hi + 1e-9; k++) ticks.push(k * step);

  const plotW = W - GL - GR;
  const bw = Math.max(44, Math.min(72, plotW * 0.14));
  const gap = Math.max(24, Math.min(38, plotW * 0.05));
  const x0 = GL + (plotW - (bw * 3 + gap * 2)) / 2;
  const vfs = bw + gap >= 104 ? 17 : bw + gap >= 90 ? 15 : 13.5; // value font shrinks if the bars get close
  const cfs = bw + gap >= 94 ? 13 : 11.5; // so do the Build-up / Unwinding / Net captions
  const xs = [0, 1, 2].map((i) => x0 + i * (bw + gap) + bw / 2);

  const nk = NET[kind === "PUT" ? "put" : "call"];
  const bars = [
    { key: "buildup", name: `${kind} OI build-up`, cap: "Build-up", x: xs[0], val: d.buildup,
      pct: pctChange(d.prev + d.buildup, d.prev), fill: `url(#gb-${kind})`, tone: deep },
    { key: "unwinding", name: `${kind} OI unwinding`, cap: "Unwinding", x: xs[1], val: d.unwinding,
      pct: pctChange(d.prev + d.unwinding, d.prev), fill: `url(#hatch-${kind})`, tone: deep },
    { key: "net", name: `Net ${kind} OI`, cap: "Net", x: xs[2], val: d.net,
      pct: d.pct, fill: d.net < 0 ? `url(#nhatch-${kind})` : `url(#gn-${kind})`, tone: nk.text },
  ].map((b) => {
    const neg = b.val < 0;
    const h = Math.max(Math.abs(y(b.val) - y0), b.key === "unwinding" ? 12 : 7);
    return { ...b, neg, h, tipY: neg ? y0 + h : y0 - h };
  });

  const show = (e, b) => {
    const box = wrapRef.current.getBoundingClientRect();
    setTip({ b, x: e.clientX - box.left, y: e.clientY - box.top, w: box.width });
  };

  const label = (b, i) => {
    const arrow = b.key === "net" ? (d.net > 0 ? "\u25B2 " : d.net < 0 ? "\u25BC " : "") : "";
    const ptxt = fmtPct(b.pct);
    const pw = ptxt.length * 6.8 + 16;
    const pillY = b.neg ? b.tipY + 8 : b.tipY - 27;
    const valY = b.neg ? b.tipY + 46 : b.tipY - 34;
    return (
      <g key={`c-${b.key}`} className="tp-fade" style={{ animationDelay: `${0.35 + i * 0.12}s` }} pointerEvents="none">
        <text x={b.x} y={valY} textAnchor="middle" fontSize={vfs} fontWeight="800" fill={b.tone}>
          {arrow}{fmtINR(b.val, { sign: true })}
        </text>
        <rect x={b.x - pw / 2} y={pillY} width={pw} height="19" rx="9.5" fill={soft} />
        <text x={b.x} y={pillY + 13.5} textAnchor="middle" fontSize="11.5" fontWeight="700" fill={b.tone}>{ptxt}</text>
      </g>
    );
  };

  return (
    <div className="tp-panel">
      <div className="tp-gwrap" ref={wrapRef} onMouseLeave={() => setTip(null)}>
        <svg width={W} height={GH} viewBox={`0 0 ${W} ${GH}`} role="img"
          aria-label={`${kind} OI for ${sector}: build-up ${fmtINR(d.buildup, { sign: true })}, unwinding ${fmtINR(d.unwinding)}, net ${fmtINR(d.net, { sign: true })}`}>
          <defs>
            <linearGradient id={`gb-${kind}`} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stopColor={gTop} /><stop offset="1" stopColor={gBot} />
            </linearGradient>
            <linearGradient id={`gn-${kind}`} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stopColor={nk.top} /><stop offset="1" stopColor={nk.base} />
            </linearGradient>
            <pattern id={`nhatch-${kind}`} patternUnits="userSpaceOnUse" width="16" height="16" patternTransform="rotate(45)">
              <rect width="16" height="16" fill={nk.hatchA} />
              <rect width="8" height="16" fill={nk.hatchB} />
            </pattern>
            <filter id={`nglow-${kind}`} x="-40%" y="-20%" width="180%" height="150%">
              <feDropShadow dx="0" dy="3" stdDeviation="5" floodColor={nk.glow} floodOpacity="0.45" />
            </filter>
            <pattern id={`hatch-${kind}`} patternUnits="userSpaceOnUse" width="16" height="16" patternTransform="rotate(45)">
              <rect width="16" height="16" fill={hatchA} />
              <rect width="8" height="16" fill={hatchB} />
            </pattern>
          </defs>

          {/* zones: above the zero line adds OI, below reduces it */}
          <rect x={GL} y={IN_TOP - 70} width={plotW} height={y0 - (IN_TOP - 70)} fill={accent} fillOpacity="0.035" />
          {lo < 0 && <rect x={GL} y={y0} width={plotW} height={IN_BOT - y0 + 64} fill={COLORS.ink} fillOpacity="0.035" />}

          {tip && <rect x={tip.b.x - bw / 2 - gap / 2} y={IN_TOP - 70} width={bw + gap} height={IN_BOT - IN_TOP + 140} rx="10" fill="#fff" fillOpacity="0.85" stroke={COLORS.line} />}

          {ticks.map((t) => t !== 0 && (
            <g key={t}>
              <line x1={GL} x2={W - GR} y1={y(t)} y2={y(t)} stroke="#D5DBE6" strokeDasharray="2 5" />
              <text x={GL - 10} y={y(t) + 4} textAnchor="end" fontSize="11" fill={COLORS.mute}>{fmtINR(t)}</text>
            </g>
          ))}

          {bars.map((b, i) => {
            const r = Math.min(12, b.h / 2);
            const x = b.x - bw / 2;
            const dPath = b.neg ? barPath(x, y0, bw, b.h, 0, 0, r, r) : barPath(x, y0 - b.h, bw, b.h, r, r, 0, 0);
            return (
              <g key={b.key} className="tp-g-bar" opacity={tip && tip.b.key !== b.key ? 0.5 : 1}
                onMouseEnter={(e) => show(e, b)} onMouseMove={(e) => show(e, b)}>
                <g className="tp-grow" style={{ transformOrigin: `50% ${b.neg ? "0%" : "100%"}`, animationDelay: `${i * 0.12}s` }}>
                  <path d={dPath} fill={b.fill} filter={b.key === "net" && b.neg ? `url(#nglow-${kind})` : undefined} />
                </g>
                <rect x={b.x - bw / 2 - gap / 2} y={IN_TOP - 70} width={bw + gap} height={IN_BOT - IN_TOP + 140} fill="transparent" />
              </g>
            );
          })}

          <line x1={GL} x2={W - GR} y1={y0} y2={y0} stroke={COLORS.ink} strokeWidth="1.6" />
          <text x={GL - 10} y={y0 + 4} textAnchor="end" fontSize="11" fontWeight="700" fill={COLORS.ink}>0</text>

          {bars.map(label)}

          {bars.map((b) => (
            <text key={`l-${b.key}`} x={b.x} y={GH - 18} textAnchor="middle" fontSize={cfs} fontWeight="700" fill={COLORS.ink}>{b.cap}</text>
          ))}
        </svg>

        {tip && (
          <div className="tp-tip" style={{
            left: tip.x, top: tip.y,
            transform: `translate(${tip.x > tip.w * 0.55 ? "calc(-100% - 16px)" : "16px"}, 14px)`,
          }}>
            <b><i style={{ background: tip.b.tone }} />{tip.b.name}</b>
            <strong className="num">{fmtINR(tip.b.val, { sign: true })}</strong>
            <span className="num" style={{ color: tip.b.tone, fontWeight: 600 }}>{fmtPct(tip.b.pct)}</span>
            <span> of previous-day OI</span>
            <hr />
            <div className="num">{rangeText(range)}</div>
            <div>{sector} sector</div>
          </div>
        )}
      </div>
    </div>
  );
}

function OICard({ side, d, sector, range, focus }) {
  const isPut = side === "put";
  const kind = isPut ? "PUT" : "CALL";
  const accent = isPut ? S1.put : S1.call;
  const deep = isPut ? S1.putText : S1.callText;
  const soft = isPut ? S1.putSoft : S1.callSoft;
  const track = isPut ? S1.putTrack : S1.callTrack;
  const hatchA = isPut ? S1.putHatchA : S1.callHatchA;
  const hatchB = isPut ? S1.putHatchB : S1.callHatchB;
  const gTop = isPut ? "#00DC96" : "#FF6B87";
  const gBot = isPut ? "#00B377" : "#FF1F4D";
  const gross = d.buildup + Math.abs(d.unwinding);
  const bShare = gross > 0 ? (d.buildup / gross) * 100 : 0;
  const arrow = d.pct > 0 ? "\u25B2 " : d.pct < 0 ? "\u25BC " : "";
  return (
    <section className={`tp-card tp-oi${focus ? " is-focus" : ""}`} style={{ "--accent": accent }}>
      <div className="tp-oi-h">
        <div>
          <h2 className="tp-oi-t"><i />{kind} OI change</h2>
        </div>
        <div className="tp-oi-p num" style={{ color: deep }}>
          {arrow}{fmtPct(d.pct)}
        </div>
      </div>
      <OIChangeChart kind={kind} d={d} accent={accent} deep={deep} soft={soft} track={track} gTop={gTop} gBot={gBot} hatchA={hatchA} hatchB={hatchB} sector={sector} range={range} />
      {gross > 0 && (
        <div className="tp-comp num">
          <div className="tp-comp-t">
            <span><i className="tp-dot" style={{ "--mk": accent }} />Build-up <b>{bShare.toFixed(1)}%</b></span>
            <span className="tp-gross" style={{ background: `${accent}14`, border: `1px solid ${accent}4D`, boxShadow: `0 4px 14px ${accent}1F` }}>
              <svg width="20" height="20" viewBox="0 0 20 20" aria-hidden="true">
                <rect x="2" y="9" width="4" height="9" rx="1.5" fill={accent} fillOpacity="0.55" />
                <rect x="8" y="3" width="4" height="15" rx="1.5" fill={accent} />
                <rect x="14" y="6" width="4" height="12" rx="1.5" fill={accent} fillOpacity="0.75" />
              </svg>
              <span className="tp-gross-t"><em>Gross OI activity</em><b style={{ color: deep }}>{fmtINR(gross)}</b></span>
            </span>
            <span>Unwinding <b>{(100 - bShare).toFixed(1)}%</b><i className="tp-dot ghost" style={{ "--mka": hatchA, "--mkb": hatchB }} /></span>
          </div>
          <div className="tp-comp-bar" aria-hidden="true">
            <span style={{ width: `${bShare}%`, background: `linear-gradient(90deg, ${gBot}, ${gTop})` }} />
            <span style={{ width: `${100 - bShare}%`, background: `repeating-linear-gradient(135deg, ${hatchA} 0 6px, ${hatchB} 6px 12px)` }} />
          </div>
        </div>
      )}
      <div className="tp-strip num" style={{ "--accent": accent }}>
        <div className="tp-cell">
          <div className="tp-cell-l"><i className="tp-dot" style={{ "--mk": accent }} />Build-up</div>
          <div className="tp-cell-v">{fmtINR(d.buildup, { sign: true })}</div>
        </div>
        <div className="tp-cell">
          <div className="tp-cell-l"><i className="tp-dot ghost" style={{ "--mka": hatchA, "--mkb": hatchB }} />Unwinding</div>
          <div className="tp-cell-v">{fmtINR(d.unwinding, { sign: true })}</div>
        </div>
        <div className="tp-cell net">
          <div className="tp-cell-l">Net</div>
          <div className="tp-cell-v">{fmtINR(d.net, { sign: true })}</div>
        </div>
        <div className="tp-cell">
          <div className="tp-cell-l">Change</div>
          <div className="tp-cell-v" style={{ color: deep }}>{arrow}{fmtPct(d.pct)}</div>
        </div>
      </div>
    </section>
  );
}

function DistributionCard({ sector, d, range }) {
  const [hot, setHot] = useState(null);
  const put = d.put.cur;
  const call = d.call.cur;
  const total = put + call;
  const pShare = total > 0 ? put / total : 0;

  const DW = 340, DH = 230, cx = 170, cy = 115, R = 70, SW = 32;
  const C = 2 * Math.PI * R;
  const gap = put > 0 && call > 0 ? 3 : 0;
  const segs = [
    { key: "put", name: "Bulls Total OI", val: put, share: pShare, color: COLORS.green, text: S1.putText, start: 0 },
    { key: "call", name: "Bears Total OI", val: call, share: 1 - pShare, color: COLORS.red, text: S1.callText, start: pShare },
  ];
  const active = segs.find((g) => g.key === hot);

  const leader = (g) => {
    if (g.share <= 0) return null;
    const th = (g.start + g.share / 2) * 2 * Math.PI;
    const sx = -Math.sin(th), sy = -Math.cos(th); // mirrored: the green (Bulls) share sits on the left
    const r1 = R + SW / 2 + 3, r2 = R + SW / 2 + 17;
    const dir = sx >= 0 ? 1 : -1;
    const p2 = [cx + r2 * sx, cy + r2 * sy];
    const p3 = [p2[0] + dir * 14, p2[1]];
    return (
      <g key={`ld-${g.key}`}>
        <polyline fill="none" stroke={g.color} strokeOpacity="0.6"
          points={`${cx + r1 * sx},${cy + r1 * sy} ${p2[0]},${p2[1]} ${p3[0]},${p3[1]}`} />
        <text x={p3[0] + dir * 5} y={p3[1] + 4} fontSize="12" fill={COLORS.mute}
          textAnchor={dir > 0 ? "start" : "end"}>{(g.share * 100).toFixed(2)}%</text>
      </g>
    );
  };

  return (
    <section className="tp-card tp-pc tp-dist" aria-label={`${sector} distribution of PUT and CALL OI`}>
      <h2 className="tp-pc-t">Distribution</h2>
      <div className="tp-panel tp-dist-panel">
        <div className="tp-np-legend">
          <span><i className="sw" style={{ background: COLORS.green }} />Bulls Total OI</span>
          <span><i className="sw" style={{ background: COLORS.red }} />Bears Total OI</span>
        </div>
        <svg width={DW} height={DH} viewBox={`0 0 ${DW} ${DH}`} role="img" style={{ maxWidth: "100%", height: "auto" }}
          aria-label={`PUT ${fmtINR(put)} versus CALL ${fmtINR(call)}`} onMouseLeave={() => setHot(null)}>
          <circle cx={cx} cy={cy} r={R} fill="none" stroke={COLORS.line} strokeWidth={SW} />
          {segs.map((g) => {
            const len = Math.max(0, C * g.share - gap);
            return (
              <circle key={g.key} className="tp-seg-arc" cx={cx} cy={cy} r={R} fill="none" stroke={g.color}
                strokeWidth={hot === g.key ? SW + 6 : SW}
                strokeDasharray={`${len} ${C - len}`}
                strokeDashoffset={-(g.start * C + gap / 2)}
                transform={`translate(${cx} 0) scale(-1 1) translate(${-cx} 0) rotate(-90 ${cx} ${cy})`}
                opacity={hot && hot !== g.key ? 0.5 : 1}
                onMouseEnter={() => setHot(g.key)} />
            );
          })}
          {segs.map(leader)}
          <text x={cx} y={cy - 6} textAnchor="middle" fontSize="11.5" fill={COLORS.mute}>{active ? active.name : "Total OI"}</text>
          <text x={cx} y={cy + 16} textAnchor="middle" fontSize="17" fontWeight="700" fill={active ? active.text : COLORS.ink}>
            {fmtINR(active ? active.val : total)}
          </text>
        </svg>
      </div>
      <div className="tp-dist-sides">
        {[
          ["put", "Total Bulls OI", "PUT OI", put, d.put.pct, COLORS.green],
          ["call", "Total Bears OI", "CALL OI", call, d.call.pct, COLORS.red],
        ].map(([k, title, sub, val, chg, col]) => (
          <div key={k}>
            <div className="tp-dist-t" style={{ color: col }}>{title}</div>
            <div className="tp-dist-s">{sub}</div>
            <div className={`tp-dist-pill num ${k}`}>{fmtINR(val)}</div>
            {chg != null && (
              <div className="tp-dist-chg num" style={{ background: col }}>
                {chg > 0 ? "\u25B2 " : chg < 0 ? "\u25BC " : ""}{chg > 0 ? "+" : ""}{chg.toFixed(2)}%
              </div>
            )}
          </div>
        ))}
      </div>
    </section>
  );
}

/* ---------- STEP 3: intraday PUT vs CALL OI movement ---------------------- */
/* Sector-level only. One line per side: how the sector's OI change built up
   through the day. Toggle between % of previous-day OI and rupee value. */

const IH = 340;
const xTime = (m) => minToTime(m);

/* Day range for one side: a bar from the day's LOW (left) to its PEAK (right), a marker where
   the LATEST value sits, a 0 tick when the range crosses zero, and the Latest value as a badge. */
function RangeBlock({ g, pts, fmtV }) {
  const isPut = g.k === "put";
  const hi = g.arr[g.e.mx];
  const lo = g.arr[g.e.mn];
  const last = g.arr[g.e.last];
  const span = hi - lo;
  const pos = (v) => (span > 0 ? ((v - lo) / span) * 100 : 50);
  const showZero = lo < 0 && hi > 0;
  const lp = Math.min(94, Math.max(6, pos(last)));
  const arrow = last > 0 ? "\u25B2 " : last < 0 ? "\u25BC " : "";
  return (
    <div className="tp-rg">
      <div className="tp-rg-h">
        <span className="tp-rg-t"><i className="tp-dot" style={{ "--mk": g.c }} />{g.label} through the day</span>
        <span className="tp-rg-latest" style={{ background: isPut ? COLORS.green : COLORS.red }}>Latest {arrow}{fmtV(last)}</span>
      </div>
      <div className="tp-rg-body">
        <div className="tp-rg-mklab" style={{ left: `${lp}%`, color: g.t }}>at {pts[g.e.last].t}</div>
        <div className="tp-rg-track" style={{ background: isPut ? "#E4F7EE" : "#FFE6EB" }}>
          <div className="tp-rg-fill" style={{ width: `${pos(last)}%`, background: isPut ? "linear-gradient(90deg,#00B377,#00DC96)" : "linear-gradient(90deg,#FF1F4D,#FF6B87)" }} />
          {showZero && <div className="tp-rg-zero" style={{ left: `${pos(0)}%` }} />}
        </div>
        <div className="tp-rg-mk" style={{ left: `${pos(last)}%`, borderColor: g.c }} />
        {showZero && <div className="tp-rg-zl" style={{ left: `${pos(0)}%` }}>0</div>}
      </div>
      <div className="tp-rg-ends">
        <div><span>Low</span><b>{fmtV(lo)}</b><small>at {pts[g.e.mn].t}</small></div>
        <div className="r"><span>Peak</span><b>{fmtV(hi)}</b><small>at {pts[g.e.mx].t}</small></div>
      </div>
    </div>
  );
}

function IntradayCard({ sector, range, date, expiries, d, intradayApiUrl, tick }) {
  const expKey = expiries.join(",");
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [mode, setMode] = useState("pct");
  const [hoverRaw, setHover] = useState(null);
  const [wrapRef, measured] = useWidth();

  useEffect(() => {
    let live = true;
    setLoading(true);
    setError(null);
    fetchSectorIntraday({ sector, ...range, date, expiries: expKey.split(",") }, intradayApiUrl)
      .then((r) => live && setData(r))
      .catch((e) => live && setError(e.message))
      .finally(() => live && setLoading(false));
    return () => { live = false; };
  }, [sector, range, date, expKey, intradayApiUrl, tick]);

  const W = measured || 640;
  const MR = W < 560 ? 78 : 96, MT = 16, MB = 32;
  const plotH = IH - MT - MB;
  // Buckets the backend had no snapshot for come as null: they are left out and the line breaks there (no interpolation).
  const pts = data ? data.points.filter((p) => p.put != null && p.call != null) : [];
  const n = pts.length;
  const hover = hoverRaw && hoverRaw.i < n ? hoverRaw : null;
  const t0 = toMin(range.from), t1 = toMin(range.to);

  const conv = (v, prev) => (mode === "pct" ? (prev > 0 ? (v / prev) * 100 : 0) : v);
  const put = pts.map((p) => conv(p.put, d.put.prev));
  const call = pts.map((p) => conv(p.call, d.call.prev));
  const fmtV = (v) => (mode === "pct" ? fmtPct(v) : fmtINR(v, { sign: true }));
  const fmtAx = (v) => (v === 0 ? "0" : mode === "pct" ? `${v > 0 ? "+" : ""}${Number(v.toFixed(2))}%` : fmtINR(v, { sign: true }));

  let hi = Math.max(0, ...put, ...call), lo = Math.min(0, ...put, ...call);
  const sp = hi - lo || 1;
  hi += sp * 0.08; lo -= sp * 0.08;
  const ML = Math.max(56, 16 + 7 * Math.max(fmtAx(hi).length, fmtAx(lo).length)); // y labels never clipped
  const plotW = W - ML - MR;
  const yy = (v) => MT + ((hi - v) / (hi - lo)) * plotH;
  const xx = (i) => ML + ((toMin(pts[i].t) - t0) / Math.max(1, t1 - t0)) * plotW;
  const brk = (i) => i === 0 || toMin(pts[i].t) - toMin(pts[i - 1].t) > MAX_JOIN_MIN;
  const line = (arr) => arr.map((v, i) => `${brk(i) ? "M" : "L"}${xx(i).toFixed(1)},${yy(v).toFixed(1)}`).join("");
  const area = (arr) => {
    let d = "", s0 = 0;
    for (let i = 0; i <= n; i++) {
      if (i === n || (i > 0 && brk(i))) {
        d += `M${xx(s0).toFixed(1)},${yy(0).toFixed(1)}`;
        for (let k = s0; k < i; k++) d += `L${xx(k).toFixed(1)},${yy(arr[k]).toFixed(1)}`;
        d += `L${xx(i - 1).toFixed(1)},${yy(0).toFixed(1)}Z`;
        s0 = i;
      }
    }
    return n ? d : "";
  };

  const step = niceStep((hi - lo) / 4);
  const yTicks = [];
  if (n) for (let k = Math.ceil(lo / step - 1e-9); k * step <= hi + 1e-9; k++) yTicks.push(k * step);
  const xs = t1 - t0 >= 180 ? 60 : t1 - t0 >= 90 ? 30 : 15;
  const xTicks = [];
  for (let m = t0; m <= t1; m += xs) xTicks.push(m);

  const onMove = (e) => {
    if (!n) return;
    const box = e.currentTarget.getBoundingClientRect();
    const tm = t0 + ((e.clientX - box.left) / box.width) * (t1 - t0);
    let best = 0;
    for (let i = 1; i < n; i++) if (Math.abs(toMin(pts[i].t) - tm) < Math.abs(toMin(pts[best].t) - tm)) best = i;
    const wb = wrapRef.current.getBoundingClientRect();
    setHover({ i: best, x: e.clientX - wb.left, w: wb.width });
  };

  // end-of-line value chips, nudged apart if the two lines finish close together
  let chips = [];
  if (n) {
    const ends = [
      { k: "put", v: put[n - 1], y: yy(put[n - 1]), c: S1.put },
      { k: "call", v: call[n - 1], y: yy(call[n - 1]), c: S1.call },
    ].sort((a, b) => a.y - b.y);
    if (ends[1].y - ends[0].y < 24) {
      const mid = (ends[0].y + ends[1].y) / 2;
      ends[0].y = mid - 12; ends[1].y = mid + 12;
    }
    chips = ends;
  }

  const ext = (arr) => {
    const from = n > 1 ? 1 : 0; // index 0 is the zero baseline
    let mx = from, mn = from;
    for (let i = from; i < n; i++) { if (arr[i] > arr[mx]) mx = i; if (arr[i] < arr[mn]) mn = i; }
    return { mx, mn, last: n - 1 };
  };
  const groups = n ? [
    { k: "put", label: "PUT OI", c: S1.put, t: S1.putText, arr: put, e: ext(put) },
    { k: "call", label: "CALL OI", c: S1.call, t: S1.callText, arr: call, e: ext(call) },
  ] : [];

  return (
    <section className="tp-card tp-ix" aria-label={`${sector} intraday OI movement`}>
      <div className="tp-ix-h">
        <div>
          <h2 className="tp-ix-t">Intraday OI movement</h2>
        </div>
        <div className="tp-seg" role="group" aria-label="Chart unit">
          <button aria-pressed={mode === "pct"} onClick={() => setMode("pct")}>Change %</button>
          <button aria-pressed={mode === "val"} onClick={() => setMode("val")} title="Net OI change, in shares">OI (shares)</button>
        </div>
      </div>
      <div className="tp-ix-legend">
        <span><i style={{ "--c": S1.put }} />PUT OI</span>
        <span><i style={{ "--c": S1.call }} />CALL OI</span>
      </div>

      <div className="tp-panel" style={{ opacity: loading && n ? 0.6 : 1, transition: "opacity .15s" }}>
        <div className="tp-gwrap" ref={wrapRef} onMouseLeave={() => setHover(null)} style={{ minHeight: IH }}>
          {error ? (
            <div className="tp-note tp-err">Could not load intraday OI. {error}. Change the time range to retry.</div>
          ) : !n ? (
            <div className="tp-note">Loading intraday OI...</div>
          ) : (
            <svg width={W} height={IH} viewBox={`0 0 ${W} ${IH}`} role="img"
              aria-label={`${sector} PUT and CALL OI change through the day. PUT ends ${fmtV(put[n - 1])}, CALL ends ${fmtV(call[n - 1])}`}>
              <defs>
                <linearGradient id="ix-put" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={S1.put} stopOpacity="0.16" /><stop offset="1" stopColor={S1.put} stopOpacity="0" /></linearGradient>
                <linearGradient id="ix-call" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={S1.call} stopOpacity="0.14" /><stop offset="1" stopColor={S1.call} stopOpacity="0" /></linearGradient>
              </defs>

              {yTicks.map((t) => t !== 0 && (
                <g key={t}>
                  <line x1={ML} x2={ML + plotW} y1={yy(t)} y2={yy(t)} stroke="#E3E8F0" />
                  <text x={ML - 10} y={yy(t) + 4} textAnchor="end" fontSize="11" fill={COLORS.mute}>{fmtAx(t)}</text>
                </g>
              ))}
              <line x1={ML} x2={ML + plotW} y1={yy(0)} y2={yy(0)} stroke="#8C95A6" />
              <text x={ML - 10} y={yy(0) + 4} textAnchor="end" fontSize="11" fontWeight="700" fill={COLORS.ink}>0</text>

              {xTicks.map((m) => (
                <text key={m} x={ML + ((m - t0) / Math.max(1, t1 - t0)) * plotW} y={IH - 10}
                  textAnchor={m === t0 ? "start" : "middle"} fontSize="11" fill={COLORS.mute}>{xTime(m)}</text>
              ))}

              <path d={area(put)} fill="url(#ix-put)" />
              <path d={area(call)} fill="url(#ix-call)" />
              <path d={line(call)} fill="none" stroke={S1.call} strokeWidth="2.2" strokeLinejoin="round" strokeLinecap="round" />
              <path d={line(put)} fill="none" stroke={S1.put} strokeWidth="2.2" strokeLinejoin="round" strokeLinecap="round" />

              {hover && (
                <g pointerEvents="none">
                  <line x1={xx(hover.i)} x2={xx(hover.i)} y1={MT} y2={MT + plotH} stroke={COLORS.ink} strokeOpacity="0.35" strokeDasharray="3 3" />
                  <circle cx={xx(hover.i)} cy={yy(put[hover.i])} r="5" fill="#fff" stroke={S1.put} strokeWidth="2.5" />
                  <circle cx={xx(hover.i)} cy={yy(call[hover.i])} r="5" fill="#fff" stroke={S1.call} strokeWidth="2.5" />
                </g>
              )}

              <circle cx={xx(n - 1)} cy={yy(put[n - 1])} r="4" fill={S1.put} />
              <circle cx={xx(n - 1)} cy={yy(call[n - 1])} r="4" fill={S1.call} />
              {chips.map((c) => (
                <g key={c.k} pointerEvents="none">
                  <rect x={ML + plotW + 10} y={c.y - 11} width={MR - 14} height="22" rx="11" fill={c.c} />
                  <text x={ML + plotW + 10 + (MR - 14) / 2} y={c.y + 4} textAnchor="middle" fontSize="11.5" fontWeight="700" fill="#fff">{fmtV(c.v)}</text>
                </g>
              ))}

              <rect x={ML} y={MT} width={plotW} height={plotH} fill="transparent" onMouseMove={onMove} onMouseEnter={onMove} />
            </svg>
          )}

          {hover && n > 0 && (
            <div className="tp-tip" style={{
              left: hover.x, top: 28,
              transform: `translateX(${hover.x > hover.w * 0.6 ? "calc(-100% - 16px)" : "16px"})`,
            }}>
              <b>{pts[hover.i].t}</b>
              <hr />
              {groups.map((g) => (
                <div key={g.k} className="num" style={{ display: "flex", justifyContent: "space-between", gap: 14 }}>
                  <span style={{ color: g.t, fontWeight: 700 }}>{g.label}</span>
                  <span>
                    <b style={{ display: "inline" }}>{fmtINR(pts[hover.i][g.k], { sign: true })}</b>
                    {" "}({fmtPct((pts[hover.i][g.k] / d[g.k].prev) * 100)})
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {n > 0 && (
        <div className="tp-ix-stats num">
          {groups.map((g) => (
            <RangeBlock key={g.k} g={g} pts={pts} fmtV={fmtV} />
          ))}
        </div>
      )}
    </section>
  );
}

/* ---------- STEP 2: selected sector ------------------------------------- */
/* STEP 3 HOOK: individual stock OI will be opened from this screen later,
   with the same { sector, range, date }. Nothing stock-level exists here. */

function SectorDetail({ sector, entry, range, date, expiries, detailApiUrl, intradayApiUrl, tick }) {
  const expKey = expiries.join(",");
  const [agg, setAgg] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    let live = true;
    setLoading(true);
    setError(null);
    fetchSectorDetail({ sector, ...range, date, expiries: expKey.split(",") }, detailApiUrl)
      .then((a) => live && setAgg(a))
      .catch((e) => live && setError(e.message))
      .finally(() => live && setLoading(false));
    return () => { live = false; };
  }, [sector, range, date, expKey, detailApiUrl, tick]);

  const d = useMemo(() => (agg ? computeSectorDetail(agg) : null), [agg]);

  return (
    <>
      <div className="tp-d-head">
        <div>
          <h2 className="tp-d-title"><SectorLogo name={sector} className="tp-d-logo" />{sector}<span>Sector OI analytics</span></h2>
        </div>
      </div>

      {error ? (
        <div className="tp-card tp-note tp-err">Could not load {sector} OI. {error}. Check the data source and change the time range to retry.</div>
      ) : !d ? (
        <div className="tp-card tp-note">Loading {sector} OI...</div>
      ) : (
        <div style={{ opacity: loading ? 0.6 : 1, transition: "opacity .15s" }}>
        <div className="tp-trio">
          <OICard side="put" d={d.put} sector={sector} range={range} focus={entry === "put"} />
          <DistributionCard sector={sector} d={d} range={range} />
          <OICard side="call" d={d.call} sector={sector} range={range} focus={entry === "call"} />
        </div>
        <IntradayCard sector={sector} range={range} date={date} expiries={expiries} d={d} intradayApiUrl={intradayApiUrl} tick={tick} />
        </div>
      )}
    </>
  );
}

/* ---------- PAGE --------------------------------------------------------- */

// Live: 09:15 -> the newest bucket that can exist (the response's asOf then trims it to the newest stored one).
// Past day: the full session 09:15 -> 15:30.
const getCurrentMarketRange = (selectedDate) => {
  if (selectedDate !== todayISO()) return { from: MARKET_OPEN, to: MARKET_CLOSE };
  return { from: MARKET_OPEN, to: minToTime(Math.max(OPEN_MIN + BUCKET_MIN, bucketNow())) };
};

export default function SectorialOI({ apiUrl = API_URL, detailApiUrl = DETAIL_API_URL, intradayApiUrl = INTRADAY_API_URL } = {}) {
  const [date, setDate] = useState(latestTradingDate);
  const [range, setRange] = useState(() => getCurrentMarketRange(date));
  const showDate = (v) => { setDate(v); setRange(getCurrentMarketRange(v)); };
  useFollowSession(date, showDate);
  const [expList, setExpList] = useState([]); // expiries offered: only the live stored list, never placeholders
  const [expiries, setExpiries] = useState([]); // ids of the expiries included (none = all)
  const [expLoaded, setExpLoaded] = useState(false); // the OI is requested once, after the expiry list is known
  const [tick, setTick] = useState(0); // re-reads today's data when the range itself does not move
  const [order, setOrder] = useState("ranked");
  const [view, setView] = useState("bull"); // "bull": LONG SECTOR | "bear": SHORT SECTOR | "mix": LONG + SHORT
  const [selected, setSelected] = useState(null); // { sector, entry: "put" | "call" } -> Step 2
  const [raw, setRaw] = useState([]);
  const [rawFor, setRawFor] = useState(""); // the date / expiries / range start that `raw` belongs to
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const detailRef = useRef(null);

  // Expiries that have not expired on the chosen date; the selection is limited to those, and never empty.
  // Hardcoded expiries go stale after they expire; load the live list from the stored stock-option OI.
  useEffect(() => {
    let live = true;
    apiClient.get("/api/expiries")
      .then((res) => {
        const ids = (res.data?.expiries || []).map((e) => e.date).filter(Boolean);
        if (live && ids.length) {
          setExpList(ids);
          setExpiries(ids);
        }
      })
      .catch(() => {}) // no list: the OI is requested without an expiry filter
      .finally(() => { if (live) setExpLoaded(true); });
    return () => { live = false; };
  }, []);

  const liveExp = useMemo(() => expList.filter((id) => daysTo(id, date) >= 0), [expList, date]);
  const activeExp = useMemo(() => {
    const a = expiries.filter((id) => liveExp.includes(id));
    // nothing live: send no filter (all expiries) rather than expired ones that match no data
    return a.length ? a : liveExp;
  }, [expiries, liveExp]);
  const expKey = activeExp.join(",");
  const toggleExp = (id) => {
    const on = activeExp.includes(id);
    if (on && activeExp.length === 1) return; // keep at least one
    const next = on ? activeExp.filter((x) => x !== id) : [...activeExp, id];
    setExpiries(expList.filter((x) => next.includes(x)));
  };

  // Bring the selected sector's analytics into view just below the chart.
  useEffect(() => {
    if (selected && detailRef.current) {
      detailRef.current.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }, [selected]);

  const rangeRef = useRef(range);
  useEffect(() => { rangeRef.current = range; }, [range]);

  useEffect(() => {
    const todayStr = todayISO();
    if (date !== todayStr) return;
    let last = getCurrentMarketRange(date), n = 0;
    const interval = setInterval(() => {
      const prev = last;
      const next = getCurrentMarketRange(date);
      last = next;
      n += 1;
      // Follow the clock only while the user is on the live range; never undo a range they picked.
      const r = rangeRef.current;
      if (r.from === prev.from && r.to === prev.to && (r.from !== next.from || r.to !== next.to)) { setRange(next); return; }
      // The range stays put (a custom / quick range, or 09:15 - 15:30 after the close): re-read it anyway. After the
      // close only the final OI is still to come (closing pass from 15:45), so check every 5 minutes until 17:00.
      const m = istNowMin();
      if (document.hidden || m < OPEN_MIN || m > FINAL_BY_MIN || (m > CLOSE_MIN && n % 5)) return;
      setTick((t) => t + 1);
    }, 60000);
    return () => clearInterval(interval);
  }, [date]);

  // The slider moves `range` on every step; the APIs get it only once dragging has paused.
  const [queryRange, setQueryRange] = useState(range);
  useEffect(() => {
    const t = setTimeout(() => setQueryRange(range), 400);
    return () => clearTimeout(t);
  }, [range]);

  useEffect(() => {
    if (!expLoaded) return undefined;
    let live = true;
    // Today before 09:15 the window is empty (from = to): nothing stored yet, and the API rejects it.
    if (toMin(queryRange.to) <= toMin(queryRange.from)) {
      setRaw([]);
      setError(null);
      setLoading(false);
      return;
    }
    setLoading(true);
    const queryKey = `${date}|${expKey}|${queryRange.from}`;
    fetchSectorOI({ ...queryRange, date, expiries: expKey.split(",") }, apiUrl)
      .then((d) => { if (live) { setRaw(d); setRawFor(queryKey); setError(null); } })
      .catch((e) => live && setError(e.message))
      .finally(() => live && setLoading(false));
    return () => { live = false; };
  }, [queryRange, date, expKey, apiUrl, expLoaded, tick]);

  const rows = useMemo(() => computeSectors(raw), [raw]);
  // "Data as of" = the snapshot the backend actually used. Live: the timeline's right end stops there.
  const asOf = raw && raw.length ? raw[0].asOf : null;
  const isLive = date === todayISO();
  const asOfMin = asOf ? toMin(new Date(asOf).toLocaleTimeString("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hourCycle: "h23" })) : null;
  const maxMin = isLive ? Math.min(bucketNow(), asOfMin ?? bucketNow()) : CLOSE_MIN;
  const columns = useMemo(() => buildColumns(rows, order, view), [rows, order, view]);
  const green = useMemo(() => buildGreen([...rows]), [rows]);
  const red = useMemo(() => buildRed([...rows]), [rows]);
  const callUp = useMemo(() => buildCallBuild([...rows]), [rows]);
  const putDown = useMemo(() => buildPutUnwind([...rows]), [rows]);

  const textOf = (k) => (k === "put" ? S1.putText : S1.callText);
  const nameOf = (k) => (k === "put" ? "PUT" : "CALL");
  // four summary tiles, mirroring the chart: top side first, bottom side second
  const flat = columns.flatMap((c) => c.slots || [c]);
  const ups = flat.filter((c) => c.up).map((c) => c.up);
  const downs = flat.filter((c) => c.down).map((c) => c.down);
  const best = ups.reduce((m, it) => (!m || pctOfItem(it) > pctOfItem(m) ? it : m), null);
  const deep = downs.reduce((m, it) => (!m || pctOfItem(it) < pctOfItem(m) ? it : m), null);
  const tileOf = (l, it) => ({ l, r: it && it.row, v: it && pctOfItem(it), c: it ? textOf(it.kind) : COLORS.mute, tag: it ? nameOf(it.kind) : "" });
  const tiles = view === "bull"
    ? [
        { l: "PUT OI RISING SECTORS", n: green.length, c: S1.putText },
        { l: "CALL OI FALLING SECTORS", n: red.length, c: S1.callText },
        { l: "Largest PUT OI rise", r: green[0], v: green[0]?.putPct, c: S1.putText },
        { l: "Largest CALL OI drop", r: red[0], v: red[0]?.callPct, c: S1.callText },
      ]
    : view === "bear"
    ? [
        { l: "CALL OI RISING SECTORS", n: callUp.length, c: S1.callText },
        { l: "PUT OI FALLING SECTORS", n: putDown.length, c: S1.putText },
        { l: "Largest CALL OI rise", r: callUp[0], v: callUp[0]?.callPct, c: S1.callText },
        { l: "Largest PUT OI drop", r: putDown[0], v: putDown[0]?.putPct, c: S1.putText },
      ]
    : [
        // Bias from the backend: OI gap (put% - call%) AND the sector's price move must agree; otherwise Neutral.
        { l: "LONG SECTORS (PUT > CALL, PRICE \u2191)", n: rows.filter((r) => r.bias === "LONG").length, c: S1.putText },
        { l: "SHORT SECTORS (CALL > PUT, PRICE \u2193)", n: rows.filter((r) => r.bias === "SHORT").length, c: S1.callText },
        { l: "NEUTRAL / MIXED", n: rows.filter((r) => r.stocks > 0 && r.bias !== "LONG" && r.bias !== "SHORT").length, c: COLORS.mute },
        tileOf("Strongest build-up", best),
      ];
  // A failed refresh keeps the last numbers, but only when they answer the same question (never another date's).
  const keepOnError = !!(raw && raw.length) && rawFor === `${date}|${expKey}|${queryRange.from}`;
  const hasBars = flat.some((c) => c.up || c.down);
  // Why the chart can be empty: no OI change yet (one snapshot so far) vs. a real "no sector fits".
  const noChange = Array.isArray(raw) && raw.length > 0 && raw.every((r) => Number(r.putCur) === Number(r.putPrev) && Number(r.callCur) === Number(r.callPrev));
  const lagMin = isLive && asOfMin != null ? Math.min(istNowMin(), CLOSE_MIN) - asOfMin : 0;
  const emptyMsg = !Array.isArray(raw) || !raw.length
    ? (isLive ? "No sector OI stored for today yet. The all-stocks sweep runs every few minutes from 09:15; this chart fills in by itself." : "No sector OI stored for this date.")
    : noChange
      ? `No OI change yet in this range (data as of ${asOfMin != null ? minToTime(asOfMin) : "n/a"} IST). Sector changes appear after the next all-stocks sweep.`
      : "No sector matches this scenario in the selected time range.";
  const chartTitle = { bull: "Long sectors", bear: "Short sectors", mix: "Long + Short combined" }[view];

  return (
    <div className="tp-so">
      <style>{CSS}</style>

      <div className="tp-head">
        <div>
          <h1 className="tp-title">Sectorial OI</h1>
          {asOf && <span className="tp-asof num">Data as of {new Date(asOf).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hour12: true })} IST{isLive ? "" : ` · ${asOf.slice(0, 10)}`}</span>}
        </div>
        <div className="tp-controls">
          <DateField value={date} onChange={showDate} />
        </div>
      </div>

      <Timeline range={range} maxMin={maxMin} onChange={(n) => setRange((r) => (r.from === n.from && r.to === n.to ? r : n))} />

      {lagMin > MAX_JOIN_MIN && (
        <div className="tp-banner" role="status">
          Sector data is from {minToTime(asOfMin)} IST ({lagMin} min ago). The all-stocks OI sweep is running behind (Angel API rate limit); this page updates by itself when new data arrives.
        </div>
      )}

      {error && keepOnError && (
        <div className="tp-banner" role="status">Could not refresh sector OI. Showing the last data received; retrying automatically.</div>
      )}

      <div className="tp-viewbar">
        <div className="tp-vtabs" role="group" aria-label="OI scenario">
          {[
            ["bull", "BULLISH SECTOR", <path key="p" d="M3 14l5-5 3 3 6-7M13 5h4v4" />],
            ["bear", "BEARISH SECTOR", <path key="p" d="M3 6l5 5 3-3 6 7M13 15h4v-4" />],
            ["mix", "COMBINE", <path key="p" d="M7 16V4M4 7l3-3 3 3M13 4v12M10 13l3 3 3-3" />],
          ].map(([k, label, icon]) => (
            <button key={k} className={`tp-vtab ${k}`} aria-pressed={view === k} onClick={() => setView(k)}>
              <span className="ic"><svg viewBox="0 0 20 20" aria-hidden="true">{icon}</svg></span>{label}
            </button>
          ))}
        </div>
        <ExpiryPicker date={date} list={expList} active={activeExp} onToggle={toggleExp} />
        <div className="tp-seg" role="group" aria-label="Sector order">
          <button aria-pressed={order === "ranked"} onClick={() => setOrder("ranked")}>By strength</button>
          <button aria-pressed={order === "configured"} onClick={() => setOrder("configured")}>Fixed order</button>
        </div>
      </div>

      <div className="tp-kpis">
        {tiles.map((t) => {
          const soft = t.c === S1.putText ? S1.putSoft : t.c === S1.callText ? S1.callSoft : "#F3F5F8";
          return (
            <div className={`tp-kpi${t.n === undefined ? " tp-kpi-s" : ""}`} key={t.l} style={{ "--k": t.c, "--s": soft }}>
              <div className="tp-kpi-l">{t.l}</div>
              {t.n !== undefined ? (
                <div className="tp-kpi-v num" style={{ color: t.c }}>{t.n}</div>
              ) : (
                <div className="tp-kpi-v num">
                  {t.r && <SectorLogo name={t.r.sector} className="tp-kpi-logo" />}
                  {t.r ? t.r.sector : "None"}
                  {t.r && <small>{`${t.tag ? t.tag + " " : ""}${fmtPct(t.v)}`}</small>}
                </div>
              )}
            </div>
          );
        })}
      </div>

      <div className="tp-card tp-chart-card">
        <div className="tp-chart-h">
          <div>
            <h2 className="tp-ch-t">{chartTitle}</h2>
          </div>
          <div className="tp-legend" style={{ margin: 0 }}>
            <span><i style={{ background: S1.put }} />PUT OI</span>
            <span><i style={{ background: S1.call }} />CALL OI</span>
          </div>
        </div>
        {error && !keepOnError ? (
          <div className="tp-note tp-err">Could not load sector OI. {error}. {isLive ? "Retrying automatically." : "Change the date or time range to retry."}</div>
        ) : loading && !raw.length ? (
          <div className="tp-note">Loading sector OI...</div>
        ) : !hasBars ? (
          <div className="tp-note">{emptyMsg}</div>
        ) : (
          <MirrorChart columns={columns} view={view} selected={selected} onSelect={(sector, entry) =>
            setSelected((cur) => (cur && cur.sector === sector && cur.entry === entry ? null : { sector, entry }))} />
        )}
      </div>

      {selected && (
        <div className="tp-detail" ref={detailRef}>
          <SectorDetail
            key={selected.sector}
            sector={selected.sector}
            entry={selected.entry}
            range={queryRange}
            date={date}
            expiries={activeExp}
            detailApiUrl={detailApiUrl}
            intradayApiUrl={intradayApiUrl}
            tick={tick}
          />
        </div>
      )}
    </div>
  );
}
