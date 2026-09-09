"use client";

import React, { useState, useEffect } from "react";
import { cn } from "@/lib/utils";
import { apiGet } from "@/lib/api";
import { pollInterval } from "@/lib/market";
import { StockLogo } from "@/components/ui/StockLogo";
import { spFor, ProgressCircle } from "./SelectedSectorSp";

// Server-computed SP ranking, per category tab. "All Stocks" is the overall
// top-30; the others are the engine's per-category lists. This replaces the old
// client-side flatten of /api/stocks -- the ranking is the engine's authority.
const TAB_ENDPOINT = {
  "All Stocks": "/api/sp/overall",
  "Nifty Stocks": "/api/sp/overall/NIFTY",
  "Non Nifty Stocks": "/api/sp/overall/NON_NIFTY",
  "Non Nifty Liquid": "/api/sp/overall/NON_NIFTY_LIQUID",
};

// /api/sp/overall returns {top30}; /api/sp/overall/{tab} returns {stocks}.
const resultKey = (tab) => (tab === "All Stocks" ? "top30" : "stocks");

// StockSP.model_dump() -> the shape this table renders. sp is already the
// {"5M":.., ..} dict spFor() reads; logoBg/initials are derived client-side.
const mapSp = (s) => ({
  symbol: s.symbol,
  chg: s.pct_change ?? 0,
  sp: s.sp || {},
  category: s.category,
});

