"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import dynamic from "next/dynamic";
import { Sidebar, SidebarExpandButton } from "@/components/ui/Sidebar";
import { MobileBottomNav } from "@/components/ui/MobileBottomNav";
import { apiGet } from "@/lib/api";
import { pollInterval } from "@/lib/market";
import { useTheme } from "@/lib/ThemeContext";
import { toPageData } from "@/lib/sectorFlux";

// The page reads the viewer's saved theme, the IST clock and the URL hash on its
// first render, so it is rendered in the browser only (no server HTML to mismatch).
const SectorFlux = dynamic(() => import("@/components/sectorflux/SectorFlux"), {
  ssr: false,
  loading: () => (
    <div className="p-6">
      <div className="h-36 animate-pulse rounded-2xl border border-border bg-card" />
      <div className="mt-4 h-[520px] animate-pulse rounded-2xl border border-border bg-card" />
    </div>
  ),
});

const fmtDay = (iso) => {
  try {
    return new Date(`${iso}T00:00:00+05:30`).toLocaleDateString("en-IN", {
      weekday: "short", day: "2-digit", month: "short", year: "numeric", timeZone: "Asia/Kolkata",
    });
  } catch {
    return iso;
  }
};

export function SectorScopeStructureDashboard() {
  const { theme } = useTheme();
  const [isCollapsed, setIsCollapsed] = useState(false);
  const [activeSidebarTab, setActiveSidebarTab] = useState("Scanners");
  const [res, setRes] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const alive = useRef(true);

  const load = useCallback(() => {
    return apiGet("/api/sector-flux")
      .then((r) => {
        if (!alive.current) return;
        setRes(r);
        setError(null);
      })
      // keep the last good session on screen, but say it could not refresh
      .catch(() => alive.current && setError("Couldn't load live sector data."))
      .finally(() => alive.current && setLoading(false));
  }, []);

  useEffect(() => {
    alive.current = true;
    load();
    let timer = null;
    const schedule = () => {
      timer = setTimeout(() => {
        if (document.visibilityState === "visible") load();
        schedule();
      }, pollInterval());
    };
    schedule();
    const onVisible = () => {
      if (document.visibilityState === "visible") load();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      alive.current = false;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [load]);

  const { data, stocks } = useMemo(() => toPageData(res), [res]);
  const benchmark = res && res.benchmark ? res.benchmark : undefined;
  const today = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
  const pastSession = res && res.trade_date && res.trade_date !== today;

  return (
    <div className="flex h-screen w-full bg-background text-foreground transition-colors duration-200 overflow-hidden font-sans">
      <Sidebar
        currentPage="sectorscopestructure"
        activeSidebarTab={activeSidebarTab}
        setActiveSidebarTab={setActiveSidebarTab}
        isCollapsed={isCollapsed}
        setIsCollapsed={setIsCollapsed}
      />

      <main className="flex-1 flex flex-col min-w-0 bg-background overflow-y-auto pb-16 md:pb-0 relative">
        {pastSession && (
          <div className="mx-4 mt-3 rounded-xl border border-border bg-card px-3 py-2 text-[11px] font-bold uppercase tracking-wider text-muted-foreground">
            Market closed · showing the last session, {fmtDay(res.trade_date)}
          </div>
        )}
        {error && res && (
          <div className="mx-4 mt-3 rounded-xl border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-[11px] font-bold text-amber-700 dark:text-amber-300">
            {error} Showing the last data received.
          </div>
        )}
        <SectorFlux
          data={data || (loading || error ? null : [])}
          stocks={stocks || undefined}
          benchmark={benchmark}
          loading={loading && !res}
          error={!res && error ? error : null}
          onRetry={load}
          marketClosed={!!(res && res.market_closed)}
          defaultSkin={theme === "dark" ? "dark" : "light"}
          leading={isCollapsed ? <SidebarExpandButton isCollapsed setIsCollapsed={setIsCollapsed} /> : null}
        />
        {/* keep the page's ↑ button above the mobile tab bar (h-16, shown below md) */}
        <style>{`@media (max-width: 767px){ .sx .sx-top{ bottom: 78px; } }`}</style>
        <MobileBottomNav activeId="Scanners" />
      </main>
    </div>
  );
}
