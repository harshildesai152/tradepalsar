"use client";

import React, { useState, useEffect, useRef, useMemo, useCallback } from "react";
import { Sidebar } from "@/components/ui/Sidebar";
import { Header } from "@/components/sectorscope/Header";
import { useISTClock } from "@/hooks/useISTClock";
import { useTheme } from "@/lib/ThemeContext";
import { apiGet } from "@/lib/api";

import {
  INDICES,
  EXPIRIES,
  build,
  analyse,
  atmIdx,
  transformHistoryToBuildupData,
  getMarketWindowTimes,
} from "./utils/buildupEngine";

import { ScrubDock } from "./components/ScrubDock";
import { HeroAndKpis } from "./components/HeroAndKpis";
import { WallCards } from "./components/WallCards";
import { HeatmapSection } from "./components/HeatmapSection";
import { StrikeComparison } from "./components/StrikeComparison";
import { TrendsGrid } from "./components/TrendsGrid";
import { RegimeSection } from "./components/RegimeSection";

export default function OIBuildupIntraday() {
  const [isCollapsed, setIsCollapsed] = useState(false);
  const currentTime = useISTClock();
  const { theme } = useTheme();
  const tipRef = useRef(null);

  /* ---------- Dynamic API & Dropdown State ---------- */
  const ALLOWED_INDICES = ["NIFTY 50", "BANK NIFTY", "FIN NIFTY", "SENSEX"];
  const [expiriesMap, setExpiriesMap] = useState({});
  const [indicesList, setIndicesList] = useState(ALLOWED_INDICES);
  const [expiriesList, setExpiriesList] = useState(EXPIRIES);
  const [apiDataset, setApiDataset] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState(null);

  /* ---------- Core State ---------- */
  const [S, setS] = useState({
    idx: "NIFTY 50",
    exp: EXPIRIES[0],
    t: 68,
    play: null,
    side: "call",
    metric: "bucket",
    bn: 5,
    range: 10,
    legs: [],
    lab: "build",
    view: "merged",
    theme: null,
  });

  /* ---------- 1. Fetch Tradable Expiries Map ---------- */
  useEffect(() => {
    let isMounted = true;
    async function loadExpiries() {
      try {
        const res = await apiGet("/api/oi/index/expiries");
        if (!isMounted) return;
        if (res && res.expiries && Object.keys(res.expiries).length > 0) {
          const map = res.expiries;
          setExpiriesMap(map);
          const keys = Object.keys(map).filter((k) => ALLOWED_INDICES.includes(k));
          const filteredKeys = keys.length > 0 ? keys : ALLOWED_INDICES;
          setIndicesList(filteredKeys);

          // Select default index and expiry if current is not in list
          const currentIdx = filteredKeys.includes(S.idx) ? S.idx : filteredKeys[0];
          const availableExps = map[currentIdx] || EXPIRIES;
          setExpiriesList(availableExps);
          const currentExp = availableExps.includes(S.exp) ? S.exp : availableExps[0];

          setS((prev) => ({
            ...prev,
            idx: currentIdx,
            exp: currentExp,
          }));
        }
      } catch (err) {
        console.warn("Failed to load /api/oi/index/expiries, falling back to defaults:", err);
      }
    }
    loadExpiries();
    return () => {
      isMounted = false;
    };
  }, []);

  /* Update available expiries when selected index changes */
  useEffect(() => {
    if (expiriesMap[S.idx] && expiriesMap[S.idx].length > 0) {
      const availableExps = expiriesMap[S.idx];
      setExpiriesList(availableExps);
      if (!availableExps.includes(S.exp)) {
        setS((prev) => ({ ...prev, exp: availableExps[0] }));
      }
    }
  }, [S.idx, expiriesMap]);

  /* ---------- 2. Fetch Live History & Snapshot ---------- */
  const fetchData = useCallback(async (showLoading = true) => {
    if (showLoading) setIsLoading(true);
    setError(null);
    try {
      const { fromTime, toTime } = getMarketWindowTimes();
      const encodedIdx = encodeURIComponent(S.idx);
      const encodedExp = encodeURIComponent(S.exp);

      const [historyRes, snapshotRes] = await Promise.all([
        apiGet(
          `/api/oi/index/${encodedIdx}/history?expiry=${encodedExp}&from=${fromTime}&to=${toTime}&interval=3&strikes=true&include_strikes=true`
        ),
        apiGet(`/api/oi/index/${encodedIdx}?expiry=${encodedExp}`).catch(() => null),
      ]);

      const dataset = transformHistoryToBuildupData(historyRes, snapshotRes);
      if (dataset) {
        setApiDataset(dataset);
        const endT = dataset.NB - 1;
        setS((prev) => {
          const validLegs = prev.legs.filter((l) => dataset.K.includes(l.k));
          return {
            ...prev,
            t: endT,
            legs: validLegs.length > 0 ? validLegs : [
              { k: dataset.K[dataset.callWall[endT] || 0], c: true, p: false },
              { k: dataset.K[dataset.putWall[endT] || 0], c: false, p: true },
            ],
          };
        });
      } else {
        setApiDataset(null);
      }
    } catch (err) {
      console.error("Error fetching OI buildup data:", err);
      const msg = err.status === 401
        ? "Authentication required. Please check your JWT login session."
        : err.message || "Failed to load OI buildup data from server.";
      setError(msg);
      setApiDataset(null);
    } finally {
      if (showLoading) setIsLoading(false);
    }
  }, [S.idx, S.exp]);

  useEffect(() => {
    fetchData(true);

    const { isMarketOpen } = getMarketWindowTimes();
    let pollInterval = null;

    if (isMarketOpen) {
      // Auto-refresh history API every 3 minutes during live market hours
      pollInterval = setInterval(() => {
        const currentStatus = getMarketWindowTimes();
        if (currentStatus.isMarketOpen) {
          fetchData(false);
        } else {
          clearInterval(pollInterval);
        }
      }, 3 * 60 * 1000);
    }

    return () => {
      if (pollInterval) clearInterval(pollInterval);
    };
  }, [fetchData]);

  /* Fallback synthetic dataset if API dataset is empty/loading */
  const fallbackD = useMemo(() => {
    const cfg = INDICES[S.idx] || INDICES["NIFTY 50"];
    const expIdx = EXPIRIES.indexOf(S.exp);
    return build(cfg, cfg.seed + (expIdx >= 0 ? expIdx : 0) * 7);
  }, [S.idx, S.exp]);

  const D = apiDataset || fallbackD;

  /* ---------- Analysis Memo ---------- */
  const A = useMemo(() => {
    if (!D || !D.NB) return null;
    const safeT = Math.max(0, Math.min(S.t ?? 0, D.NB - 1));
    return analyse(D, safeT);
  }, [D, S.t]);

  /* ---------- Tooltip Controls ---------- */
  const showTip = useCallback((html, e) => {
    const tip = tipRef.current;
    if (!tip || !e) return;
    tip.innerHTML = html;
    tip.style.opacity = "1";
    tip.style.display = "block";
    const w = tip.offsetWidth || 180,
      h = tip.offsetHeight || 80;
    const clientX = e.clientX ?? e.nativeEvent?.clientX ?? 0;
    const clientY = e.clientY ?? e.nativeEvent?.clientY ?? 0;
    let x = clientX + 14,
      y = clientY + 14;
    if (x + w > window.innerWidth - 8) x = clientX - w - 14;
    if (y + h > window.innerHeight - 8) y = clientY - h - 14;
    tip.style.left = Math.max(8, x) + "px";
    tip.style.top = Math.max(8, y) + "px";
  }, []);

  const hideTip = useCallback(() => {
    if (tipRef.current) {
      tipRef.current.style.opacity = "0";
    }
  }, []);

  /* ---------- Replay Timer Controls ---------- */
  const stopReplay = useCallback(() => {
    setS((prev) => {
      if (prev.play) {
        clearInterval(prev.play);
        return { ...prev, play: null };
      }
      return prev;
    });
  }, []);

  const toggleReplay = useCallback(() => {
    setS((prev) => {
      if (prev.play) {
        clearInterval(prev.play);
        return { ...prev, play: null };
      }
      let currentT = prev.t;
      if (currentT >= D.NB - 1) currentT = 0;
      const timer = setInterval(() => {
        setS((p) => {
          if (p.t >= D.NB - 1) {
            clearInterval(p.play);
            return { ...p, play: null };
          }
          return { ...p, t: p.t + 1 };
        });
      }, 400);
      return { ...prev, t: currentT, play: timer };
    });
  }, [D]);

  /* ---------- Handlers for Dock Controls ---------- */
  const handleSelectIndex = useCallback((idx) => {
    stopReplay();
    setS((prev) => ({ ...prev, idx, legs: [] }));
  }, [stopReplay]);

  const handleSelectExpiry = useCallback((exp) => {
    stopReplay();
    setS((prev) => ({ ...prev, exp, legs: [] }));
  }, [stopReplay]);

  const handleSliderChange = useCallback((tVal) => {
    stopReplay();
    setS((prev) => ({ ...prev, t: tVal }));
  }, [stopReplay]);

  const handleJumpLive = useCallback(() => {
    stopReplay();
    if (D) setS((prev) => ({ ...prev, t: D.NB - 1 }));
  }, [D, stopReplay]);

  const handleToggleLeg = useCallback(
    (k) => {
      setS((prev) => {
        const sd = prev.side === "put" ? "p" : "c";
        const ot = sd === "c" ? "p" : "c";
        const legs = [...prev.legs];
        const ch = legs.find((l) => l.k === k);

        if (ch) {
          if (!ch[sd]) ch[sd] = true;
          else if (ch[ot]) ch[sd] = false;
          else if (legs.length > 1) legs.splice(legs.indexOf(ch), 1);
        } else {
          legs.push({ k, c: sd === "c", p: sd === "p" });
          if (legs.length > 4) legs.shift();
        }
        return { ...prev, legs };
      });
    },
    []
  );

  /* ---------- Keybindings & Window Event Listeners ---------- */
  useEffect(() => {
    const onKey = (e) => {
      if (
        /INPUT|SELECT|TEXTAREA/.test(document.activeElement?.tagName) &&
        document.activeElement?.type !== "range"
      )
        return;
      if (e.key === "ArrowLeft") {
        setS((prev) => {
          if (prev.t > 0) {
            if (prev.play) clearInterval(prev.play);
            return { ...prev, t: prev.t - 1, play: null };
          }
          return prev;
        });
      }
      if (e.key === "ArrowRight") {
        setS((prev) => {
          if (D && prev.t < D.NB - 1) {
            if (prev.play) clearInterval(prev.play);
            return { ...prev, t: prev.t + 1, play: null };
          }
          return prev;
        });
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [D]);

  /* Cleanup replay timer on unmount */
  useEffect(() => {
    return () => {
      setS((prev) => {
        if (prev.play) clearInterval(prev.play);
        return prev;
      });
    };
  }, []);

  return (
    <div className="flex h-screen w-full overflow-hidden bg-background text-foreground">
      {/* Shared Collapsible Sidebar */}
      <Sidebar
        currentPage="buildup"
        activeSidebarTab="OI Analytics"
        setActiveSidebarTab={() => {}}
        isCollapsed={isCollapsed}
        setIsCollapsed={setIsCollapsed}
      />

      {/* Main Content Area */}
      <main className="flex min-w-0 flex-1 flex-col overflow-y-auto pb-16 md:pb-0">
        {/* Shared Header Navbar */}
        <Header
          currentTime={currentTime}
          isCollapsed={isCollapsed}
          setIsCollapsed={setIsCollapsed}
          title="OI Build-Up · Intraday"
          subtitle="How index option writers build and unwind through the day"
          showTimeframe={false}
          indicatorText="OI"
          showNotifications={true}
        />

        {/* CSS reference */}
        <link rel="stylesheet" href="/style.css" />

        {/* Top Control Scrub Dock */}
        <ScrubDock
          S={S}
          D={D}
          indicesList={indicesList}
          expiriesList={expiriesList}
          onSelectIndex={handleSelectIndex}
          onSelectExpiry={handleSelectExpiry}
          onTogglePlay={toggleReplay}
          onSliderChange={handleSliderChange}
          onJumpLive={handleJumpLive}
        />

        {/* Loading Indicator / Error Alert Banner */}
        {error && (
          <div className="mx-4 my-2 flex items-center justify-between rounded-md border border-red-500/30 bg-red-500/10 px-4 py-2.5 text-sm text-red-400">
            <span>⚠️ {error}</span>
            <button
              onClick={fetchData}
              className="ml-4 rounded bg-red-500/20 px-3 py-1 font-medium hover:bg-red-500/30"
            >
              Retry
            </button>
          </div>
        )}

        {isLoading && !apiDataset && (
          <div className="mx-4 my-2 flex items-center gap-3 text-sm text-muted-foreground">
            <div className="h-4 w-4 animate-spin rounded-full border-2 border-primary border-t-transparent" />
            <span>Loading intra-day OI data for {S.idx} ({S.exp})...</span>
          </div>
        )}

        {/* Main Dashboard Wrap */}
        <div className="wrap">
          <HeroAndKpis A={A} D={D} S={S} />
          <WallCards A={A} D={D} S={S} />
          <HeatmapSection
            D={D}
            S={S}
            setS={setS}
            showTip={showTip}
            hideTip={hideTip}
            onToggleLeg={handleToggleLeg}
          />
          <StrikeComparison
            D={D}
            S={S}
            setS={setS}
            showTip={showTip}
            hideTip={hideTip}
            theme={theme}
          />
          <TrendsGrid D={D} S={S} showTip={showTip} hideTip={hideTip} theme={theme} />
          <RegimeSection
            D={D}
            S={S}
            setS={setS}
            showTip={showTip}
            hideTip={hideTip}
          />

          <p className="foot">
            Open interest is two-sided: a rise can be fresh writing or fresh
            buying. Regimes combine the change in OI with the change in price
            and are inference, not confirmed intent. Values are in K (thousand),
            L (lakh) and Cr (crore).
          </p>
        </div>
      </main>

      {/* Tooltip Element */}
      <div id="tip" ref={tipRef} role="tooltip"></div>
    </div>
  );
}
