"use client";

import React, { useState, useEffect, useCallback, useMemo, useRef } from "react";
import { Header } from "@/components/sectorscope/Header";
import { TipChat } from "@/components/ui/TipChat";
import { Sidebar } from "@/components/ui/Sidebar";
import { useRouter } from "next/navigation";
import { useIndicesWebSocket } from "@/hooks/useIndicesWebSocket";
import { useISTClock } from "@/hooks/useISTClock";
import { MobileBottomNav } from "@/components/ui/MobileBottomNav";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { apiGet } from "@/lib/api";
import { isMarketOpenIST, get3MinMarketTo } from "@/lib/market";
import { NewsSectionDashboard } from "@/components/NewsSectionDashboard";
import { INTRADAY_TIMES, computePresetRanges } from "@/components/oianalytics/constants";

// Redesigned OI Analytics UI. Every number is computed by the backend
// (GET /api/oi/index/{index}/dashboard); these components only render it.
import "@/components/oianalytics/dashboard/oiDashboard.css";
import { IndexCards, INDEX_ORDER } from "@/components/oianalytics/dashboard/IndexCards";
import { RangePanel } from "@/components/oianalytics/dashboard/RangePanel";
import { StrikeChart } from "@/components/oianalytics/dashboard/StrikeChart";
import { ExpiryFlow } from "@/components/oianalytics/dashboard/ExpiryFlow";
import { MarketSnapshot } from "@/components/oianalytics/dashboard/MarketSnapshot";
import { Icon, clockLabel, sideView } from "@/components/oianalytics/dashboard/ui";

const INDEX_SLUG = {
  "NIFTY 50": "nifty-50",
  "BANK NIFTY": "bank-nifty",
  "SENSEX": "sensex",
  "FINNIFTY": "fin-nifty",
};

const normalizeName = (raw) => {
  if (!raw) return null;
  const s = String(raw).toUpperCase().replace(/[-_]/g, " ").trim();
  if (/^NIFTY\s*50$|^NIFTY$|^NSE:?NIFTY/.test(s)) return "NIFTY 50";
  if (/^BANK\s*NIFTY$|^NIFTY\s*BANK$|^BANKNIFTY/.test(s)) return "BANK NIFTY";
  if (/^FIN\s*NIFTY$|^FINNIFTY$|^NIFTY\s*FIN/.test(s)) return "FINNIFTY";
  if (/^INDIA\s*VIX$|^VIX$|^INDIAVIX/.test(s)) return "INDIA VIX";
  if (/^SENSEX$|^BSE\s*SENSEX$|^BSE:?SENSEX/.test(s)) return "SENSEX";
  return s;
};

// Merge one index quote into the cards state, keeping the last good values.
const mergeQuote = (prevItem = {}, ind, rawPx) => {
  const px = rawPx > 0 ? rawPx : (prevItem.price || 0);
  return {
    price: px,
    change: ind.change || prevItem.change || 0,
    pct: ind.pct_change || ind.pct || prevItem.pct || 0,
    high: (ind.high && ind.high > 0) ? ind.high : (prevItem.high || px),
    low: (ind.low && ind.low > 0) ? ind.low : (prevItem.low || px),
    open: ind.open || prevItem.open || 0,
  };
};

const expiryOptionLabel = (o) => {
  const kind = o.type === "Expiry" ? "Last session" : o.type;
  return `${o.label} (${kind})${o.has_data ? "" : " – no data yet"}`;
};

