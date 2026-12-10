"use client";

// 1H SP Breakout Board -- the only content of the /sectorscope page.
//
// Shows every stock that has a REAL 1H-zone breakout (or breakdown) event
// today. All numbers come from the backend /api/stocks payload (REST or the
// /ws full-state push): breakout_time / breakdown_time are read from the
// BreakoutEvent table, sp["1H"] from the SP engine, pct_change from the live
// feed. Nothing is computed or invented here beyond sorting and counting.
//
// Ranking follows the Part-3 spec: earliest breakout time = rank 1.
// Only events the backend flags `sp_panel_eligible` (candle closed after 10:15
// and by 11:15 IST) are listed, so nothing new is added after 11:15. The zone
// range % (09:15-10:15 low -> high) also comes from the backend.

import React, { useMemo, useState } from "react";
import { cn } from "@/lib/utils";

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
  const v = stock?.sp?.["1H"];
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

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

function StockLogo({ symbol, size = "w-8 h-8" }) {
  const [failed, setFailed] = useState(false);
  if (failed) {
    return (
      <div className={cn(size, "rounded-full flex items-center justify-center text-[10px] font-extrabold bg-secondary text-foreground/70 shrink-0 border border-border")}>
        {symbol.slice(0, 2)}
      </div>
    );
  }
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={`/logos/${symbol}.png`}
      alt=""
      onError={() => setFailed(true)}
      className={cn(size, "rounded-full object-contain shrink-0 bg-white border border-border/60 p-0.5")}
    />
  );
}

function SpMeter({ value, mode }) {
  if (value === null) {
    return <span className="text-xs font-bold text-muted-foreground/50" title="1H SP not computed yet">—</span>;
  }
  const v = Math.max(0, Math.min(100, value));
  return (
    <div className="flex items-center gap-2.5 justify-end">
      <div className="w-20 h-1.5 rounded-full bg-secondary overflow-hidden">
        <div
          className={cn("h-full rounded-full transition-all duration-500", mode === "BO" ? "bg-emerald-500" : "bg-rose-500")}
          style={{ width: `${Math.max(3, v)}%` }}
        />
      </div>
      <span className="w-8 text-right font-mono text-sm font-extrabold text-foreground tabular-nums">{Math.round(value)}</span>
    </div>
  );
}

function StatCard({ label, value, sub, accent }) {
  return (
    <div className="rounded-2xl border border-border bg-card px-4 py-3.5 shadow-sm min-w-0">
      <div className="text-[10px] font-black uppercase tracking-widest text-muted-foreground">{label}</div>
      <div className={cn("mt-1.5 text-xl font-black tracking-tight truncate", accent || "text-foreground")}>{value}</div>
      <div className="mt-0.5 text-[11px] font-semibold text-muted-foreground truncate">{sub}</div>
    </div>
  );
}

