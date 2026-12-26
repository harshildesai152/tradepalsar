"use client";

// 1H SP Breakout Board -- the only content of the /sectorscope page.
//
// Shows every stock that has a REAL 1H-zone breakout (or breakdown) event
// today. All numbers come from the backend /api/stocks payload (REST or the
// /ws full-state push) and the small price frames between two pushes: break
// times, 1H SP and zone range from the live scan, price and day % from the
// feed. Nothing is computed or invented here beyond sorting and counting; a
// value the backend does not know is a dash, never a zero.
//
// Rank and order: RANK is the order of appearance within the ACTIVE TAB --
// earliest event is 1, and when several land in the same minute the one with
// the smaller 09:15-10:15 zone range % ranks first. Breakouts, Breakdowns and
// Both are each numbered 1..n in their own right, so Both reads as one
// continuous sequence instead of two interleaved ones. Rows are LISTED in that
// same order, newest-first by default (a stock that just broke out sits on
// top) and earliest-first via the sort control -- the row order is always the
// rank order or its exact reverse, never a third ordering.
//
// Only events the backend flags `sp_panel_eligible` (candle closed after 10:15
// and by 11:15 IST) are listed. The zone range % (09:15-10:15 low -> high)
// also comes from the backend.

import React, { useEffect, useMemo, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import { SectorLogo } from "@/components/ui/SectorLogo";

// How long a just-arrived row stays highlighted.
const FRESH_MS = 12000;

const PILL_PALETTE = [
  "bg-indigo-500/10 text-indigo-600 border-indigo-500/20 dark:text-indigo-300",
  "bg-sky-500/10 text-sky-600 border-sky-500/20 dark:text-sky-300",
  "bg-amber-500/10 text-amber-700 border-amber-500/20 dark:text-amber-300",
  "bg-violet-500/10 text-violet-600 border-violet-500/20 dark:text-violet-300",
  "bg-teal-500/10 text-teal-600 border-teal-500/20 dark:text-teal-300",
  "bg-rose-500/10 text-rose-600 border-rose-500/20 dark:text-rose-300",
  "bg-lime-500/10 text-lime-700 border-lime-500/20 dark:text-lime-300",
  "bg-fuchsia-500/10 text-fuchsia-600 border-fuchsia-500/20 dark:text-fuchsia-300",
];

function pillClass(sector) {
  const h = (sector || "").split("").reduce((s, c) => s + c.charCodeAt(0), 0);
  return PILL_PALETTE[h % PILL_PALETTE.length];
}

// "10:27 AM" -> minutes since midnight (for sorting). Unknown -> Infinity.
function timeToMinutes(t) {
  if (!t || typeof t !== "string") return Infinity;
  const m = t.trim().match(/^(\d{1,2}):(\d{2})\s*([AP]M)$/i);
  if (!m) return Infinity;
  let h = parseInt(m[1], 10) % 12;
  if (m[3].toUpperCase() === "PM") h += 12;
  return h * 60 + parseInt(m[2], 10);
}

function sp1h(stock) {
  const v = stock?.one_hour_sp;
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

// What to say when the active tab has no rows: "no breakouts" is an answer the
// board may only give once the server has really looked.
function emptyBoard(board, { tracked, failed, now, plural }) {
  const minutes = Math.floor(now / 60000 + 330) % 1440; // IST time of day
  if (!tracked) {
    return failed
      ? { title: "The board could not be loaded", text: "The server is not answering. Trying again every few seconds." }
      : { title: "Loading today's board", text: "Waiting for the first data from the server." };
  }
  if (board && board.phase !== "closed") {
    if (board.phase === "pre" || (minutes < 616 && board.as_of)) {
      return { title: "Today's board opens at 10:16 AM", text: "The first hour is still forming. Stocks appear here as they break out of it." };
    }
    if (!board.as_of) {
      return { title: "No prices received today", text: "The market may be closed for a holiday. The board fills as soon as prices arrive." };
    }
    if (board.judged < board.tracked) {
      return { title: `Checking stocks: ${board.judged} of ${board.tracked} done`, text: "Breaks appear here as soon as each stock's first hour is confirmed." };
    }
  }
  return {
    title: `No ${plural} in the 10:15–11:15 window`,
    text: "Stocks appear here when a 1-minute candle closes beyond the 09:15–10:15 zone between 10:15 and 11:15 AM IST. No new stocks are added after 11:15.",
  };
}

// "Thu, 24 Dec" while the board still holds an earlier session (holiday, weekend, before the open).
function lastSessionLabel(tradeDate, now) {
  if (!tradeDate || tradeDate === new Date(now + 330 * 60000).toISOString().slice(0, 10)) return null;
  return new Date(`${tradeDate}T00:00:00Z`).toLocaleDateString("en-IN", {
    weekday: "short", day: "2-digit", month: "short", timeZone: "UTC",
  });
}

const CHIP_TONE = {
  live: ["border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400", "bg-emerald-500 animate-pulse"],
  warn: ["border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-400", "bg-amber-500 animate-pulse"],
  idle: ["border-border bg-secondary text-muted-foreground", "bg-muted-foreground/50"],
};

function fmtPrice(v) {
  if (typeof v !== "number" || !Number.isFinite(v) || v <= 0) return "—";
  return v.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function fmtPct(v) {
  if (typeof v !== "number" || !Number.isFinite(v)) return "—";
  return `${v >= 0 ? "+" : ""}${v.toFixed(2)}%`;
}

function fmtRange(v) {
  if (typeof v !== "number" || !Number.isFinite(v)) return "—";
  return `${v.toFixed(2)}%`;
}

// Show the company name only when it adds something beyond the symbol.
function displayName(e) {
  const n = (e.name || "").trim();
  return n && n.toUpperCase() !== e.symbol.toUpperCase() ? n : null;
}

function fmtUpdated(iso) {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return d.toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: true }).toUpperCase();
}

const eventKey = (e) => `${e.kind}-${e.symbol}`;

// Ranking order, used for BOTH the rank numbers and the row order so the two
// can never disagree:
//   1. time of appearance, earliest first;
//   2. same minute -> the SMALLER 09:15-10:15 zone range % ranks first (a
//      tighter zone is the stronger signal), events with no range go last;
//   3. symbol, so the result is deterministic and does not reshuffle between
//      live pushes.
function byAppearance(a, b) {
  if (a.minutes !== b.minutes) return a.minutes - b.minutes;
  const ar = typeof a.range === "number" && Number.isFinite(a.range) ? a.range : Infinity;
  const br = typeof b.range === "number" && Number.isFinite(b.range) ? b.range : Infinity;
  if (ar !== br) return ar - br;
  return a.symbol.localeCompare(b.symbol);
}

function StockLogo({ symbol, size = "w-8 h-8", className }) {
  const [failed, setFailed] = useState(false);
  if (failed) {
    return (
      <div className={cn(size, "rounded-full flex items-center justify-center text-[10px] font-extrabold bg-secondary text-foreground/70 shrink-0 border border-border", className)}>
        {symbol.slice(0, 2)}
      </div>
    );
  }
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={`/logos/${symbol}.png`}
      alt=""
      title={symbol}
      onError={() => setFailed(true)}
      className={cn(size, "rounded-full object-contain shrink-0 bg-white border border-border/60 p-0.5", className)}
    />
  );
}

