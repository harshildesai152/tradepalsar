"use client";

import React, { useState, useEffect, useRef, useMemo, useCallback } from "react";
import { Sidebar } from "@/components/ui/Sidebar";
import { Header } from "@/components/sectorscope/Header";
import { useISTClock } from "@/hooks/useISTClock";

import { clamp } from "./utils/buildupEngine";
import { useBuildup, useExpiries } from "./utils/useBuildup";
import { ScrubDock } from "./components/ScrubDock";
import { HeroAndKpis } from "./components/HeroAndKpis";
import { WallCards } from "./components/WallCards";
import { HeatmapSection } from "./components/HeatmapSection";
import { StrikeComparison, wallLegs } from "./components/StrikeComparison";
import { TrendsGrid } from "./components/TrendsGrid";
import { RegimeSection } from "./components/RegimeSection";

const INDICES = ["NIFTY 50", "BANK NIFTY", "FIN NIFTY", "SENSEX"];
const NONE = [];

/** The shared header ticks every second; on its own, so the page below does not redraw with it. */
function ClockHeader(props) {
  return <Header currentTime={useISTClock()} {...props} />;
}

const dayText = (iso) =>
  new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-IN", {
    weekday: "short",
    day: "numeric",
    month: "short",
    timeZone: "UTC",
  });

