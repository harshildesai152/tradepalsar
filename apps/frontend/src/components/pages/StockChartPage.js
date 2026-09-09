"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";

import { StockChart } from "@/components/chart/StockChart";
import { MobileBottomNav } from "@/components/ui/MobileBottomNav";
import { Sidebar } from "@/components/ui/Sidebar";
import { Header } from "@/components/sectorscope/Header";
import { StockLogo } from "@/components/ui/StockLogo";
import { apiGet, unwrapStocks } from "@/lib/api";
import { useISTClock } from "@/hooks/useISTClock";
import { cn } from "@/lib/utils";

export function StockChartPage({ symbol: initialSymbol }) {
  const router = useRouter();
  const currentTime = useISTClock();

  const [symbol, setSymbol] = useState((initialSymbol || "").toUpperCase());
  const [timeframe, setTimeframe] = useState("5m");
  const [stocks, setStocks] = useState([]);
  const [isCollapsed, setIsCollapsed] = useState(false);
  const [query, setQuery] = useState((initialSymbol || "").toUpperCase());

  useEffect(() => {
    apiGet("/api/stocks")
      .then((res) => setStocks(unwrapStocks(res)))
      .catch(() => {});
  }, []);

  const symbols = useMemo(
    () => [...new Set(stocks.map((s) => s.symbol).filter(Boolean))].sort(),
    [stocks]
  );

  const goTo = useCallback(
    (sym) => {
      const s = (sym || "").trim().toUpperCase();
      if (!s) return;
      setSymbol(s);
      setQuery(s);
    },
    []
  );

  const idx = symbols.indexOf(symbol);
  const prev = idx > 0 ? symbols[idx - 1] : null;
  const next = idx >= 0 && idx < symbols.length - 1 ? symbols[idx + 1] : null;

  const onSubmit = (e) => {
    e.preventDefault();
    goTo(query);
  };

  const meta = stocks.find((s) => s.symbol === symbol);
  const pct = meta && meta.pct_change != null ? meta.pct_change : null;

  return (
    <div className="flex h-screen w-full overflow-hidden bg-background text-foreground">
      <Sidebar
        currentPage="stock-oi"
        activeSidebarTab="OI Analytics"
        setActiveSidebarTab={() => {}}
        isCollapsed={isCollapsed}
        setIsCollapsed={setIsCollapsed}
      />
      <main className="flex min-w-0 flex-1 flex-col overflow-y-auto pb-16 md:pb-0">
        <Header
          currentTime={currentTime}
          isCollapsed={isCollapsed}
          setIsCollapsed={setIsCollapsed}
          title={`Stock Chart · ${symbol || "—"}`}
          subtitle="Live analytical chart from the platform's own 1-minute data"
          showTimeframe={false}
          indicatorText="C"
          showNotifications={true}
        />

        <div className="space-y-3 p-4 sm:p-5">
          {/* Symbol switcher */}
          <div className="flex flex-wrap items-center gap-2 rounded-xl border border-border bg-card p-3 shadow-sm">
            <form onSubmit={onSubmit} className="flex items-center gap-2">
              <label className="flex flex-col gap-1">
                <span className="text-[10px] font-extrabold uppercase tracking-[0.08em] text-muted-foreground">Stock</span>
                <div className="flex items-center gap-1.5">
                  <StockLogo symbol={symbol} size="sm" />
                  <input
                    list="chart-stock-symbols"
                    value={query}
                    onChange={(e) => setQuery(e.target.value.toUpperCase())}
                    placeholder="RELIANCE"
                    autoComplete="off"
                    aria-label="Stock symbol"
                    className="h-9 w-40 rounded-lg border border-border bg-secondary px-3 font-mono text-xs font-bold uppercase text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-primary"
                  />
                </div>
                <datalist id="chart-stock-symbols">
                  {symbols.map((s) => (
                    <option key={s} value={s} />
                  ))}
                </datalist>
              </label>
              <button
                type="submit"
                disabled={!query.trim()}
                className="mt-4 h-9 rounded-full bg-primary px-4 text-xs font-extrabold uppercase tracking-wide text-primary-foreground transition-opacity hover:opacity-90 focus:outline-none focus:ring-2 focus:ring-primary disabled:opacity-50"
              >
                Load
              </button>
            </form>

            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => prev && goTo(prev)}
                disabled={!prev}
                className="h-9 w-9 flex items-center justify-center rounded-lg border border-border bg-secondary text-muted-foreground hover:text-foreground disabled:opacity-30 cursor-pointer transition-colors"
                title={prev ? `Previous: ${prev}` : "No previous stock"}
              >
                ←
              </button>
              <button
                type="button"
                onClick={() => next && goTo(next)}
                disabled={!next}
                className="h-9 w-9 flex items-center justify-center rounded-lg border border-border bg-secondary text-muted-foreground hover:text-foreground disabled:opacity-30 cursor-pointer transition-colors"
                title={next ? `Next: ${next}` : "No next stock"}
              >
                →
              </button>
            </div>

            <div className="ml-auto flex flex-wrap items-center gap-2 font-mono text-[11px]">
              {meta && (
                <>
                  <span className="rounded-lg bg-secondary px-2 py-1 text-muted-foreground">
                    {meta.sector || "—"}
                  </span>
                  <span className={cn(
                    "rounded-lg px-2 py-1 font-bold",
                    pct != null && pct > 0
                      ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                      : pct != null && pct < 0
                        ? "bg-rose-500/10 text-rose-600 dark:text-rose-400"
                        : "bg-secondary text-muted-foreground"
                  )}>
                    {pct != null ? `${pct >= 0 ? "+" : ""}${Number(pct).toFixed(2)}%` : "—"}
                  </span>
                </>
              )}
              <span className="rounded-lg bg-secondary px-2 py-1 text-muted-foreground">
                Intraday · 1m live
              </span>
            </div>
          </div>

          <StockChart
            key={symbol}
            symbol={symbol}
            timeframe={timeframe}
            onTimeframeChange={setTimeframe}
          />
        </div>
      </main>
      <MobileBottomNav activeId="OI Analytics" />
    </div>
  );
}
