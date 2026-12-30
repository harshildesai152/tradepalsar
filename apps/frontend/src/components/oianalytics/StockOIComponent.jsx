"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useFollowSession } from "@/hooks/useFollowSession";
import { apiClient } from "@/lib/api";
import { latestTradingDate } from "@/lib/market";
import { OiChangeCard, OiDistribution, OiMovement, SIDES, fmtPct, pcOf } from "./OiCards";
import OiOverview, { seriesNote } from "./OiOverview";
import { OiExpiryPicker, OiTimeline, expiryItem } from "./OiControls";
import { CLOSE_MIN, FINAL_BY_MIN, FULL, OPEN_MIN, hhmm, istISO, istMinutes, minuteOf, newestPrice, resolveRange, sessionEnd, t12, toMin } from "./oiSession";
import "./stockOi.css";

/* ==========================================================================
   TRADE PULSAR · STOCK OI PAGE · STOCK OI
   One stock at a time: search -> ANALYSE -> total CALL / PUT OI of the chosen expiries and time range.
     1. Stock search and expiries                2. Time range
     3. Net Position & Distribution              4. Intraday OI movement
     5. Stock OI Overview: price, OI and their phase through the whole session (OiOverview.jsx)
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
const POST_CLOSE_POLL_MS = 5 * 60_000; // after the close only the final OI is still to come (closing pass from 16:00)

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

// One point per stored snapshot; `since` (minute) asks only for newer ones. Readings are never invented.
async function fetchStockSeries(symbol, signal, since, expiries, date) {
  try {
    const { data: raw } = await apiClient.get("/api/stock-series", { params: params(symbol, date, expiries, since != null ? { since: hhmm(since) } : null), signal });
    if (!raw) return null;
    const pc = raw.prevClose || {}, fut = raw.futContract ? expiryItem(raw.futContract, date) : null;
    return {
      points: (raw.points ?? [])
        .map((p) => ({ m: toMin(String(p.t)), price: positive(p.price), fut: positive(p.futPrice), sec: Number.isFinite(p.sectorChg) ? p.sectorChg : null, call: Number(p.callOI), put: Number(p.putOI) }))
        .filter((p) => [p.m, p.call, p.put].every(Number.isFinite)),
      prevClose: { call: positive(pc.callOI), put: positive(pc.putOI), price: positive(pc.price), fut: positive(pc.futPrice) },
      sector: raw.sector ?? null, // { name, change, stocks, advancing, declining } at the newest reading
      futLabel: fut ? fut.label.split(" ")[1] : null,
      // calculated by the backend, always for the whole day (see OiOverview)
      phases: raw.phases ?? [], phaseTotals: raw.phaseTotals ?? null, phaseRule: raw.phaseRule ?? null,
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
        // The closing snapshot is rewritten with the final OI after the close: ask for it again, not only for newer ones.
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
  // Showing an earlier session (no data yet today) is not live: its timeline is the full day.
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
  const lastPx = newestPrice(series.series?.points, "price"), dayChg = lastPx != null && prev?.price > 0 ? (lastPx / prev.price - 1) * 100 : null;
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
    else if (istMinutes() <= FINAL_BY_MIN && lagMin > (um?.focus ? 8 : 3 * (um?.sweepMinutes || 5))) notice = `The newest OI reading of ${req.symbol} is from ${t12(dataEnd)} IST (${lagMin} min ago). The data feed is running behind; this page updates by itself when new data arrives.`;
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
        <OiOverview key={req.symbol} st={series} />
      </section>
    </section>
  );
}
