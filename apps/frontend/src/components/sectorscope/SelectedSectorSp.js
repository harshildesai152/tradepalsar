"use client";

import React, { useState } from "react";
import { cn } from "@/lib/utils";
import { StarButton } from "@/components/ui/StarButton";
import { StockLogo } from "@/components/ui/StockLogo";

// Real SP for a stock at a timeframe, straight from the engine's /api/stocks
// `sp` payload. Null means the engine hasn't computed that timeframe yet.
export function spFor(stock, tf) {
  const sp = stock?.sp || {};
  const v = sp[tf];
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

export function ProgressCircle({ value, isActive, tf, isPositive }) {
  const scoreDisplay = value > 10 ? Math.round(value) : Math.round(Math.min(100, Math.max(0, value * 20)));

  return (
    <div className={cn(
      "inline-block px-2.5 py-1 rounded-full text-[10px] font-extrabold w-14 text-center select-none tracking-tight transition-all",
      isPositive
        ? isActive
          ? "bg-emerald-200 text-emerald-950 dark:bg-emerald-900/60 dark:text-emerald-250 ring-1 ring-emerald-500/30 scale-105"
          : "bg-emerald-100 text-emerald-850 dark:bg-emerald-950/40 dark:text-emerald-300"
        : isActive
          ? "bg-rose-200 text-rose-950 dark:bg-rose-900/60 dark:text-rose-250 ring-1 ring-rose-500/30 scale-105"
          : "bg-rose-100 text-rose-850 dark:bg-rose-950/40 dark:text-rose-300"
    )}>
      {scoreDisplay}
    </div>
  );
}

// Clickable row of every available sector (strongest %-change first). Selecting
// one drives the panel below. Rendered in BOTH the empty and selected states so
// there is always a visible picker -- the old dropdown lived only in the header,
// which never rendered while no sector was selected ("pick above" with nothing
// above).
function SectorChips({ allSectors, activeId, onSelect, suppressScrollRef }) {
  if (!allSectors || !onSelect) return null;
  const list = Object.values(allSectors)
    .filter(sec => sec && typeof sec === 'object' && sec.stocks)
    .sort((a, b) => (b.pct ?? 0) - (a.pct ?? 0));
  if (!list.length) return null;
  return (
    <div className="flex flex-wrap gap-1.5 mb-3">
      {list.map((sec) => {
        const active = sec.id === activeId;
        const pos = (sec.pct ?? 0) >= 0;
        return (
          <button
            key={sec.id}
            type="button"
            onClick={() => {
              if (suppressScrollRef) suppressScrollRef.current = true;
              onSelect(sec.id);
            }}
            className={cn(
              "px-2.5 py-1 text-[10px] font-bold rounded-lg border transition-all cursor-pointer flex items-center gap-1.5",
              active
                ? "bg-primary text-primary-foreground border-primary shadow-sm"
                : "bg-secondary text-muted-foreground border-border hover:bg-secondary/80 hover:text-foreground"
            )}
          >
            <span className="uppercase tracking-wide">{sec.name}</span>
            <span
              className={cn(
                "font-mono",
                active ? "" : pos ? "text-emerald-600 dark:text-emerald-400" : "text-rose-600 dark:text-rose-400"
              )}
            >
              {pos ? "+" : ""}{(sec.pct ?? 0).toFixed(2)}%
            </span>
          </button>
        );
      })}
    </div>
  );
}

export function SelectedSectorSp({ activeSector, activeTimeframe, allSectors, onSelectSector, suppressScrollRef }) {
  const [prevActiveTimeframe, setPrevActiveTimeframe] = useState(activeTimeframe);
  const [sortTimeframe, setSortTimeframe] = useState(activeTimeframe || "1H");

  if (activeTimeframe !== prevActiveTimeframe) {
    setPrevActiveTimeframe(activeTimeframe);
    setSortTimeframe(activeTimeframe || "1H");
  }

  // No sector selected: prompt, never fall back to mock IT prices. The old
  // fixture rendered stale LTPs that looked exactly like live quotes.
  const sector = activeSector;

  if (!sector?.stocks?.length) {
    return (
      <div className="bg-card rounded-xl border border-border p-4 shadow-sm">
        <div className="flex items-center gap-2.5 pb-3.5 border-b border-border/40 mb-3">
          <div className="h-6 w-6 rounded-md bg-indigo-600 dark:bg-indigo-500 text-white font-extrabold flex items-center justify-center text-xs shrink-0 shadow-sm">
            3
          </div>
          <h2 className="text-[12px] font-black tracking-wider uppercase text-foreground font-display">
            Selected Sector Stocks SP Calculation Display
          </h2>
        </div>
        <SectorChips
          allSectors={allSectors}
          activeId={activeSector?.id}
          onSelect={onSelectSector}
          suppressScrollRef={suppressScrollRef}
        />
        <div className="rounded-2xl border border-dashed border-border bg-card/40 px-6 py-10 text-center">
          <h3 className="text-sm font-bold text-foreground">No sector selected</h3>
          <p className="mx-auto mt-1 max-w-[46ch] text-xs text-muted-foreground">
            Pick a sector above to see its stocks ranked by SP across each timeframe.
          </p>
        </div>
      </div>
    );
  }

  // Map stocks, keeping the engine's real per-timeframe SP values.
  const stocksWithSp = sector.stocks.map((stock) => ({ ...stock }));

  // Sort stocks based on active timeframe's real SP descending; stocks the
  // engine hasn't scored yet sort to the bottom (never fabricated).
  const sortedStocks = [...stocksWithSp].sort((a, b) => {
    return (spFor(b, sortTimeframe) ?? -1) - (spFor(a, sortTimeframe) ?? -1);
  });

  const timeframes = ["5M", "10M", "15M", "30M", "1H"];

  return (
    <div className="bg-card rounded-xl border border-border p-4 shadow-sm flex flex-col justify-between">

      {/* Header */}
      <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-3 pb-3.5 border-b border-border/40 mb-3">
        <div className="flex flex-col gap-1">
          <div className="flex items-center gap-2.5">
            {/* Circled Number "3" */}
            <div className="h-6 w-6 rounded-md bg-indigo-600 dark:bg-indigo-500 text-white font-extrabold flex items-center justify-center text-xs shrink-0 shadow-sm">
              3
            </div>
            <h2 className="text-[12px] font-black tracking-wider uppercase text-foreground font-display">
              Selected Sector Stocks SP Calculation Display
            </h2>
          </div>
          <div className="text-[10px] font-extrabold text-indigo-600 dark:text-indigo-400 tracking-wider uppercase mt-1 pl-8">
            Sorted by {sortTimeframe} Strength
          </div>
        </div>

      </div>

      {/* Sector picker: click any sector to switch the panel below. */}
      <SectorChips
        allSectors={allSectors}
        activeId={activeSector?.id}
        onSelect={onSelectSector}
        suppressScrollRef={suppressScrollRef}
      />

      {/* Summary Cards — Long / Short counts */}
      {(() => {
        const spThreshold = 50;
        const h1 = (s) => spFor(s, "1H");
        const strongLong = stocksWithSp.filter(s => s.chg >= 0 && h1(s) !== null && h1(s) >= spThreshold).length;
        const weakLong = stocksWithSp.filter(s => s.chg >= 0 && (h1(s) === null || h1(s) < spThreshold)).length;
        const strongShort = stocksWithSp.filter(s => s.chg < 0 && h1(s) !== null && h1(s) >= spThreshold).length;
        const weakShort = stocksWithSp.filter(s => s.chg < 0 && (h1(s) === null || h1(s) < spThreshold)).length;

        const cards = [
          { label: "LONG", score: 100, count: strongLong, variant: "long-strong", up: true },
          { label: "LONG", score: 0,   count: weakLong,   variant: "long-weak",   up: true },
          { label: "SHORT", score: 100, count: strongShort, variant: "short-strong", up: false },
          { label: "SHORT", score: 0,   count: weakShort,   variant: "short-weak",   up: false },
        ];

        return (
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-4 w-full">
            {cards.map((card) => {
              const isLong = card.label === "LONG";
              const isStrong = card.score > 0;
              return (
                <div
                  key={card.variant}
                  className={cn(
                    "rounded-xl border p-3.5 flex items-center justify-center gap-3 w-full min-w-0 transition-all",
                    isLong && isStrong && "border-emerald-300 dark:border-emerald-800 bg-emerald-50/50 dark:bg-emerald-950/20",
                    isLong && !isStrong && "border-border bg-card",
                    !isLong && isStrong && "border-rose-300 dark:border-rose-800 bg-rose-50/50 dark:bg-rose-950/20",
                    !isLong && !isStrong && "border-border bg-card"
                  )}
                >
                  {/* Arrow Icon */}
                  <div className={cn(
                    "w-10 h-10 rounded-lg flex items-center justify-center shrink-0",
                    isLong ? "bg-emerald-100 dark:bg-emerald-900/50" : "bg-rose-100 dark:bg-rose-900/50"
                  )}>
                    {card.up ? (
                      <svg className="w-5 h-5 text-emerald-600 dark:text-emerald-400" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M13 7h8m0 0v8m0-8l-8 8-4-4-6 6" />
                      </svg>
                    ) : (
                      <svg className="w-5 h-5 text-rose-600 dark:text-rose-400" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M13 17h8m0 0V9m0 8l-8-8-4 4-6-6" />
                      </svg>
                    )}
                  </div>

                  {/* Text + Badge */}
                  <div className="flex flex-col items-center gap-1 min-w-0">
                    <span className="text-[10px] font-extrabold text-foreground uppercase tracking-wide">
                      {card.label}
                    </span>
                    <span className={cn(
                      "px-2.5 py-0.5 rounded-full text-[11px] font-black",
                      isLong && isStrong && "bg-emerald-200 text-emerald-900 dark:bg-emerald-800 dark:text-emerald-100",
                      isLong && !isStrong && "bg-rose-100 text-rose-700 dark:bg-rose-900/50 dark:text-rose-300",
                      !isLong && isStrong && "bg-rose-200 text-rose-900 dark:bg-rose-800 dark:text-rose-100",
                      !isLong && !isStrong && "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/50 dark:text-emerald-300"
                    )}>
                      {card.score}
                    </span>
                  </div>

                  {/* Separator */}
                  <div className="w-px h-8 bg-border/60 shrink-0" />

                  {/* Stock Count */}
                  <div className="flex flex-col items-center min-w-0">
                    <span className="text-xl font-black text-foreground leading-none">{card.count}</span>
                    <span className="text-[9px] font-bold text-muted-foreground uppercase tracking-wider">Stocks</span>
                  </div>
                </div>
              );
            })}
          </div>
        );
      })()}

      {/* Table Container */}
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
            {sortedStocks.map((stock, idx) => {
              // Direction comes from the stock's real day change, never from a
              // row index -- SP values are the engine's real ones or a dash.
              const isPositive = stock.chg >= 0;

              return (
                <tr key={stock.symbol} className="hover:bg-secondary/10 transition-colors group">
                  {/* Rank */}
                  <td className="py-2.5 px-3 font-semibold font-mono text-muted-foreground/80 w-[8%]">
                    {idx + 1}
                  </td>
                  {/* Logo + Symbol */}
                  <td className="py-2.5 px-2 font-bold text-foreground w-[22%]">
                    <div className="flex items-center gap-2">
                      <StockLogo symbol={stock.symbol} size="sm" />
                      <span className="truncate tracking-tight text-[13px] font-black text-foreground">{stock.symbol}</span>
                      <StarButton symbol={stock.symbol} size="sm" />
                    </div>
                  </td>
                  {/* Timeframe values */}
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
                            <ProgressCircle value={val} isActive={isColActive} tf={tf} isPositive={isPositive} />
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

    </div>
  );
}