export function BreakoutBoard({ sectors = {}, isLoading = false, isLive = false }) {
  const [mode, setMode] = useState("BO"); // "BO" | "BD"
  const [sectorFilter, setSectorFilter] = useState("ALL");
  const [query, setQuery] = useState("");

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

  const modeEvents = useMemo(() => events.filter((e) => e.kind === mode), [events, mode]);
  const boCount = useMemo(() => events.filter((e) => e.kind === "BO").length, [events]);
  const bdCount = events.length - boCount;

  // Sector chips with counts for the active tab.
  const sectorCounts = useMemo(() => {
    const m = {};
    modeEvents.forEach((e) => { m[e.sector] = (m[e.sector] || 0) + 1; });
    return Object.entries(m).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  }, [modeEvents]);

  // Reset a sector filter that no longer has any rows in this tab.
  const activeSector = sectorFilter !== "ALL" && !sectorCounts.some(([s]) => s === sectorFilter) ? "ALL" : sectorFilter;

  const rows = useMemo(() => {
    const q = query.trim().toUpperCase();
    return modeEvents
      .filter((e) => activeSector === "ALL" || e.sector === activeSector)
      .filter((e) => !q || e.symbol.includes(q) || (e.name || "").toUpperCase().includes(q))
      .sort((a, b) => a.minutes - b.minutes || (b.sp ?? -1) - (a.sp ?? -1) || a.symbol.localeCompare(b.symbol));
  }, [modeEvents, activeSector, query]);

  // Largest zone range % in the active tab: scales the Range % bars so each
  // row reads relative to today's widest 09:15-10:15 zone. Display-only.
  const maxRange = useMemo(() => {
    const vals = modeEvents.map((e) => e.range).filter((v) => typeof v === "number" && Number.isFinite(v) && v > 0);
    return vals.length ? Math.max(...vals) : null;
  }, [modeEvents]);

  // Summary figures (for the active tab, whole market).
  const summary = useMemo(() => {
    if (!modeEvents.length) return null;
    const first = [...modeEvents].sort((a, b) => a.minutes - b.minutes)[0];
    const withSp = modeEvents.filter((e) => e.sp !== null);
    const strongest = withSp.length ? withSp.reduce((a, b) => (b.sp > a.sp ? b : a)) : null;
    const topSector = sectorCounts[0];
    return { first, strongest, topSector };
  }, [modeEvents, sectorCounts]);

  const label = mode === "BO" ? "Breakout" : "Breakdown";
  const updated = fmtUpdated(sectors.updated_at);
  const openChart = (e) =>
    window.open(`/sectorscope/charts?symbols=${encodeURIComponent(e.symbol)}&sector=${encodeURIComponent(e.sector)}`, "_blank");

  return (
    <div className="space-y-5">
      {/* Title row */}
      <div className="flex flex-col gap-3 md:flex-row md:items-end md:justify-between">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="text-lg font-black tracking-tight text-foreground">1H SP Breakout Board</h2>
            <span
              className={cn(
                "inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[10px] font-black uppercase tracking-wider",
                isLive ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400" : "border-border bg-secondary text-muted-foreground"
              )}
            >
              <span className={cn("h-1.5 w-1.5 rounded-full", isLive ? "bg-emerald-500 animate-pulse" : "bg-muted-foreground/50")} />
              {isLive ? "Live" : "Snapshot"}
            </span>
          </div>
          <p className="mt-1 text-xs font-medium text-muted-foreground">
            Stocks whose 1-minute close crossed the 09:15–10:15 zone {mode === "BO" ? "high" : "low"} between 10:15 and 11:15 AM. Earliest {label.toLowerCase()} is rank 1.
          </p>
        </div>

        {/* BO / BD tabs */}
        <div className="inline-flex self-start rounded-xl border border-border bg-card p-1 shadow-sm md:self-auto">
          {[
            { id: "BO", text: "Breakouts", n: boCount, on: "bg-emerald-500 shadow-sm" },
            { id: "BD", text: "Breakdowns", n: bdCount, on: "bg-rose-500 shadow-sm" },
          ].map((t) => (
            <button
              key={t.id}
              onClick={() => setMode(t.id)}
              className={cn(
                "group flex items-center gap-2 rounded-lg px-3.5 py-1.5 transition-colors cursor-pointer",
                mode === t.id ? t.on : "hover:bg-secondary/60"
              )}
            >
              {/* Text styles live on spans: a global unlayered `button { color/font: inherit }`
                  rule overrides Tailwind utilities set on the <button> itself. */}
              <span className={cn("text-xs font-black uppercase tracking-wider", mode === t.id ? "text-white" : "text-muted-foreground group-hover:text-foreground")}>{t.text}</span>
              <span className={cn("rounded-md px-1.5 py-px font-mono text-[10px] font-bold", mode === t.id ? "bg-white/20 text-white" : "bg-secondary text-muted-foreground")}>{t.n}</span>
            </button>
          ))}
        </div>
      </div>

      {/* Summary cards */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard
          label={`Total ${label}s`}
          value={isLoading && !tracked ? "…" : modeEvents.length}
          sub={tracked ? `of ${tracked} F&O stocks tracked` : "Waiting for data"}
          accent={mode === "BO" ? "text-emerald-600 dark:text-emerald-400" : "text-rose-600 dark:text-rose-400"}
        />
        <StatCard
          label={`First ${label}`}
          value={summary ? summary.first.symbol : "—"}
          sub={summary ? `at ${summary.first.time} · ${summary.first.sector}` : "None yet today"}
        />
        <StatCard
          label="Highest 1H SP"
          value={summary?.strongest ? summary.strongest.symbol : "—"}
          sub={summary?.strongest ? `SP ${Math.round(summary.strongest.sp)} · ${summary.strongest.sector}` : "None yet today"}
        />
        <StatCard
          label="Most Active Sector"
          value={summary?.topSector ? summary.topSector[0] : "—"}
          sub={summary?.topSector ? `${summary.topSector[1]} ${label.toLowerCase()}${summary.topSector[1] > 1 ? "s" : ""}` : "None yet today"}
        />
      </div>

      {/* Board */}
      <div className="rounded-2xl border border-border bg-card shadow-sm">
        {/* Filters */}
        <div className="flex flex-col gap-3 border-b border-border p-4 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex flex-wrap gap-1.5">
            <button
              onClick={() => setSectorFilter("ALL")}
              className={cn(
                "rounded-full border px-3 py-1 leading-none transition-colors cursor-pointer",
                activeSector === "ALL" ? "border-slate-900 bg-slate-900 dark:border-white dark:bg-white" : "border-border hover:bg-secondary/60"
              )}
            >
              <span className={cn("text-[10px] font-black uppercase tracking-wider", activeSector === "ALL" ? "text-white dark:text-slate-900" : "text-muted-foreground")}>All · {modeEvents.length}</span>
            </button>
            {sectorCounts.map(([s, n]) => (
              <button
                key={s}
                onClick={() => setSectorFilter(s === activeSector ? "ALL" : s)}
                className={cn(
                  "rounded-full border px-3 py-1 leading-none transition-colors cursor-pointer",
                  activeSector === s ? "border-slate-900 bg-slate-900 dark:border-white dark:bg-white" : "border-border hover:bg-secondary/60"
                )}
              >
                <span className={cn("text-[10px] font-black uppercase tracking-wider", activeSector === s ? "text-white dark:text-slate-900" : "text-muted-foreground")}>{s} · {n}</span>
              </button>
            ))}
          </div>
          <div className="relative w-full text-xs font-semibold text-foreground lg:w-60">
            <svg className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
              <path strokeLinecap="round" strokeLinejoin="round" d="M21 21l-4.35-4.35M11 18a7 7 0 100-14 7 7 0 000 14z" />
            </svg>
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search stock"
              className="w-full rounded-lg border border-border bg-background py-1.5 pl-8 pr-3 placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-indigo-500/30"
            />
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
              {modeEvents.length ? `No ${label.toLowerCase()}s match this filter` : `No ${label.toLowerCase()}s in the 10:15–11:15 window`}
            </p>
            <p className="max-w-sm text-xs text-muted-foreground">
              {modeEvents.length
                ? "Clear the search or pick another sector."
                : "Stocks appear here when a 1-minute candle closes beyond the 09:15–10:15 zone between 10:15 and 11:15 AM IST. No new stocks are added after 11:15."}
            </p>
          </div>
        ) : (
          <>
            {/* Desktop table */}
            <div className="hidden overflow-x-auto md:block">
              <table className="w-full border-collapse text-left">
                <thead>
                  <tr className="border-b border-border bg-secondary/40 text-[10px] font-black uppercase tracking-widest text-muted-foreground">
                    <th className="w-14 py-3 pl-5 pr-2">Rank</th>
                    <th className="px-3 py-3">Stock</th>
                    <th className="px-3 py-3">Sector</th>
                    <th className="px-3 py-3">{label} Time</th>
                    <th className="px-3 py-3 text-right">LTP</th>
                    <th className="px-3 py-3 text-right" title="09:15–10:15 zone: (High − Low) ÷ Low. Bar is relative to the widest zone in this tab.">Range %</th>
                    <th className="py-3 pl-3 pr-5 text-right">1H SP</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/60">
                  {rows.map((e, i) => (
                    <tr
                      key={`${e.kind}-${e.symbol}`}
                      onClick={() => openChart(e)}
                      title={`Open ${e.symbol} chart`}
                      className="group cursor-pointer transition-colors hover:bg-secondary/40"
                    >
                      <td className="py-3 pl-5 pr-2">
                        <span
                          className={cn(
                            "inline-flex h-7 w-7 items-center justify-center rounded-lg font-mono text-xs font-black",
                            i < 3
                              ? mode === "BO" ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300" : "bg-rose-500/15 text-rose-700 dark:text-rose-300"
                              : "text-muted-foreground"
                          )}
                        >
                          {i + 1}
                        </span>
                      </td>
                      <td className="px-3 py-3">
                        <div className="flex items-center gap-3 min-w-0">
                          <StockLogo symbol={e.symbol} />
                          <div className="min-w-0">
                            <div className="text-sm font-extrabold tracking-tight text-foreground group-hover:text-indigo-600 dark:group-hover:text-indigo-400">{e.symbol}</div>
                            {displayName(e) && <div className="max-w-[220px] truncate text-[11px] font-medium text-muted-foreground">{displayName(e)}</div>}
                          </div>
                        </div>
                      </td>
                      <td className="px-3 py-3">
                        <span className={cn("inline-block rounded-md border px-2 py-0.5 text-[10px] font-black uppercase tracking-wider", pillClass(e.sector))}>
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
                        <SpMeter value={e.sp} mode={mode} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Mobile cards */}
            <div className="divide-y divide-border/60 md:hidden">
              {rows.map((e, i) => (
                <button
                  key={`${e.kind}-${e.symbol}`}
                  onClick={() => openChart(e)}
                  className="flex w-full items-center gap-3 px-4 py-3 text-left active:bg-secondary/40"
                >
                  <span className="w-5 shrink-0 font-mono text-xs font-black text-muted-foreground">{i + 1}</span>
                  <StockLogo symbol={e.symbol} size="w-9 h-9" />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="truncate text-sm font-extrabold text-foreground">{e.symbol}</span>
                      <span className={cn("shrink-0 rounded border px-1.5 py-px text-[9px] font-black uppercase", pillClass(e.sector))}>{e.sector}</span>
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
              ))}
            </div>
          </>
        )}

        {/* Footer */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border px-5 py-3 text-[10px] font-black uppercase tracking-wider text-muted-foreground">
          <div className="flex flex-wrap gap-x-5 gap-y-1">
            <span>SP: Strength Percentage (1H candle, 09:15–10:15)</span>
            <span>Range: 09:15–10:15 low → high %</span>
            <span>Window: 10:15–11:15 AM</span>
            <span>Click a row to open its chart</span>
          </div>
          {updated && <span className="font-mono normal-case">Updated {updated} IST</span>}
        </div>
      </div>
    </div>
  );
}
