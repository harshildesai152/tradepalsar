"use client";

import React, { useState, useEffect, useRef, useMemo, useCallback } from "react";
import { Sidebar } from "@/components/ui/Sidebar";
import { Header } from "@/components/sectorscope/Header";
import { useISTClock } from "@/hooks/useISTClock";
import { useTheme } from "@/lib/ThemeContext";
import { apiGet } from "@/lib/api";
import { readRaw, writeRaw, readExpiries, writeExpiries } from "./utils/rawCache";

import {
  analyse,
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
  const lastNB = useRef(0);
  const lastFut = useRef({}); // `${idx}|${exp}` -> last good /futures answer
  const activeKey = useRef(""); // index|expiry the newest fetch is for
  const shownKey = useRef(""); // index|expiry of the data on screen

  /* ---------- Dynamic API & Dropdown State ---------- */
  const ALLOWED_INDICES = ["NIFTY 50", "BANK NIFTY", "FIN NIFTY", "SENSEX"];
  const [expiriesMap, setExpiriesMap] = useState({});
  const [indicesList, setIndicesList] = useState(ALLOWED_INDICES);
  const [expiriesList, setExpiriesList] = useState([]);
  const [apiDataset, setApiDataset] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState(null);

  /* ---------- Core State ---------- */
  const [S, setS] = useState({
    idx: "NIFTY 50",
    exp: "", // set from /api/oi/index/expiries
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
  // Today's map from the last visit is applied at once so the data request
  // starts immediately; the fresh map from the server replaces it after.
  useEffect(() => {
    let isMounted = true;
    const applyMap = (map) => {
      setExpiriesMap(map);
      const keys = Object.keys(map).filter((k) => ALLOWED_INDICES.includes(k));
      const filteredKeys = keys.length > 0 ? keys : ALLOWED_INDICES;
      setIndicesList(filteredKeys);
      let found = "";
      setS((prev) => {
        // Select default index and expiry if current is not in list
        const currentIdx = filteredKeys.includes(prev.idx) ? prev.idx : filteredKeys[0];
        const availableExps = map[currentIdx] || [];
        const currentExp = availableExps.includes(prev.exp) ? prev.exp : availableExps[0] || "";
        found = currentExp;
        setExpiriesList(availableExps);
        if (currentIdx === prev.idx && currentExp === prev.exp) return prev;
        return { ...prev, idx: currentIdx, exp: currentExp };
      });
      return found;
    };
    const cachedMap = readExpiries();
    if (cachedMap && Object.keys(cachedMap).length > 0) applyMap(cachedMap);
    async function loadExpiries() {
      try {
        const res = await apiGet("/api/oi/index/expiries");
        if (!isMounted) return;
        if (res && res.expiries && Object.keys(res.expiries).length > 0) {
          writeExpiries(res.expiries);
          applyMap(res.expiries);
        } else if (!cachedMap) {
          setIsLoading(false);
        }
      } catch (err) {
        console.warn("Failed to load /api/oi/index/expiries:", err);
        if (isMounted && !cachedMap) {
          setError("Failed to load expiries from server.");
          setIsLoading(false);
        }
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
  // Builds the dataset from raw answers and puts it on screen.
  const applyRaw = useCallback((key, raw) => {
    const { isMarketOpen, nowMin } = getMarketWindowTimes();
    const dataset = transformHistoryToBuildupData(
      raw.history,
      raw.snapshot,
      raw.futures,
      isMarketOpen ? nowMin : null
    );
    if (!dataset) return false;
    dataset.fetchedAt = new Date(raw.at);
    setApiDataset(dataset);
    shownKey.current = key;
    const endT = dataset.NB - 1;
    const prevNB = lastNB.current;
    lastNB.current = dataset.NB;
    setS((prev) => {
      const validLegs = prev.legs.filter((l) => dataset.K.includes(l.k));
      return {
        ...prev,
        // Follow the live edge unless the user scrubbed back in time.
        t: prev.t >= prevNB - 1 ? endT : prev.t,
        legs: validLegs.length > 0 ? validLegs : [
          { k: dataset.K[dataset.callWall[endT] || 0], c: true, p: false },
          { k: dataset.K[dataset.putWall[endT] || 0], c: false, p: true },
        ],
      };
    });
    return true;
  }, []);

  const fetchData = useCallback(async (showLoading = true) => {
    if (!S.exp) return; // wait for real expiries
    const key = `${S.idx}|${S.exp}`;
    activeKey.current = key;
    const current = () => activeKey.current === key;
    if (showLoading === true) {
      // Instant paint: today's last answer for this index+expiry, if any.
      const cached = await readRaw(key);
      if (!current()) return;
      if (cached && shownKey.current !== key) {
        lastNB.current = 0; // follow the live edge of the cached data
        applyRaw(key, cached);
      }
      setIsLoading(!cached);
    }
    setError(null);
    try {
      const encodedIdx = encodeURIComponent(S.idx);
      const encodedExp = encodeURIComponent(S.exp);

      // `to` stays 15:40: the server caps today's read at the current bucket,
      // and a fixed URL keeps one shared cache entry per bucket (a minute-by-
      // minute `to` missed the cache and the post-collector rewarm).
      // Futures never block the page: a throttled futures read used to hold
      // the whole refresh. It gets a short head start alongside history; when
      // it fails or is slow the last good answer for this index+expiry is used
      // and the late answer is kept for the next poll.
      const futKey = key;
      const futReq = apiGet(`/api/oi/index/${encodedIdx}/futures?expiry=${encodedExp}`)
        .then((r) => {
          if (r && (Number(r.ltp) > 0 || (r.series && r.series.length))) {
            // Keep the previous closes if this answer lacks them (quote failed).
            const prev = lastFut.current[futKey];
            lastFut.current[futKey] = {
              ...r,
              prev_close: Number(r.prev_close) || prev?.prev_close || 0,
              spot_prev_close: Number(r.spot_prev_close) || prev?.spot_prev_close || 0,
              series: r.series && r.series.length ? r.series : prev?.series || [],
            };
          }
          return lastFut.current[futKey] || null;
        })
        .catch(() => lastFut.current[futKey] || null);
      // All three requests go out together (they used to run one after the
      // other). The page is drawn as soon as history arrives and redrawn when
      // the live snapshot lands.
      const snapReq = apiGet(`/api/oi/index/${encodedIdx}?expiry=${encodedExp}`).catch(() => null);
      const historyRes = await apiGet(
        `/api/oi/index/${encodedIdx}/history?expiry=${encodedExp}&from=09:15&to=15:40&interval=3&strikes=true&include_strikes=true`
      );
      if (!current()) return;
      if (!historyRes?.summary?.length) {
        if (shownKey.current !== key) setApiDataset(null);
        return;
      }
      const prevRaw = (await readRaw(key)) || {};
      const at = Date.now();
      // First draw: fresh history, plus the previous snapshot/futures if they
      // are under a minute old (else none: the forming bucket waits a moment).
      const recent = prevRaw.at && at - prevRaw.at < 60000;
      applyRaw(key, {
        history: historyRes,
        snapshot: recent ? prevRaw.snapshot : null,
        futures: lastFut.current[futKey] || null,
        at,
      });
      if (showLoading === true) setIsLoading(false);
      const [snapshotRes, futuresRes] = await Promise.all([
        snapReq,
        Promise.race([
          futReq,
          new Promise((res) => setTimeout(() => res(lastFut.current[futKey] || null), 3000)),
        ]),
      ]);
      if (!current()) return;
      const raw = { history: historyRes, snapshot: snapshotRes, futures: futuresRes, at: Date.now() };
      applyRaw(key, raw);
      writeRaw(key, raw);
    } catch (err) {
      console.error("Error fetching OI buildup data:", err);
      if (!current()) return;
      const msg = err.status === 401
        ? "Authentication required. Please check your JWT login session."
        : err.message || "Failed to load OI buildup data from server.";
      setError(msg);
      // Keep what is on screen for this index+expiry; a failed poll must not blank the page.
      if (shownKey.current !== key) setApiDataset(null);
    } finally {
      if (showLoading === true && current()) setIsLoading(false);
    }
  }, [S.idx, S.exp, applyRaw]);

  useEffect(() => {
    fetchData(true);
    let timer = null;
    // Live: refetch ~20s after each 3-min boundary (the collector stores a
    // bucket ~15s in) and at least every 15s for the forming bucket/futures
    // (both come from the backend's live stream, so a poll is cheap).
    const schedule = () => {
      const { isMarketOpen, secIntoBucket } = getMarketWindowTimes();
      if (!isMarketOpen) return;
      const toBoundary = (180 - secIntoBucket + 20) % 180 || 180;
      timer = setTimeout(async () => {
        await fetchData(false);
        schedule();
      }, Math.min(15, toBoundary) * 1000);
    };
    schedule();
    return () => clearTimeout(timer);
  }, [fetchData]);

  const D = apiDataset; // real API data only; null => "no data" state
  // Clamp t so a stale index from a previous (longer) dataset never reads past the end.
  const SView = D && S.t > D.NB - 1 ? { ...S, t: D.NB - 1 } : S;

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

  /* ---------- Handlers for Dock Controls ---------- */
  const handleSelectIndex = useCallback((idx) => {
    stopReplay();
    setS((prev) => ({ ...prev, idx, legs: [] }));
  }, [stopReplay]);

  const handleSelectExpiry = useCallback((exp) => {
    stopReplay();
    setS((prev) => ({ ...prev, exp, legs: [] }));
  }, [stopReplay]);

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
          S={SView}
          indicesList={indicesList}
          expiriesList={expiriesList}
          onSelectIndex={handleSelectIndex}
          onSelectExpiry={handleSelectExpiry}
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

        {!isLoading && !D && !error && (
          <div className="mx-4 my-6 rounded-md border border-border px-4 py-6 text-center text-sm text-muted-foreground">
            No OI data available for {S.idx}{S.exp ? ` (${S.exp})` : ""} yet.
          </div>
        )}

        {/* Main Dashboard Wrap */}
        {D && (
        <div className="wrap">
          <p className="foot" style={{ margin: 0, gridColumn: "1 / -1" }}>
            Data as of {(D.asOf ? new Date(D.asOf) : D.fetchedAt).toLocaleTimeString("en-IN", { hour12: false, timeZone: "Asia/Kolkata" })} IST
            {D.liveSlot >= 0 ? ` · ${D.timestamps[D.liveSlot]} bucket still forming` : ""}
            {" · "}each time label is a 3-min bucket START
            {D.openKnown ? "" : " · 09:15 baseline unavailable, changes since open shown as —"}
            {SView.t < D.NB - 1 && (
              <>
                {" · "}
                <b>Viewing {D.timestamps[SView.t]}</b>{" "}
                <button
                  type="button"
                  onClick={() => setS((prev) => ({ ...prev, t: D.NB - 1 }))}
                  style={{ textDecoration: "underline", cursor: "pointer", background: "none", border: "none", padding: 0, color: "inherit", font: "inherit" }}
                >
                  Back to live
                </button>
              </>
            )}
          </p>
          <HeroAndKpis A={A} D={D} S={SView} />
          <WallCards A={A} D={D} S={SView} />
          <HeatmapSection
            D={D}
            S={SView}
            setS={setS}
            showTip={showTip}
            hideTip={hideTip}
            onToggleLeg={handleToggleLeg}
          />
          <StrikeComparison
            D={D}
            S={SView}
            setS={setS}
            showTip={showTip}
            hideTip={hideTip}
            theme={theme}
          />
          <TrendsGrid D={D} S={SView} showTip={showTip} hideTip={hideTip} theme={theme} />
          <RegimeSection
            D={D}
            S={SView}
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
        )}
      </main>

      {/* Tooltip Element */}
      <div id="tip" ref={tipRef} role="tooltip"></div>
    </div>
  );
}
