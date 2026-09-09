"use client";

import React, { useState, useEffect, useRef, useMemo } from "react";
import { cn } from "@/lib/utils";
import { useTheme } from "@/lib/ThemeContext";
import { useRouter } from "next/navigation";
import { Sidebar } from "@/components/ui/Sidebar";

// Sector scope subcomponents
import { apiGet, unwrapStocks } from "@/lib/api";
import { isMarketOpenIST, pollInterval, formatISTTime } from "@/lib/market";
import { Header } from "@/components/sectorscope/Header";
import { SelectedSectorSp } from "@/components/sectorscope/SelectedSectorSp";
import { OverallSectorSp } from "@/components/sectorscope/OverallSectorSp";
import { SpBreakoutPanel } from "@/components/sectorscope/SpBreakoutPanel";
import { AllSectorsSp } from "@/components/sectorscope/AllSectorsSp";
import { buildSectorsFromStocks } from "@/lib/sectors";
import { useISTClock } from "@/hooks/useISTClock";
import { useFullStateWebSocket } from "@/hooks/useFullStateWebSocket";
import { MobileBottomNav } from "@/components/ui/MobileBottomNav";
import { ErrorBanner } from "@/components/ui/ErrorBanner";

export function SpStructureDashboard() {
  const router = useRouter();
  const { theme } = useTheme();
  const [isCollapsed, setIsCollapsed] = useState(false);
  // Start empty, never with mock prices: seeded fixtures render identically to
  // live data and a trader cannot tell them apart.
  const [restSectors, setRestSectors] = useState({});
  const [selectedSector, setSelectedSector] = useState(null);
  const suppressScrollRef = useRef(false);
  const currentTime = useISTClock();
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [lastUpdated, setLastUpdated] = useState(null);
  const [lastFetchAt, setLastFetchAt] = useState(null);

  // Fetch live sector/stocks data from API (REST safety net).
  const fetchSectors = React.useCallback(() => {
    apiGet("/api/stocks")
      .then((res) => {
        const stocks = unwrapStocks(res);
        if (stocks.length) {
          setRestSectors(buildSectorsFromStocks(stocks, {
            active_timeframe: res.active_timeframe,
            sp_finalized: res.sp_finalized,
            updated_at: res.updated_at,
            count: res.count,
          }));
          setLastUpdated(res.updated_at || null);
          setLastFetchAt(new Date());
          setLoadError(null);
        } else {
          setLoadError("No stock data returned.");
        }
      })
      // A silent catch leaves the last-good (or empty) view on screen with no
      // hint it is stale -- on a live-market screen that reads as fresh data.
      .catch(() => setLoadError("Couldn't load live SP structure data."))
      .finally(() => setIsLoading(false));
  }, []);

  // Live push: the backend broadcasts a full /api/stocks payload over /ws
  // whenever the engine state changes. Derive the sector map from it while the
  // socket is connected (same builder, same shape as the REST response), and
  // fall back to the REST snapshot otherwise so a dropped socket never freezes
  // the board on stale WS data. lastUpdated / lastFetchAt stay driven by REST.
  const live = useFullStateWebSocket();
  const liveSectors = useMemo(
    () => (live.stocks && live.stocks.length ? buildSectorsFromStocks(live.stocks, {
      active_timeframe: live.activeTimeframe,
      sp_finalized: live.spFinalized,
      updated_at: live.stocksUpdatedAt,
      count: live.stocks.length,
    }) : null),
    [live.stocks, live.activeTimeframe, live.spFinalized, live.stocksUpdatedAt]
  );
  const sectorsData = live.connected && liveSectors ? liveSectors : restSectors;

  // Use backend's active_timeframe (from orch.state.sp_view.active_timeframe) instead of local clock.
  // Backend sets this correctly at each SP snapshot: 5M@09:20, 10M@09:25, 15M@09:30, 30M@09:45, 1H@10:15
  const [activeTimeframe, setActiveTimeframe] = useState("1H");
  useEffect(() => {
    if (live.connected && live.activeTimeframe) {
      setActiveTimeframe(live.activeTimeframe);
    } else if (!live.connected && restSectors && restSectors.active_timeframe) {
      // REST payload includes active_timeframe at top level (build_stocks_payload returns it)
      setActiveTimeframe(restSectors.active_timeframe);
    }
  }, [live.connected, live.activeTimeframe, restSectors]);

  // Adaptive polling: 10s during market hours, 60s otherwise, plus an immediate
  // refresh when the tab regains focus so a returning trader never sees stale SP.
  useEffect(() => {
    fetchSectors();
    let timer = null;
    const schedule = () => {
      timer = setTimeout(() => {
        fetchSectors();
        schedule();
      }, pollInterval());
    };
    schedule();

    const onFocus = () => {
      if (document.visibilityState === "visible") fetchSectors();
    };
    window.addEventListener("visibilitychange", onFocus);

    // Re-read market status every 30s so the cadence flips at open/close.
    const statusTimer = setInterval(() => {
      schedule();
      clearTimeout(timer);
      timer = null;
    }, 30000);

    return () => {
      if (timer) clearTimeout(timer);
      clearInterval(statusTimer);
      window.removeEventListener("visibilitychange", onFocus);
    };
  }, [fetchSectors]);

  // Ticking "now" drives the stale indicator (no impure Date.now() in render).
  const [nowTick, setNowTick] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNowTick(Date.now()), 10000);
    return () => clearInterval(t);
  }, []);

  // Is the data stale for the current session state? Only matters while live.
  const isStale = lastFetchAt && isMarketOpenIST() && (nowTick - lastFetchAt.getTime()) > 30000;

  // Trigger manual data refresh from API
  const handleRefresh = () => {
    setIsRefreshing(true);
    apiGet("/api/stocks")
      .then((res) => {
        const stocks = unwrapStocks(res);
        if (stocks.length) {
          setRestSectors(buildSectorsFromStocks(stocks, {
            active_timeframe: res.active_timeframe,
            sp_finalized: res.sp_finalized,
            updated_at: res.updated_at,
            count: res.count,
          }));
          setLastUpdated(res.updated_at || null);
          setLastFetchAt(new Date());
          setLoadError(null);
        }
      })
      .catch(() => setLoadError("Refresh failed. Data may be out of date."))
      .finally(() => setTimeout(() => setIsRefreshing(false), 600));
  };

  return (
    <div className="flex h-screen w-full bg-background text-foreground transition-colors duration-200 overflow-hidden font-sans">
      <Sidebar
        currentPage="spstructure"
        activeSidebarTab="Scanners"
        setActiveSidebarTab={() => {}}
        isCollapsed={isCollapsed}
        setIsCollapsed={setIsCollapsed}
      />

      {/* Main Panel Content */}
      <main className="flex-1 flex flex-col min-w-0 bg-background overflow-y-auto pb-16 md:pb-0 relative">

        {/* Header Component */}
        <Header
          currentTime={currentTime}
          isCollapsed={isCollapsed}
          setIsCollapsed={setIsCollapsed}
          title="SP Structure"
          subtitle="Real-time Selected Sector, 1H Breakouts, & Overall SP Calculations"
          showTimeframe={false}
          indicatorText="SP"
          showNotifications={true}
          onRefresh={handleRefresh}
          isRefreshing={isRefreshing}
        />

        {/* Scrollable Main Content Container */}
        <div className="flex-1 overflow-y-auto p-4 xl:p-5 no-scrollbar">
          <div className="space-y-6 animate-in fade-in duration-300">

            <ErrorBanner message={loadError} hint="Showing no SP data rather than stale prices." />

            {/* Live data freshness indicator */}
            {(lastUpdated || lastFetchAt) && (
              <div className={cn(
                "flex flex-wrap items-center gap-x-4 gap-y-1 rounded-xl border px-3.5 py-2 text-[11px] font-bold",
                isStale
                  ? "border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-400"
                  : "border-emerald-500/20 bg-emerald-500/5 text-emerald-700 dark:text-emerald-400"
              )}>
                <span className="flex items-center gap-1.5 uppercase tracking-wider">
                  <span className="relative flex h-1.5 w-1.5">
                    <span className="absolute inline-flex h-full w-full rounded-full bg-emerald-500 opacity-75 animate-ping" />
                    <span className="relative inline-flex rounded-full h-1.5 w-1.5 bg-emerald-500" />
                  </span>
                  Live
                </span>
                <span className="text-muted-foreground font-sans uppercase tracking-wider">
                  Engine updated {lastUpdated ? new Date(lastUpdated).toLocaleTimeString("en-US", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: true }) + " IST" : "—"}
                </span>
                <span className="text-muted-foreground font-sans uppercase tracking-wider">
                  Last fetch {lastFetchAt ? formatISTTime(lastFetchAt, true) : "—"}
                </span>
                <span className="text-muted-foreground font-sans uppercase tracking-wider">
                  Auto-refresh {isMarketOpenIST() ? "every 10s" : "every 60s"}
                </span>
                {isStale && (
                  <span className="text-amber-600 dark:text-amber-400 font-black uppercase tracking-wider">
                    Data stalled — check feed
                  </span>
                )}
              </div>
            )}

            {isLoading && !Object.keys(sectorsData).length && (
              <div className="space-y-3">
                {Array.from({ length: 3 }).map((_, i) => (
                  <div
                    key={i}
                    className="h-32 animate-pulse rounded-2xl border border-border bg-card"
                  />
                ))}
              </div>
            )}

            {/* Selected Sector Stocks SP Calculation Display (Full Row) */}
            <SelectedSectorSp 
              activeSector={selectedSector ? sectorsData[selectedSector] : null} 
              activeTimeframe={activeTimeframe} 
              allSectors={sectorsData}
              onSelectSector={setSelectedSector}
              suppressScrollRef={suppressScrollRef}
            />

            {/* Overall Sector Stocks SP Calculation Display (Full Row) */}
            <OverallSectorSp
              activeTimeframe={activeTimeframe}
            />

            {/* 1H SP BREAKOUT PANEL */}
            <SpBreakoutPanel
              allSectors={sectorsData}
              selectedSector={selectedSector}
            />

            {/* ALL-SECTORS SP MASTER TABLE (server-ranked, all filters) */}
            <AllSectorsSp activeTimeframe={activeTimeframe} />

          </div>
        </div>

        {/* MOBILE BOTTOM NAVIGATION */}
        <MobileBottomNav activeId="Scanners" />
      </main>

    </div>
  );
}
