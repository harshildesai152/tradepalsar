import React from "react";
import { cn } from "@/lib/utils";

// Helper to get custom logos for each index
const getIndexLogo = (key) => {
  switch (key) {
    case "NIFTY 50":
      return (
        <div className="w-6.5 h-6.5 rounded-lg bg-gradient-to-br from-blue-500 to-indigo-600 flex items-center justify-center shadow-sm text-white shrink-0 select-none">
          <svg className="w-3.5 h-3.5 text-white" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
            <path strokeLinecap="round" strokeLinejoin="round" d="M13 7h8m0 0v8m0-8l-8 8-4-4-6 6" />
          </svg>
        </div>
      );
    case "BANK NIFTY":
      return (
        <div className="w-6.5 h-6.5 rounded-lg bg-gradient-to-br from-emerald-500 to-teal-600 flex items-center justify-center shadow-sm text-white shrink-0 select-none">
          <svg className="w-3.5 h-3.5 text-white" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
            <path strokeLinecap="round" strokeLinejoin="round" d="M19 21V5a2 2 0 00-2-2H7a2 2 0 00-2 2v16m14 0h2m-2 0h-5m-9 0H3m2 0h5M9 7h1m-1 4h1m4-4h1m-1 4h1m-5 10v-5a1 1 0 011-1h2a1 1 0 011 1v5m-4 0h4" />
          </svg>
        </div>
      );
    case "FINNIFTY":
      return (
        <div className="w-6.5 h-6.5 rounded-lg bg-gradient-to-br from-amber-500 to-orange-600 flex items-center justify-center shadow-sm text-white shrink-0 select-none">
          <svg className="w-3.5 h-3.5 text-white" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
            <path strokeLinecap="round" strokeLinejoin="round" d="M12 8c-1.657 0-3 .895-3 2s1.343 2 3 2 3 .895 3 2-1.343 2-3 2m0-8c1.11 0 2.08.402 2.599 1M12 8V7m0 1v8m0 0v1m0-1c-1.11 0-2.08-.402-2.599-1M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
          </svg>
        </div>
      );
    case "SENSEX":
      return (
        <div className="w-6.5 h-6.5 rounded-lg bg-gradient-to-br from-rose-500 to-red-600 flex items-center justify-center shadow-sm text-white shrink-0 select-none">
          <svg className="w-3.5 h-3.5 text-white" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
            <path strokeLinecap="round" strokeLinejoin="round" d="M12 3v1m0 16v1m9-9h-1M4 12H3m15.364-6.364l-.707.707M6.343 17.657l-.707.707m0-12.728l.707.707m11.314 11.314l.707.707M12 5a7 7 0 100 14 7 7 0 000-14z" />
          </svg>
        </div>
      );
    default:
      return (
        <div className="w-6.5 h-6.5 rounded-lg bg-gradient-to-br from-slate-500 to-slate-600 flex items-center justify-center shadow-sm text-white shrink-0 select-none">
          <svg className="w-3.5 h-3.5 text-white" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
            <path strokeLinecap="round" strokeLinejoin="round" d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 002 2h2a2 2 0 002-2z" />
          </svg>
        </div>
      );
  }
};

const safeFormat = (val, fractionDigits = 2) => {
  if (val === undefined || val === null) return "—";
  return typeof val === "number"
    ? val.toLocaleString("en-IN", { minimumFractionDigits: fractionDigits, maximumFractionDigits: fractionDigits })
    : String(val);
};

const safeFormatPct = (val) => {
  if (val === undefined || val === null) return "0.00";
  return typeof val === "number" ? val.toFixed(2) : String(val);
};

