"use client";

import React, { useState, useEffect, useMemo } from "react";
import { useTheme } from "@/lib/ThemeContext";
import { TipChat } from "@/components/ui/TipChat";
import { useRouter } from "next/navigation";
import { Sidebar } from "@/components/ui/Sidebar";

// Sector scope subcomponents
import { apiGet, unwrapStocks } from "@/lib/api";
import { Header } from "@/components/sectorscope/Header";
import { BreakoutBoard } from "@/components/sectorscope/BreakoutBoard";
import { NewsSectionDashboard } from "@/components/NewsSectionDashboard";
import { buildSectorsFromStocks } from "@/lib/sectors";
import { useISTClock } from "@/hooks/useISTClock";
import { useFullStateWebSocket } from "@/hooks/useFullStateWebSocket";
import { MobileBottomNav } from "@/components/ui/MobileBottomNav";
import { ErrorBanner } from "@/components/ui/ErrorBanner";

export function SectorScopeDashboard() {
  const router = useRouter();
  const { theme } = useTheme();
  const [isCollapsed, setIsCollapsed] = useState(false);
  const [timeframe, setTimeframe] = useState("1H");
  // Start empty, never with mock prices: seeded fixtures render identically to
  // live data and a trader cannot tell them apart.
  const [restSectors, setRestSectors] = useState({});
  const currentTime = useISTClock();
  const [activeSidebarTab, setActiveSidebarTab] = useState("Scanners");
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);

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
          setLoadError(null);
        } else {
          setLoadError("No stock data returned.");
        }
      })
      // A silent catch leaves the last-good (or empty) view on screen with no
      // hint it is stale -- on a live-market screen that reads as fresh data.
      .catch(() => setLoadError("Couldn't load live sector data."))
      .finally(() => setIsLoading(false));
  }, []);

  // Live push: the backend broadcasts a full /api/stocks payload over /ws
  // whenever the engine state changes. Derive the sector map from it while the
  // socket is connected (same builder, same shape as the REST response), and
  // fall back to the REST snapshot otherwise so a dropped socket never freezes
  // the board on stale WS data.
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

  useEffect(() => {
    fetchSectors();
    let timer = null;
    let pollIntervalFn = null;
    // Load pollInterval dynamically
    import("@/lib/market").then(({ pollInterval }) => {
      pollIntervalFn = pollInterval;
      const schedule = () => {
        timer = setTimeout(() => {
          fetchSectors();
          schedule();
        }, pollIntervalFn());
      };
      schedule();
    });

    const onFocus = () => {
      if (document.visibilityState === "visible") fetchSectors();
    };
    window.addEventListener("visibilitychange", onFocus);

    return () => {
      if (timer) clearTimeout(timer);
      window.removeEventListener("visibilitychange", onFocus);
    };
  }, [fetchSectors]);

  // Update live clock ticking

  // Redirect to Watchlist page if Watchlist tab is activated
  useEffect(() => {
    if (activeSidebarTab === "Watchlist") {
      router.push("/watchlist");
    }
  }, [activeSidebarTab, router]);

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

  return (
    <div className="flex h-screen w-full bg-background text-foreground transition-colors duration-200 overflow-hidden font-sans">
      <Sidebar
        currentPage="sectorscope"
        activeSidebarTab={activeSidebarTab}
        setActiveSidebarTab={setActiveSidebarTab}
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
          title="Sector Scope · 1H SP Breakouts"
          subtitle="Live 1H zone breakouts & breakdowns across F&O stocks"
          showTimeframe={false}
          indicatorText={null}
          showNotifications={true}
        />

        {/* Scrollable Main Content Container */}
        <div className="flex-1 overflow-y-auto p-4 xl:p-5 no-scrollbar">
          {activeSidebarTab === "Tip Chat" ? (
            <TipChat />
          ) : activeSidebarTab === "News" ? (
            <NewsSectionDashboard />
          ) : activeSidebarTab === "Watchlist" || activeSidebarTab === "Settings" ? (
            <div className="bg-card border border-border rounded-2xl p-8 text-center max-w-md mx-auto my-12 shadow-sm">
              <h3 className="text-sm font-bold text-foreground mb-1">{activeSidebarTab} Panel</h3>
              <p className="text-xs text-muted-foreground">
                This panel is currently configured. Select active contents in the sidebar.
              </p>
            </div>
          ) : (
            <div className="space-y-6 animate-in fade-in duration-300">

              <ErrorBanner message={live.connected && liveSectors ? null : loadError} hint="Showing no breakout data rather than stale prices." />

              {/* 1H SP Breakout Board: the only section on this page */}
              <BreakoutBoard
                sectors={sectorsData}
                isLoading={isLoading}
                isLive={live.connected && Boolean(liveSectors)}
              />

            </div>
          )}
        </div>

        {/* Footer removed */}

        <MobileBottomNav activeId="Scanners" onReselect={() => setActiveSidebarTab("Scanners")} />
      </main>

    </div>
  );
}
