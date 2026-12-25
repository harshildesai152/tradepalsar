"use client";

import React, { useState, useEffect, useMemo, useRef, useCallback } from "react";
import { TipChat } from "@/components/ui/TipChat";
import { useRouter } from "next/navigation";
import { Sidebar } from "@/components/ui/Sidebar";

// Sector scope subcomponents
import { apiGet, unwrapStocks } from "@/lib/api";
import { Header } from "@/components/sectorscope/Header";
import { BreakoutBoard } from "@/components/sectorscope/BreakoutBoard";
import { NewsSectionDashboard } from "@/components/NewsSectionDashboard";
import { boardState, buildSectorsFromStocks, withBoardPrices } from "@/lib/sectors";
import { formatISTTime, pollInterval } from "@/lib/market";
import { useISTClock } from "@/hooks/useISTClock";
import { useBoardPrices, useFullStateWebSocket } from "@/hooks/useFullStateWebSocket";
import { MobileBottomNav } from "@/components/ui/MobileBottomNav";
import { ErrorBanner } from "@/components/ui/ErrorBanner";

// The server pushes the board at least every 30 s while the market runs. With a frame
// newer than this, a REST poll would only fetch the same data again.
const PUSH_FRESH_MS = 45000;
// After a failed load, or while the server is starting.
const RETRY_MS = 5000;

const toSectors = (stocks, meta, receivedAt) =>
  buildSectorsFromStocks(stocks, {
    active_timeframe: meta.active_timeframe,
    sp_finalized: meta.sp_finalized,
    updated_at: meta.updated_at,
    count: stocks.length,
    board: meta.board ? { ...meta.board, receivedAt } : null,
  });

export function SectorScopeDashboard() {
  const router = useRouter();
  const [isCollapsed, setIsCollapsed] = useState(false);
  // Last good /api/stocks answer. Starts empty, never with mock prices: seeded
  // fixtures render identically to live data and a trader cannot tell them apart.
  const [rest, setRest] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [now, setNow] = useState(0);
  const currentTime = useISTClock();
  const [activeSidebarTab, setActiveSidebarTab] = useState("Scanners");

  // Live push: a full /api/stocks payload whenever the engine state changes, and
  // the newest prices of the stocks on the board every few seconds in between.
  const live = useFullStateWebSocket("stocks_update,sp_update,board_prices");
  const prices = useBoardPrices();

  // REST: the first load and the safety net. Resolves to true when it got data.
  const fetchStocks = useCallback(
    () =>
      apiGet("/api/stocks")
        .then((res) => {
          const stocks = unwrapStocks(res);
          if (!stocks.length) {
            setLoadError("The server is starting up.");
            return false;
          }
          setRest(toSectors(stocks, res, Date.now()));
          setLoadError(null);
          return true;
        })
        .catch(() => {
          setLoadError("Can't reach the server.");
          return false;
        })
        .finally(() => setIsLoading(false)),
    []
  );

  // Whichever of the two is newer. The last push stays in memory while the socket is
  // down, so "connected" alone says nothing about which one to show.
  const base = useMemo(() => {
    if (!live.stocks?.length) return rest;
    const pushed = toSectors(
      live.stocks,
      {
        active_timeframe: live.activeTimeframe,
        sp_finalized: live.spFinalized,
        updated_at: live.stocksUpdatedAt,
        board: live.stocksBoard,
      },
      live.stocksReceivedAt
    );
    return rest && Date.parse(rest.updated_at) > Date.parse(pushed.updated_at) ? rest : pushed;
  }, [rest, live.stocks, live.activeTimeframe, live.spFinalized, live.stocksUpdatedAt, live.stocksBoard, live.stocksReceivedAt]);
  const sectors = useMemo(() => (base ? withBoardPrices(base, prices) : {}), [base, prices]);

  const liveRef = useRef(live);
  useEffect(() => {
    liveRef.current = live;
  }, [live]);

  const loop = useRef(null);
  useEffect(() => {
    let timer = null;
    let stopped = false;
    const visible = () => document.visibilityState === "visible";
    const pushIsFresh = () =>
      liveRef.current.connected && Date.now() - liveRef.current.stocksReceivedAt < PUSH_FRESH_MS;

    // One loop: nothing is fetched while the tab is hidden or the push is fresh.
    const run = async (force) => {
      clearTimeout(timer);
      let ok = true;
      if (visible() && (force || !pushIsFresh())) ok = await fetchStocks();
      if (stopped) return;
      clearTimeout(timer);
      timer = setTimeout(run, ok ? pollInterval() : RETRY_MS);
    };
    loop.current = run;
    run(true);

    const onVisible = () => {
      if (visible()) run();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      stopped = true;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [fetchStocks]);

  // The socket dropped or came back (server restart, network): ask at once. Either the
  // answer is current, or the page says so instead of staying "Live" on old prices.
  const wasConnected = useRef(false);
  useEffect(() => {
    if (wasConnected.current) loop.current?.(true);
    else if (live.connected) wasConnected.current = true; // first connect: a load is already on its way
  }, [live.connected]);

  // Clock for the status chip and the empty states.
  useEffect(() => {
    const tick = () => setNow(Date.now());
    tick();
    const id = setInterval(tick, 5000);
    return () => clearInterval(id);
  }, []);

  const reachable = live.connected || !loadError;
  const status = boardState(sectors.board, { reachable, now });
  const lastData = sectors.board?.receivedAt;

  // Redirect to Watchlist page if Watchlist tab is activated
  useEffect(() => {
    if (activeSidebarTab === "Watchlist") {
      router.push("/watchlist");
    }
  }, [activeSidebarTab, router]);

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

              <ErrorBanner
                message={reachable ? null : loadError}
                hint={
                  lastData
                    ? `Showing the board as received at ${formatISTTime(new Date(lastData))}; trying again every few seconds.`
                    : "Trying again every few seconds."
                }
              />

              {/* 1H SP Breakout Board: the only section on this page */}
              <BreakoutBoard sectors={sectors} isLoading={isLoading && !base} status={status} now={now} failed={!reachable} />

            </div>
          )}
        </div>

        {/* Footer removed */}

        <MobileBottomNav activeId="Scanners" onReselect={() => setActiveSidebarTab("Scanners")} />
      </main>

    </div>
  );
}