export function MarketDashboard() {
  const router = useRouter();
  const currentTime = useISTClock();
  const [isCollapsed, setIsCollapsed] = useState(false);
  const [activeSidebarTab, setActiveSidebarTab] = useState("OI Analytics");

  // ---- selection state (what the backend is asked for)
  const [selectedIndex, setSelectedIndex] = useState("NIFTY 50");
  const [expirySel, setExpirySel] = useState("all"); // "all" or an Angel expiry e.g. "08DEC2026"
  const [strikeCount, setStrikeCount] = useState("Show All"); // "Show All" | 5 | 10 | 15

  // ---- intraday window on the 3-min slot axis (same presets as before)
  const intradayTimes = INTRADAY_TIMES;
  const [marketTo, setMarketTo] = useState(get3MinMarketTo());
  const [selectedPreset, setSelectedPreset] = useState("Full Day");
  const [startIndex, setStartIndex] = useState(0);
  const [endIndex, setEndIndex] = useState(() => {
    const idx = INTRADAY_TIMES.indexOf(get3MinMarketTo());
    return idx !== -1 ? idx : INTRADAY_TIMES.length - 1;
  });
  const presetRanges = useMemo(() => computePresetRanges(intradayTimes, marketTo), [intradayTimes, marketTo]);
  const maxIndex = Math.max(1, intradayTimes.indexOf(marketTo) === -1 ? intradayTimes.length - 1 : intradayTimes.indexOf(marketTo));

  // ---- dashboard payload
  const [dash, setDash] = useState(null);
  const [dashLoading, setDashLoading] = useState(true);
  const [dashError, setDashError] = useState(null);
  const [refreshTick, setRefreshTick] = useState(0);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [optionsByIndex, setOptionsByIndex] = useState({});

  // Wall clock for the OI-data age badge; Date.now() can't run during render.
  const [nowMs, setNowMs] = useState(0);
  useEffect(() => {
    const id = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);

  // ---- live index cards (unchanged sources: /api/indices + /ws)
  const [indicesData, setIndicesData] = useState({});
  const [indicesError, setIndicesError] = useState(null);

  useEffect(() => {
    apiGet("/api/indices")
      .then((payload) => {
        const data = Array.isArray(payload) ? payload : payload?.indices;
        if (!Array.isArray(data) || data.length === 0) return;
        setIndicesData((prev) => {
          const next = { ...prev };
          data.forEach((ind) => {
            if (!ind) return;
            const key = normalizeName(ind.name ?? ind.symbol ?? ind.index_name ?? ind.ticker ?? ind.index);
            if (!key || !INDEX_ORDER.includes(key)) return;
            next[key] = mergeQuote(prev[key], ind, ind.ltp ?? ind.last_price ?? ind.spot ?? ind.price ?? 0);
          });
          return next;
        });
        setIndicesError(null);
      })
      .catch(() => setIndicesError("Couldn't load live index prices."));
  }, []);

  const { connected, feedSource, lastUpdated, stale } = useIndicesWebSocket(
    "/ws",
    null,
    useCallback((newIndices) => {
      setIndicesData((prev) => {
        const next = { ...prev };
        newIndices.forEach((ind) => {
          if (!ind || !ind.name) return;
          const key = normalizeName(ind.name);
          if (!key || !INDEX_ORDER.includes(key)) return;
          next[key] = mergeQuote(prev[key], ind, ind.ltp ?? ind.price ?? 0);
        });
        return next;
      });
    }, [])
  );

  // Seed card prices from each index's OI snapshot spot (covers a cold WS start).
  useEffect(() => {
    INDEX_ORDER.forEach((idxName) => {
      apiGet(`/api/oi/index/${INDEX_SLUG[idxName]}`)
        .then((data) => {
          if (!(data?.spot > 0)) return;
          setIndicesData((prev) => {
            const cur = prev[idxName] || {};
            if (cur.price > 0) return prev;
            return { ...prev, [idxName]: { ...cur, price: data.spot, high: cur.high || data.spot, low: cur.low || data.spot } };
          });
        })
        .catch(() => {});
    });
  }, []);

  // Tab routing (?tab=) and the Watchlist redirect, as before.
  useEffect(() => {
    if (typeof window === "undefined") return;
    const tabParam = new URLSearchParams(window.location.search).get("tab");
    if (tabParam) setActiveSidebarTab(tabParam);
  }, []);
  useEffect(() => {
    if (activeSidebarTab === "Watchlist") router.push("/watchlist");
  }, [activeSidebarTab, router]);

  // ---- window handling
  // Live 3-min 'To' for Full Day while the market is open.
  useEffect(() => {
    if (!isMarketOpenIST()) return;
    const id = setInterval(() => {
      const nextTo = get3MinMarketTo();
      setMarketTo((prev) => (prev !== nextTo ? nextTo : prev));
    }, 10000);
    return () => clearInterval(id);
  }, []);

  // A selected preset pins the thumbs to its window, and follows marketTo.
  useEffect(() => {
    const pinned = selectedPreset && presetRanges[selectedPreset];
    if (!pinned) return;
    const s = intradayTimes.indexOf(pinned.start);
    const e = intradayTimes.indexOf(pinned.end);
    if (s !== -1 && e !== -1) {
      setStartIndex(s);
      setEndIndex(e);
    }
  }, [selectedPreset, presetRanges, intradayTimes]);

  const handlePreset = (p) => setSelectedPreset(p);
  const handleRangeChange = (s, e) => {
    setSelectedPreset(null); // manual drag = custom window
    setStartIndex(s);
    setEndIndex(e);
  };

  const handleIndexChange = useCallback((next) => {
    setSelectedIndex(next);
    setExpirySel("all");
  }, []);

  // ---- fetch the computed dashboard (debounced; stale responses dropped)
  const toTime = intradayTimes[Math.min(endIndex, intradayTimes.length - 1)] || marketTo;
  // Window start: at the open the backend measures vs the previous close;
  // a later start gives the change between the two times (Sensibull-style).
  const fromTime = startIndex > 0 ? intradayTimes[Math.min(startIndex, intradayTimes.length - 1)] : "";
  const reqId = useRef(0);
  useEffect(() => {
    const slug = INDEX_SLUG[selectedIndex];
    if (!slug) return undefined;
    const controller = new AbortController();
    const id = ++reqId.current;
    setDashLoading(true);
    const timer = setTimeout(() => {
      const qs = new URLSearchParams({
        expiries: expirySel === "all" ? "all" : expirySel,
        to: toTime,
        ...(fromTime ? { from: fromTime } : {}),
        strikes: strikeCount === "Show All" ? "all" : String(strikeCount),
      });
      apiGet(`/api/oi/index/${slug}/dashboard?${qs.toString()}`, { signal: controller.signal })
        .then((data) => {
          if (id !== reqId.current) return;
          setDash(data || null);
          setDashError(null);
          if (data?.expiry_options) {
            setOptionsByIndex((prev) => ({ ...prev, [selectedIndex]: data.expiry_options }));
          }
        })
        .catch((err) => {
          if (id !== reqId.current || controller.signal.aborted) return;
          if (err?.code === "ERR_CANCELED" || err?.name === "CanceledError") return; // superseded request
          setDashError(err?.message || "Couldn't load OI analytics right now.");
        })
        .finally(() => {
          if (id === reqId.current) setDashLoading(false);
        });
    }, 150);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [selectedIndex, expirySel, toTime, fromTime, strikeCount, refreshTick]);

  const handleRefresh = () => {
    setIsRefreshing(true);
    setRefreshTick((t) => t + 1);
    setTimeout(() => setIsRefreshing(false), 600);
  };

  // ---- view model (formatting only)
  // Only show a payload that belongs to the selected index (never the previous one while loading).
  const dashSlug = dash?.index ? String(dash.index).toLowerCase().replace(/\s+/g, "-") : null;
  const current = dashSlug && dashSlug === INDEX_SLUG[selectedIndex] ? dash : null;
  const options = optionsByIndex[selectedIndex] || current?.expiry_options || [];
  const loadedCount = current?.loaded_expiries?.length || 0;
  const selectedOpt = options.find((o) => o.expiry === expirySel);
  const missingOpts = expirySel === "all" ? options.filter((o) => !o.has_data) : [];
  const liveSpot = Number(indicesData[selectedIndex]?.price) || Number(current?.spot) || 0;

  // "window" = user-picked start; "open" = the day's 09:15 reading (Sensibull's base)
  const inWindow = (current?.baseline === "window" || current?.baseline === "open") && current?.start_time;
  const baseLbl = inWindow ? clockLabel(current.start_time) : null;
  const ex = current?.has_data
    ? {
        // null = previous day close; else the window start clock ("10:00 AM")
        baseLbl,
        windowLbl: inWindow ? `${clockLabel(current.start_time)} – ${clockLabel(current.end_time)}` : null,
        label: expirySel === "all"
          ? `${selectedIndex} ALL EXPIRIES`
          : `${selectedIndex} ${(selectedOpt?.label || expirySel).toUpperCase()}`,
        tag: expirySel === "all"
          ? `${loadedCount} OF ${options.length || loadedCount} EXPIRIES`
          : (selectedOpt?.type === "Expiry" ? "EXPIRY" : (selectedOpt?.type || "Expiry").toUpperCase()),
        put: sideView(current.flow.put),
        call: sideView(current.flow.call),
        net: current.net,
        baselineKnown: current.baseline_known !== false,
      }
    : null;

  const asOf = current?.as_of ? new Date(current.as_of) : null;
  const asOfOld = asOf && nowMs > 0 && isMarketOpenIST() && nowMs - asOf.getTime() > 6 * 60 * 1000;
  const feedOk = connected && !stale;

  return (
    <div className="flex h-screen w-full bg-background text-foreground transition-colors duration-200 overflow-hidden font-sans">
      <Sidebar
        currentPage="oianalytics"
        activeSidebarTab={activeSidebarTab}
        setActiveSidebarTab={setActiveSidebarTab}
        isCollapsed={isCollapsed}
        setIsCollapsed={setIsCollapsed}
      />

      <main className="flex-1 flex flex-col min-w-0 bg-background overflow-y-auto pb-16 md:pb-0 relative">
        <Header
          currentTime={currentTime}
          isCollapsed={isCollapsed}
          setIsCollapsed={setIsCollapsed}
          title="Market Dashboard"
          subtitle="Indices & Open Interest"
          showTimeframe={false}
          indicatorText={null}
          showNotifications={true}
        />

        <div className="flex-1 p-4 xl:p-5">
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
            <div className="oi">
              <ErrorBanner message={indicesError} hint="Prices are hidden rather than shown stale." />

              <IndexCards indicesData={indicesData} selectedIndex={selectedIndex} onSelectIndex={handleIndexChange} />

              <section className="panel">
                {/* Header: title, feed status, selectors */}
                <div className="sec-h">
                  <h2>OPEN INTEREST (OI) ANALYTICS</h2>
                  <span className={`feed ${feedOk ? "" : "warn"}`}>
                    <i />
                    {!connected ? "Feed offline" : stale ? "Stale feed" : `Live · ${feedSource || "WebSocket"}`}
                    {lastUpdated && <small>{lastUpdated.toLocaleTimeString("en-IN")}</small>}
                  </span>
                  {asOf && (
                    <span className={`feed ${asOfOld ? "warn" : ""}`} title="Time of the option-chain snapshot these numbers use">
                      <i />{asOfOld ? "OI data not live" : "OI data"}
                      <small>{asOf.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}</small>
                    </span>
                  )}
                  <div className="sec-tools">
                    <div className="sel">
                      <select aria-label="Index" value={selectedIndex} onChange={(e) => handleIndexChange(e.target.value)}>
                        {INDEX_ORDER.map((s) => <option key={s} value={s}>{s}</option>)}
                      </select>
                      <Icon name="down" size={14} />
                    </div>
                    <div className="sel sel-exp">
                      <select aria-label="Expiry" value={expirySel} onChange={(e) => setExpirySel(e.target.value)}>
                        <option value="all">All Expiries ({options.length || "—"})</option>
                        {options.map((o) => (
                          <option key={o.expiry} value={o.expiry}>{expiryOptionLabel(o)}</option>
                        ))}
                      </select>
                      <Icon name="down" size={14} />
                    </div>
                    <button type="button" className="ibtn" aria-label="Refresh" title="Refresh data" onClick={handleRefresh}>
                      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"
                        style={isRefreshing ? { animation: "oiSpin .8s linear" } : undefined} aria-hidden="true">
                        <path d="M21 12a9 9 0 11-3-6.7L21 8" /><path d="M21 3v5h-5" />
                      </svg>
                    </button>
                  </div>
                </div>

                <div className="sec-h" style={{ borderBottom: 0, paddingBottom: 0 }}>
                  <h2 style={{ fontSize: 13.5 }}>OI DISTRIBUTION (STRIKE WISE)</h2>
                  <span className="muted" title="Strike-wise call & put open interest"><Icon name="info" size={15} /></span>
                  <div style={{ marginLeft: "auto" }} className="legend">
                    <span><i style={{ background: "var(--call)" }} />CALL OI</span>
                    <span><i style={{ background: "var(--put)" }} />PUT OI</span>
                  </div>
                </div>

                <RangePanel
                  times={intradayTimes}
                  startIndex={startIndex}
                  endIndex={endIndex}
                  maxIndex={maxIndex}
                  onRangeChange={handleRangeChange}
                  selectedPreset={selectedPreset}
                  onPreset={handlePreset}
                  strikeCount={strikeCount}
                  onStrikeCount={setStrikeCount}
                />

                {dashError && <div className="oi-error">{dashError}</div>}

                {current?.has_data && missingOpts.length > 0 && (
                  <div className="exp-note">
                    <Icon name="info" size={15} />
                    <span>
                      All Expiries includes only <b>{(current.loaded_expiries || []).map((e) => options.find((o) => o.expiry === e)?.label || e).join(", ")}</b> right now.
                      {" "}Data for <b>{missingOpts.map((o) => o.label).join(", ")}</b> isn&apos;t being collected, so these totals cover {loadedCount} of {options.length} expiries.
                      {" "}Turn on &quot;Update All Expiries&quot; in Account settings to collect every expiry.
                    </span>
                  </div>
                )}

                {!current && dashLoading ? (
                  <div className="oi-loading"><i />Loading OI analytics…</div>
                ) : current && !current.has_data ? (
                  <div className="nodata">
                    <div className="nodata-ic"><Icon name="layers" size={22} /></div>
                    <b>No OI data for {selectedIndex} {expirySel === "all" ? "yet" : (selectedOpt?.label || expirySel)}</b>
                    <p>
                      {expirySel === "all"
                        ? "None of the upcoming expiries for this index has stored option-chain data yet. It appears once the collector records the session."
                        : "This expiry's option chain isn't being collected right now. Turn on \"Update All Expiries\" in Account settings, or pick an expiry that has data."}
                    </p>
                    {expirySel !== "all" && options.some((o) => o.has_data) && (
                      <button type="button" className="rp-chip" onClick={() => setExpirySel("all")}>Show expiries with data</button>
                    )}
                  </div>
                ) : current?.has_data ? (
                  // Previous numbers stay on screen (dimmed) while the new window loads.
                  <div className={`oi-data ${dashLoading ? "updating" : ""}`} aria-busy={dashLoading}>
                    <div className="chart-card">
                      <StrikeChart rows={current.strikes} spot={liveSpot} atm={current.atm_strike} symbol={selectedIndex}
                        windowStart={inWindow ? current.start_time : null} windowEnd={current.end_time} />
                      <div className="chart-foot">
                        <div className="legend">
                          <span><i style={{ background: "var(--put)" }} />PUT OI</span>
                          <span><i style={{ background: "var(--call)" }} />CALL OI</span>
                          <span><i style={{ background: "var(--accentSoft)", border: "1px solid var(--accent)" }} />ATM</span>
                        </div>
                        <span className="muted" style={{ fontSize: 11 }}>Values in Lakhs/Crores</span>
                      </div>
                    </div>

                    <ExpiryFlow ex={ex} />

                    <MarketSnapshot totals={current.totals} />
                  </div>
                ) : null}
              </section>
            </div>
          )}
        </div>
        <MobileBottomNav activeId="OI Analytics" onReselect={() => setActiveSidebarTab("OI Analytics")} />
      </main>
    </div>
  );
}
