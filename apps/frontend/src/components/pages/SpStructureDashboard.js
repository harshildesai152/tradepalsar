"use client";

import React, { useState, useEffect, useCallback, useRef } from "react";
import { useTheme } from "@/lib/ThemeContext";
import { Sidebar } from "@/components/ui/Sidebar";
import { apiGet } from "@/lib/api";
import { isMarketOpenIST } from "@/lib/market";
import { Header } from "@/components/sectorscope/Header";
import { useISTClock } from "@/hooks/useISTClock";
import { MobileBottomNav } from "@/components/ui/MobileBottomNav";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { SpStructureBoard } from "@/components/sp-structure/SpStructureBoard";

// 15s while the market is open (a 5M candle closes every 5 minutes, so a new
// SP shows within 15s of the close), 60s otherwise. The endpoint is an
// in-memory read behind the 5s response cache, so this is cheap for the API.
const POLL_OPEN_MS = 15000;
const POLL_CLOSED_MS = 60000;

export function SpStructureDashboard() {
  const { theme } = useTheme();
  const [isCollapsed, setIsCollapsed] = useState(false);
  const currentTime = useISTClock();
  // Start empty, never with mock prices: fixtures would look identical to live data.
  const [data, setData] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const inFlight = useRef(false);

  const fetchStructure = useCallback(() => {
    if (inFlight.current) return Promise.resolve();
    inFlight.current = true;
    return apiGet("/api/sp/structure")
      .then((res) => {
        if (res && Array.isArray(res.stocks)) {
          setData(res);
          setLoadError(null);
        } else {
          setLoadError("The server returned no SP structure data.");
        }
      })
      // Keep the last good board on screen but say it is stale -- on a live
      // market screen a silent failure reads as fresh data.
      .catch(() => setLoadError("Couldn't load live SP structure data."))
      .finally(() => {
        inFlight.current = false;
        setIsLoading(false);
      });
  }, []);

  useEffect(() => {
    fetchStructure();
    let timer = null;
    const schedule = () => {
      timer = setTimeout(() => {
        fetchStructure();
        schedule();
      }, isMarketOpenIST() ? POLL_OPEN_MS : POLL_CLOSED_MS);
    };
    schedule();
    // refresh straight away when the trader comes back to the tab
    const onFocus = () => {
      if (document.visibilityState === "visible") fetchStructure();
    };
    document.addEventListener("visibilitychange", onFocus);
    return () => {
      if (timer) clearTimeout(timer);
      document.removeEventListener("visibilitychange", onFocus);
    };
  }, [fetchStructure]);

  const handleRefresh = () => {
    setIsRefreshing(true);
    fetchStructure().finally(() => setTimeout(() => setIsRefreshing(false), 600));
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

      <main className="flex-1 flex flex-col min-w-0 bg-background overflow-y-auto pb-16 md:pb-0 relative">
        <Header
          currentTime={currentTime}
          isCollapsed={isCollapsed}
          setIsCollapsed={setIsCollapsed}
          title="SP Structure"
          subtitle=""
          showTimeframe={false}
          indicatorText="SP"
          showNotifications={true}
          onRefresh={handleRefresh}
          isRefreshing={isRefreshing}
        />

        <div className="flex-1 overflow-y-auto p-4 xl:p-5 no-scrollbar">
          {data && loadError && (
            <div className="mb-4">
              <ErrorBanner message={loadError} hint="Showing the last data that loaded." />
            </div>
          )}
          <SpStructureBoard data={data} error={loadError} loading={isLoading} theme={theme} />
        </div>

        <MobileBottomNav activeId="Scanners" />
      </main>
    </div>
  );
}
