"use client";

import React from "react";

export function Footer({ currentTime, onRefresh, isRefreshing }) {
  return (
    <footer className="bg-card border-t border-border p-4 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 mt-auto shadow-sm select-none">
      
      {/* Left side: Information / Legends */}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[10px] font-bold text-muted-foreground uppercase">
        <div className="flex items-center gap-1">
          {/* Info Icon */}
          <svg className="w-3.5 h-3.5 text-muted-foreground/80" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
            <path strokeLinecap="round" strokeLinejoin="round" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
          </svg>
          <span>LTP: Last Traded Price (₹)</span>
        </div>
        <span className="hidden sm:inline text-muted-foreground/30">•</span>
        <div>
          <span>CHG %: Change Percentage</span>
        </div>
      </div>

      {/* Right side: Last Updated & Refresh */}
      <div className="flex items-center gap-3 text-[10px] font-bold text-muted-foreground uppercase ml-auto">
        <span className="font-sans">All values in INR</span>
        <span className="text-muted-foreground/30">|</span>
        <span className="font-sans">
          Last Updated: <span className="font-mono text-foreground font-semibold">{currentTime || "10:17:30 AM IST"}</span>
        </span>
        
        {/* Refresh button */}
        <button
          onClick={onRefresh}
          type="button"
          className="p-1 rounded hover:bg-secondary text-muted-foreground hover:text-foreground cursor-pointer transition-colors border border-transparent hover:border-border/60 focus:outline-none"
          title="Refresh Data"
        >
          <svg
            className={`w-3.5 h-3.5 ${isRefreshing ? "animate-spin text-primary" : ""}`}
            fill="none"
            viewBox="0 0 24 24"
            stroke="currentColor"
            strokeWidth="2.5"
          >
            <path strokeLinecap="round" strokeLinejoin="round" d="M4 4v5h.582m15.356 2A8.001 8.001 0 1121.21 7.89M21 8h-5V3" />
          </svg>
        </button>
      </div>

    </footer>
  );
}