export default function OIBuildupIntraday() {
  const [isCollapsed, setIsCollapsed] = useState(false);
  const [S, setS] = useState({
    idx: INDICES[0],
    exp: "", // "" = the nearest expiry
    day: "", // trading day on screen
    t: null, // slot being viewed; null = follow the live edge
    side: "call",
    metric: "bucket",
    bn: 5,
    range: 10,
    legs: NONE,
    lab: "build",
    view: "merged",
  });

  /* ---------- Data ---------- */
  const expiriesMap = useExpiries();
  const offered = expiriesMap?.[S.idx];
  // An expiry that has run out while the page was open falls back to the nearest one.
  const exp = S.exp && (!offered || offered.includes(S.exp)) ? S.exp : "";
  const { D, fresh, error, loading, reload } = useBuildup(S.idx, exp);

  const shownExp = exp || D?.expiry || offered?.[0] || "";
  const expiries = useMemo(() => {
    const list = offered || NONE;
    return !shownExp || list.includes(shownExp) ? list : [shownExp, ...list];
  }, [offered, shownExp]);
  const indices = useMemo(() => INDICES.filter((k) => !expiriesMap || expiriesMap[k]), [expiriesMap]);

  if (D && S.day !== D.tradeDate) {
    // First data, or a new session on a page left open: follow it live.
    setS((prev) => ({ ...prev, day: D.tradeDate, t: null }));
  }
  const last = D ? D.NB - 1 : 0;
  const t = S.t == null ? last : Math.min(S.t, last);
  const legs = useMemo(() => (D ? S.legs.filter((l) => D.at.has(l.k)) : NONE), [S.legs, D]);
  if (D && !legs.length) {
    // First data of this index: compare the two walls.
    setS((prev) => ({ ...prev, legs: wallLegs(D, t) }));
  }

  /* ---------- Tooltip ---------- */
  const tipRef = useRef(null);
  const showTip = useCallback((html, e) => {
    const tip = tipRef.current;
    if (!tip || !e) return;
    if (tip.shown !== html) {
      tip.shown = html;
      tip.innerHTML = html;
    }
    tip.style.opacity = "1";
    const w = tip.offsetWidth || 180,
      h = tip.offsetHeight || 80;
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

  /* ---------- Controls ---------- */
  const handleSelectIndex = useCallback((idx) => {
    setS((prev) => (prev.idx === idx ? prev : { ...prev, idx, exp: "", t: null, legs: NONE }));
  }, []);
  const nearest = offered?.[0];
  const handleSelectExpiry = useCallback(
    (e) => setS((prev) => ({ ...prev, exp: e === nearest ? "" : e, t: null, legs: NONE })),
    [nearest]
  );
  const setTime = useCallback((b) => setS((prev) => ({ ...prev, t: b >= last ? null : Math.max(0, b) })), [last]);
  const handleToggleLeg = useCallback((k) => {
    setS((prev) => {
      const sd = prev.side === "put" ? "p" : "c";
      const ot = sd === "c" ? "p" : "c";
      const leg = prev.legs.find((l) => l.k === k);
      if (!leg) return { ...prev, legs: [...prev.legs, { k, c: sd === "c", p: sd === "p" }].slice(-4) };
      if (!leg[sd] || leg[ot]) return { ...prev, legs: prev.legs.map((l) => (l === leg ? { ...l, [sd]: !l[sd] } : l)) };
      return prev.legs.length > 1 ? { ...prev, legs: prev.legs.filter((l) => l !== leg) } : prev;
    });
  }, []);

  /* Left / right arrows step through the day */
  useEffect(() => {
    const onKey = (e) => {
      if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
      const el = document.activeElement;
      // Fields and the scrollable grid use the arrows themselves.
      if (/INPUT|SELECT|TEXTAREA/.test(el?.tagName) || el?.closest?.(".hm")) return;
      setS((prev) => {
        const next = clamp((prev.t ?? last) + (e.key === "ArrowLeft" ? -1 : 1), 0, last);
        return { ...prev, t: next >= last ? null : next };
      });
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [last]);

  const status = error ? "error" : !fresh ? "loading" : D ? D.state : "no_data";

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
      <main className="flex min-w-0 flex-1 flex-col overflow-y-auto pb-16 md:pb-0" onScroll={hideTip}>
        {/* Shared Header Navbar */}
        <ClockHeader
          isCollapsed={isCollapsed}
          setIsCollapsed={setIsCollapsed}
          title="OI Build-Up · Intraday"
          subtitle="How index option writers build and unwind through the day"
          showTimeframe={false}
          indicatorText="OI"
          showNotifications={true}
        />

        {/* Index, expiry and data status */}
        <ScrubDock
          idx={S.idx}
          exp={shownExp}
          status={status}
          indices={indices}
          expiries={expiries}
          onSelectIndex={handleSelectIndex}
          onSelectExpiry={handleSelectExpiry}
        />

        {error && (
          <div className="mx-4 my-2 flex items-center justify-between rounded-md border border-red-500/30 bg-red-500/10 px-4 py-2.5 text-sm text-red-400">
            <span>⚠️ {error}{D ? " Showing the last data received." : ""} Trying again automatically.</span>
            <button
              type="button"
              onClick={reload}
              className="ml-4 rounded bg-red-500/20 px-3 py-1 font-medium hover:bg-red-500/30"
            >
              Retry
            </button>
          </div>
        )}

        {loading && !D && (
          <div className="mx-4 my-2 flex items-center gap-3 text-sm text-muted-foreground">
            <div className="h-4 w-4 animate-spin rounded-full border-2 border-primary border-t-transparent" />
            <span>Loading intra-day OI data for {S.idx}{shownExp ? ` (${shownExp})` : ""}...</span>
          </div>
        )}

        {fresh && !D && (
          <div className="mx-4 my-6 rounded-md border border-border px-4 py-6 text-center text-sm text-muted-foreground">
            No OI data stored for {S.idx}{shownExp ? ` (${shownExp})` : ""} yet. It starts with the first bucket at 09:15.
          </div>
        )}

        {/* Main Dashboard Wrap */}
        {D && (
        <div className="wrap">
          <p className="foot" style={{ margin: 0, gridColumn: "1 / -1" }}>
            {D.state === "previous" || D.state === "pre_open" ? "Last session: " : ""}
            <b>{dayText(D.tradeDate)}</b>
            {D.asOf ? `, data as of ${D.asOf.slice(11, 19)} IST` : ""}
            {D.liveSlot >= 0 ? ` · ${D.timestamps[D.liveSlot]} bucket still forming` : ""}
            {" · "}each time label is a 3-min bucket START
            {D.openKnown
              ? D.openingFrom
                ? ` · 09:15 OI is the closing OI of ${dayText(D.openingFrom)}`
                : " · 09:15 OI is the first reading of the day (no previous close stored)"
              : " · 09:15 baseline unavailable, changes since open shown as —"}
            {t < last && (
              <>
                {" · "}
                <b>Viewing {D.timestamps[t]}</b>{" "}
                <button
                  type="button"
                  onClick={() => setTime(last)}
                  style={{ textDecoration: "underline", cursor: "pointer", background: "none", border: "none", padding: 0, color: "inherit", font: "inherit" }}
                >
                  Back to live
                </button>
              </>
            )}
          </p>
          <HeroAndKpis D={D} t={t} />
          <WallCards D={D} t={t} />
          <HeatmapSection
            D={D}
            t={t}
            side={S.side}
            metric={S.metric}
            bn={S.bn}
            range={S.range}
            legs={legs}
            setS={setS}
            showTip={showTip}
            hideTip={hideTip}
            onToggleLeg={handleToggleLeg}
          />
          <StrikeComparison
            D={D}
            t={t}
            legs={legs}
            lab={S.lab}
            view={S.view}
            setS={setS}
            showTip={showTip}
            hideTip={hideTip}
          />
          <TrendsGrid D={D} t={t} showTip={showTip} hideTip={hideTip} />
          <RegimeSection D={D} t={t} setTime={setTime} showTip={showTip} hideTip={hideTip} />

          <p className="foot">
            Open interest is two-sided: a rise can be fresh writing or fresh
            buying. Regimes combine the change in OI with the change in price
            and are inference, not confirmed intent. Values are in K (thousand),
            L (lakh) and Cr (crore).
          </p>
        </div>
        )}
      </main>

      {/* Tooltip Element */}
      <div id="tip" ref={tipRef} role="tooltip"></div>
    </div>
  );
}
