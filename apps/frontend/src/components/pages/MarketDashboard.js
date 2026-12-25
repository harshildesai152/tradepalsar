"use client";

import React, { useState, useEffect, useCallback, useMemo } from "react";
import { Header } from "@/components/sectorscope/Header";
import { TipChat } from "@/components/ui/TipChat";
import { Sidebar } from "@/components/ui/Sidebar";
import { useRouter } from "next/navigation";
import { useISTClock } from "@/hooks/useISTClock";
import { MobileBottomNav } from "@/components/ui/MobileBottomNav";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { NewsSectionDashboard } from "@/components/NewsSectionDashboard";
import { INTRADAY_TIMES } from "@/components/oianalytics/constants";

// Redesigned OI Analytics UI. Every number is computed by the backend
// (GET /api/oi/index/{index}/dashboard); these components only render it.
import "@/components/oianalytics/dashboard/oiDashboard.css";
import { IndexCards, INDEX_ORDER } from "@/components/oianalytics/dashboard/IndexCards";
import { FeedBadges } from "@/components/oianalytics/dashboard/FeedBadges";
import { RangePanel } from "@/components/oianalytics/dashboard/RangePanel";
import { StrikeChart } from "@/components/oianalytics/dashboard/StrikeChart";
import { ExpiryFlow } from "@/components/oianalytics/dashboard/ExpiryFlow";
import { MarketSnapshot } from "@/components/oianalytics/dashboard/MarketSnapshot";
import { useMarketClock } from "@/components/oianalytics/dashboard/session";
import { useIndexQuotes } from "@/components/oianalytics/dashboard/useIndexQuotes";
import { useOiDashboard } from "@/components/oianalytics/dashboard/useOiDashboard";
import { Icon, clockLabel, sideView } from "@/components/oianalytics/dashboard/ui";

const INDEX_SLUG = {
  "NIFTY 50": "nifty-50",
  "BANK NIFTY": "bank-nifty",
  "SENSEX": "sensex",
  "FINNIFTY": "fin-nifty",
};

const FULL_DAY = { preset: "Full Day", start: 0, end: null };
const GAP_MIN = 6; // a reading this much older than the range end is pointed out

const minutesOf = (hhmm) => {
  const [h, m] = String(hhmm).split(":").map(Number);
  return h * 60 + m;
};

const expiryOptionLabel = (o) => {
  const kind = o.type === "Expiry" ? "Last session" : o.type;
  return `${o.label} (${kind})${o.has_data ? "" : " – no data yet"}`;
};

// The time the numbers are from: the last stored reading, or the moment the
// live chain was read ("10:17" while the 10:15 slot is running). IST.
const endClock = (d) => (d.live && d.as_of ? String(d.as_of).slice(11, 16) : d.end_time);

// Backend payload -> the strings the OI-change cards show (formatting only).
function flowView(d, index, expiry, options) {
  if (!d?.has_data) return null;
  // "window" = user-picked start; "open" = the day's 09:15 reading (Sensibull's base)
  const inWindow = (d.baseline === "window" || d.baseline === "open") && d.start_time;
  const picked = options.find((o) => o.expiry === expiry);
  const loaded = d.loaded_expiries?.length || 0;
  return {
    // null = previous day close; else the window start clock ("10:00 AM")
    baseLbl: inWindow ? clockLabel(d.start_time) : null,
    windowLbl: inWindow ? `${clockLabel(d.start_time)} – ${clockLabel(endClock(d))}` : null,
    label: expiry === "all"
      ? `${index} ALL EXPIRIES`
      : `${index} ${(picked?.label || expiry).toUpperCase()}`,
    tag: expiry === "all"
      ? `${loaded} OF ${options.length || loaded} EXPIRIES`
      : (picked?.type === "Expiry" ? "EXPIRY" : (picked?.type || "Expiry").toUpperCase()),
    put: sideView(d.flow.put),
    call: sideView(d.flow.call),
    net: d.net,
    baselineKnown: d.baseline_known !== false,
  };
}

