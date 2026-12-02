"use client";

import React, { useState, useEffect, useCallback, useRef } from "react";
import { useTheme } from "@/lib/ThemeContext";
import { Dropdown } from "@/components/ui/Dropdown";
import { ExpiriesDropdown } from "@/components/oianalytics/ExpiriesDropdown";
import { Header } from "@/components/sectorscope/Header";
import { TipChat } from "@/components/ui/TipChat";
import { Sidebar } from "@/components/ui/Sidebar";
import { cn } from "@/lib/utils";
import { useRouter } from "next/navigation";
import { useIndicesWebSocket } from "@/hooks/useIndicesWebSocket";
import { useISTClock } from "@/hooks/useISTClock";
import { MobileBottomNav } from "@/components/ui/MobileBottomNav";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import { apiGet } from "@/lib/api";
import { isMarketOpenIST, get3MinMarketTo } from "@/lib/market";
import {
  normalizeHistory,
  windowSummary,
  strikeDistribution,
  getFilteredStrikeStats,
  formatAngelExpiry,
  getInstrumentConfig,
} from "@/lib/oiAnalyticsTransform";

// Shared datasets and helpers

// Subcomponents
import { IndicesRow } from "@/components/oianalytics/IndicesRow";
import { OiDistribution } from "@/components/oianalytics/OiDistribution";
import { BullsBearsOiChart } from "@/components/oianalytics/BullsBearsOiChart";
import { NewsSectionDashboard } from "@/components/NewsSectionDashboard";
import { INTRADAY_TIMES, computePresetRanges } from "@/components/oianalytics/constants";

const INDEX_SLUG = {
  "NIFTY 50": "nifty-50",
  "BANK NIFTY": "bank-nifty",
  "SENSEX": "sensex",
  "FINNIFTY": "fin-nifty"
};

// Indices that actually have tradable options — VIX has none
const OI_SUPPORTED = new Set(["NIFTY 50", "BANK NIFTY", "SENSEX", "FINNIFTY"]);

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

