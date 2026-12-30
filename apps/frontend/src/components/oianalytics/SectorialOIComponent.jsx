"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { SectorLogo } from "@/components/ui/SectorLogo";
import { useFollowSession } from "@/hooks/useFollowSession";
import { apiClient } from "@/lib/api";
import { latestTradingDate } from "@/lib/market";
import { MAX_JOIN_MIN, OiChangeCard, OiDistribution, OiMovement, SIDES, fmtOI, fmtPct, niceStep } from "./OiCards";
import { OiExpiryPicker, OiTimeline, expiryItem } from "./OiControls";
import { CLOSE_MIN, FINAL_BY_MIN, FULL, OPEN_MIN, followsEnd, hhmm, istISO, istMinutes, minuteOf, resolveRange, t12, toMin } from "./oiSession";
import "./stockOi.css";

/* ==========================================================================
   TRADE PULSAR  ·  STOCK OI PAGE  ·  SECTORIAL OI
   Three requests to our own backend, each with  from, to (HH:MM, IST), date, expiries:
     /api/sectorial-oi           [ { sector, putPrev, putCur, callPrev, callCur, priceChgPct, bias, stocks,
                                     asOf, latestAt } ]
                                 asOf = the snapshot these numbers come from (follows `to`);
                                 latestAt = the newest snapshot of the day (how far the timeline goes)
     /api/sectorial-oi/detail    + sector: { putPrev, putBuildup, putUnwinding, callPrev, callBuildup, callUnwinding }
     /api/sectorial-oi/intraday  + sector: { points: [ { t: "09:15", put, call } ] }  net change since the range start
   All OI is in SHARES: the sum of the sector's stocks, the numbers the Stock OI section shows.

   1. DATA    2. CORE LOGIC (pure functions)    3. UI
   ========================================================================== */

/* ---------- 1. DATA -------------------------------------------------------- */

const API_URL = "/api/sectorial-oi";

// q = { from, to, date, expiries }; no expiries = no filter
const read = (path, q, signal) => {
  const params = { ...q };
  if (!params.expiries) delete params.expiries;
  return apiClient.get(path, { params, signal }).then((r) => r.data);
};

/* ---------- 2. CORE LOGIC -------------------------------------------------- */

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

// The top ranked bar of a view, as the columns rank them: the highest build-up; with none, the deepest unwinding.
export const topItem = (items) => items.reduce((best, it) => {
  if (!best) return it;
  const a = pctOfItem(best), b = pctOfItem(it);
  return a > 0 || b > 0 ? (b > a ? it : best) : b < a ? it : best;
}, null);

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

/* ---------- 3. UI ---------------------------------------------------------- */

const BAR_MAX_PX = 176; // pixel height of the largest bar on either side
const MIN_PLOT_PX = 30; // smallest plot area a side keeps, so the 0% line never sits on the labels
const LAB_PX = 52;      // room for the sector name + percentage pill at each bar tip
const GUTTER_PX = 54;   // left gutter for the % axis (also in stockOi.css)
const NAME_ROW_PX = 49; // row under the plot that holds every sector logo and name (same position for all)
const LOGO_PX = 22;     // the sector's logo, above its name

function Bar({ item, side, max, onSelect, selected, onHover, onLeave, idx, showName }) {
  const { row, kind } = item;
  const S = SIDES[kind], pct = pctOfItem(item);
  const pill = <span className="tp-pill num" style={{ "--c": S.text, "--s": S.soft, "--chip": S.chip }}>{fmtPct(pct)}</span>;
  const nm = showName ? <span className="tp-nm"><SectorLogo name={row.sector} />{row.sector}</span> : null;
  const label = <div className="tp-lab">{side === "up" ? <>{nm}{pill}</> : <>{pill}{nm}</>}</div>;
  const open = () => onSelect(row.sector, kind);
  return (
    <div
      className={`tp-half ${side} tp-click${selected ? (selected.sector === row.sector ? " tp-sel" : " tp-dim") : ""}`}
      role="button" tabIndex={0} aria-label={`Open ${row.sector} sector OI analytics. ${S.name} OI ${fmtPct(pct)}`}
      onClick={open} onMouseEnter={() => onHover(row, kind)} onFocus={() => onHover(row, kind)} onBlur={onLeave}
      onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } }}
    >
      {side === "up" && label}
      <div className={`tp-bar ${side} ${kind}`} style={{ height: (Math.abs(pct) / max) * BAR_MAX_PX, "--d": `${idx * 0.03}s` }} />
      {side === "down" && label}
    </div>
  );
}

