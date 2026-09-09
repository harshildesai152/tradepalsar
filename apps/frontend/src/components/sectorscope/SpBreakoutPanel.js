"use client";

import React, { useState } from "react";
import { cn } from "@/lib/utils";
import { spFor } from "./SelectedSectorSp";

function getSectorPillStyles(sector) {
  switch (sector) {
    case "POWER":
      return "bg-yellow-500/10 text-yellow-600 border border-yellow-500/20 dark:bg-yellow-500/20 dark:text-yellow-400";
    case "IT":
      return "bg-blue-500/10 text-blue-600 border border-blue-500/20 dark:bg-blue-500/20 dark:text-blue-400";
    case "BANKING":
      return "bg-purple-500/10 text-purple-600 border border-purple-500/20 dark:bg-purple-500/20 dark:text-purple-400";
    case "AUTO":
      return "bg-sky-500/10 text-sky-600 border border-sky-500/20 dark:bg-sky-500/20 dark:text-sky-400";
    case "FMCG":
      return "bg-amber-500/10 text-amber-600 border border-amber-500/20 dark:bg-amber-500/20 dark:text-amber-400";
    case "PHARMA":
      return "bg-indigo-500/10 text-indigo-600 border border-indigo-500/20 dark:bg-indigo-500/20 dark:text-indigo-400";
    case "METAL":
      return "bg-rose-500/10 text-rose-600 border border-rose-500/20 dark:bg-rose-500/20 dark:text-rose-400";
    case "OIL & GAS":
      return "bg-stone-500/10 text-stone-600 border border-stone-500/20 dark:bg-stone-500/20 dark:text-stone-400";
    default:
      return "bg-slate-500/10 text-slate-600 border border-slate-500/20 dark:bg-slate-500/20 dark:text-slate-400";
  }
}