export function MarketDashboard() {
  const router = useRouter();
  const { theme } = useTheme();
  const [isCollapsed, setIsCollapsed] = useState(false);
  const [selectedIndex, setSelectedIndex] = useState("NIFTY 50");
  const [selectedExpiries, setSelectedExpiries] = useState([]);
  // Per-index expiry map from ExpiriesDropdown: { "NIFTY 50": { "01_Sep": "01SEP2026", ... } }
  const [expiriesByIndex, setExpiriesByIndex] = useState({});
  const [selectedTime, setSelectedTime] = useState("09:15");
  const [viewByDistribution, setViewByDistribution] = useState("Absolute OI"); // Absolute OI, Change in OI
  const [selectedStrikeCount, setSelectedStrikeCount] = useState("Show All"); // Show All, 5, 10, 15
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [oiData, setOiData] = useState(null);

  const [startIndex, setStartIndex] = useState(0);
  const [endIndex, setEndIndex] = useState(() => {
    const idx = INTRADAY_TIMES.indexOf(get3MinMarketTo());
    return idx !== -1 ? idx : 0;
  });
  // Track if the range was set by user (slider drag) vs by data load/preset
  const userRangeRef = useRef(false);
  const manualDragRef = useRef(false); // stays true after manual drag until preset click
  const currentTime = useISTClock();
  // Wall clock for the OI-data age badge; Date.now() can't run during render.
  const [nowMs, setNowMs] = useState(0);
  useEffect(() => {
    const id = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);
  const [activeSidebarTab, setActiveSidebarTab] = useState("OI Analytics");
  const [oiLoading, setOiLoading] = useState(true);
  const oiRetryTimer = useRef(null);
  const oiRetryCount = useRef(0);

  // Intraday range preset (drives the real /history?from=&to= window).
  // "Full Day" is the default so the chart opens on the whole session.
  const [selectedPreset, setSelectedPreset] = useState("Full Day");
  // Live 'To' boundary for Full Day — advances every 3 min while market open.
  const [marketTo, setMarketTo] = useState(get3MinMarketTo());
  // Active expiry the engine actually tracks (single, nearest). No multi-expiry
  // data exists in the backend, so the selected-expiry set is accepted but this
  // is what the API returns for every query.
  const [activeExpiry, setActiveExpiry] = useState(null);
  // Normalized history (by clock time) + history fetch error. The live snapshot
  // (`oiData`) is separate so an empty history window never blanks the KPIs.
  const [normHistory, setNormHistory] = useState({ labels: [], summaryByTime: {}, strikesByTime: {}, expiry: null });
  const [historyError, setHistoryError] = useState(null);

  // Central handler for index selection changes — resets expiry selection to
  // the new index's valid expiries so no stale /history?expiries= values leak.
  const handleIndexChange = useCallback((nextIndex) => {
    setSelectedIndex(nextIndex);
    const map = expiriesByIndex[nextIndex];
    if (map) {
      const keys = Object.keys(map).sort((a, b) => {
        const pa = (map[a] || "").toString(), pb = (map[b] || "").toString();
        const toNum = s => { if (s.length >= 9) { const d = s.slice(0,2), mo = s.slice(2,5), y = s.slice(5,9); const m = {JAN:1,FEB:2,MAR:3,APR:4,MAY:5,JUN:6,JUL:7,AUG:8,SEP:9,OCT:10,NOV:11,DEC:12}[mo] || 1; return parseInt(y+String(m).padStart(2,"0")+d,10); } return 0; };
        return toNum(pa) - toNum(pb);
      });
      // Only first/nearest expiry by default on index change
      setSelectedExpiries([keys[0]]);
    } else {
      // Map not loaded yet — clear to avoid sending wrong index's expiry IDs.
      setSelectedExpiries([]);
    }
  }, [expiriesByIndex]);

  // Seed the CURRENT index's expiry selection once the per-index map arrives
  // (first load), so the dropdown isn't left empty before any user interaction.
  useEffect(() => {
    if (selectedExpiries.length > 0) return;
    const map = expiriesByIndex[selectedIndex];
    if (map && Object.keys(map).length > 0) {
      const keys = Object.keys(map).sort((a, b) => {
        const pa = (map[a] || "").toString();
        const pb = (map[b] || "").toString();
        // Angel format "01SEP2026" -> compare YYYYMMDD
        const toNum = s => {
          if (s.length >= 9) { const d = s.slice(0,2), mo = s.slice(2,5), y = s.slice(5,9); const m = {JAN:1,FEB:2,MAR:3,APR:4,MAY:5,JUN:6,JUL:7,AUG:8,SEP:9,OCT:10,NOV:11,DEC:12}[mo] || 1; return parseInt(y+String(m).padStart(2,"0")+d,10); }
          return 0;
        };
        return toNum(pa) - toNum(pb);
      });
      // Default: only the first/nearest expiry (e.g. 8 Sep, not all)
      setSelectedExpiries([keys[0]]);
    }
  }, [selectedExpiries, expiriesByIndex, selectedIndex]);



  // Real-time fluctuating state for indices — pre-seeded so skeleton never shows.
  const EMPTY_INDEX = { price: 0, change: 0, pct: 0, high: 0, low: 0, open: 0, sector: "" };
  // Empty until /api/indices responds. Seeding plausible-looking prices here
  // renders invented index levels that are indistinguishable from live ones.
  const [indicesData, setIndicesData] = useState({});
  const [indicesError, setIndicesError] = useState(null);

  // Seed indices from REST on mount; WebSocket overlay will update on each message
  useEffect(() => {
    apiGet("/api/indices")
      .then(payload => {
        // /api/indices returns { count, indices: [...] }; tolerate a bare array too.
        const data = Array.isArray(payload) ? payload : payload?.indices;
        if (!Array.isArray(data) || data.length === 0) return;
        setIndicesData(prev => {
          const next = { ...prev };
          const allowed = ["NIFTY 50", "BANK NIFTY", "SENSEX", "FINNIFTY"];
          data.forEach(ind => {
            if (!ind) return;
            const key = normalizeName(
              ind.name ?? ind.symbol ?? ind.index_name ?? ind.ticker ?? ind.index
            );
            if (!key || !allowed.includes(key)) return;
            const prevItem = prev[key] || {};
            const rawPx = ind.ltp ?? ind.last_price ?? ind.spot ?? ind.price ?? 0;
            const px = rawPx > 0 ? rawPx : (prevItem.price || 0);
            next[key] = {
              price: px,
              change: ind.change || prevItem.change || 0,
              pct: ind.pct_change || ind.pct || prevItem.pct || 0,
              high: (ind.high && ind.high > 0) ? ind.high : (prevItem.high || px),
              low: (ind.low && ind.low > 0) ? ind.low : (prevItem.low || px),
              open: ind.open || prevItem.open || 0,
              sector: ind.sector || prevItem.sector || "",
            };
          });
          return next;
        });
        setIndicesError(null);
      })
      .catch(() => setIndicesError("Couldn't load live index prices."));
  }, []);

  // Connect to live WebSocket stream with a callback to safely update state from the WebSocket message handler
  const { connected, feedSource, lastUpdated, stale } = useIndicesWebSocket(
    "/ws",
    null,
    useCallback((newIndices) => {
      setIndicesData((prev) => {
        const next = { ...prev };
        const allowed = ["NIFTY 50", "BANK NIFTY", "SENSEX", "FINNIFTY"];
        newIndices.forEach((ind) => {
          if (!ind || !ind.name) return;
          const key = normalizeName(ind.name);
          if (!key || !allowed.includes(key)) return;
          const prevItem = prev[key] || {};
          const rawPx = ind.ltp ?? ind.price ?? 0;
          const px = rawPx > 0 ? rawPx : (prevItem.price || 0);
          next[key] = {
            price: px,
            change: ind.change || prevItem.change || 0,
            pct: ind.pct_change || ind.pct || prevItem.pct || 0,
            high: (ind.high && ind.high > 0) ? ind.high : (prevItem.high || px),
            low: (ind.low && ind.low > 0) ? ind.low : (prevItem.low || px),
            open: ind.open || prevItem.open || 0,
            sector: ind.sector || prevItem.sector || ""
          };
        });
        return next;
      });
    }, [])
  );

  // Pre-seed spot prices for all supported index cards from OI analytics
  useEffect(() => {
    const supported = ["NIFTY 50", "BANK NIFTY", "SENSEX", "FINNIFTY"];
    supported.forEach((idxName) => {
      const slug = INDEX_SLUG[idxName];
      if (!slug) return;
      apiGet(`/api/oi/index/${slug}`)
        .then((data) => {
          if (data?.spot && data.spot > 0) {
            setIndicesData((prev) => ({
              ...prev,
              [idxName]: {
                ...prev[idxName],
                price: (prev[idxName]?.price && prev[idxName].price > 0) ? prev[idxName].price : data.spot,
                high: Math.max(prev[idxName]?.high ?? 0, data.spot),
                low: (prev[idxName]?.low && prev[idxName].low > 0) ? Math.min(prev[idxName].low, data.spot) : data.spot,
              },
            }));
          }
        })
        .catch(() => {});
    });
  }, []);

  // Handle tab routing parameter on initial mount (e.g. from watchlist / journal sidebar clicks)
  useEffect(() => {
    if (typeof window !== "undefined") {
      const params = new URLSearchParams(window.location.search);
      const tabParam = params.get("tab");
      if (tabParam) {
        setActiveSidebarTab(tabParam);
      }
    }
  }, []);

  // Redirect to Watchlist page if Watchlist tab is activated
  useEffect(() => {
    if (activeSidebarTab === "Watchlist") {
      router.push("/watchlist");
    }
  }, [activeSidebarTab, router]);

  // Bucket-count grid (per-index per-expiry per 3-min slot) — fetched alongside OI snapshot
  const [bucketGrid, setBucketGrid] = useState([]);
  const [bucketGridLoading, setBucketGridLoading] = useState(true);
  const [bucketGridError, setBucketGridError] = useState(null);

  const fetchBucketGrid = useCallback((index) => {
    setBucketGridLoading(true);
    setBucketGridError(null);
    const slug = INDEX_SLUG[index] || index;
    apiGet(`/api/oi/index/coverage`, { index: slug, grid: true })
      .then((data) => {
        setBucketGrid(Array.isArray(data) ? data : []);
        setBucketGridLoading(false);
      })
      .catch((err) => {
        console.warn("Failed to fetch bucket grid:", err);
        setBucketGrid([]);
        setBucketGridError("Couldn't load bucket grid.");
        setBucketGridLoading(false);
      });
  }, []);

  // Seed selected index card from oiData.spot whenever OI data loads
  useEffect(() => {
    if (!oiData?.spot) return;
    setIndicesData(prev => ({
      ...prev,
      [selectedIndex]: {
        ...prev[selectedIndex],
        price: oiData.spot,
        high: Math.max(prev[selectedIndex]?.high ?? 0, oiData.spot),
        low: (prev[selectedIndex]?.low && prev[selectedIndex].low > 0) ? Math.min(prev[selectedIndex].low, oiData.spot) : oiData.spot,
      }
    }));
  }, [oiData, selectedIndex]);

  // Fetch OI analytics + the active-expiry snapshot when the index changes.
  // Retry up to 3× on 404 (cold-start lag before the option chain loads).
  useEffect(() => {
    clearTimeout(oiRetryTimer.current);
    oiRetryCount.current = 0;

    if (!OI_SUPPORTED.has(selectedIndex)) {
      setOiData(null);
      setNormHistory({ labels: [], summaryByTime: {}, strikesByTime: {}, expiry: null });
      setActiveExpiry(null);
      setOiLoading(false);
      return;
    }

    const slug = INDEX_SLUG[selectedIndex];

    const fetchOi = () => {
      setOiLoading(true);
      apiGet(`/api/oi/index/${slug}`)
        .then((data) => {
          setOiData(data);
          // The snapshot's expiry is the ONLY expiry the engine tracks.
          if (data?.expiry) setActiveExpiry(data.expiry);
          setOiLoading(false);
          oiRetryCount.current = 0;
        })
        .catch((err) => {
          console.warn("Failed to fetch OI data:", err);
          if (oiRetryCount.current < 3) {
            oiRetryCount.current++;
            oiRetryTimer.current = setTimeout(fetchOi, 5000);
          } else {
            setOiData(null);
            setNormHistory({ labels: [], summaryByTime: {}, strikesByTime: {}, expiry: null });
            setOiLoading(false);
          }
        });
    };

    fetchOi();
    fetchBucketGrid(selectedIndex);
    return () => { clearTimeout(oiRetryTimer.current); };
  }, [selectedIndex, fetchBucketGrid]);

  // Intraday range times should always cover full market hours
  const intradayTimes = INTRADAY_TIMES;

  // Preset windows (shared with OiDistribution) resolved against the full
  // session axis. This is the REQUESTED span for each preset, independent of
  // how much data the backend actually returned. Declared before the fetch
  // handlers because both use it to scope /history from/to.
  // Preset windows (shared with OiDistribution) resolved against the full
  // session axis. This is the REQUESTED span for each preset, independent of
  // how much data the backend actually returned. Declared before the fetch
  // handlers because both use it to scope /history from/to.
  const presetRanges = React.useMemo(() => computePresetRanges(intradayTimes, marketTo), [intradayTimes, marketTo]);

  // Fetch the selected intraday window from the real /history endpoint.
  // The backend only stores the active expiry, so the same series answers every
  // window -- we just ask for a tighter from/to and let it return exactly the
  // buckets the user selected. Stale responses are ignored (the request carries
  // the preset + index it was issued for) and superseded requests are cancelled.
  // Fetch intraday history for the active index and expiries.
  const windowReqId = useRef(0);
  const fetchWindow = useCallback(({ index, preset, signal }) => {
    if (!OI_SUPPORTED.has(index)) {
      setNormHistory({ labels: [], summaryByTime: {}, strikesByTime: {}, expiry: null });
      setHistoryError(null);
      return Promise.resolve();
    }
    const slug = INDEX_SLUG[index];
    const qs = new URLSearchParams({ strikes: "true" });

    // Always pass expiries parameter so backend hits the Redis fast path (<1 ms)
    const indexMap = expiriesByIndex[index] || {};
    const matchingExpiries = selectedExpiries
      .filter((id) => id in indexMap)
      .map((id) => indexMap[id]);
    const expiriesParam =
      matchingExpiries.length > 0
        ? matchingExpiries.join(",")
        : activeExpiry || (Object.values(indexMap)[0] ?? "");
    if (expiriesParam) {
      qs.set("expiries", expiriesParam);
    }

    // Scope the request to the selected preset's window: send the preset's
    // stated from/to (clock labels from computePresetRanges) so the backend
    // returns only the buckets inside [from, to]. Without an active preset,
    // fallback to the custom range selected by startIndex & endIndex.
    let presetRange = preset && presetRanges[preset];
    if (presetRange) {
      qs.set("from", presetRange.start);
      qs.set("to", presetRange.end);
    } else {
      const fromTime = intradayTimes[startIndex] || "09:15";
      const toTime = intradayTimes[endIndex] || marketTo;
      if (fromTime) qs.set("from", fromTime);
      if (toTime) qs.set("to", toTime);
    }

    const reqId = ++windowReqId.current;
    return apiGet(`/api/oi/index/${slug}/history?${qs.toString()}`, { signal })
      .then((history) => {
        if (reqId !== windowReqId.current) return;
        setNormHistory(normalizeHistory(history));
        if (history?.expiry) setActiveExpiry(history.expiry);
        setHistoryError(null);
      })
      .catch((err) => {
        if (reqId !== windowReqId.current) return;
        if (signal?.aborted) return;
        setHistoryError(err?.message || "Couldn't load the selected time window.");
      });
  }, [selectedExpiries, expiriesByIndex, presetRanges, intradayTimes, startIndex, endIndex, marketTo]);

  // (Re)load the time window whenever the index, preset, custom range or live marketTo changes.
  // Debounced so rapid changes collapse into one request; the previous one is cancelled.
  const windowDebounce = useRef(null);
  useEffect(() => {
    if (!OI_SUPPORTED.has(selectedIndex)) return;
    if (windowDebounce.current) clearTimeout(windowDebounce.current);
    const controller = new AbortController();
    windowDebounce.current = setTimeout(() => {
      fetchWindow({ index: selectedIndex, preset: selectedPreset, signal: controller.signal });
    }, 150);
    return () => {
      controller.abort();
      if (windowDebounce.current) clearTimeout(windowDebounce.current);
    };
  }, [selectedIndex, selectedPreset, startIndex, endIndex, marketTo, fetchWindow]);

  // Live 3-min 'To' for Full Day while market is open; stops when closed.
  useEffect(() => {
    if (!isMarketOpenIST()) return;

    const tick = () => {
      const nextTo = get3MinMarketTo();
      setMarketTo((prev) => (prev !== nextTo ? nextTo : prev));
    };

    // Check every 10 seconds for 3-minute sequence updates while market is open
    const id = setInterval(tick, 10000);
    return () => clearInterval(id);
  }, []);

  // Sync slider thumbs & labels whenever marketTo advances or preset changes
  useEffect(() => {
    if (manualDragRef.current) return;
    const pinned = selectedPreset && presetRanges[selectedPreset];
    if (pinned) {
      const s = intradayTimes.indexOf(pinned.start);
      const e = intradayTimes.indexOf(pinned.end);
      if (s !== -1 && e !== -1) {
        setStartIndex(s);
        setEndIndex(e);
        setSelectedTime(pinned.end);
      }
    }
  }, [marketTo, selectedPreset, presetRanges, intradayTimes]);

  // Trigger brief refresh spinner, re-fetch OI data and the selected window.
  const handleRefresh = () => {
    setIsRefreshing(true);
    if (OI_SUPPORTED.has(selectedIndex)) {
      const slug = INDEX_SLUG[selectedIndex];
      setOiLoading(true);
      apiGet(`/api/oi/index/${slug}`)
        .then((data) => {
          setOiData(data);
          if (data?.expiry) setActiveExpiry(data.expiry);
          setOiLoading(false);
        })
        .catch(() => {
          setOiLoading(false);
        });
      // Refresh the time-filtered window too, preserving the current preset.
      fetchWindow({ index: selectedIndex, preset: selectedPreset, signal: new AbortController().signal });
    }
    // Prices come from the fetch above only. Never nudge them to make a refresh
    // feel responsive -- an invented tick is indistinguishable from a real one.
    setTimeout(() => setIsRefreshing(false), 600);
  };

  // Times actually present in the (window-filtered) history data
  const timesInHistory = normHistory.labels;

  // Position the slider over the window the user REQUESTED. When a named preset
  // is active, map that preset's stated range (e.g. Full Day = 09:15-15:30) onto
  // the INTRADAY_TIMES axis and keep the thumbs there — never shrink them to the
  // span the API returned. The backend only stores non-empty buckets, so the
  // returned labels (e.g. 11:33-12:27) are narrower than the requested window;
  // re-snapping to them is what made Full Day thumbs "stick" mid-session.
  // Only auto-fit to the returned data bounds when no preset pins the range, and
  // never override a manual drag (userRangeRef.current).
  useEffect(() => {
    if (timesInHistory.length === 0) return;
    // If user manually dragged the slider, don't override their selection
    if (manualDragRef.current) {
      // Manual drag just finished — preserve user's range, don't snap to preset or data bounds
      manualDragRef.current = false;
      return;
    }
    // A selected preset pins the thumbs to its requested window.
    const pinned = selectedPreset && presetRanges[selectedPreset];
    if (pinned) {
      const s = intradayTimes.indexOf(pinned.start);
      const e = intradayTimes.indexOf(pinned.end);
      if (s !== -1 && e !== -1) {
        setStartIndex(s);
        setEndIndex(e);
        return;
      }
    }
    // No preset pins the range (custom / fallback) — do NOT auto-fit startIndex
    // to returned data when user just manually changed the From handle; that
    // was resetting the dragged From to the first data bucket (11:33 AM).
    // Only snap when preset is explicitly selected above; manual range stays.
  }, [timesInHistory, intradayTimes, presetRanges, selectedPreset]);

  // Reset drag flags when preset changes so preset-driven ranges work
  useEffect(() => {
    userRangeRef.current = false;
    manualDragRef.current = false;
  }, [selectedPreset]);

  // Sync selectedTime prop to endIndex in intraday session time list
  useEffect(() => {
    if (intradayTimes.length > 0 && endIndex >= 0 && endIndex < intradayTimes.length) {
      setSelectedTime(intradayTimes[endIndex]);
    }
  }, [endIndex, intradayTimes]);

  // Range-filtered totals / changes / PCR / max-pain for the selected window.
  // Falls back to the live snapshot when no window data is loaded yet so the
  // KPIs always reflect real numbers, never placeholders.
  const windowStats = React.useMemo(
    () => windowSummary(normHistory, startIndex, endIndex, INTRADAY_TIMES),
    [normHistory, startIndex, endIndex]
  );

  // Strike-wise distribution for the tornado / change charts, driven by the
  // selected window. Centers on ATM and applies the strike-count filter (5, 10, 15, Show All).
  const liveSpot = Number(indicesData[selectedIndex]?.price) || 0;
  const distributionData = React.useMemo(() => {
    // ATM = strike nearest the LIVE spot, re-derived on every price update.
    const step = getInstrumentConfig(selectedIndex).strikeStep;
    const atm = liveSpot > 0
      ? Math.round(liveSpot / step) * step
      : oiData?.atm_strike != null
        ? Number(String(oiData.atm_strike).replace(/,/g, ""))
        : null;
    return strikeDistribution(
      normHistory,
      startIndex,
      endIndex,
      viewByDistribution,
      atm,
      selectedStrikeCount,
      selectedIndex,
      INTRADAY_TIMES
    );
  }, [normHistory, startIndex, endIndex, viewByDistribution, selectedStrikeCount, selectedIndex, oiData, liveSpot]);

  // Dynamically compute range-filtered totals (Bulls/Bears OI, PCR, Max Pain, OI changes)
  // driven by the selected strike range (5, 10, 15, Show All) and time window.
  const filteredOiData = React.useMemo(() => {
    if (!oiData) return null;

    // When the history API response is empty (count 0 / no records in normHistory),
    // zero out all total & breakdown numbers so no stale cached snapshot values show,
    // while keeping section containers rendered.
    if (normHistory.labels.length === 0) {
      return {
        ...oiData,
        total_call_oi: 0,
        total_put_oi: 0,
        prev_total_call_oi: 0,
        prev_total_put_oi: 0,
        total_oi: "0",
        pcr: 0,
        pcr_oi: 0,
        max_pain: 0,
        total_put_oi_change: 0,
        total_call_oi_change: 0,
        call_buildup: 0,
        call_unwinding: 0,
        put_buildup: 0,
        put_unwinding: 0,
        call_buildup_pct: 0,
        call_unwinding_pct: 0,
        call_change_pct: 0,
        put_buildup_pct: 0,
        put_unwinding_pct: 0,
        put_change_pct: 0,
        oi_change_pct: 0,
      };
    }

    let base = windowStats ? {
      ...oiData,
      expiry: windowStats.expiry || oiData.expiry,
      expiries: windowStats.expiries || (oiData.expiry ? [oiData.expiry] : []),
      total_call_oi: windowStats.total_call_oi,
      total_put_oi: windowStats.total_put_oi,
      prev_total_call_oi: windowStats.prev_total_call_oi ?? oiData.prev_total_call_oi,
      prev_total_put_oi: windowStats.prev_total_put_oi ?? oiData.prev_total_put_oi,
      total_oi: windowStats.total_oi != null ? Math.round(windowStats.total_oi).toLocaleString("en-IN") : oiData.total_oi,
      pcr: windowStats.pcr_oi ?? windowStats.pcr ?? oiData.pcr,
      pcr_oi: windowStats.pcr_oi ?? oiData.pcr_oi,
      max_pain: windowStats.max_pain ?? oiData.max_pain,
      total_put_oi_change: windowStats.total_put_oi_change,
      total_call_oi_change: windowStats.total_call_oi_change,
      call_buildup: windowStats.call_buildup ?? oiData.call_buildup,
      call_unwinding: windowStats.call_unwinding ?? oiData.call_unwinding,
      put_buildup: windowStats.put_buildup ?? oiData.put_buildup,
      put_unwinding: windowStats.put_unwinding ?? oiData.put_unwinding,
      call_buildup_pct: windowStats.call_buildup_pct ?? oiData.call_buildup_pct,
      call_unwinding_pct: windowStats.call_unwinding_pct ?? oiData.call_unwinding_pct,
      call_change_pct: windowStats.call_change_pct ?? oiData.call_change_pct,
      put_buildup_pct: windowStats.put_buildup_pct ?? oiData.put_buildup_pct,
      put_unwinding_pct: windowStats.put_unwinding_pct ?? oiData.put_unwinding_pct,
      put_change_pct: windowStats.put_change_pct ?? oiData.put_change_pct,
      oi_change_pct: windowStats.oi_change_pct ?? oiData.oi_change_pct,
      spot: windowStats.spot ?? oiData.spot,
      atm_strike: windowStats.atm_strike ?? oiData.atm_strike,
    } : oiData;

    const rangeStats = getFilteredStrikeStats(
      normHistory,
      startIndex,
      endIndex,
      selectedStrikeCount,
      selectedIndex,
      INTRADAY_TIMES
    );

    if (rangeStats) {
      return {
        ...base,
        ...rangeStats,
      };
    }

    return base;
  }, [oiData, windowStats, normHistory, startIndex, endIndex, selectedStrikeCount, selectedIndex]);

  const maxOiValue = distributionData.length
    ? Math.max(...distributionData.map((d) => Math.max(d.call, d.put)))
    : 0;

  const expiryNotice = false;



  // KPI calculations — actual API fields:
  // total_oi (comma-string), total_call_oi, total_put_oi,
  // total_call_oi_change, total_put_oi_change,
  // pcr_oi, pcr_volume, max_pain, oi_change_pct, atm_strike
  const getKpis = () => {
    if (filteredOiData) {
      // total_oi arrives as "23,41,39,815" — strip commas before Number()
      const parseN = (v) => {
        if (v == null) return null;
        const n = Number(typeof v === "string" ? v.replace(/,/g, "") : v);
        return Number.isNaN(n) ? null : n;
      };
      const fmt = (n) => n != null ? Math.round(n).toLocaleString("en-IN") : "—";

      const totalCall = parseN(filteredOiData.total_call_oi);
      const totalPut = parseN(filteredOiData.total_put_oi);
      const totalOi = parseN(filteredOiData.total_oi) ?? ((totalCall ?? 0) + (totalPut ?? 0));
      const callChange = parseN(filteredOiData.total_call_oi_change);
      const putChange = parseN(filteredOiData.total_put_oi_change);
      const oiChangePct = filteredOiData.oi_change_pct;
      const pcr = filteredOiData.pcr_oi ?? filteredOiData.pcr;
      const pcrVol = filteredOiData.pcr_volume;

      return {
        totalOi: fmt(totalOi),
        totalOiChange: oiChangePct != null ? `(${oiChangePct >= 0 ? "+" : ""}${Number(oiChangePct).toFixed(2)}%)` : "—",
        changeInOi: callChange != null && putChange != null ? fmt(callChange + putChange) : "—",
        changeInOiPct: oiChangePct != null ? `(${oiChangePct >= 0 ? "+" : ""}${Number(oiChangePct).toFixed(2)}%)` : "",
        pcr: pcr != null ? Number(pcr).toFixed(2) : "—",
        pcrChange: "—",
        callOi: fmt(totalCall),
        callOiChange: callChange != null ? `${callChange >= 0 ? "+" : ""}${fmt(callChange)}` : "—",
        putOi: fmt(totalPut),
        putOiChange: putChange != null ? `${putChange >= 0 ? "+" : ""}${fmt(putChange)}` : "—",
        callPutRatio: pcrVol != null ? Number(pcrVol).toFixed(2) : (totalCall && totalPut ? (totalCall / totalPut).toFixed(2) : "—"),
        callPutRatioChange: "—",
        maxPain: fmt(parseN(filteredOiData.max_pain))
      };
    }
    // No live OI -> dashes, not fabricated numbers.
    return {
      totalOi: "—", totalOiChange: "—", changeInOi: "—", changeInOiPct: "",
      pcr: "—", pcrChange: "—", callOi: "—", callOiChange: "—",
      putOi: "—", putOiChange: "—", callPutRatio: "—", callPutRatioChange: "—",
      maxPain: "—",
    };
  };

  const kpis = getKpis();

  return (
    <div className="flex h-screen w-full bg-background text-foreground transition-colors duration-200 overflow-hidden font-sans">
      <Sidebar
        currentPage="oianalytics"
        activeSidebarTab={activeSidebarTab}
        setActiveSidebarTab={setActiveSidebarTab}
        isCollapsed={isCollapsed}
        setIsCollapsed={setIsCollapsed}
      />

      {/* ==================== MAIN PANEL CONTENT ==================== */}
      <main className="flex-1 flex flex-col min-w-0 bg-background overflow-y-auto pb-16 md:pb-0 relative">

        {/* Top Header Bar */}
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

        {/* Dashboard Content Container */}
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
            <div className="space-y-4">
              <ErrorBanner message={indicesError} hint="Prices are hidden rather than shown stale." />

              {/* Indices Row */}
              <IndicesRow
                indicesData={indicesData}
                selectedIndex={selectedIndex}
                onSelectIndex={handleIndexChange}
              />

              {/* ==================== OPEN INTEREST (OI) ANALYTICS PANEL ==================== */}
              <div className="bg-card rounded-2xl border border-border shadow-sm overflow-hidden">

                {/* Header and Filter Controls */}
                <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 px-4 py-3.5 xl:px-5 border-b border-border bg-gradient-to-r from-primary/[0.06] via-transparent to-accent/[0.05]">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <span className="w-8 h-8 rounded-xl bg-primary/10 text-primary flex items-center justify-center shrink-0">
                      <svg className="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                        <path d="M3 3v18h18" /><path d="M7 15l4-4 3 3 5-6" />
                      </svg>
                    </span>
                    <h2 className="text-sm font-bold tracking-tight text-foreground font-display">
                      Open Interest Analytics
                    </h2>
                    <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-card border border-border text-[9px] font-black uppercase font-mono select-none">
                      <span className="relative flex h-1.5 w-1.5">
                        <span className={`animate-ping absolute inline-flex h-full w-full rounded-full ${connected && !stale ? "bg-emerald-500" : "bg-amber-500"} opacity-75`}></span>
                        <span className={`relative inline-flex rounded-full h-1.5 w-1.5 ${connected && !stale ? "bg-emerald-500" : "bg-amber-500"}`}></span>
                      </span>
                      <span className="text-muted-foreground">
                        {!connected ? "Simulated" : stale ? "Stale feed" : `Live: ${feedSource || "WebSocket"}`}
                      </span>
                      {lastUpdated && (
                        <span className="text-[8px] text-muted-foreground/60 normal-case border-l border-border pl-1.5 ml-1">
                          {lastUpdated.toLocaleTimeString()}
                        </span>
                      )}
                    </div>
                    {oiData?.as_of && (() => {
                      // Age of the option-chain data the numbers are computed from.
                      const asOf = new Date(oiData.as_of);
                      const old = nowMs > 0 && nowMs - asOf.getTime() > 3 * 60 * 1000;
                      return (
                        <span className={`text-[9px] font-black uppercase font-mono px-2.5 py-1 rounded-full border ${old ? "border-amber-500/50 bg-amber-500/10 text-amber-600 dark:text-amber-400" : "border-border bg-card text-muted-foreground"}`}>
                          {old ? "OI data not live · " : "OI data · "}{asOf.toLocaleTimeString("en-IN")}
                        </span>
                      );
                    })()}
                  </div>

                  {/* Filtering Fields */}
                  <div className="flex flex-wrap items-center gap-2.5">
                    {/* Reusable Dropdown select */}
                    <Dropdown
                      options={["NIFTY 50", "BANK NIFTY", "SENSEX", "FINNIFTY"]}
                      value={selectedIndex}
                      onChange={(val) => handleIndexChange(val)}
                      className="bg-card shrink-0"
                    />

                    {/* Expiries dropdown multi-select */}
                    <ExpiriesDropdown
                      selectedExpiries={selectedExpiries}
                      setSelectedExpiries={setSelectedExpiries}
                      className="bg-card shrink-0"
                      selectedIndex={selectedIndex}
                      onExpiriesMap={setExpiriesByIndex}
                    />

                    {/* Refresh Trigger - matches Header refresh button style */}
                    <button
                      onClick={handleRefresh}
                      type="button"
                      className="group relative w-9 h-9 flex items-center justify-center rounded-xl border border-border bg-card hover:bg-primary/10 hover:border-primary/40 text-muted-foreground hover:text-primary cursor-pointer transition-all duration-300 shadow-sm active:scale-95 focus:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                      title="Refresh Data"
                    >
                      <svg
                        className={`w-[18px] h-[18px] transition-transform duration-700 ease-out ${isRefreshing ? "animate-spin text-primary" : "group-hover:rotate-[360deg]"
                          }`}
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="2"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                      >
                        <path d="M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8" />
                        <polyline points="21 3 21 8 16 8" />
                      </svg>
                    </button>
                  </div>
                </div>

                <div className="p-4 xl:p-5 space-y-5">
                {/* OI Distribution (Tornado Chart) */}
                <OiDistribution
                  selectedIndex={selectedIndex}
                  selectedTime={selectedTime}
                  setSelectedTime={setSelectedTime}
                  viewByDistribution={viewByDistribution}
                  setViewByDistribution={setViewByDistribution}
                  selectedStrikeCount={selectedStrikeCount}
                  setSelectedStrikeCount={setSelectedStrikeCount}
                  distributionData={distributionData}
                  maxOiValue={maxOiValue}
                  indicesData={indicesData}
                  loading={oiLoading}
                  oiData={filteredOiData}
                  intradayTimes={intradayTimes}
                  startIndex={startIndex}
                  setStartIndex={setStartIndex}
                  endIndex={endIndex}
                  setEndIndex={setEndIndex}
                  selectedPreset={selectedPreset}
                  setSelectedPreset={setSelectedPreset}
                  onRangeChange={(s, e) => {
                    userRangeRef.current = true;
                    manualDragRef.current = true; // manual drag active
                    setStartIndex(s);
                    setEndIndex(e);
                    setSelectedPreset(null); // manual drag = custom range, deselect preset
                  }}
                />

                {/* Honest notice when the user has selected an expiry the engine
                    does not track. The backend only stores the active/nearest
                    expiry, so we surface that instead of fabricating others. */}
                {expiryNotice && (
                  <div className="text-[10px] font-semibold text-amber-600 dark:text-amber-400 bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800/50 rounded-lg px-3 py-2 flex items-center gap-2">
                    <svg className="w-3.5 h-3.5 shrink-0" fill="currentColor" viewBox="0 0 20 20"><path fillRule="evenodd" d="M8.257 3.099c.765-1.36 2.722-1.36 3.486 0l5.58 9.92c.75 1.334-.213 2.98-1.742 2.98H4.42c-1.53 0-2.493-1.646-1.743-2.98l5.58-9.92zM11 13a1 1 0 11-2 0 1 1 0 012 0zm-1-8a1 1 0 00-1 1v3a1 1 0 002 0V6a1 1 0 00-1-1z" clipRule="evenodd" /></svg>
                    {trackedExpiryId
                      ? `Showing live OI for the active expiry (${formatAngelExpiry(activeExpiry)}). The backend streams only the nearest expiry — other selected expiries have no history.`
                      : "Showing the live OI for the active expiry. The backend streams only the nearest expiry — other selected expiries have no history."}
                  </div>
                )}

                {/* Empty / error state for the selected time window (not the whole
                    page) -- the snapshot KPIs above still show real values. */}
                {!oiLoading && normHistory.labels.length === 0 && (
                  <div className="text-[10px] font-semibold text-muted-foreground bg-secondary/40 border border-border rounded-lg px-3 py-2">
                    {historyError
                      ? historyError
                      : `No 3-min OI snapshots stored for this window yet. The chart populates as the engine records the session.`}
                  </div>
                )}

                {/* Bulls vs Bears OI Doughnut Chart Card */}
                <BullsBearsOiChart
                  oiData={filteredOiData}
                  loading={oiLoading}
                />

                {/* Bucket Count Grid — per-expiry stored buckets (09:15–15:30, 126 slots) */}
                <div className="rounded-xl border border-border bg-secondary/30 px-4 py-3">
                  <h3 className="text-[10px] font-black uppercase tracking-wider text-muted-foreground mb-2.5">
                    Bucket Coverage <span className="normal-case font-semibold tracking-normal text-muted-foreground/70">· 3-min slots, 126/day</span>
                  </h3>
                  {bucketGridLoading ? (
                    <div className="flex gap-2 flex-wrap">
                      {["06OCT","08SEP","15SEP","22SEP"].map((e) => (
                        <div key={e} className="h-6 w-20 bg-muted rounded animate-pulse" />
                      ))}
                    </div>
                  ) : bucketGridError ? (
                    <div className="text-[10px] text-amber-600 dark:text-amber-400">{bucketGridError}</div>
                  ) : bucketGrid.length === 0 ? (
                    <div className="text-[10px] text-muted-foreground">No bucket data stored yet for this index.</div>
                  ) : (
                    <div className="flex gap-2 flex-wrap">
                      {(() => {
                        // Group grid rows by expiry
                        const byExpiry = {};
                        bucketGrid.forEach((row) => {
                          if (!byExpiry[row.expiry]) byExpiry[row.expiry] = { total: 0, slots: [] };
                          byExpiry[row.expiry].total += row.bucket_count;
                          if (row.bucket_count > 0) byExpiry[row.expiry].slots.push(row.bucket_time);
                        });
                        return Object.entries(byExpiry).map(([exp, info]) => {
                          const pct = Math.round((info.total / 126) * 100);
                          const barColor = pct === 100 ? "bg-emerald-500" : pct > 50 ? "bg-amber-500" : "bg-rose-500";
                          return (
                            <div key={exp} className="flex items-center gap-2 bg-card rounded-lg px-3 py-1.5 border border-border shadow-xs">
                              <span className="text-[9px] font-black text-muted-foreground uppercase shrink-0">{exp}</span>
                              <div className="w-12 h-1.5 bg-muted rounded-full overflow-hidden">
                                <div className={`h-full rounded-full ${barColor} transition-all duration-500`} style={{ width: `${pct}%` }} />
                              </div>
                              <span className="text-[9px] font-mono font-bold text-foreground">{info.total}/126</span>
                            </div>
                          );
                        });
                      })()}
                    </div>
                  )}
                </div>
                </div>

              </div>
            </div>
          )}
        </div>
        {/* ==================== MOBILE BOTTOM NAVIGATION ==================== */}
        <MobileBottomNav activeId="OI Analytics" />
      </main>
    </div>
  );
}