export function MarketDashboard() {
  const router = useRouter();
  const currentTime = useISTClock();
  const [isCollapsed, setIsCollapsed] = useState(false);
  const [activeSidebarTab, setActiveSidebarTab] = useState("OI Analytics");

  const clock = useMarketClock();
  const { quotes, error: quotesError, feed } = useIndexQuotes();

  // ---- selection state (what the backend is asked for)
  const [selectedIndex, setSelectedIndex] = useState("NIFTY 50");
  const [expirySel, setExpirySel] = useState("all"); // "all" or an Angel expiry e.g. "08DEC2026"
  const [strikeCount, setStrikeCount] = useState(15); // strikes each side of ATM: 5 | 10 | 15 | "Show All"
  // Intraday window: a preset, or a custom one. `end: null` = "now": the window
  // keeps following the clock until its end is dragged to an earlier time.
  const [range, setRange] = useState(FULL_DAY);

  // Tab routing (?tab=) and the Watchlist redirect, as before.
  useEffect(() => {
    if (typeof window === "undefined") return;
    const tabParam = new URLSearchParams(window.location.search).get("tab");
    if (tabParam) setActiveSidebarTab(tabParam);
  }, []);
  useEffect(() => {
    if (activeSidebarTab === "Watchlist") router.push("/watchlist");
  }, [activeSidebarTab, router]);

  const handleIndexChange = useCallback((next) => {
    setSelectedIndex(next);
    setExpirySel("all");
  }, []);

  const { window: win, data, current, failure, refreshing, refresh } = useOiDashboard({
    slug: INDEX_SLUG[selectedIndex], expiry: expirySel, strikes: strikeCount, range, clock,
  });
  const atNow = win.end === win.now;
  const toTime = INTRADAY_TIMES[win.end];

  // ---- view model (formatting only)
  const options = useMemo(() => data?.expiry_options || [], [data]);
  const selectedOpt = options.find((o) => o.expiry === expirySel);
  const optLabel = (expiry) => options.find((o) => o.expiry === expiry)?.label || expiry;
  const loaded = data?.loaded_expiries || [];
  const missingOpts = expirySel === "all" ? options.filter((o) => !loaded.includes(o.expiry)) : [];
  const ex = useMemo(() => flowView(data, selectedIndex, expirySel, options), [data, selectedIndex, expirySel, options]);
  // The live price belongs on the chart only when the chart shows "now".
  const livePrice = quotes[selectedIndex]?.price || 0;
  const spot = (atNow && current && livePrice) || data?.spot || 0;
  const gap = current && data.has_data && !data.live && minutesOf(toTime) - minutesOf(data.end_time) >= GAP_MIN;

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
              <ErrorBanner message={quotesError} hint="Prices are hidden rather than shown stale." />

              <IndexCards indicesData={quotes} selectedIndex={selectedIndex} onSelectIndex={handleIndexChange} />

              <section className="panel">
                {/* Header: title, feed status, selectors */}
                <div className="sec-h">
                  <h2>OPEN INTEREST (OI) ANALYTICS</h2>
                  <FeedBadges clock={clock} feed={feed} data={data} atNow={atNow} />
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
                    <button type="button" className="ibtn" aria-label="Refresh" title="Refresh data" onClick={refresh}>
                      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"
                        style={refreshing ? { animation: "oiSpin .8s linear infinite" } : undefined} aria-hidden="true">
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
                  times={INTRADAY_TIMES}
                  startIndex={win.start}
                  endIndex={win.end}
                  maxIndex={win.now}
                  onRangeChange={(start, end) => setRange({ preset: null, start, end: end >= win.now ? null : end })}
                  selectedPreset={range.preset}
                  onPreset={(preset) => setRange({ ...FULL_DAY, preset })}
                  strikeCount={strikeCount}
                  onStrikeCount={setStrikeCount}
                />

                {failure && (!current || failure.count > 1) && (
                  <div className="oi-error" role="alert">
                    <span>
                      {current ? "Couldn't refresh the OI data, so the last numbers stay on screen." : "Couldn't load OI analytics right now."}
                      {" "}{failure.message} Trying again automatically…
                    </span>
                    <button type="button" className="rp-chip sm" onClick={refresh}>Retry now</button>
                  </div>
                )}

                {current && data.has_data && missingOpts.length > 0 && (
                  <div className="exp-note">
                    <Icon name="info" size={15} />
                    <span>
                      These totals are for <b>{loaded.map(optLabel).join(", ")}</b> only ({loaded.length} of {options.length} expiries).
                      {" "}No option-chain data is being collected for <b>{missingOpts.map((o) => o.label).join(", ")}</b> right now.
                    </span>
                  </div>
                )}
                {gap && (
                  <div className="exp-note">
                    <Icon name="info" size={15} />
                    <span>There is no complete reading at {clockLabel(toTime)}, so the last one before it is shown: <b>{clockLabel(data.end_time)}</b>.</span>
                  </div>
                )}

                {!data ? (
                  !failure && <div className="oi-loading"><i />Loading OI analytics…</div>
                ) : !data.has_data ? (
                  <div className="nodata">
                    <div className="nodata-ic"><Icon name="layers" size={22} /></div>
                    <b>No OI data for {selectedIndex} {expirySel === "all" ? "yet" : (selectedOpt?.label || expirySel)}</b>
                    <p>
                      {data.first_time
                        ? `The first reading of this day is at ${clockLabel(data.first_time)}. Pick a later end time to see it.`
                        : expirySel === "all"
                          ? "None of the upcoming expiries for this index has stored option-chain data yet. It appears once the collector records the session."
                          : "This expiry's option chain isn't being collected right now. Pick an expiry that has data."}
                    </p>
                    {data.first_time ? (
                      <button type="button" className="rp-chip" onClick={() => setRange(FULL_DAY)}>Show the full day</button>
                    ) : expirySel !== "all" && options.some((o) => o.has_data) && (
                      <button type="button" className="rp-chip" onClick={() => setExpirySel("all")}>Show expiries with data</button>
                    )}
                  </div>
                ) : (
                  // Previous numbers stay on screen (dimmed) while a new selection loads;
                  // the automatic refreshes are silent.
                  <div className={`oi-data ${current && !refreshing ? "" : "updating"}`} aria-busy={!current || refreshing}>
                    <div className="chart-card">
                      <StrikeChart rows={data.strikes} spot={spot} atm={data.atm_strike} symbol={selectedIndex}
                        windowStart={ex.baseLbl ? data.start_time : null} windowEnd={endClock(data)} />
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

                    <MarketSnapshot totals={data.totals} />
                  </div>
                )}
              </section>
            </div>
          )}
        </div>
        <MobileBottomNav activeId="OI Analytics" onReselect={() => setActiveSidebarTab("OI Analytics")} />
      </main>
    </div>
  );
}
