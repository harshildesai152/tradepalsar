"use client";

import React from "react";
import { cn } from "@/lib/utils";
import { ResponsiveContainer, PieChart, Pie, Cell } from "recharts";

export function BullsBearsOiChart({ oiData, loading, className }) {
  if (loading) {
    return (
      <div className={cn("grid grid-cols-1 md:grid-cols-2 gap-5 w-full select-none", className)}>
        <div className="border border-border bg-card rounded-2xl p-6 shadow-sm flex flex-col items-center justify-center h-[220px] animate-pulse">
          <div className="w-28 h-28 rounded-full border-8 border-muted/30 border-t-muted animate-spin mb-4" />
          <div className="h-4 w-32 bg-muted rounded" />
        </div>
        <div className="border border-border bg-card rounded-2xl p-6 shadow-sm flex flex-col items-center justify-center h-[220px] animate-pulse">
          <div className="w-28 h-14 rounded-t-full border-8 border-muted/30 border-t-muted animate-spin mb-4" />
          <div className="h-4 w-32 bg-muted rounded" />
        </div>
      </div>
    );
  }

  const parseN = (v) => {
    if (v == null) return 0;
    const n = Number(typeof v === "string" ? v.replace(/,/g, "") : v);  
    return Number.isNaN(n) ? 0 : n;
  };

  // Raw call & put totals from oiData
  const rawCallOi = parseN(oiData?.total_call_oi);
  const rawPutOi = parseN(oiData?.total_put_oi);

  const putBuildUp = parseN(oiData?.put_buildup);
  const callUnwinding = Math.abs(parseN(oiData?.call_unwinding));
  const callBuildUp = parseN(oiData?.call_buildup);
  const putUnwinding = Math.abs(parseN(oiData?.put_unwinding));

  const totalBullsOi = oiData?.total_bulls_oi != null ? parseN(oiData.total_bulls_oi) : (putBuildUp + callUnwinding);
  const totalBearsOi = oiData?.total_bears_oi != null ? parseN(oiData.total_bears_oi) : (callBuildUp + putUnwinding);

  // Fallback to bulls/bears total if raw call/put OI is not present
  const callOi = rawCallOi > 0 ? rawCallOi : totalBullsOi;
  const putOi = rawPutOi > 0 ? rawPutOi : totalBearsOi;
  const totalOiSum = callOi + putOi;

  const callPct = totalOiSum > 0 ? (callOi / totalOiSum) * 100 : 50.0;
  const putPct = totalOiSum > 0 ? (putOi / totalOiSum) * 100 : 50.0;

  // PCR & Max Pain
  const pcr = parseN(oiData?.pcr ?? oiData?.pcr_oi);
  const pcrStr = pcr != null && !isNaN(pcr) && (pcr > 0 || oiData != null) ? pcr.toFixed(2) : "0.00";

  // Formatted string values
  const callPctStr = `${callPct.toFixed(1)}%`;
  const putPctStr = `${putPct.toFixed(1)}%`;

  // Format Total OI for Donut Center (e.g. "15.12 Cr" or "84.20 L")
  const formatTotalOiCenter = (num) => {
    if (!num || num === 0) return "0";
    if (num >= 10000000) {
      return `${(num / 10000000).toFixed(2)} Cr`;
    } else if (num >= 100000) {
      return `${(num / 100000).toFixed(2)} L`;
    }
    return num.toLocaleString("en-IN");
  };

  const formattedTotalOi = formatTotalOiCenter(totalOiSum);

  // Needle angle for Market Sentiment Gauge
  // Mapping PCR to angle between -75deg (bearish left) and +75deg (bullish right)
  const getNeedleAngle = (val) => {
    if (val == null || isNaN(val) || val <= 0) return 0;
    if (val <= 1.0) {
      return Math.max(-75, -75 + val * 75);
    } else {
      return Math.min(75, (val - 1.0) * 75);
    }
  };

  const needleAngle = getNeedleAngle(pcr);

  // Recharts Data for Donut Ring
  const donutData = [
    { name: "Call OI", value: callOi > 0 ? callOi : 50, color: "#22c55e" },
    { name: "Put OI", value: putOi > 0 ? putOi : 50, color: "#ef4444" },
  ];

  // Recharts Data for Market Sentiment Gauge Arc
  const gaugeSegments = [
    { name: "Bearish Strong", value: 25, color: "#ef4444" },
    { name: "Bearish Mild", value: 25, color: "#fca5a5" },
    { name: "Bullish Mild", value: 25, color: "#86efac" },
    { name: "Bullish Strong", value: 25, color: "#22c55e" },
  ];

  return (
    <div className={cn("grid grid-cols-1 md:grid-cols-2 gap-5 w-full select-none", className)}>
      
      {/* Card 1: Call vs Put OI (Left Set) */}
      <div className="border border-border/80 bg-card rounded-2xl p-5 shadow-sm flex flex-col justify-between relative min-h-[220px]">
        {/* Card Header */}
        <div className="flex items-center justify-between mb-3">
          <h3 className="text-slate-900 dark:text-white font-bold text-base sm:text-lg flex items-center gap-2">
            Call vs Put OI
          </h3>
          <div className="text-muted-foreground/70 hover:text-foreground cursor-pointer transition-colors" title="Call vs Put Total Open Interest">
            <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
              <path strokeLinecap="round" strokeLinejoin="round" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
            </svg>
          </div>
        </div>

        {/* Card Body: Donut on Left + Stats Box on Right */}
        <div className="flex items-center justify-between gap-4 my-auto">
          {/* Left: Donut Chart using Recharts */}
          <div className="relative flex items-center justify-center w-36 h-36 shrink-0">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={donutData}
                  cx="50%"
                  cy="50%"
                  innerRadius={46}
                  outerRadius={65}
                  startAngle={90}
                  endAngle={-270}
                  dataKey="value"
                  stroke="none"
                  isAnimationActive={false}
                >
                  <Cell key="cell-call" fill="#22c55e" />
                  <Cell key="cell-put" fill="#ef4444" />
                </Pie>
              </PieChart>
            </ResponsiveContainer>

            {/* Callout percentage labels on ring */}
            <div className="absolute top-2 left-1 text-[10px] font-black text-red-500 bg-card/90 px-1 rounded shadow-xs border border-red-500/20 pointer-events-none">
              {putPctStr}
            </div>
            <div className="absolute bottom-2 right-1 text-[10px] font-black text-emerald-500 bg-card/90 px-1 rounded shadow-xs border border-emerald-500/20 pointer-events-none">
              {callPctStr}
            </div>

            {/* Inner Hole */}
            <div className="absolute inset-0 flex flex-col items-center justify-center text-center pointer-events-none">
              <span className="text-sm font-extrabold text-slate-900 dark:text-white font-mono leading-tight">
                {formattedTotalOi}
              </span>
              <span className="text-[10px] font-medium text-muted-foreground mt-0.5">
                Total OI
              </span>
            </div>
          </div>

          {/* Right: Data Box */}
          <div className="flex-1 bg-slate-50/80 dark:bg-slate-900/40 border border-slate-200/80 dark:border-slate-800 rounded-xl p-3.5 flex flex-col justify-center gap-3.5">
            {/* Call OI Row */}
            <div className="flex flex-col gap-1">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-muted-foreground">
                <span className="w-2.5 h-2.5 rounded-full bg-emerald-500 inline-block shrink-0" />
                <span>Call OI</span>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm font-extrabold text-slate-800 dark:text-slate-100 font-mono">
                  {callOi.toLocaleString("en-IN")}
                </span>
                <span className="text-xs font-bold text-emerald-500 font-mono">
                  {callPctStr}
                </span>
              </div>
            </div>

            {/* Put OI Row */}
            <div className="flex flex-col gap-1 border-t border-border/40 pt-2.5">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-muted-foreground">
                <span className="w-2.5 h-2.5 rounded-full bg-red-500 inline-block shrink-0" />
                <span>Put OI</span>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm font-extrabold text-slate-800 dark:text-slate-100 font-mono">
                  {putOi.toLocaleString("en-IN")}
                </span>
                <span className="text-xs font-bold text-red-500 font-mono">
                  {putPctStr}
                </span>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Card 2: Market Sentiment (Right Set) */}
      <div className="border border-border/80 bg-card rounded-2xl p-5 shadow-sm flex flex-col justify-between relative min-h-[220px]">
        {/* Card Header */}
        <div className="flex items-center justify-between mb-1">
          <h3 className="text-slate-900 dark:text-white font-bold text-base sm:text-lg flex items-center gap-2">
            Market Sentiment
          </h3>
          <div className="text-muted-foreground/70 hover:text-foreground cursor-pointer transition-colors" title="Put Call Ratio Sentiment Gauge">
            <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
              <path strokeLinecap="round" strokeLinejoin="round" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
            </svg>
          </div>
        </div>

        {/* Card Body: Semi-circle Arc Gauge using Recharts */}
        <div className="flex flex-col items-center justify-center relative w-full pt-1 my-auto">
          {/* Recharts Semi-circle Pie Gauge */}
          <div className="relative w-full max-w-[220px] h-[110px] flex items-center justify-center">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart margin={{ top: 0, right: 0, bottom: 0, left: 0 }}>
                <Pie
                  data={gaugeSegments}
                  cx="50%"
                  cy="90%"
                  startAngle={180}
                  endAngle={0}
                  innerRadius={65}
                  outerRadius={82}
                  paddingAngle={0}
                  dataKey="value"
                  stroke="none"
                  isAnimationActive={false}
                >
                  {gaugeSegments.map((entry, index) => (
                    <Cell key={`gauge-cell-${index}`} fill={entry.color} />
                  ))}
                </Pie>
              </PieChart>
            </ResponsiveContainer>

            {/* Rotating Needle Pointer */}
            <svg
              viewBox="0 0 200 110"
              className="absolute inset-0 w-full h-full pointer-events-none overflow-visible"
            >
              <g transform={`rotate(${needleAngle}, 100, 100)`}>
                <line x1="100" y1="100" x2="100" y2="34" stroke="#1e293b" strokeWidth="4" strokeLinecap="round" className="dark:stroke-slate-100" />
                <circle cx="100" cy="100" r="6" fill="#1e293b" className="dark:fill-slate-100" />
              </g>
            </svg>

            {/* Center PCR Text inside Arc */}
            <div className="absolute bottom-1 left-1/2 -translate-x-1/2 flex flex-col items-center text-center pointer-events-none">
              <span className="text-xl sm:text-2xl font-black text-slate-900 dark:text-white font-mono leading-none">
                {pcrStr}
              </span>
              <span className="text-[10px] font-semibold text-muted-foreground mt-0.5 whitespace-nowrap">
                PCR (OI)
              </span>
            </div>
          </div>

          {/* Bottom Labels: Bearish & Bullish */}
          <div className="flex items-center justify-between w-full px-4 mt-2">
            <span className="text-xs font-bold text-red-500">
              Bearish
            </span>
            <span className="text-xs font-bold text-emerald-500">
              Bullish
            </span>
          </div>
        </div>
      </div>

    </div>
  );
}