export function OverallSectorSp({ activeTimeframe }) {
  const [activeTab, setActiveTab] = useState("All Stocks"); // All Stocks, Nifty Stocks, Non Nifty Stocks, Non Nifty Liquid
  const [prevActiveTimeframe, setPrevActiveTimeframe] = useState(activeTimeframe);
  const [sortTimeframe, setSortTimeframe] = useState(activeTimeframe || "5M");
  const [pool, setPool] = useState([]);

  if (activeTimeframe !== prevActiveTimeframe) {
    setPrevActiveTimeframe(activeTimeframe);
    setSortTimeframe(activeTimeframe || "5M");
  }

  // Fetch the server ranking for the active tab, then poll on the market-aware
  // cadence (re-reads pollInterval() each cycle so it flips at open/close). A
  // failed poll keeps the last pool rather than blanking a live board.
  useEffect(() => {
    let alive = true;
    let timer = null;
    const url = TAB_ENDPOINT[activeTab] || "/api/sp/overall";
    const key = resultKey(activeTab);
    const tick = () => {
      apiGet(url)
        .then((res) => {
          if (alive) setPool((Array.isArray(res?.[key]) ? res[key] : []).map(mapSp));
        })
        .catch(() => {})
        .finally(() => {
          if (alive) timer = setTimeout(tick, pollInterval());
        });
    };
    tick();
    return () => {
      alive = false;
      if (timer) clearTimeout(timer);
    };
  }, [activeTab]);

  // Category filtering is server-side now; just sort by the active timeframe's
  // real SP descending (uncomputed values sink) and take the top 15.
  const sortedStocks = [...pool].sort((a, b) => {
    return (spFor(b, sortTimeframe) ?? -1) - (spFor(a, sortTimeframe) ?? -1);
  });
  const displayPool = sortedStocks.slice(0, 15);

  const tabs = ["All Stocks", "Nifty Stocks", "Non Nifty Stocks", "Non Nifty Liquid"];
  const timeframes = ["5M", "10M", "15M", "30M", "1H"];

  return (
    <div className="bg-card rounded-xl border border-border p-4 shadow-sm flex flex-col justify-between">

      {/* Top Section: Header & Timeframe switcher */}
      <div>
        <div className="flex flex-col sm:flex-row sm:items-center justify-between pb-3.5 border-b border-border/40 gap-3">
          <div className="flex items-center gap-2.5">
            {/* Circled Number "4" */}
            <div className="h-6 w-6 rounded-md bg-indigo-600 dark:bg-indigo-500 text-white font-extrabold flex items-center justify-center text-xs shrink-0 shadow-sm">
              4
            </div>
            <h2 className="text-[12px] font-black tracking-wider uppercase text-foreground font-display">
              Overall Sector Stocks SP Calculation Display
            </h2>
          </div>
        </div>

        {/* Sub-Filters / Category Tabs & Subtitle */}
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 my-3">
          <div className="flex flex-wrap gap-2">
            {tabs.map((tab) => (
              <button
                key={tab}
                type="button"
                onClick={() => setActiveTab(tab)}
                className={cn(
                  "px-3 py-1 text-[10px] font-bold rounded-lg border transition-all duration-200 cursor-pointer",
                  activeTab === tab
                    ? "bg-primary text-primary-foreground border-primary shadow-sm"
                    : "bg-secondary text-muted-foreground border-border hover:bg-secondary/80 hover:text-foreground"
                )}
              >
                {tab}
              </button>
            ))}
          </div>
          <div className="text-[10px] font-black text-indigo-600 dark:text-indigo-400 tracking-wider uppercase">
            Sorted by {sortTimeframe} Strength
          </div>
        </div>
      </div>

      {/* Summary Cards — Long / Short counts */}
      {(() => {
        const spThreshold = 50;
        const h1 = (s) => spFor(s, "1H");
        const strongLong = displayPool.filter(s => s.chg >= 0 && h1(s) !== null && h1(s) >= spThreshold).length;
        const weakLong = displayPool.filter(s => s.chg >= 0 && (h1(s) === null || h1(s) < spThreshold)).length;
        const strongShort = displayPool.filter(s => s.chg < 0 && h1(s) !== null && h1(s) >= spThreshold).length;
        const weakShort = displayPool.filter(s => s.chg < 0 && (h1(s) === null || h1(s) < spThreshold)).length;

        // Order: top row = LONG strong + SHORT strong, bottom row = LONG weak + SHORT weak
        const cards = [
          { label: "LONG",  score: 100, count: strongLong,  variant: "long-strong",  up: true },
          { label: "SHORT", score: 100, count: strongShort, variant: "short-strong", up: false },
          { label: "LONG",  score: 0,   count: weakLong,    variant: "long-weak",    up: true },
          { label: "SHORT", score: 0,   count: weakShort,   variant: "short-weak",   up: false },
        ];

        return (
          <div className="grid grid-cols-2 gap-2.5 mb-4 w-full sm:w-fit">
            {cards.map((card) => {
              const isLong = card.up;
              const isStrong = card.score > 0;
              return (
                <div
                  key={card.variant}
                  className={cn(
                    "rounded-2xl border px-4 py-3.5 flex items-center gap-3 transition-all",
                    isLong && isStrong && "border-emerald-300 dark:border-emerald-700 bg-emerald-50/70 dark:bg-emerald-950/20",
                    isLong && !isStrong && "border-border bg-card",
                    !isLong && isStrong && "border-rose-300 dark:border-rose-700 bg-rose-50/70 dark:bg-rose-950/20",
                    !isLong && !isStrong && "border-border bg-card"
                  )}
                >
                  {/* Circular Icon */}
                  <div className={cn(
                    "w-14 h-14 rounded-full flex items-center justify-center shrink-0",
                    isLong && isStrong && "bg-emerald-200 dark:bg-emerald-800",
                    isLong && !isStrong && "bg-emerald-100 dark:bg-emerald-900/50",
                    !isLong && isStrong && "bg-rose-200 dark:bg-rose-800",
                    !isLong && !isStrong && "bg-rose-100 dark:bg-rose-900/50"
                  )}>
                    {card.up ? (
                      <svg className="w-7 h-7 text-emerald-700 dark:text-emerald-200" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M13 7h8m0 0v8m0-8l-8 8-4-4-6 6" />
                      </svg>
                    ) : (
                      <svg className="w-7 h-7 text-rose-700 dark:text-rose-200" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M13 17h8m0 0V9m0 8l-8-8-4 4-6-6" />
                      </svg>
                    )}
                  </div>

                  {/* Label + Score Badge */}
                  <div className="flex flex-col items-start gap-2 min-w-0">
                    <span className="text-sm font-black text-foreground uppercase tracking-wider leading-none">
                      {card.label}
                    </span>
                    <span className={cn(
                      "px-2.5 py-1 rounded-full text-xs font-black leading-none",
                      isStrong
                        ? "bg-emerald-200 text-emerald-800 dark:bg-emerald-800 dark:text-emerald-100"
                        : "bg-rose-100 text-rose-700 dark:bg-rose-900/50 dark:text-rose-300"
                    )}>
                      {card.score}
                    </span>
                  </div>

                  {/* Spacer pushes count to the right */}
                  <div className="flex-1" />

                  {/* Stock Count */}
                  <div className="flex flex-col items-center min-w-0 shrink-0">
                    <span className="text-3xl font-black text-foreground leading-none tabular-nums">{card.count}</span>
                    <span className="text-[9px] font-black text-muted-foreground uppercase tracking-widest leading-none mt-1.5">Stocks</span>
                  </div>
                </div>
              );
            })}
          </div>
        );
      })()}

      {/* Grid / Table */}
      <div className="flex-1 overflow-x-auto no-scrollbar">
        <table className="w-full text-left text-[11px] font-sans border-collapse table-fixed">
          <thead>
            <tr className="bg-[#f1f5f9] dark:bg-slate-800 text-muted-foreground/65 font-black uppercase text-[10px] tracking-wider select-none h-10">
              <th className="py-2.5 px-3 text-left font-mono rounded-l-md w-[8%]">Rank</th>
              <th className="py-2.5 px-3 text-left w-[22%]">Stock</th>
              {timeframes.map((tf) => {
                const isColActive = sortTimeframe === tf;
                return (
                  <th
                    key={tf}
                    onClick={() => setSortTimeframe(tf)}
                    className={cn(
                      "p-1 text-right font-mono cursor-pointer select-none w-[14%]",
                      tf === "1H" ? "rounded-r-md" : ""
                    )}
                  >
                    <div className={cn(
                      "py-1.5 pr-2.5 pl-1.5 rounded-md text-right transition-all",
                      isColActive
                        ? "bg-white dark:bg-slate-900 text-indigo-600 dark:text-indigo-400 font-black shadow-[0_2px_8px_rgba(0,0,0,0.06)] dark:shadow-[0_2px_8px_rgba(0,0,0,0.3)] border border-indigo-500/10 scale-[1.04]"
                        : "text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200"
                    )}>
                      {tf}
                    </div>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody className="divide-y divide-border/10">
            {displayPool.map((stock, idx) => {
              return (
                <tr key={stock.symbol} className="hover:bg-secondary/10 transition-colors group">
                  <td className="py-2.5 pr-2 font-semibold font-mono text-muted-foreground/80 w-[8%]">
                    {idx + 1}
                  </td>
                  <td className="py-2.5 px-2 font-bold text-foreground w-[22%]">
                    <div className="flex items-center gap-2">
                      <StockLogo symbol={stock.symbol} size="sm" />
                      <span className="truncate tracking-tight">{stock.symbol}</span>
                      <svg
                        onClick={(e) => {
                          e.stopPropagation();
                        }}
                        className="w-3.5 h-3.5 text-muted-foreground/45 hover:text-amber-500 hover:fill-amber-500 transition-colors cursor-pointer shrink-0"
                        fill="none"
                        viewBox="0 0 24 24"
                        stroke="currentColor"
                        strokeWidth="2.5"
                        title="Add Stock to Watchlist"
                      >
                        <path strokeLinecap="round" strokeLinejoin="round" d="M11.049 2.927c.3-.921 1.603-.921 1.902 0l1.519 4.674a1 1 0 00.95.69h4.907c.969 0 1.371 1.24.588 1.81l-3.97 2.883a1 1 0 00-.364 1.118l1.518 4.674c.3.922-.755 1.688-1.538 1.118l-3.971-2.883a1 1 0 00-1.17 0l-3.97 2.883c-.783.57-1.838-.197-1.538-1.118l1.518-4.674a1 1 0 00-.364-1.118L2.98 10.1c-.783-.57-.38-1.81.588-1.81h4.914a1 1 0 00.951-.69l1.519-4.674z" />
                      </svg>
                    </div>
                  </td>
                  {timeframes.map((tf) => {
                    const val = spFor(stock, tf);
                    const isColActive = sortTimeframe === tf;
                    return (
                      <td
                        key={tf}
                        className={cn(
                          "py-2.5 px-3 text-right w-[14%]",
                          isColActive ? "bg-secondary/5" : ""
                        )}
                      >
                        <div className="flex justify-end">
                          {val === null ? (
                            <span className="inline-flex w-14 items-center justify-center text-[10px] font-bold text-muted-foreground/50" title="SP not yet computed for this timeframe">
                              —
                            </span>
                          ) : (
                            <ProgressCircle value={val} isActive={isColActive} tf={tf} isPositive={stock.chg >= 0} />
                          )}
                        </div>
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {/* Footer Info */}
      <div className="border-t border-border/40 pt-3.5 mt-3 flex items-center justify-between text-[10px] font-bold text-muted-foreground uppercase">
        <div className="flex items-center gap-1">
          <svg className="w-3.5 h-3.5 text-muted-foreground/80" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
            <path strokeLinecap="round" strokeLinejoin="round" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
          </svg>
          <span>Showing 1 to 15 of 15 stocks</span>
        </div>
        <div className="flex items-center gap-1.5 font-sans">
          <span>Live SP — refreshes every few seconds</span>
          <svg className="w-3.5 h-3.5 animate-pulse text-indigo-500" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
            <path strokeLinecap="round" strokeLinejoin="round" d="M4 4v5h.582m15.356 2A8.001 8.001 0 1121.21 7.89M21 8h-5V3" />
          </svg>
        </div>
      </div>

    </div>
  );
}