// The sector tag used in the table, reused in the summary cards so a sector
// reads the same colour wherever it appears on the page.
function SectorPill({ sector, className }) {
  if (!sector) return null;
  return (
    <span className={cn("inline-flex shrink-0 items-center gap-1 rounded-md border pl-px pr-1.5 text-[9px] font-black uppercase leading-none tracking-wider", pillClass(sector), className)}>
      <SectorLogo name={sector} className="h-4 w-4 shrink-0" />
      {sector}
    </span>
  );
}

// Up to three logos from one sector, overlapped.
function LogoStack({ symbols }) {
  return (
    <div className="flex shrink-0 -space-x-2">
      {symbols.slice(0, 3).map((sym) => (
        <StockLogo key={sym} symbol={sym} size="w-8 h-8" className="ring-2 ring-card" />
      ))}
    </div>
  );
}

function SpMeter({ value, kind }) {
  if (value === null) {
    return <span className="text-xs font-bold text-muted-foreground/50" title="1H SP not computed yet">—</span>;
  }
  const v = Math.max(0, Math.min(100, value));
  return (
    <div className="flex items-center gap-2.5 justify-end">
      <div className="w-20 h-1.5 rounded-full bg-secondary overflow-hidden">
        <div
          className={cn("h-full rounded-full transition-all duration-500", kind === "BO" ? "bg-emerald-500" : "bg-rose-500")}
          style={{ width: `${Math.max(3, v)}%` }}
        />
      </div>
      <span className="w-8 text-right font-mono text-sm font-extrabold text-foreground tabular-nums">{Math.round(value)}</span>
    </div>
  );
}

function StatShell({ label, children }) {
  return (
    <div className="flex min-w-0 flex-col rounded-2xl border border-border bg-card px-4 py-3 shadow-sm">
      <div className="text-[10px] font-black uppercase tracking-widest text-muted-foreground">{label}</div>
      <div className="mt-2 flex flex-1 items-center">{children}</div>
    </div>
  );
}

// Same two-line block in every card -- a 32px badge on the left, then the
// headline with a meta line under it -- so the four cards read as one row
// instead of four differently-shaped boxes.
function StatBody({ badge, value, valueClass, meta, onClick, title }) {
  const Tag = onClick ? "button" : "div";
  return (
    <Tag
      onClick={onClick}
      title={title}
      className={cn("group flex w-full min-w-0 items-center gap-2.5 text-left", onClick && "cursor-pointer")}
    >
      {badge}
      <div className="min-w-0 flex-1">
        <div className={cn("truncate text-lg font-black leading-tight tracking-tight", valueClass || "text-foreground", onClick && "group-hover:text-indigo-600 dark:group-hover:text-indigo-400")}>
          {value}
        </div>
        <div className="mt-1 flex min-w-0 items-center gap-1.5">{meta}</div>
      </div>
    </Tag>
  );
}