const signTone = (v) => (v == null || Number(v.toFixed(1)) === 0 ? "" : v > 0 ? "up" : "down"); // as fmtPct rounds it
const Cell = ({ label, value, tone = "" }) => (
  <div className="tp-read-c"><span>{label}</span><b className={`num ${tone}`}>{value ?? "\u2013"}</b></div>
);

function MirrorChart({ columns, view, onSelect, selected }) {
  const [tip, setTip] = useState(null); // { sector, kind } under the pointer
  const mix = view === "mix";
  const grouped = !!(columns[0] && columns[0].slots); // sector-aligned data comes as groups
  const mags = useMemo(() => sideMagnitudes(columns), [columns]);
  const max = mags.max, px = (t) => (t / max) * BAR_MAX_PX;
  // Same pixels per % on both sides, but each side is only as tall as its own biggest bar.
  const upPlot = Math.max(px(mags.up), MIN_PLOT_PX), downPlot = Math.max(px(mags.down), MIN_PLOT_PX);
  const lab = LAB_PX + (grouped ? 0 : LOGO_PX); // in groups the names stand under the plot, not at the bars
  const upHalf = upPlot + lab, downHalf = downPlot + lab;
  const step = niceStep(max / 4), ticks = [];
  for (let t = step; t <= max + 1e-9; t += step) ticks.push(Math.round(t * 100) / 100);
  const zone = (k) => (mix ? "var(--so-ink)" : SIDES[VIEWS[view][k]].bar);
  const dense = columns.length > 14; // all 18 sectors side by side: narrower columns, so the chart need not scroll
  const colMin = columns.some((c) => c.slots?.length === 2) ? 76 : dense ? 56 : 68; // two bars in one column need more room
  const leave = () => setTip(null);
  const hover = (row, kind) => setTip((t) => (t && t.sector === row.sector && t.kind === kind ? t : { sector: row.sector, kind }));

  // The line under the chart: the bar under the pointer, else the sector that is open below, else the top ranked one.
  // Always read out of the current columns, so a refresh also updates its numbers.
  const items = columns.flatMap((c) => c.slots || [c]).flatMap((s) => [s.up, s.down]).filter(Boolean);
  const find = (sector, kind) => items.find((it) => it.row.sector === sector && it.kind === kind);
  const pointed = tip && find(tip.sector, tip.kind);
  const shown = pointed || (selected && find(selected.sector, selected.entry)) || topItem(items);
  const kind = shown?.kind, tr = shown?.row, S = SIDES[kind], prev = tr?.[`${kind}Prev`], cur = tr?.[`${kind}Cur`];
  const bar = (it, side, i, named) => it
    ? <Bar item={it} side={side} max={max} onSelect={onSelect} selected={selected} onHover={hover} onLeave={leave} idx={i} showName={named} />
    : null;

  return (
    <div>
      <div className="tp-scroll">
        <div className={`tp-plot${dense ? " tp-dense" : ""}`} onMouseLeave={leave}
          style={{ height: upHalf + downHalf + (grouped ? NAME_ROW_PX : 0), minWidth: Math.max(720, columns.length * colMin + GUTTER_PX), "--lab": `${lab}px` }}>
          <div className="tp-zone up" style={{ height: upHalf, "--z": zone("up") }} />
          <div className="tp-zone down" style={{ top: upHalf, height: downHalf, "--z": zone("down") }} />
          {ticks.map((v) => ( // a gridline is drawn only on the side that reaches that far
            <div key={v}>
              {px(v) <= upPlot + 0.5 && <div className="tp-grid" style={{ top: upHalf - px(v) }}><span className="num">+{v}%</span></div>}
              {px(v) <= downPlot + 0.5 && <div className="tp-grid" style={{ top: upHalf + px(v) }}><span className="num">-{v}%</span></div>}
            </div>
          ))}
          <div className="tp-neck" style={{ top: upHalf }}><span className="num">0%</span></div>
          <div className="tp-cols">
            {columns.map((c, i) => {
              const slots = grouped ? c.slots : [c];
              return (
                // Every sector is ONE column of the same width; two same-sign bars stand side by side inside it.
                <div className={`tp-col${grouped && slots.length === 2 ? " tp-pair" : ""}`} key={c.sector || i}>
                  <div className="tp-slots">
                    {slots.map((s, j) => (
                      <div className="tp-slot" key={j}>
                        <div style={{ height: upHalf, display: "flex", flexDirection: "column", justifyContent: "flex-end" }}>{bar(s.up, "up", i, !grouped)}</div>
                        <div style={{ height: downHalf }}>{bar(s.down, "down", i, !grouped)}</div>
                      </div>
                    ))}
                  </div>
                  {grouped && c.sector && (
                    <div className={`tp-gname${selected && selected.sector !== c.sector ? " tp-dim" : ""}`} style={{ top: upHalf + downHalf + 6 }}><SectorLogo name={c.sector} />{c.sector}</div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      </div>
      {tr && (
        <div className={`tp-read${pointed ? " is-on" : ""}`} aria-live={pointed ? "polite" : "off"}>
          <div className="tp-read-g">
            <div className="tp-read-h">
              <SectorLogo name={tr.sector} className="tp-read-logo" />
              <span><b>{tr.sector}</b><em><i style={{ background: S.bar }} />{S.name} OI change</em></span>
              <strong className="num" style={{ color: S.text }}>{fmtPct(pctOfItem(shown))}</strong>
            </div>
            {/* Always the same six places: a missing value shows a dash, so nothing moves from bar to bar. */}
            <Cell label="Previous day" value={prev == null ? null : fmtOI(prev)} />
            <Cell label="Current" value={cur == null ? null : fmtOI(cur)} />
            <Cell label="Net change" value={prev == null || cur == null ? null : fmtOI(cur - prev, { sign: true })} />
            <Cell label="Sector price" value={tr.priceChgPct == null ? null : fmtPct(tr.priceChgPct)} tone={signTone(tr.priceChgPct)} />
            <Cell label="Bias" value={tr.bias} tone={tr.bias === "LONG" ? "up" : tr.bias === "SHORT" ? "down" : ""} />
            <Cell label="Stocks" value={tr.stocks > 0 ? tr.stocks : null} />
          </div>
        </div>
      )}
    </div>
  );
}

/* Selected sector: both sides' OI change, the distribution and the movement through the range. */
function SectorDetail({ sector, entry, range, query, tick, onClose }) {
  const [res, setRes] = useState(null); // { agg, points, query }
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    const ac = new AbortController();
    setLoading(true);
    Promise.all([read(`${API_URL}/detail`, { sector, ...query }, ac.signal), read(`${API_URL}/intraday`, { sector, ...query }, ac.signal)])
      .then(([agg, day]) => { setRes({ agg, points: day.points || [], query }); setError(null); })
      .catch((e) => { if (!ac.signal.aborted) setError(e.message); })
      .finally(() => { if (!ac.signal.aborted) setLoading(false); });
    return () => ac.abort();
  }, [sector, query, tick]);

  // After a failed request the old figures stay only if they answer the same question.
  const d = useMemo(() => (res && res.agg.sector && !(error && res.query !== query) ? computeSectorDetail(res.agg) : null), [res, error, query]);
  // Minutes before the sector's first reading come as null: left out, never filled in.
  const rows = useMemo(() => (res ? res.points.filter((p) => p.put != null && p.call != null).map((p) => ({ m: toMin(p.t), put: p.put, call: p.call })) : []), [res]);

  return (
    <>
      <div className="tp-d-head">
        <h2 className="tp-d-title"><SectorLogo name={sector} className="tp-d-logo" />{sector}<span>Sector OI analytics</span></h2>
        <button type="button" className="tp-d-close" onClick={onClose}>Close</button>
      </div>
      {error && (d
        ? <div className="oic-banner" role="status">Could not refresh {sector}. Showing the last data received; retrying automatically.</div>
        : <div className="oic-card oic-note oic-err">Could not load {sector} OI. {error}. Change the time range to retry.</div>)}
      {!d ? (error ? null : <div className="oic-card oic-note">{loading ? `Loading ${sector} OI...` : `No OI stored for ${sector} in this range.`}</div>) : (
        <div style={{ opacity: loading ? 0.6 : 1, transition: "opacity .15s" }}>
          <div className="tp-trio">
            <OiChangeCard side="put" d={d.put} name={`${sector} sector`} focus={entry === "put"} showGross />
            <section className="oic-card tp-pc tp-dist" aria-label={`${sector} distribution of PUT and CALL OI`}>
              <h3 className="tp-pc-t">Distribution</h3>
              <OiDistribution name={sector} put={{ total: d.put.cur, pct: d.put.pct }} call={{ total: d.call.cur, pct: d.call.pct }} pcr={d.call.cur > 0 ? d.put.cur / d.call.cur : null} />
            </section>
            <OiChangeCard side="call" d={d.call} name={`${sector} sector`} focus={entry === "call"} showGross />
          </div>
          <section className="oic-card tp-ix" aria-label={`${sector} intraday OI movement`}>
            <h3 className="tp-ix-t">Intraday OI Movement</h3>
            {rows.length
              ? <OiMovement rows={rows} prev={{ put: d.put.prev, call: d.call.prev }} range={range} name={`${sector} sector`} />
              : <div className="oic-note">No new OI reading of this sector between {t12(range.from)} and {t12(range.to)}. Choose a wider time range.</div>}
          </section>
        </div>
      )}
    </>
  );
}

const VIEW_TABS = [
  ["bull", "BULLISH SECTOR", <path key="p" d="M3 14l5-5 3 3 6-7M13 5h4v4" />],
  ["bear", "BEARISH SECTOR", <path key="p" d="M3 6l5 5 3-3 6 7M13 15h4v-4" />],
  ["mix", "COMBINE", <path key="p" d="M7 16V4M4 7l3-3 3 3M13 4v12M10 13l3 3 3-3" />],
];

export default function SectorialOI() {
  const [date, setDate] = useState(latestTradingDate);
  const [sel, setSel] = useState(FULL);         // what the timeline shows
  const [applied, setApplied] = useState(FULL); // what the data uses (a moment later, while dragging)
  const showDate = (v) => { setDate(v); setSel(FULL); setApplied(FULL); };
  useFollowSession(date, showDate);
  const [exp, setExp] = useState({ date: null, tradeDate: null, list: [], chosen: [] }); // the day's stored expiries
  const [tick, setTick] = useState(0); // re-reads today's data
  const [order, setOrder] = useState("ranked");
  const [view, setView] = useState("bull");       // "bull" | "bear" | "mix"
  const [selected, setSelected] = useState(null); // { sector, entry: "put" | "call" }
  const [raw, setRaw] = useState([]);
  const [rawFor, setRawFor] = useState("");       // the question `raw` answers
  const [latest, setLatest] = useState({ date: null, min: null }); // newest snapshot stored that day
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const detailRef = useRef(null);
  const live = date === istISO();

  useEffect(() => { const t = setTimeout(() => setApplied(sel), 250); return () => clearTimeout(t); }, [sel]);

  // Expiries of the day shown. Asked again until that day has its own rows (a page opened before the first snapshot).
  const expReady = exp.date === date;
  const expTick = expReady && exp.tradeDate !== date && live ? tick : 0;
  useEffect(() => {
    const ac = new AbortController();
    apiClient.get("/api/expiries", { params: { date }, signal: ac.signal })
      .then(({ data }) => {
        const own = !data?.tradeDate || data.tradeDate === date; // another day's expiries would match no row
        const list = own ? (data?.expiries || []).map((e) => expiryItem(e.date, date)) : [];
        setExp({ date, tradeDate: data?.tradeDate ?? date, list, chosen: list.map((e) => e.date) });
      })
      .catch(() => { if (!ac.signal.aborted) setExp({ date, tradeDate: null, list: [], chosen: [] }); }); // no list: no expiry filter
    return () => ac.abort();
  }, [date, expTick]);
  const chosen = expReady ? exp.chosen : [];
  const expKey = chosen.join(",");
  const toggleExp = (id) => setExp((e) => {
    if (e.chosen.includes(id) && e.chosen.length === 1) return e; // at least one stays included
    return { ...e, chosen: e.list.map((x) => x.date).filter((d) => (d === id ? !e.chosen.includes(d) : e.chosen.includes(d))) };
  });

  const dataEnd = latest.date === date ? latest.min : null;
  const range = resolveRange(applied, live, dataEnd);
  // An end that follows the newest snapshot is asked for as "until the close": the backend answers with the newest
  // rows, and the question stays the same while the day goes on.
  const from = hhmm(range.from), to = followsEnd(applied) ? hhmm(CLOSE_MIN) : hhmm(range.to);
  const query = useMemo(() => ({ from, to, date, expiries: expKey }), [from, to, date, expKey]);
  const question = `${date}|${expKey}|${from}|${to}`;

  useEffect(() => {
    if (!live) return undefined;
    let n = 0;
    const id = setInterval(() => {
      n += 1;
      const m = istMinutes();
      // After the close only the final OI is still to come (closing pass from 15:45): every 5 minutes until 17:00.
      if (document.hidden || m < OPEN_MIN || m > FINAL_BY_MIN || (m > CLOSE_MIN && n % 5)) return;
      setTick((t) => t + 1);
    }, 60000);
    return () => clearInterval(id);
  }, [live, date]);

  useEffect(() => {
    if (!expReady) return undefined;
    const ac = new AbortController();
    setLoading(true);
    read(API_URL, query, ac.signal)
      .then((d) => {
        const rows = Array.isArray(d) ? d : [];
        setRaw(rows);
        setRawFor(question);
        setError(null);
        // `asOf` follows the chosen end, so it says how far the day goes only when the whole day was asked for.
        const min = minuteOf(rows[0]?.latestAt ?? (query.to === hhmm(CLOSE_MIN) ? rows[0]?.asOf : null));
        if (min != null) setLatest({ date: query.date, min });
      })
      .catch((e) => { if (!ac.signal.aborted) setError(e.message); })
      .finally(() => { if (!ac.signal.aborted) setLoading(false); });
    return () => ac.abort();
  }, [query, question, expReady, tick]);

  // Bring the selected sector's analytics into view just below the chart.
  useEffect(() => {
    if (selected) detailRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [selected]);

  const rows = useMemo(() => computeSectors(raw), [raw]);
  const columns = useMemo(() => buildColumns(rows, order, view), [rows, order, view]);
  const asOfMin = minuteOf(raw[0]?.asOf);

  // Four summary tiles, mirroring the chart: top side first, bottom side second.
  const count = (l, list, side) => ({ l, n: list.length, side });
  const top = (l, list, side) => ({ l, r: list[0], v: list[0]?.[`${side}Pct`], side });
  const put = SIDES.put.name, call = SIDES.call.name;
  let tiles;
  if (view === "bull") {
    const up = buildGreen(rows), down = buildRed(rows);
    tiles = [count(`${put} OI RISING SECTORS`, up, "put"), count(`${call} OI FALLING SECTORS`, down, "call"), top(`Largest ${put} OI rise`, up, "put"), top(`Largest ${call} OI drop`, down, "call")];
  } else if (view === "bear") {
    const up = buildCallBuild(rows), down = buildPutUnwind(rows);
    tiles = [count(`${call} OI RISING SECTORS`, up, "call"), count(`${put} OI FALLING SECTORS`, down, "put"), top(`Largest ${call} OI rise`, up, "call"), top(`Largest ${put} OI drop`, down, "put")];
  } else {
    // Bias from the backend: OI gap (put% - call%) AND the sector's price move must agree; otherwise Neutral.
    const p = buildGreen(rows)[0], c = buildCallBuild(rows)[0];
    const side = p && (!c || p.putPct >= c.callPct) ? "put" : "call", r = side === "put" ? p : c;
    tiles = [
      count("LONG SECTORS (PUT > CALL, PRICE \u2191)", rows.filter((x) => x.bias === "LONG"), "put"),
      count("SHORT SECTORS (CALL > PUT, PRICE \u2193)", rows.filter((x) => x.bias === "SHORT"), "call"),
      count("NEUTRAL / MIXED", rows.filter((x) => x.stocks > 0 && x.bias !== "LONG" && x.bias !== "SHORT")),
      { l: "Strongest build-up", r, v: r?.[`${side}Pct`], side, tag: SIDES[side].name },
    ];
  }

  // A failed refresh keeps the last numbers, but only when they answer the same question.
  const keepOnError = raw.length > 0 && rawFor === question;
  const hasBars = columns.flatMap((c) => c.slots || [c]).some((c) => c.up || c.down);
  const waiting = !raw.length && loading; // nothing answered yet: a dash, not a 0
  const noChange = raw.length > 0 && raw.every((r) => r.putCur === r.putPrev && r.callCur === r.callPrev);
  const lagMin = live && dataEnd != null ? Math.min(istMinutes(), CLOSE_MIN) - dataEnd : 0;
  const fallback = raw.reduce((n, r) => n + (r.baselineFallback?.length || 0), 0);
  const emptyMsg = !raw.length
    ? (live ? "No sector OI stored for today yet. The all-stocks sweep runs every few minutes from 09:15; this chart fills in by itself." : "No sector OI stored for this date. Only the last trading day is kept.")
    : noChange ? "No OI change in this time range. Choose a wider range, or wait for the next all-stocks reading." : "No sector matches this scenario in the selected time range.";

  return (
    <section className="soi tp-so" aria-label="Sectorial OI">
      <div className="oic-head">
        <div>
          <h1 className="oic-title">Sectorial OI</h1>
          <span className="oic-asof num">{asOfMin != null ? `Data as of ${t12(asOfMin)} IST${live ? "" : ` \u00b7 ${date}`}` : waiting ? "Loading..." : "No data stored"}</span>
        </div>
      </div>

      <OiTimeline sel={sel} onChange={setSel} live={live} dataEnd={dataEnd} busy={loading && raw.length > 0} />

      {lagMin > MAX_JOIN_MIN && (
        <div className="oic-banner" role="status">
          The newest sector reading is from {t12(dataEnd)} IST ({lagMin} min ago). The all-stocks OI sweep is running behind; this page updates by itself when new data arrives.
        </div>
      )}
      {error && keepOnError && <div className="oic-banner" role="status">Could not refresh sector OI. Showing the last data received; retrying automatically.</div>}
      {fallback > 0 && <div className="oic-banner" role="status">The previous close is not available for {fallback} stock{fallback === 1 ? "" : "s"}; their change is measured from today&apos;s first reading.</div>}

      <div className="tp-viewbar">
        <div className="tp-vtabs" role="group" aria-label="OI scenario">
          {VIEW_TABS.map(([k, label, icon]) => (
            <button type="button" key={k} className={`tp-vtab ${k}`} aria-pressed={view === k} onClick={() => setView(k)}>
              <span className="ic"><svg viewBox="0 0 20 20" aria-hidden="true">{icon}</svg></span>{label}
            </button>
          ))}
        </div>
        <OiExpiryPicker list={expReady ? exp.list : []} active={chosen} onToggle={toggleExp} />
        <div className="tp-seg" role="group" aria-label="Sector order">
          <button type="button" aria-pressed={order === "ranked"} onClick={() => setOrder("ranked")}>By strength</button>
          <button type="button" aria-pressed={order === "configured"} onClick={() => setOrder("configured")}>Fixed order</button>
        </div>
      </div>

      <div className="tp-kpis">
        {tiles.map((t) => {
          const S = t.side ? SIDES[t.side] : { text: "var(--so-mute)", soft: "var(--so-raise)" };
          return (
            <div className={`tp-kpi${t.n === undefined ? " tp-kpi-s" : ""}`} key={t.l} style={{ "--k": S.text, "--s": S.soft }}>
              <div className="tp-kpi-l">{t.l}</div>
              {t.n !== undefined
                ? <div className="tp-kpi-v num" style={{ color: S.text }}>{waiting ? "\u2013" : t.n}</div>
                : <div className="tp-kpi-v num">{t.r ? <><SectorLogo name={t.r.sector} className="tp-kpi-logo" />{t.r.sector}<small>{t.tag ? `${t.tag} ` : ""}{fmtPct(t.v)}</small></> : waiting ? "\u2013" : "None"}</div>}
            </div>
          );
        })}
      </div>

      <div className="oic-card tp-chart-card">
        <div className="tp-chart-h">
          <h2 className="tp-ch-t">{{ bull: "Long sectors", bear: "Short sectors", mix: "Long + Short combined" }[view]}</h2>
          <div className="tp-legend">
            <span><i style={{ "--c": SIDES.put.bar }} />PUT OI</span>
            <span><i style={{ "--c": SIDES.call.bar }} />CALL OI</span>
          </div>
        </div>
        {error && !keepOnError ? (
          <div className="oic-note oic-err">Could not load sector OI. {error}. {live ? "Retrying automatically." : "Change the time range to retry."}</div>
        ) : loading && !raw.length ? (
          <div className="oic-note">Loading sector OI...</div>
        ) : !hasBars ? (
          <div className="oic-note">{emptyMsg}</div>
        ) : (
          <div style={{ opacity: loading && rawFor !== question ? 0.6 : 1, transition: "opacity .15s" }}>
            <MirrorChart columns={columns} view={view} selected={selected} onSelect={(sector, entry) =>
              setSelected((c) => (c && c.sector === sector && c.entry === entry ? null : { sector, entry }))} />
          </div>
        )}
      </div>

      {selected && (
        <div className="tp-detail" ref={detailRef}>
          <SectorDetail key={selected.sector} sector={selected.sector} entry={selected.entry} range={range} query={query} tick={tick} onClose={() => setSelected(null)} />
        </div>
      )}
    </section>
  );
}
