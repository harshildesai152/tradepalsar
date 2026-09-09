import { Suspense } from "react";
import { MultiChartsView } from "@/components/sectorscope/MultiChartsView";

export const metadata = {
  title: "Orbit — Selected Stocks Multi-Charts",
  description: "Live TradingView candlestick chart viewer for multiple selected stocks.",
};

export default function MultiChartsPage() {
  return (
    <Suspense fallback={
      <div className="flex h-screen w-screen items-center justify-center bg-background text-foreground font-sans">
        <div className="flex flex-col items-center gap-3">
          <svg className="animate-spin h-8 w-8 text-indigo-600" fill="none" viewBox="0 0 24 24">
            <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
            <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z" />
          </svg>
          <span className="text-xs font-bold text-muted-foreground uppercase tracking-widest animate-pulse">Loading Charts Panel...</span>
        </div>
      </div>
    }>
      <MultiChartsView />
    </Suspense>
  );
}
