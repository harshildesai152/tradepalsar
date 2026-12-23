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

// 15s while the market is open, 60s otherwise. During the first hour a poll is
// also timed for just after each 5-minute close, so the new column shows in ~2s
// instead of up to 15s later. A failed load is tried again after 5s.
const POLL_OPEN_MS = 15000;
const POLL_CLOSED_MS = 60000;
const RETRY_MS = 5000;
const AFTER_CLOSE_MS = 2000;
const FIVE_MIN_MS = 300000;

function nextPollMs(failed) {
  if (failed) return RETRY_MS;
  if (!isMarketOpenIST()) return POLL_CLOSED_MS;
  const now = Date.now();
  const istMs = (now + 5.5 * 3600000) % 86400000;
  // 5-minute marks are the same in IST and UTC
  const toClose = FIVE_MIN_MS - (now % FIVE_MIN_MS) + AFTER_CLOSE_MS;
  const firstHour = istMs < 10 * 3600000 + 16 * 60000; // until 10:16
  return firstHour && toClose < POLL_OPEN_MS ? toClose : POLL_OPEN_MS;
}

export function SpStructureDashboard() {
  const { theme } = useTheme();
  const [isCollapsed, setIsCollapsed] = useState(false);
  const currentTime = useISTClock();
  // Start empty, never with mock prices: fixtures would look identical to live data.
  const [data, setData] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [updatedAt, setUpdatedAt] = useState(null); // when the board last received data
  const [isRefreshing, setIsRefreshing] = useState(false);
  const inFlight = useRef(null);

  // Resolves to true when the board got fresh data. Overlapping calls share one request.
  const fetchStructure = useCallback(() => {
    if (inFlight.current) return inFlight.current;
    inFlight.current = apiGet("/api/sp/structure")
      .then((res) => {
        if (res && Array.isArray(res.stocks)) {
          setData(res);
          setLoadError(null);
          setUpdatedAt(Date.now());
          return true;
        }
        setLoadError("The server returned no SP structure data.");
        return false;
      })
      // Keep the last good board on screen but say it is stale -- on a live
      // market screen a silent failure reads as fresh data.
      .catch(() => {
        setLoadError("Couldn't load live SP structure data.");
        return false;
      })
      .finally(() => {
        inFlight.current = null;
        setIsLoading(false);
      });
    return inFlight.current;
  }, []);

  useEffect(() => {
    let timer = null;
    let stopped = false;
    const poll = () => {
      if (timer) clearTimeout(timer);
      timer = null;
      fetchStructure().then((ok) => {
        if (stopped) return;
        // a hidden tab stops polling; coming back to it loads at once
        if (timer) clearTimeout(timer);
        timer = document.visibilityState === "hidden" ? null : setTimeout(poll, nextPollMs(!ok));
      });
    };
    poll();
    const onFocus = () => {
      if (document.visibilityState === "visible") poll();
    };
    document.addEventListener("visibilitychange", onFocus);
    return () => {
      stopped = true;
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
          <SpStructureBoard data={data} error={loadError} loading={isLoading} updatedAt={updatedAt} theme={theme} />
        </div>

        <MobileBottomNav activeId="Scanners" />
      </main>
    </div>
  );
}
