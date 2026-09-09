import React from "react";
import { cn } from "@/lib/utils";

export function KpiSummary({ kpis, loading }) {
  if (loading) {
    return (
      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-3 border-y border-border/60 py-3 animate-pulse">
        {Array.from({ length: 7 }).map((_, idx) => (
          <div key={idx} className="flex flex-col p-0.5 space-y-1.5">
            <div className="h-2.5 w-16 bg-muted rounded"></div>
            <div className="h-4 w-20 bg-muted rounded"></div>
            <div className="h-2.5 w-12 bg-muted rounded"></div>
          </div>
        ))}
      </div>
    );
  }

  const kpiList = [
    { title: "Total OI", value: kpis.totalOi, sub: kpis.totalOiChange, isGreen: true },
    { title: "Change in OI", value: kpis.changeInOi, sub: kpis.changeInOiPct, isGreen: true },
    { title: "PCR (OI)", value: kpis.pcr, sub: kpis.pcrChange, isGreen: false },
    { title: "Call OI (Total)", value: kpis.callOi, sub: kpis.callOiChange, isGreen: false, customColor: "text-rose-600 dark:text-rose-400" },
    { title: "Put OI (Total)", value: kpis.putOi, sub: kpis.putOiChange, isGreen: true, customColor: "text-emerald-600 dark:text-emerald-400" },
    { title: "Call/Put Ratio (Vol)", value: kpis.callPutRatio, sub: kpis.callPutRatioChange, isGreen: true },
    { title: "Max Pain", value: kpis.maxPain, isBlue: true }
  ];

  return (
    <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-3 border-y border-border/60 py-3">
      {kpiList.map((kpi, idx) => (
        <div key={idx} className="flex flex-col p-0.5">
          <span className="text-[10px] font-bold text-muted-foreground tracking-wide uppercase">
            {kpi.title}
          </span>
          <span className={cn(
            "text-sm font-bold font-display tracking-tight mt-0.5",
            kpi.isBlue ? "text-primary" : kpi.customColor || "text-foreground"
          )}>
            {kpi.value}
          </span>
          {kpi.sub && (
            <span className={cn(
              "text-[9px] font-extrabold mt-0.5 font-mono",
              kpi.isGreen ? "text-emerald-600 dark:text-emerald-400" : "text-rose-600 dark:text-rose-400"
            )}>
              {kpi.sub}
            </span>
          )}
        </div>
      ))}
    </div>
  );
}
