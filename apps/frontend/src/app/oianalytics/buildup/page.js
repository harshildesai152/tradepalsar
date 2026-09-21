"use client";

import React, { useState, useEffect, useRef, useMemo, useCallback } from "react";
import { Sidebar } from "@/components/ui/Sidebar";
import { Header } from "@/components/sectorscope/Header";
import { useISTClock } from "@/hooks/useISTClock";
import { useTheme } from "@/lib/ThemeContext";

import {
  INDICES,
  EXPIRIES,
  build,
  analyse,
  atmIdx,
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

  /* ---------- Load/Build Dataset ---------- */
  const D = useMemo(() => {
    const cfg = INDICES[S.idx] || INDICES["NIFTY 50"];
    const expIdx = EXPIRIES.indexOf(S.exp);
    const dataset = build(cfg, cfg.seed + (expIdx >= 0 ? expIdx : 0) * 7);
    return dataset;
  }, [S.idx, S.exp]);

  /* Reset time & legs on index/expiry change */
  useEffect(() => {
    if (!D) return;
    const endT = D.NB - 1;
    setS((prev) => ({
      ...prev,
      t: endT,
      legs: [
        { k: D.K[D.callWall[endT]], c: true, p: false },
        { k: D.K[D.putWall[endT]], c: false, p: true },
      ],
    }));
  }, [D]);

  /* ---------- Analysis Memo ---------- */
  const A = useMemo(() => {
    if (!D) return null;
    return analyse(D, S.t);
  }, [D, S.t]);

  /* ---------- Tooltip Controls ---------- */
  const showTip = useCallback((html, e) => {
    const tip = tipRef.current;
    if (!tip) return;
    tip.innerHTML = html;
    tip.style.opacity = "1";
    const w = tip.offsetWidth,
      h = tip.offsetHeight;
    let x = e.clientX + 14,
      y = e.clientY + 14;
    if (x + w > window.innerWidth - 8) x = e.clientX - w - 14;
    if (y + h > window.innerHeight - 8) y = e.clientY - h - 14;
    tip.style.left = Math.max(8, x) + "px";
    tip.style.top = Math.max(8, y) + "px";
  }, []);

  const hideTip = useCallback(() => {
    if (tipRef.current) tipRef.current.style.opacity = "0";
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
      if (currentT >= D.NB - 1) currentT = 3;
      const timer = setInterval(() => {
        setS((p) => {
          if (p.t >= D.NB - 1) {
            clearInterval(p.play);
            return { ...p, play: null };
          }
          return { ...p, t: p.t + 1 };
        });
      }, 380);
      return { ...prev, t: currentT, play: timer };
    });
  }, [D]);

  /* ---------- Handlers for Dock Controls ---------- */
  const handleSelectIndex = useCallback((idx) => {
    stopReplay();
    setS((prev) => ({ ...prev, idx }));
  }, [stopReplay]);

  const handleSelectExpiry = useCallback((exp) => {
    stopReplay();
    setS((prev) => ({ ...prev, exp }));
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
          if (prev.t > 3) {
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
          onSelectIndex={handleSelectIndex}
          onSelectExpiry={handleSelectExpiry}
          onTogglePlay={toggleReplay}
          onSliderChange={handleSliderChange}
          onJumpLive={handleJumpLive}
        />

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
            L (lakh) and Cr (crore). All numbers on this page are sample data.
          </p>
        </div>
      </main>

      {/* Tooltip Element */}
      <div id="tip" ref={tipRef} role="tooltip"></div>
    </div>
  );
}
