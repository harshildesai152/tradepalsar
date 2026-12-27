"use client";

import React, { useState, useEffect, useRef, useMemo, useCallback } from "react";
import { Sidebar } from "@/components/ui/Sidebar";
import { Header } from "@/components/sectorscope/Header";
import { useISTClock } from "@/hooks/useISTClock";

import { clamp, dayText, expiryText } from "./utils/buildupEngine";
import { useBuildup, useExpiries } from "./utils/useBuildup";
import { INDEXES } from "./components/IndexCards";
import { WallsHead } from "./components/BetweenWalls";
import { ChainTools, ScrubDock } from "./components/ScrubDock";
import { HeroAndKpis } from "./components/HeroAndKpis";
import { WallCards } from "./components/WallCards";
import { HeatmapSection } from "./components/HeatmapSection";
import { StrikeComparison, wallLegs } from "./components/StrikeComparison";
import { TrendsGrid } from "./components/TrendsGrid";
import { RegimeSection } from "./components/RegimeSection";

const NONE = [];

/** The shared header ticks every second; on its own, so the page below does not redraw with it. */
function ClockHeader(props) {
  return <Header currentTime={useISTClock()} {...props} />;
}

export default function OIBuildupIntraday() {
  const [isCollapsed, setIsCollapsed] = useState(false);
  const [S, setS] = useState({
    idx: INDEXES[0].id,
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
  const indices = useMemo(() => INDEXES.filter(({ id }) => !expiriesMap || expiriesMap[id]), [expiriesMap]);

  if (D && S.day !== D.tradeDate) {
    // First data, or a new session on a page left open: follow it live.
    setS((prev) => ({ ...prev, day: D.tradeDate, t: null }));
  }
  // The cards keep their last prices while another index loads; a remembered answer never replaces newer ones.
  const [quotes, setQuotes] = useState(null);
  if (D?.quotes && D.quotes !== quotes && (fresh || !quotes)) setQuotes(D.quotes);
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
  const goLatest = useCallback(() => setS((prev) => ({ ...prev, t: null })), []);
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

  // Live data needs no label. A failed request has its own message below the cards.
  let warning = "";
  if (fresh && D?.state === "outdated") warning = `Old data, from ${dayText(D.tradeDate)}`; // nothing was collected since
  else if (fresh && D?.state === "delayed") warning = `Delayed, data till ${D.asOf.slice(11, 16)}`;
  else if (D && !D.openKnown) warning = "09:15 OI not available"; // the changes since the open read "—"
  const note = warning || (D && !fresh && !error ? "Updating…" : "");
  const viewing = D && t < last ? D.timestamps[t] : "";
  const live = D?.state === "live";
  const tools = useMemo(
    () => (
      <ChainTools
        exp={shownExp}
        expiries={expiries}
        onSelectExpiry={handleSelectExpiry}
        note={note}
        warn={Boolean(warning)}
        viewing={viewing}
        live={live}
        onLatest={goLatest}
      />
    ),
    [shownExp, expiries, handleSelectExpiry, note, warning, viewing, live, goLatest]
  );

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
        {/* Shared Header Navbar. In a box of its own it scrolls away: the bar below stays on screen instead. */}
        <div>
          <ClockHeader
            isCollapsed={isCollapsed}
            setIsCollapsed={setIsCollapsed}
            title="OI Build-Up · Intraday"
            subtitle="How index option writers build and unwind through the day"
            showTimeframe={false}
            indicatorText="OI"
            showNotifications={true}
          />
        </div>

        {/* Index cards, and the bar that replaces them further down */}
        <ScrubDock
          idx={S.idx}
          quotes={quotes}
          indices={indices}
          onSelectIndex={handleSelectIndex}
          viewing={viewing}
          tools={tools}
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

        {/* Without data: the first card with its title and the expiry, so another one can be chosen */}
        {!D && (
          <div className="wrap bd-wrap">
            <section className="panel c12 bw">
              <WallsHead tools={tools} />
              <div className="bw-wait" role="status">
                {loading && <div className="h-4 w-4 animate-spin rounded-full border-2 border-primary border-t-transparent" />}
                {loading
                  ? `Loading intra-day OI data for ${S.idx}${shownExp ? ` (${expiryText(shownExp)})` : ""}...`
                  : fresh
                  ? `No OI data stored for ${S.idx}${shownExp ? ` (${expiryText(shownExp)})` : ""} yet. It starts with the first bucket at 09:15.`
                  : "The data appears here as soon as the server answers."}
              </div>
            </section>
          </div>
        )}

        {/* Main Dashboard Wrap */}
        {D && (
        <div className="wrap bd-wrap">
          <HeroAndKpis D={D} t={t} tools={tools} showTip={showTip} hideTip={hideTip} />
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