function StatEmpty({ text }) {
  return (
    <StatBody
      badge={<div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-dashed border-border text-muted-foreground/60">—</div>}
      value={<span className="text-muted-foreground">—</span>}
      meta={<span className="truncate text-[11px] font-semibold text-muted-foreground">{text}</span>}
    />
  );
}

export function BreakoutBoard({ sectors = {}, isLoading = false, status = { tone: "idle", label: "Loading" }, now = 0, failed = false }) {
  const [mode, setMode] = useState("BO"); // "BO" | "BD" | "ALL"
  // Sectors are multi-select: [] means "all". Clicking a chip toggles it, so
  // PHARMA + IT + BANK can be watched together instead of one at a time.
  const [selectedSectors, setSelectedSectors] = useState([]);
  const [showAllChips, setShowAllChips] = useState(false);
  const [query, setQuery] = useState("");
  // Newest event on top, so a fresh break never lands below the fold.
  const [newestFirst, setNewestFirst] = useState(true);

  // Flatten every stock carrying a real event into one list.
  const { events, tracked } = useMemo(() => {
    const out = [];
    let count = 0;
    Object.values(sectors)
      .filter((sec) => sec && typeof sec === "object" && Array.isArray(sec.stocks))
      .forEach((sec) => {
        sec.stocks.forEach((s) => {
          count++;
          const push = (kind, time) =>
            out.push({
              kind,
              symbol: s.symbol,
              name: s.name,
              sector: sec.name,
              time,
              minutes: timeToMinutes(time),
              sp: sp1h(s),
              ltp: s.ltp,
              chg: s.chg,
              range: s.one_hour_range_pct,
            });
          // Only 10:15-11:15 events belong on this panel (backend-flagged).
          if (!s.sp_panel_eligible) return;
          if (s.breakout_time) push("BO", s.breakout_time);
          if (s.breakdown_time) push("BD", s.breakdown_time);
        });
      });

    return { events: out, tracked: count };
  }, [sectors]);

  const boCount = useMemo(() => events.filter((e) => e.kind === "BO").length, [events]);
  const bdCount = events.length - boCount;
  // Events of the active tab, numbered 1..n in order of appearance.
  //
  // The rank belongs to the TAB, not to the direction: Breakouts runs 1..n over
  // breakouts, Breakdowns 1..n over breakdowns, and Both runs 1..n over every
  // event of the day in one sequence. Numbering per direction (as this did
  // before) made Both read 1, 1, 2, 3, 2 ... once the two streams interleaved,
  // which looked random even though the rows were in time order.
  //
  // Numbered over the whole tab, before the sector chips and the search box
  // filter it, so narrowing the view never renumbers a stock.
  const modeEvents = useMemo(() => {
    const scoped = mode === "ALL" ? events : events.filter((e) => e.kind === mode);
    return [...scoped].sort(byAppearance).map((e, i) => ({ ...e, rank: i + 1 }));
  }, [events, mode]);

  // "NEW" marks the single latest arrival -- the stock sitting at the top of
  // the board -- for a few seconds, never a whole screen of rows.
  //
  // Seeding matters: the very first render happens while `sectors` is still {}
  // (the payload has not landed), so seeding the seen-set there left it empty
  // and the first real payload made EVERY event look brand new. Wait for the
  // payload that actually carries the universe -- `tracked` > 0 -- and treat
  // whatever is on the board at that moment as history.
  const seenRef = useRef(null);
  const seenDay = useRef(null);
  const freshTimer = useRef(null);
  const [freshKey, setFreshKey] = useState(null);
  const tradeDate = sectors.board?.trade_date ?? null;
  useEffect(() => {
    const keys = events.map(eventKey);
    if (seenRef.current === null || seenDay.current !== tradeDate) {
      if (!tracked) return; // no universe yet -- nothing is "already seen"
      seenRef.current = new Set(keys);
      seenDay.current = tradeDate; // a page left open overnight starts afresh
      return;
    }
    const added = keys.filter((k) => !seenRef.current.has(k));
    if (!added.length) return;
    added.forEach((k) => seenRef.current.add(k));
    // Several can land in one push; flag only the latest of them, which is the
    // one that takes the top row under the default newest-first order.
    const latest = added
      .map((k) => events.find((e) => eventKey(e) === k))
      .filter(Boolean)
      .sort(byAppearance)
      .pop();
    if (!latest) return;
    setFreshKey(eventKey(latest));
    clearTimeout(freshTimer.current);
    freshTimer.current = setTimeout(() => setFreshKey(null), FRESH_MS);
  }, [events, tracked, tradeDate]);
  useEffect(() => () => clearTimeout(freshTimer.current), []);

  // Sector chips with counts for the active tab.
  const sectorCounts = useMemo(() => {
    const m = {};
    modeEvents.forEach((e) => { m[e.sector] = (m[e.sector] || 0) + 1; });
    return Object.entries(m).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  }, [modeEvents]);

  // Drop any picked sector that has no rows in this tab (the tabs carry
  // different sector mixes), so a stale pick can never blank the board.
  const activeSectors = useMemo(() => {
    const present = new Set(sectorCounts.map(([s]) => s));
    return selectedSectors.filter((s) => present.has(s));
  }, [selectedSectors, sectorCounts]);
  const picked = useMemo(() => new Set(activeSectors), [activeSectors]);
  const toggleSector = (s) =>
    setSelectedSectors((prev) => (prev.includes(s) ? prev.filter((x) => x !== s) : [...prev, s]));

  // The chip grid is 9 wide and two rows tall: "All" plus 17 sectors. Most
  // days that is every sector there is. If a day brings more, the 18th slot
  // becomes a "+N" button rather than letting the grid grow a third row --
  // except that a picked sector is always kept visible, so a selection can
  // never hide behind the overflow.
  const CHIP_SLOTS = 18;
  const { visibleSectorCounts, hiddenChips } = useMemo(() => {
    if (showAllChips || sectorCounts.length <= CHIP_SLOTS - 1) {
      return { visibleSectorCounts: sectorCounts, hiddenChips: 0 };
    }
    const head = sectorCounts.slice(0, CHIP_SLOTS - 2); // leave a slot for "+N"
    const tail = sectorCounts.slice(CHIP_SLOTS - 2).filter(([sec]) => picked.has(sec));
    return { visibleSectorCounts: [...head, ...tail], hiddenChips: sectorCounts.length - head.length - tail.length };
  }, [sectorCounts, showAllChips, picked]);

  const rows = useMemo(() => {
    const q = query.trim().toUpperCase();
    // Order IS the rank: ascending shows 1, 2, 3 ... top to bottom, and
    // "Newest" is its exact reverse. Sorting on anything else here is what
    // would let the numbers run out of order down the page.
    return modeEvents
      .filter((e) => picked.size === 0 || picked.has(e.sector))
      .filter((e) => !q || e.symbol.includes(q) || (e.name || "").toUpperCase().includes(q))
      .sort((a, b) => (newestFirst ? b.rank - a.rank : a.rank - b.rank));
  }, [modeEvents, picked, query, newestFirst]);

  // Largest zone range % in the active tab: scales the Range % bars so each
  // row reads relative to today's widest 09:15-10:15 zone. Display-only.
  const maxRange = useMemo(() => {
    const vals = modeEvents.map((e) => e.range).filter((v) => typeof v === "number" && Number.isFinite(v) && v > 0);
    return vals.length ? Math.max(...vals) : null;
  }, [modeEvents]);

  // Summary figures (for the active tab, whole market).
  const summary = useMemo(() => {
    if (!modeEvents.length) return null;
    const first = modeEvents[0]; // already in order of appearance
    const withSp = modeEvents.filter((e) => e.sp !== null);
    const strongest = withSp.length ? withSp.reduce((a, b) => (b.sp > a.sp ? b : a)) : null;
    const topSector = sectorCounts[0];
    const topSectorSymbols = topSector
      ? modeEvents.filter((e) => e.sector === topSector[0]).map((e) => e.symbol)
      : [];
    return { first, strongest, topSector, topSectorSymbols };
  }, [modeEvents, sectorCounts]);

  const isAll = mode === "ALL";
  const label = isAll ? "Event" : mode === "BO" ? "Breakout" : "Breakdown";
  const accentText = isAll
    ? "text-indigo-600 dark:text-indigo-400"
    : mode === "BO"
      ? "text-emerald-600 dark:text-emerald-400"
      : "text-rose-600 dark:text-rose-400";
  const modeTint = isAll ? "bg-indigo-500/10" : mode === "BO" ? "bg-emerald-500/10" : "bg-rose-500/10";
  // The time of the prices themselves, not of the server's last calculation.
  const updated = fmtUpdated(sectors.board ? sectors.board.as_of : sectors.updated_at);
  const [chipClass, dotClass] = CHIP_TONE[status.tone];
  const lastSession = lastSessionLabel(tradeDate, now);
  const none = !tracked ? "Waiting for data" : lastSession ? "None in this session" : "None yet today";
  const empty = emptyBoard(sectors.board, {
    tracked, failed, now, plural: isAll ? "events" : `${label.toLowerCase()}s`,
  });
  const openChart = (e) =>
    window.open(`/sectorscope/charts?symbols=${encodeURIComponent(e.symbol)}&sector=${encodeURIComponent(e.sector)}`, "_blank");

  return (
    <div className="space-y-5">
      {/* Title row */}
      <div>
        <div className="flex items-center gap-2">
          <h2 className="text-lg font-black tracking-tight text-foreground">1H SP Breakout Board</h2>
          <span
            className={cn(
              "inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[10px] font-black uppercase tracking-wider",
              chipClass
            )}
          >
            <span className={cn("h-1.5 w-1.5 rounded-full", dotClass)} />
            {status.label}
          </span>
          {lastSession && <span className="text-xs font-bold text-muted-foreground">Last session · {lastSession}</span>}
        </div>
        <p className="mt-1 text-xs font-medium text-muted-foreground">
          Stocks whose 1-minute close crossed the 09:15–10:15 zone {isAll ? "high or low" : mode === "BO" ? "high" : "low"} between 10:15 and 11:15 AM.{" "}
          Ranked by time of appearance (1 = first); same minute, the smaller zone range % ranks first.
        </p>
      </div>

      {/* Summary cards. Every card that names a stock shows its logo, and
          every sector is the same coloured tag the table uses, so the strip
          can be read at a glance instead of parsed as text. The two cards
          that name a stock open its chart, like the rows do. */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <StatShell label={isAll ? "Total Events" : `Total ${label}s`}>
          <StatBody
            badge={
              <div className={cn("flex h-8 w-8 shrink-0 items-center justify-center rounded-full", modeTint)}>
                <svg className={cn("h-4 w-4", accentText)} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                  <path strokeLinecap="round" strokeLinejoin="round" d="M3 13h4l3 7 4-16 3 9h4" />
                </svg>
              </div>
            }
            value={isLoading && !tracked ? "…" : modeEvents.length}
            valueClass={accentText}
            meta={
              <span className="truncate text-[11px] font-semibold text-muted-foreground">
                {tracked ? `of ${tracked} F&O stocks tracked` : "Waiting for data"}
              </span>
            }
          />
        </StatShell>

        <StatShell label={`First ${label}`}>
          {summary ? (
            <StatBody
              badge={<StockLogo symbol={summary.first.symbol} size="w-8 h-8" />}
              value={summary.first.symbol}
              onClick={() => openChart(summary.first)}
              title={`Open ${summary.first.symbol} chart`}
              meta={
                <>
                  <span className="shrink-0 font-mono text-[11px] font-bold text-muted-foreground">{summary.first.time}</span>
                  <SectorPill sector={summary.first.sector} />
                </>
              }
            />
          ) : (
            <StatEmpty text={none} />
          )}
        </StatShell>

        <StatShell label="Highest 1H SP">
          {summary?.strongest ? (
            <StatBody
              badge={<StockLogo symbol={summary.strongest.symbol} size="w-8 h-8" />}
              value={summary.strongest.symbol}
              onClick={() => openChart(summary.strongest)}
              title={`Open ${summary.strongest.symbol} chart`}
              meta={
                <>
                  <span className={cn("shrink-0 rounded-md px-1.5 py-px font-mono text-[11px] font-black", modeTint, accentText)}>
                    SP {Math.round(summary.strongest.sp)}
                  </span>
                  <SectorPill sector={summary.strongest.sector} />
                </>
              }
            />
          ) : (
            <StatEmpty text={none} />
          )}
        </StatShell>

        <StatShell label="Most Active Sector">
          {summary?.topSector ? (
            <StatBody
              badge={<LogoStack symbols={summary.topSectorSymbols} />}
              value={
                <>
                  <SectorLogo name={summary.topSector[0]} className="mr-1.5 inline-block h-[22px] w-[22px] align-[-5px]" />
                  {summary.topSector[0]}
                </>
              }
              meta={
                <>
                  <span className="shrink-0 text-[11px] font-semibold text-muted-foreground">
                    {summary.topSector[1]} {isAll ? "event" : label.toLowerCase()}{summary.topSector[1] > 1 ? "s" : ""}
                  </span>
                  {summary.topSectorSymbols.length > 3 && (
                    <span className="shrink-0 text-[11px] font-semibold text-muted-foreground/70">
                      +{summary.topSectorSymbols.length - 3} more
                    </span>
                  )}
                </>
              }
            />
          ) : (
            <StatEmpty text={none} />
          )}
        </StatShell>
      </div>

      {/* Board */}
      <div className="rounded-2xl border border-border bg-card shadow-sm">
        {/* Controls. Sector chips fill the LEFT in a fixed 9-per-row grid (two
            rows hold the usual 18 chips); the direction tabs sit to their
            RIGHT with the sort toggle and search under them, so both columns
            are two rows tall and line up top and bottom.
            The side-by-side split starts at 1360px, not at Tailwind's xl
            (1280px): measured at 1280 the 1/9 column is a few pixels too
            narrow for the longest label (HEALTHCARE) and it truncated. Below
            1360 the right column moves above the chips, which then get the
            full row width and stay 9-per-row with room to spare. */}
        <div className="flex flex-col gap-3 border-b border-border p-4 min-[1360px]:flex-row min-[1360px]:items-start min-[1360px]:gap-4">
          {/* LEFT: sector chips, multi-select. Each column is as wide as its names need, so
              none is cut; two rows of 36px chips are as tall as the controls beside them. */}
          <div className="order-2 min-w-0 flex-1 min-[1360px]:order-1">
            <div className="flex flex-wrap gap-1.5 lg:grid lg:grid-cols-[repeat(9,auto)]">
              <button
                onClick={() => setSelectedSectors([])}
                title="Show every sector"
                className={cn(
                  "flex h-7 min-w-0 items-center justify-center gap-0.5 rounded-full border px-2 leading-none transition-colors cursor-pointer lg:h-9 lg:rounded-[12px] 2xl:px-2.5",
                  picked.size === 0 ? "border-slate-900 bg-slate-900 dark:border-white dark:bg-white" : "border-border hover:bg-secondary/60"
                )}
              >
                <span className={cn("truncate text-[9px] font-black uppercase 2xl:text-[10px] 2xl:tracking-wider", picked.size === 0 ? "text-white dark:text-slate-900" : "text-muted-foreground")}>All</span>
                <span className={cn("shrink-0 text-[9px] font-black 2xl:text-[10px]", picked.size === 0 ? "text-white/70 dark:text-slate-900/70" : "text-muted-foreground/70")}>· {modeEvents.length}</span>
              </button>
              {visibleSectorCounts.map(([sec, n]) => {
                const on = picked.has(sec);
                return (
                  <button
                    key={sec}
                    onClick={() => toggleSector(sec)}
                    title={`${sec} · ${n} — click to add or remove; pick as many sectors as you like`}
                    className={cn(
                      "flex h-7 min-w-0 items-center gap-[3px] rounded-full border pl-1 pr-1.5 leading-none transition-colors cursor-pointer lg:h-9 lg:gap-1 lg:rounded-[12px]",
                      on ? "border-slate-900 bg-slate-900 dark:border-white dark:bg-white" : "border-border hover:bg-secondary/60"
                    )}
                  >
                    <SectorLogo name={sec} className="h-4 w-4 shrink-0 lg:h-[18px] lg:w-[18px] 2xl:h-5 2xl:w-5" />
                    {/* on a wide screen the count goes under the name, so the logo takes no room from it */}
                    <span className="flex min-w-0 items-center gap-0.5 lg:flex-col lg:items-start lg:gap-[3px]">
                      <span className={cn("max-w-full truncate text-[9px] font-black uppercase 2xl:text-[10px] 2xl:tracking-wider", on ? "text-white dark:text-slate-900" : "text-muted-foreground")}>{sec}</span>
                      <span className={cn("shrink-0 text-[9px] font-black 2xl:text-[10px]", on ? "text-white/70 dark:text-slate-900/70" : "text-muted-foreground/70")}><span className="lg:hidden">· </span>{n}</span>
                    </span>
                  </button>
                );
              })}
              {/* Only when a day brings more sectors than the two rows hold. */}
              {(hiddenChips > 0 || showAllChips) && (
                <button
                  onClick={() => setShowAllChips((v) => !v)}
                  className="flex h-7 min-w-0 items-center justify-center rounded-full border border-dashed border-border px-2 leading-none transition-colors cursor-pointer hover:bg-secondary/60 lg:h-9 lg:rounded-[12px] 2xl:px-2.5"
                >
                  <span className="truncate text-[9px] font-black uppercase text-muted-foreground 2xl:text-[10px] 2xl:tracking-wider">
                    {showAllChips ? "Less" : `+${hiddenChips}`}
                  </span>
                </button>
              )}
            </div>
            {picked.size > 0 && (
              <button
                onClick={() => setSelectedSectors([])}
                className="mt-2 text-[10px] font-black uppercase tracking-wider text-indigo-600 transition-colors cursor-pointer hover:text-indigo-500 dark:text-indigo-400 min-[1360px]:mt-1 min-[1360px]:-mb-[9px] min-[1360px]:block"
              >
                {picked.size} sector{picked.size > 1 ? "s" : ""} selected · clear
              </button>
            )}
          </div>

          {/* RIGHT: direction tabs, then sort + search */}
          <div className="order-1 flex shrink-0 flex-col gap-2 min-[1360px]:order-2 min-[1360px]:items-end">
            <div className="inline-flex h-9 shrink-0 items-center self-start rounded-xl border border-border bg-secondary/50 p-1 min-[1360px]:self-auto">
              {[
                { id: "BO", text: "Breakouts", n: boCount, on: "bg-emerald-500 shadow-sm" },
                { id: "BD", text: "Breakdowns", n: bdCount, on: "bg-rose-500 shadow-sm" },
                { id: "ALL", text: "Both", n: events.length, on: "bg-indigo-500 shadow-sm" },
              ].map((t) => (
                <button
                  key={t.id}
                  onClick={() => setMode(t.id)}
                  title={t.id === "ALL" ? "Track breakouts and breakdowns together" : undefined}
                  className={cn(
                    "group flex h-7 items-center gap-1.5 rounded-lg px-2.5 transition-colors cursor-pointer 2xl:px-3",
                    mode === t.id ? t.on : "hover:bg-background/70"
                  )}
                >
                  {/* Text styles live on spans: a global unlayered `button { color/font: inherit }`
                      rule overrides Tailwind utilities set on the <button> itself. */}
                  <span className={cn("whitespace-nowrap text-[10px] font-black uppercase tracking-wider 2xl:text-[11px]", mode === t.id ? "text-white" : "text-muted-foreground group-hover:text-foreground")}>{t.text}</span>
                  <span className={cn("rounded-md px-1.5 py-px font-mono text-[10px] font-bold", mode === t.id ? "bg-white/20 text-white" : "bg-background text-muted-foreground")}>{t.n}</span>
                </button>
              ))}
            </div>

            <div className="flex items-center gap-2">
              {/* Sort order: newest-first keeps a just-broken stock at the top. */}
              <button
                onClick={() => setNewestFirst((v) => !v)}
                title={newestFirst ? "Newest first — latest event on top" : "Earliest first — rank 1 on top"}
                className="flex h-9 shrink-0 items-center gap-1.5 rounded-lg border border-border px-2.5 transition-colors cursor-pointer hover:bg-secondary/60"
              >
                <svg className="h-3.5 w-3.5 text-muted-foreground" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                  {newestFirst ? (
                    <path strokeLinecap="round" strokeLinejoin="round" d="M3 5h12M3 10h9M3 15h6M17 18V6m0 0l-3 3m3-3l3 3" />
                  ) : (
                    <path strokeLinecap="round" strokeLinejoin="round" d="M3 5h6M3 10h9M3 15h12M17 6v12m0 0l-3-3m3 3l3-3" />
                  )}
                </svg>
                <span className="whitespace-nowrap text-[10px] font-black uppercase tracking-wider text-muted-foreground">
                  {newestFirst ? "Newest" : "Earliest"}
                </span>
              </button>
              <div className="relative w-full text-xs font-semibold text-foreground sm:w-52 min-[1360px]:w-44 2xl:w-60">
                <svg className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                  <path strokeLinecap="round" strokeLinejoin="round" d="M21 21l-4.35-4.35M11 18a7 7 0 100-14 7 7 0 000 14z" />
                </svg>
                <input
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Search stock"
                  className="h-9 w-full rounded-lg border border-border bg-background pl-8 pr-3 placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-indigo-500/30"
                />
              </div>
            </div>
          </div>
        </div>

        {isLoading && !tracked ? (
          <div className="space-y-2 p-4">
            {Array.from({ length: 6 }).map((_, i) => (
              <div key={i} className="h-12 animate-pulse rounded-lg bg-secondary/60" />
            ))}
          </div>
        ) : rows.length === 0 ? (
          <div className="flex flex-col items-center justify-center gap-2 px-6 py-16 text-center">
            <div className="flex h-11 w-11 items-center justify-center rounded-full bg-secondary text-muted-foreground">
              <svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.2">
                <path strokeLinecap="round" strokeLinejoin="round" d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" />
              </svg>
            </div>
            <p className="text-sm font-bold text-foreground">
              {modeEvents.length ? `No ${isAll ? "events" : `${label.toLowerCase()}s`} match this filter` : empty.title}
            </p>
            <p className="max-w-sm text-xs text-muted-foreground">
              {modeEvents.length ? "Clear the search or pick another sector." : empty.text}
            </p>
          </div>
        ) : (
          <>
            {/* Desktop table */}
            <div className="hidden overflow-x-auto md:block">
              <table className="w-full border-collapse text-left">
                <thead>
                  <tr className="border-b border-border bg-secondary/40 text-[10px] font-black uppercase tracking-widest text-muted-foreground">
                    <th className="w-14 py-3 pl-5 pr-2" title="Order of appearance in this tab (1 = first). Same minute: the smaller 09:15–10:15 zone range % ranks first. Independent of the sort order and of the sector / search filters.">Rank</th>
                    <th className="px-3 py-3">Stock</th>
                    <th className="px-3 py-3">Sector</th>
                    <th className="px-3 py-3">{label} Time</th>
                    <th className="px-3 py-3 text-right" title="Last traded price and the day's change against the previous close.">LTP</th>
                    <th className="px-3 py-3 text-right" title="09:15–10:15 zone: (High − Low) ÷ Low. Bar is relative to the widest zone in this tab.">Range %</th>
                    <th className="py-3 pl-3 pr-5 text-right" title="Strength of the first hour in the direction of the break: higher is stronger, for breakouts and breakdowns alike.">1H SP</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/60">
                  {rows.map((e) => {
                    const key = eventKey(e);
                    const fresh = key === freshKey;
                    return (
                    <tr
                      key={key}
                      onClick={() => openChart(e)}
                      title={`Open ${e.symbol} chart`}
                      className={cn(
                        "group cursor-pointer transition-colors hover:bg-secondary/40",
                        fresh && "animate-in fade-in slide-in-from-top-1 duration-500",
                        fresh && (e.kind === "BO" ? "bg-emerald-500/[0.07]" : "bg-rose-500/[0.07]")
                      )}
                    >
                      <td className="py-3 pl-5 pr-2">
                        <span
                          className={cn(
                            "inline-flex h-7 w-7 items-center justify-center rounded-lg font-mono text-xs font-black",
                            e.rank <= 3
                              ? e.kind === "BO" ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300" : "bg-rose-500/15 text-rose-700 dark:text-rose-300"
                              : "text-muted-foreground"
                          )}
                        >
                          {e.rank}
                        </span>
                      </td>
                      <td className="px-3 py-3">
                        <div className="flex items-center gap-3 min-w-0">
                          <StockLogo symbol={e.symbol} />
                          <div className="min-w-0">
                            <div className="flex items-center gap-1.5">
                              <span className="text-sm font-extrabold tracking-tight text-foreground group-hover:text-indigo-600 dark:group-hover:text-indigo-400">{e.symbol}</span>
                              {fresh && (
                                <span className="shrink-0 rounded-md bg-indigo-600 px-1.5 py-px text-[9px] font-black uppercase tracking-wider text-white dark:bg-indigo-500">New</span>
                              )}
                            </div>
                            {displayName(e) && <div className="max-w-[220px] truncate text-[11px] font-medium text-muted-foreground">{displayName(e)}</div>}
                          </div>
                        </div>
                      </td>
                      <td className="px-3 py-3">
                        <span className={cn("inline-flex items-center gap-[5px] whitespace-nowrap rounded-md border py-px pl-0.5 pr-2 align-middle text-[10px] font-black uppercase leading-none tracking-wider", pillClass(e.sector))}>
                          <SectorLogo name={e.sector} className="h-[18px] w-[18px] shrink-0" />
                          {e.sector}
                        </span>
                      </td>
                      <td className="px-3 py-3">
                        <div className="flex items-center">
                          <span className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-border bg-secondary/40 px-2.5 py-1 font-mono text-xs font-bold text-foreground">
                            <svg className="h-3.5 w-3.5 text-muted-foreground" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                              <path strokeLinecap="round" strokeLinejoin="round" d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" />
                            </svg>
                            {e.time}
                          </span>
                        </div>
                      </td>
                      <td className="px-3 py-3">
                        <div className="flex items-center justify-end gap-2.5 whitespace-nowrap">
                          <span className="font-mono text-xs font-bold tabular-nums text-foreground">{fmtPrice(e.ltp)}</span>
                          <span
                            className={cn(
                              "inline-block min-w-[62px] rounded-md px-1.5 py-0.5 text-right font-mono text-[11px] font-extrabold tabular-nums",
                              e.chg > 0 ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400" : e.chg < 0 ? "bg-rose-500/10 text-rose-600 dark:text-rose-400" : "bg-secondary text-muted-foreground"
                            )}
                          >
                            {fmtPct(e.chg)}
                          </span>
                        </div>
                      </td>
                      <td className="px-3 py-3">
                        {(() => {
                          const has = typeof e.range === "number" && Number.isFinite(e.range);
                          const isMax = has && maxRange !== null && e.range === maxRange;
                          const width = has && maxRange ? Math.max(6, (e.range / maxRange) * 100) : 0;
                          return (
                            <div className="ml-auto flex w-44 items-center gap-3">
                              <div className="h-2 flex-1 overflow-hidden rounded-full bg-indigo-500/10">
                                <div
                                  className={cn("h-full rounded-full transition-all duration-500", isMax ? "bg-indigo-600 dark:bg-indigo-400" : "bg-indigo-400/70 dark:bg-indigo-500/70")}
                                  style={{ width: `${width}%` }}
                                />
                              </div>
                              <span
                                className={cn(
                                  "inline-block min-w-[64px] rounded-lg px-2 py-1 text-center font-mono text-[13px] font-black tabular-nums",
                                  !has
                                    ? "text-muted-foreground"
                                    : isMax
                                      ? "bg-indigo-600 text-white shadow-sm dark:bg-indigo-500"
                                      : "bg-indigo-500/10 text-indigo-700 dark:text-indigo-300"
                                )}
                                title={isMax ? "Widest 09:15–10:15 zone in this tab" : undefined}
                              >
                                {fmtRange(e.range)}
                              </span>
                            </div>
                          );
                        })()}
                      </td>
                      <td className="py-3 pl-3 pr-5">
                        <SpMeter value={e.sp} kind={e.kind} />
                      </td>
                    </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {/* Mobile cards */}
            <div className="divide-y divide-border/60 md:hidden">
              {rows.map((e) => {
                const key = eventKey(e);
                const fresh = key === freshKey;
                return (
                <button
                  key={key}
                  onClick={() => openChart(e)}
                  className={cn(
                    "flex w-full items-center gap-3 px-4 py-3 text-left active:bg-secondary/40",
                    fresh && "animate-in fade-in slide-in-from-top-1 duration-500",
                    fresh && (e.kind === "BO" ? "bg-emerald-500/[0.07]" : "bg-rose-500/[0.07]")
                  )}
                >
                  <span className="w-5 shrink-0 font-mono text-xs font-black text-muted-foreground">{e.rank}</span>
                  <StockLogo symbol={e.symbol} size="w-9 h-9" />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="truncate text-sm font-extrabold text-foreground">{e.symbol}</span>
                      {fresh && (
                        <span className="shrink-0 rounded bg-indigo-600 px-1.5 py-px text-[9px] font-black uppercase text-white dark:bg-indigo-500">New</span>
                      )}
                      <SectorPill sector={e.sector} />
                    </div>
                    <div className="mt-0.5 flex flex-wrap gap-x-1.5 font-mono text-[11px] font-semibold text-muted-foreground">
                      <span className="whitespace-nowrap">{e.time}</span>
                      <span className="whitespace-nowrap">· SP {e.sp === null ? "—" : Math.round(e.sp)}</span>
                      <span className="whitespace-nowrap">· Range {fmtRange(e.range)}</span>
                    </div>
                  </div>
                  <div className="flex shrink-0 flex-col items-end gap-0.5">
                    <span className="font-mono text-xs font-bold tabular-nums text-foreground">{fmtPrice(e.ltp)}</span>
                    <span className={cn("font-mono text-[11px] font-extrabold tabular-nums", e.chg > 0 ? "text-emerald-600 dark:text-emerald-400" : e.chg < 0 ? "text-rose-600 dark:text-rose-400" : "text-muted-foreground")}>
                      {fmtPct(e.chg)}
                    </span>
                  </div>
                </button>
                );
              })}
            </div>
          </>
        )}

        {/* Footer */}
        {updated && (
          <div className="flex flex-wrap items-center justify-end gap-2 border-t border-border px-5 py-3 text-[10px] font-black uppercase tracking-wider text-muted-foreground">
            <span className="font-mono normal-case">Prices as of {updated} IST</span>
          </div>
        )}
      </div>
    </div>
  );
}