export function IndicesRow({ indicesData, selectedIndex, onSelectIndex }) {
  if (!indicesData || Object.keys(indicesData).length === 0) {
    return (
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5 animate-pulse">
        {["NIFTY 50", "BANK NIFTY", "SENSEX", "FINNIFTY"].map((name) => (
          <div key={name} className="p-3.5 bg-card rounded-2xl border border-border flex flex-col justify-between shadow-sm h-[118px] w-full">
            <div className="flex items-center justify-between w-full gap-2">
              <div className="flex items-center gap-2 overflow-hidden w-full">
                <div className="w-6.5 h-6.5 rounded-lg bg-muted shrink-0"></div>
                <div className="h-2.5 w-16 bg-muted rounded shrink-0"></div>
              </div>
            </div>
            <div className="my-1 space-y-1.5">
              <div className="h-4.5 w-24 bg-muted rounded"></div>
              <div className="h-3 w-16 bg-muted rounded"></div>
            </div>
            <div className="flex items-center justify-between border-t border-border/40 pt-1.5 w-full">
              <div className="h-2.5 w-12 bg-muted rounded"></div>
              <div className="h-2.5 w-12 bg-muted rounded"></div>
            </div>
          </div>
        ))}
      </div>
    );
  }

  const allowedIndices = ["NIFTY 50", "BANK NIFTY", "SENSEX", "FINNIFTY"];

  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
      {allowedIndices.map((key) => {
        // Always render all five cards; indexes without data yet show "—"
        // placeholders (safeFormat handles undefined) rather than vanishing
        // until their price arrives.
        const item = indicesData[key] ?? {};
        const isPositive = (item.change ?? 0) >= 0;
        const isActive = key === selectedIndex;
        return (
          <button 
            key={key} 
            onClick={() => onSelectIndex && onSelectIndex(key)}
            className={cn(
              "relative overflow-hidden p-3.5 bg-card rounded-2xl border flex flex-col justify-between shadow-sm hover:shadow-md hover:-translate-y-0.5 transition-all duration-300 group cursor-pointer text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-ring w-full",
              isActive 
                ? "border-primary/60 bg-gradient-to-br from-primary/[0.08] to-card ring-1 ring-primary/25 shadow-md"
                : "border-border hover:border-primary/30"
            )}
          >
            <div className="flex items-center justify-between w-full gap-2">
              <div className="flex items-center gap-2 overflow-hidden">
                {getIndexLogo(key)}
                <span className={cn("text-[10px] font-extrabold uppercase tracking-wider truncate", isActive ? "text-primary" : "text-muted-foreground")}>
                  {key}
                </span>
              </div>
              <span className={cn(
                "transition-transform duration-300 group-hover:translate-x-0.5 group-hover:-translate-y-0.5 shrink-0",
                item.change == null ? "text-muted-foreground"
                  : isPositive ? "text-emerald-500" : "text-rose-500"
              )}>
                <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="3">
                  <path strokeLinecap="round" strokeLinejoin="round" d="M17 8l4 4m0 0l-4 4m4-4H3" />
                </svg>
              </span>
            </div>

            <div className="my-1">
              <div className="text-lg font-bold font-display tracking-tight text-foreground leading-snug tabular-nums">
                {safeFormat(item.price)}
              </div>
              <div className={cn(
                "text-[10px] font-black font-mono mt-1 inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md w-fit",
                item.change == null ? "text-muted-foreground"
                  : isPositive ? "text-emerald-600 dark:text-emerald-400 bg-emerald-500/10" : "text-rose-600 dark:text-rose-400 bg-rose-500/10"
              )}>
                {item.change == null ? (
                  <span>—</span>
                ) : (
                  <>
                    <span>{isPositive ? "+" : ""}{safeFormat(item.change)}</span>
                    <span>({isPositive ? "+" : ""}{safeFormatPct(item.pct)}%)</span>
                  </>
                )}
              </div>
            </div>

            <div className="flex items-center justify-between text-[9px] font-bold text-muted-foreground border-t border-border/60 pt-2 font-mono w-full">
              <div>High <span className="text-foreground font-semibold">{safeFormat(item.high)}</span></div>
              <div>Low <span className="text-foreground font-semibold">{safeFormat(item.low)}</span></div>
            </div>
          </button>
        );
      })}
    </div>
  );
}