export function SpBreakoutPanel({ allSectors = {}, selectedSector = null }) {
  const [filterMode, setFilterMode] = useState("BO"); // "BO" | "BD"
  const [logoErrors, setLogoErrors] = useState({});

  // Collect all stocks based on selectedSector
  let sectorList = [];
  if (selectedSector && allSectors[selectedSector]) {
    sectorList = [allSectors[selectedSector]];
  } else {
    sectorList = Object.values(allSectors).filter(sec => sec && typeof sec === 'object' && sec.stocks);
  }

  // Flatten and map all stocks that have a REAL 1H-SP breakout or breakdown
  // event today (from the engine's breakout_time / breakdown_time fields).
  // Stocks without an event are not "breakouts" and are never shown.
  const allStocks = [];
  sectorList.forEach((sector) => {
    if (sector && sector.stocks) {
      sector.stocks.forEach((stock) => {
        const isBo = Boolean(stock.breakout_time);
        const isBd = Boolean(stock.breakdown_time);
        if (!isBo && !isBd) return;

        allStocks.push({
          symbol: stock.symbol,
          initials: stock.initials,
          logoBg: stock.logoBg,
          sp: spFor(stock, "1H"),
          time: isBo ? stock.breakout_time : stock.breakdown_time,
          chg: stock.chg,
          sectorName: sector.name,
          isBo
        });
      });
    }
  });

  // Filter stocks by BO vs BD mode
  const filteredStocks = allStocks.filter((stock) => {
    return filterMode === "BO" ? stock.isBo : !stock.isBo;
  });

  // Sort descending by real 1H SP (uncomputed values sink), then by day change.
  const sortedStocks = filteredStocks.sort((a, b) => {
    const sa = a.sp ?? -1;
    const sb = b.sp ?? -1;
    if (sb !== sa) return sb - sa;
    return Math.abs(b.chg) - Math.abs(a.chg);
  });

  // Take top 10 items
  const topStocks = sortedStocks.slice(0, 10).map((stock, index) => ({
    rank: index + 1,
    ...stock
  }));

  const activeSectorName = selectedSector && allSectors[selectedSector]
    ? `${allSectors[selectedSector].name} Sector`
    : "All Sectors";

  return (
    <div className="bg-card rounded-xl border border-border p-4 shadow-sm flex flex-col justify-between">
      
      {/* Header */}
      <div className="flex items-center justify-between pb-3.5 border-b border-border/40 mb-3 gap-2">
        <div className="flex items-center gap-2.5">
          {/* Circled Number "5" */}
          <div className="h-6 w-6 rounded-md bg-indigo-600 dark:bg-indigo-500 text-white font-extrabold flex items-center justify-center text-xs shrink-0 shadow-sm font-sans">
            5
          </div>
          <h2 className="text-[12px] font-black tracking-wider uppercase text-foreground font-display">
            1H SP Breakout Panel ({activeSectorName})
          </h2>
        </div>

        {/* BO / BD Buttons */}
        <div className="flex items-center gap-2 shrink-0">
          {/* BO Button */}
          <button
            onClick={() => setFilterMode("BO")}
            className={cn(
              "flex items-center gap-1.5 px-3 py-1 rounded-lg text-[10px] font-black tracking-wider transition-all duration-200 border cursor-pointer",
              filterMode === "BO"
                ? "bg-emerald-500/10 border-emerald-500/30 text-emerald-600 dark:text-emerald-400 shadow-sm"
                : "bg-transparent border-border text-muted-foreground hover:bg-secondary/40 hover:text-foreground"
            )}
          >
            BO
            <svg className="w-3 h-3" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3.5" strokeLinecap="round" strokeLinejoin="round">
              <polyline points="23 6 13.5 15.5 8.5 10.5 1 18" />
              <polyline points="17 6 23 6 23 12" />
            </svg>
          </button>
          
          {/* BD Button */}
          <button
            onClick={() => setFilterMode("BD")}
            className={cn(
              "flex items-center gap-1.5 px-3 py-1 rounded-lg text-[10px] font-black tracking-wider transition-all duration-200 border cursor-pointer",
              filterMode === "BD"
                ? "bg-rose-500/10 border-rose-500/30 text-rose-600 dark:text-rose-400 shadow-sm"
                : "bg-transparent border-border text-muted-foreground hover:bg-secondary/40 hover:text-foreground"
            )}
          >
            BD
            <svg className="w-3 h-3" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3.5" strokeLinecap="round" strokeLinejoin="round">
              <polyline points="23 18 13.5 8.5 8.5 13.5 1 6" />
              <polyline points="17 18 23 18 23 12" />
            </svg>
          </button>
        </div>
      </div>

      {/* Table grid wrapper */}
      <div className="overflow-x-auto no-scrollbar rounded-lg border border-border">
        <table className="w-full text-left text-[11px] font-sans border-collapse">
          <thead>
            {/* Dark Styled Header */}
            <tr className="bg-[#0f172a] text-white font-extrabold uppercase text-[10px]">
              <th className="py-2.5 px-3 text-left font-mono rounded-tl-lg w-[12%]">Rank</th>
              <th className="py-2.5 px-2 text-left w-[24%]">Stocks</th>
              <th className="py-2.5 px-3 text-center font-mono w-[15%]">Sector</th>
              <th className="py-2.5 pl-2 pr-1 text-center font-mono w-[18%]">Breakout Time</th>
              <th className="py-2.5 px-3 text-right font-mono w-[13%]">Day %</th>
              <th className="py-2.5 pl-3 pr-4 text-right font-mono rounded-tr-lg w-[18%]">1H SP %</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border/10 bg-card">
            {topStocks.length > 0 ? (
              topStocks.map((item) => {
                return (
                  <tr key={item.symbol} className="hover:bg-secondary/15 transition-colors group">
                    {/* Rank */}
                    <td className="py-2.5 px-3 font-semibold font-mono text-muted-foreground/80">
                      {item.rank}
                    </td>
                    {/* Logo + Name */}
                    <td className="py-2.5 px-2 font-bold text-foreground">
                      <div className="flex items-center gap-2">
                        {logoErrors[item.symbol] ? (
                          <div className={cn(
                            "w-8 h-8 rounded-full flex items-center justify-center text-[10px] font-extrabold text-white shrink-0 shadow-sm",
                            item.logoBg || "bg-secondary"
                          )}>
                            {item.initials}
                          </div>
                        ) : (
                          <img
                            src={`/logos/${item.symbol}.png`}
                            alt={item.symbol}
                            onError={() => setLogoErrors(prev => ({ ...prev, [item.symbol]: true }))}
                            className="w-8 h-8 rounded-full object-contain shrink-0 bg-white border border-slate-100 shadow-sm"
                          />
                        )}
                        <span className="truncate tracking-tight text-sm font-bold">{item.symbol}</span>
                      </div>
                    </td>
                    {/* Sector (matches /cz page sector pill design) */}
                    <td className="py-2.5 px-3 text-center">
                      <span className={cn(
                        "px-2.5 py-0.5 rounded text-[9px] font-black uppercase tracking-wider inline-block",
                        getSectorPillStyles(item.sectorName)
                      )}>
                        {item.sectorName}
                      </span>
                    </td>
                    {/* Breakout time */}
                    <td className="py-2.5 pl-2 pr-1 text-center font-semibold text-muted-foreground flex items-center justify-center gap-1.5 font-mono">
                      <svg className="w-3.5 h-3.5 text-muted-foreground/75" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" />
                      </svg>
                      <span>{item.time}</span>
                    </td>
                    {/* Candle bar graphic driven by the real 1H SP strength */}
                    <td className="py-2.5 px-3 text-right font-bold font-mono">
                      <div className="inline-flex items-center gap-3">
                        <span className="text-foreground">{item.chg >= 0 ? "+" : ""}{item.chg.toFixed(2)}%</span>
                        <div className="w-16 h-2 bg-secondary/80 rounded-full overflow-hidden shrink-0 border border-border/10 p-[2px]">
                          <div
                            className={cn(
                              "h-full rounded-full transition-all duration-300",
                              filterMode === "BO" ? "bg-emerald-500" : "bg-rose-500"
                            )}
                            style={{ width: `${Math.max(4, Math.min(100, item.sp ?? 0))}%` }}
                          />
                        </div>
                      </div>
                    </td>
                    {/* 1H SP percentage value */}
                    <td className="py-2.5 pl-3 pr-4 text-right font-mono">
                      {item.sp === null ? (
                        <span className="inline-flex items-center justify-center text-[11px] font-bold text-muted-foreground/50" title="1H SP not yet computed">
                          —
                        </span>
                      ) : (
                        <div className="inline-flex items-center justify-center w-9 h-9 rounded-full bg-indigo-50 dark:bg-indigo-950/40 text-indigo-600 dark:text-indigo-400 font-extrabold text-[11px] border border-indigo-200/50 dark:border-indigo-900/50 shadow-3xs">
                          {Math.round(item.sp)}
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })
            ) : (
              <tr>
                <td colSpan="6" className="py-8 text-center text-muted-foreground font-semibold">
                  No {filterMode === "BO" ? "Breakouts" : "Breakdowns"} available for this sector.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {/* Footer Info details */}
      <div className="pt-3.5 mt-3 flex flex-wrap items-center gap-x-5 gap-y-1.5 text-[9px] font-black text-muted-foreground uppercase tracking-wider">
        <div className="flex items-center gap-1">
          <svg className="w-3.5 h-3.5 text-muted-foreground/75" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
            <path strokeLinecap="round" strokeLinejoin="round" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
          </svg>
          <span>SP: Strength Percentage</span>
        </div>
        <div className="flex items-center gap-1.5">
          <svg className="w-3.5 h-3.5 text-muted-foreground/75" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
            <path strokeLinecap="round" strokeLinejoin="round" d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" />
          </svg>
          <span>Based on candle length % of timeframe</span>
        </div>
      </div>

    </div>
  );
}
