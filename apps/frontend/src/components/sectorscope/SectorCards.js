"use client";

import React from "react";
import { cn } from "@/lib/utils";

// Sector icons lookup
export function SectorIcon({ type, className = "w-5 h-5" }) {
  switch (type) {
    case "monitor":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
          <rect x="2" y="3" width="20" height="14" rx="2" ry="2" />
          <line x1="8" y1="21" x2="16" y2="21" />
          <line x1="12" y1="17" x2="12" y2="21" />
        </svg>
      );
    case "briefcase":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
          <rect x="2" y="7" width="20" height="14" rx="2" ry="2" />
          <path d="M16 21V5a2 2 0 00-2-2h-4a2 2 0 00-2 2v16" />
          <line x1="12" y1="11" x2="12" y2="17" />
          <line x1="9" y1="14" x2="15" y2="14" />
        </svg>
      );
    case "bank":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
          <path d="M3 21h18M3 10h18M5 6l7-3 7 3M4 10v11M20 10v11M8 14v3M12 14v3M16 14v3" />
        </svg>
      );
    case "lightning":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
          <polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2" />
        </svg>
      );
    case "car":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
          <path d="M19 17h2c.6 0 1-.4 1-1v-3c0-.9-.7-1.7-1.5-1.9C18.7 10.6 16 10 16 10s-1.3-1.4-2.2-2.3c-.5-.4-1.1-.7-1.8-.7H5c-.6 0-1.1.4-1.4.9l-1.4 2.9A3.7 3.7 0 001 13v3c0 .6.4 1 1 1h2m10 0h4" />
          <circle cx="7" cy="17" r="2" />
          <circle cx="17" cy="17" r="2" />
        </svg>
      );
    case "cart":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
          <circle cx="9" cy="21" r="1" />
          <circle cx="20" cy="21" r="1" />
          <path d="M1 1h4l2.68 13.39a2 2 0 002 1.61h9.72a2 2 0 002-1.61L23 6H6" />
        </svg>
      );
    case "building":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
          <path d="M19 21V5a2 2 0 00-2-2H7a2 2 0 00-2 2v16m14 0h2m-2 0h-5m-9 0H3m2 0h5M9 7h1m-1 4h1m-1 4h1m5-8h1m-1 4h1m-1 4h1" />
        </svg>
      );
    case "drop":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
          <path d="M12 22a7 7 0 007-7c0-4.3-7-13-7-13S5 10.7 5 15a7 7 0 007 7z" />
        </svg>
      );
    default:
      return null;
  }
}

export function SectorCards({ sectors, selectedSector, onSelectSector }) {
  // Styles for the sector card wrapper background
  const getIconColorClass = (sectorId) => {
    switch (sectorId) {
      case "it":
        return "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20";
      case "pharma":
        return "bg-blue-500/10 text-blue-600 dark:text-blue-400 border border-blue-500/20";
      case "banking":
        return "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20";
      case "power":
        return "bg-amber-500/10 text-amber-600 dark:text-amber-400 border border-amber-500/20";
      case "auto":
        return "bg-purple-500/10 text-purple-600 dark:text-purple-400 border border-purple-500/20";
      case "fmcg":
        return "bg-amber-500/10 text-amber-600 dark:text-amber-400 border border-amber-500/20";
      case "metal":
        return "bg-rose-500/10 text-rose-600 dark:text-rose-400 border border-rose-500/20";
      case "oilgas":
        return "bg-rose-500/10 text-rose-600 dark:text-rose-400 border border-rose-500/20";
      default:
        return "bg-secondary text-muted-foreground";
    }
  };

  return (
    <div className="space-y-4">
      {/* 8 Sector Cards Row */}
      <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-8 gap-3">
        {Object.values(sectors).filter(sec => sec && typeof sec === 'object' && sec.stocks).map((sec) => {
          const isPositive = sec.pct >= 0;
          const isActive = selectedSector === sec.id;

          return (
            <button
              key={sec.id}
              onClick={() => onSelectSector(sec.id)}
              className={cn(
                "p-3.5 bg-card rounded-xl border flex flex-col justify-between shadow-sm hover:shadow-md transition-all duration-300 group cursor-pointer text-left focus:outline-none w-full",
                isActive
                  ? "border-emerald-500 bg-emerald-500/[0.06] dark:bg-emerald-950/20 ring-1 ring-emerald-500/30"
                  : "border-border hover:bg-secondary/20"
              )}
            >
              {/* Top Row: Icon, Name, Pct, Watchlist */}
              <div className="flex items-center justify-between w-full mb-2">
                <div className="flex items-center gap-2">
                  <div className={cn("p-1.5 rounded-lg shrink-0 flex items-center justify-center", getIconColorClass(sec.id))}>
                    <SectorIcon type={sec.icon} className="w-4 h-4" />
                  </div>
                  <span className="text-[11px] font-black text-foreground tracking-tight select-none uppercase">
                    {sec.name}
                  </span>
                </div>
                <div className="flex items-center gap-1.5">
                  <span className={cn(
                    "text-[11px] font-extrabold font-mono",
                    isPositive ? "text-emerald-600 dark:text-emerald-400" : "text-rose-600 dark:text-rose-400"
                  )}>
                    {isPositive ? "+" : ""}{sec.pct.toFixed(2)}%
                  </span>
                </div>
              </div>

              {/* Bottom Row: Up/Down stock counters */}
              <div className="flex items-center justify-between text-[10px] font-bold text-muted-foreground border-t border-border/40 pt-2 mt-1 w-full font-mono">
                <div className="flex items-center gap-0.5 text-emerald-600 dark:text-emerald-500">
                  <svg className="w-3 h-3 stroke-[2.5]" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path strokeLinecap="round" strokeLinejoin="round" d="M5 10l7-7m0 0l7 7m-7-7v18" />
                  </svg>
                  <span>{sec.up}</span>
                </div>
                <div className="flex items-center gap-0.5 text-rose-600 dark:text-rose-500">
                  <svg className="w-3 h-3 stroke-[2.5]" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path strokeLinecap="round" strokeLinejoin="round" d="M19 14l-7 7m0 0l-7-7m7 7V3" />
                  </svg>
                  <span>{sec.down}</span>
                </div>
              </div>
            </button>
          );
        })}
      </div>

      {/* Legend Row underneath */}
      <div className="flex items-center justify-end gap-5 text-[10px] font-black text-muted-foreground uppercase tracking-wider px-1 py-0.5 select-none">
        <div className="flex items-center gap-1">
          <svg className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-500 stroke-[3]" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" d="M5 10l7-7m0 0l7 7m-7-7v18" />
          </svg>
          <span>Stocks Up</span>
        </div>
        <div className="flex items-center gap-1">
          <svg className="w-3.5 h-3.5 text-rose-600 dark:text-rose-500 stroke-[3]" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" d="M19 14l-7 7m0 0l-7-7m7 7V3" />
          </svg>
          <span>Stocks Down</span>
        </div>
        <div className="flex items-center gap-1">
          <span className="text-[12px] font-bold text-muted-foreground/60 select-none">=</span>
          <span>Neutral</span>
        </div>
      </div>
    </div>
  );
}
