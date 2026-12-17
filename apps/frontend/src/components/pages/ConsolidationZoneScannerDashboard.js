"use client";

import React, { useState, useEffect, useMemo, useRef } from "react";
import { cn } from "@/lib/utils";
import { useTheme } from "@/lib/ThemeContext";
import { Sidebar } from "@/components/ui/Sidebar";
import { Header } from "@/components/sectorscope/Header";
import { TipChat } from "@/components/ui/TipChat";
import { NewsSectionDashboard } from "@/components/NewsSectionDashboard";
import { useRouter, usePathname } from "next/navigation";
import { apiClient } from "@/lib/api";
import { pollInterval, formatISTTime } from "@/lib/market";
import { useISTClock } from "@/hooks/useISTClock";
import { useFullStateWebSocket } from "@/hooks/useFullStateWebSocket";

// The category tabs, and the only values `?index=` may carry.
const INDEX_TABS = [
  { id: "ALL", label: "ALL", icon: "line" },
  { id: "NIFTY", label: "NIFTY", icon: "line" },
  { id: "NON NIFTY", label: "NON NIFTY", icon: "bar" },
  { id: "NON NIFTY LIQUID", label: "NON NIFTY LIQUID", icon: "bar" },
];
const INDEX_TAB_IDS = INDEX_TABS.map((t) => t.id);

// "ALL" is the only tab that applies no category filter; every other tab maps
// to a real `category=` the backend filters on. Clearing filters must return
// here, not to NIFTY (which silently hid every non-NIFTY zone).
const DEFAULT_INDEX_TAB = "ALL";
const DEFAULT_CZ_LEVELS = [1];

// CZ Range % that fills the row's bar. A zone wider than this pins at 100%.
// Fixed on purpose: a scale derived from the rows in view would redraw every
// bar whenever a filter changed, so the same zone would look different.
const RANGE_BAR_FULL_PCT = 4;

// Icon per sector. Sectors absent here still render with SectorIcon's default
// glyph, so a new sector from the backend never breaks the row.
const SECTOR_ICONS = {
  IT: "laptop",
  FMCG: "cart",
  PHARMA: "pill",
  HEALTHCARE: "pill",
  METAL: "warehouse",
  CAPGOODS: "warehouse",
  BANKING: "bank",
  FINANCE: "bank",
  AUTO: "car",
  ENERGY: "lightning",
  POWER: "lightning",
  REALTY: "building",
  INFRA: "building",
  CEMENT: "building",
  CONSUMER: "bag",
  TELECOM: "signal",
  CONGLOMERATE: "layers",
  CHEMICAL: "flask",
};

// Canonical 18-sector scheme (NSE F&O guide, July 2026). BANK shown as BANKING
// to match the display/selection code below. Every sector always gets a chip,
// even with zero zones, so the full list is visible.
const SECTORS = [
  "BANKING", "FINANCE", "AUTO", "METAL", "CEMENT", "CHEMICAL",
  "ENERGY", "POWER", "INFRA", "CAPGOODS", "FMCG", "CONSUMER",
  "IT", "TELECOM", "PHARMA", "HEALTHCARE", "REALTY", "CONGLOMERATE",
];

// Helper component to render sector icons
function SectorIcon({ type, className = "w-4 h-4" }) {
  switch (type) {
    case "laptop":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
          <rect x="2" y="3" width="20" height="14" rx="2" ry="2" />
          <line x1="8" y1="21" x2="16" y2="21" />
          <line x1="12" y1="17" x2="12" y2="21" />
        </svg>
      );
    case "cart":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
          <circle cx="9" cy="21" r="1" />
          <circle cx="20" cy="21" r="1" />
          <path d="M1 1h4l2.68 13.39a2 2 0 0 0 2 1.61h9.72a2 2 0 0 0 2-1.61L23 6H6" />
        </svg>
      );
    case "pill":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2" style={{ transform: "rotate(45deg)" }}>
          <rect x="5" y="10" width="14" height="4" rx="2" />
          <line x1="12" y1="10" x2="12" y2="14" />
        </svg>
      );
    case "warehouse":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
          <path d="M3 21h18M3 10l9-7 9 7v11H3V10z" />
          <path d="M9 21v-8h6v8" />
        </svg>
      );
    case "bank":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
          <path d="M3 22h18M6 18v-7M10 18v-7M14 18v-7M18 18v-7M3 11l9-7 9 7" />
        </svg>
      );
    case "car":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
          <rect x="1" y="10" width="22" height="8" rx="2" />
          <path d="M4 10l2-6h12l2 6" />
          <circle cx="6" cy="18" r="2" />
          <circle cx="18" cy="18" r="2" />
        </svg>
      );
    case "lightning":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
          <polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2" />
        </svg>
      );
    case "building":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
          <rect x="4" y="2" width="16" height="20" rx="2" ry="2" />
          <line x1="9" y1="22" x2="9" y2="16" />
          <line x1="9" y1="16" x2="15" y2="16" />
          <line x1="15" y1="16" x2="15" y2="22" />
          <line x1="9" y1="6" x2="9.01" y2="6" />
          <line x1="15" y1="6" x2="15.01" y2="6" />
          <line x1="9" y1="11" x2="9.01" y2="11" />
          <line x1="15" y1="11" x2="15.01" y2="11" />
        </svg>
      );
    case "bag":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M6 2 3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4z" />
          <line x1="3" y1="6" x2="21" y2="6" />
          <path d="M16 10a4 4 0 0 1-8 0" />
        </svg>
      );
    case "signal":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M2 20h.01M7 20v-4M12 20v-8M17 20V8M22 4v16" />
        </svg>
      );
    case "layers":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <polygon points="12 2 2 7 12 12 22 7 12 2" />
          <polyline points="2 17 12 22 22 17" />
          <polyline points="2 12 12 17 22 12" />
        </svg>
      );
    case "flask":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M9 2h6M10 2v6.5L4.5 19A2 2 0 0 0 6.3 22h11.4a2 2 0 0 0 1.8-3L14 8.5V2" />
          <path d="M7 15h10" />
        </svg>
      );
    default:
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
          <circle cx="12" cy="12" r="1" />
          <circle cx="5" cy="12" r="1" />
          <circle cx="19" cy="12" r="1" />
        </svg>
      );
  }
}

// Vector stock logo renderer
function StockLogo({ symbol, size = "md" }) {
  const [imgError, setImgError] = React.useState(false);
  const upperSymbol = symbol.toUpperCase();
  const isLg = size === "lg";

  if (!imgError) {
    return (
      <div className={cn(
        "rounded-full overflow-hidden shrink-0 border border-border flex items-center justify-center bg-white",
        isLg ? "w-11 h-11" : "w-8 h-8"
      )}>
        <img
          src={`/logos/${upperSymbol}.png`}
          alt={symbol}
          className="w-full h-full object-contain p-0.5"
          onError={() => setImgError(true)}
        />
      </div>
    );
  }

  return (
    <div className={cn(
      "rounded-lg bg-secondary/80 border border-border flex items-center justify-center shrink-0 font-black text-muted-foreground uppercase",
      isLg ? "w-11 h-11 text-xs" : "w-8 h-8 text-[10px]"
    )}>
      {symbol.slice(0, 3)}
    </div>
  );
}

// Styled sector badges mapping
function getSectorPillStyles(sector) {
  switch (sector) {
    case "ENERGY":
      return "bg-emerald-500/10 text-emerald-600 border border-emerald-500/20 dark:bg-emerald-500/20 dark:text-emerald-400";
    case "IT":
      return "bg-blue-500/10 text-blue-600 border border-blue-500/20 dark:bg-blue-500/20 dark:text-blue-400";
    case "BANKING":
      return "bg-purple-500/10 text-purple-600 border border-purple-500/20 dark:bg-purple-500/20 dark:text-purple-400";
    case "CONSTRUCTION":
      return "bg-orange-500/10 text-orange-600 border border-orange-500/20 dark:bg-orange-500/20 dark:text-orange-400";
    case "TELECOM":
      return "bg-cyan-500/10 text-cyan-600 border border-cyan-500/20 dark:bg-cyan-500/20 dark:text-cyan-400";
    case "FMCG":
      return "bg-amber-500/10 text-amber-600 border border-amber-500/20 dark:bg-amber-500/20 dark:text-amber-400";
    case "PHARMA":
      return "bg-indigo-500/10 text-indigo-600 border border-indigo-500/20 dark:bg-indigo-500/20 dark:text-indigo-400";
    case "METAL":
      return "bg-rose-500/10 text-rose-600 border border-rose-500/20 dark:bg-rose-500/20 dark:text-rose-400";
    case "REALTY":
      return "bg-pink-500/10 text-pink-600 border border-pink-500/20 dark:bg-pink-500/20 dark:text-pink-400";
    default:
      return "bg-slate-500/10 text-slate-600 border border-slate-500/20 dark:bg-slate-500/20 dark:text-slate-400";
  }
}

// The API classifies every CZ row itself (`category`: NIFTY | NON_NIFTY |
// NON_NIFTY_LIQUID), derived from the backend's sector map. Map that value
// straight through -- a hardcoded symbol list here silently drifts out of date
// as the index is rebalanced, and mislabels rows the server already filtered.
const CATEGORY_LABELS = {
  NIFTY: "NIFTY",
  NON_NIFTY: "NON NIFTY",
  NON_NIFTY_LIQUID: "NON NIFTY LIQUID",
};

// Times are always shown in IST (market time), whatever the viewer's device
// timezone is -- the browser-local formatting showed wrong clock times (and a
// wrong "today") on any device not set to India time.
const IST_DAY_KEY = new Intl.DateTimeFormat("en-CA", {
  timeZone: "Asia/Kolkata",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
});
const IST_DAY_LABEL = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Asia/Kolkata",
  day: "2-digit",
  month: "short",
});

const formatDateTime = (isoString) => {
  if (!isoString) return null;
  try {
    const date = new Date(isoString);
    if (isNaN(date.getTime())) return isoString;
    const timePart = formatISTTime(date);
    if (IST_DAY_KEY.format(date) === IST_DAY_KEY.format(new Date())) {
      return timePart;
    }
    return `${IST_DAY_LABEL.format(date)}, ${timePart}`;
  } catch (e) {
    return isoString;
  }
};

// Split a formatted time into the clock digits and the AM/PM suffix, so the
// breakout time can be set in two weights -- the digits are the data, the
// meridiem is just a qualifier and should not compete with them.
//   "01:48 PM"        -> ["01:48", "PM"]
//   "16 Dec, 01:48 PM"-> ["16 Dec, 01:48", "PM"]   (a zone from an earlier day)
// Split on a whitespace CLASS, never a literal " ": Intl emits a narrow
// no-break space (U+202F) before the meridiem on current browsers, so a
// literal-space split silently leaves "01:48 PM" in one span on those.
const splitMeridiem = (text) => {
  if (!text) return [null, null];
  const m = String(text).match(/^(.*\S)\s+(AM|PM)$/i);
  return m ? [m[1], m[2].toUpperCase()] : [String(text), null];
};

// The WS cz_update frame carries the SAME rows as GET /api/cz (both are built
// by build_cz_payload), just unfiltered. While the socket is connected we
// replicate the route's server-side filters here so the table and counts come
// from the live push; REST stays the safety net when the socket drops.
const CATEGORY_PARAMS = {
  NIFTY: "NIFTY",
  "NON NIFTY": "NON_NIFTY",
  "NON NIFTY LIQUID": "NON_NIFTY_LIQUID",
};

function applyCzFilters(rows, { indexTab, czLevels, sectors, statuses }) {
  const catVal = CATEGORY_PARAMS[indexTab];
  const czSet = new Set(czLevels);
  const statusSet = new Set(statuses.map((s) => s.toUpperCase()));

  const base = rows.filter((row) => {
    if (catVal && row.category !== catVal) return false;
    if (czSet.size && !czSet.has(row.cz_number)) return false;
    return true;
  });

  if (sectors.length === 0 && statusSet.size === 0) return { base, table: base };

  const wantSectors = sectors.map((s) => (s === "BANKING" ? "BANK" : s));
  const table = base.filter((row) => {
    const sec = (row.sector || "").toUpperCase();
    if (wantSectors.length && !wantSectors.includes(sec)) return false;
    if (statusSet.size && !statusSet.has((row.status || "").toUpperCase())) return false;
    return true;
  });
  return { base, table };
}

// Helper to map and sanitize raw response data. Pure over its input, so the
// same rows from either REST or the WS frame produce identical table rows.
function mapRawData(rawResponse) {
  let rawResponseObj = rawResponse;
  if (typeof rawResponseObj === "string") {
    try {
      rawResponseObj = JSON.parse(rawResponseObj);
    } catch (e) {
      throw new Error("Failed to parse response as JSON: " + e.message);
    }
  }

  if (rawResponseObj && !Array.isArray(rawResponseObj)) {
    const errMsg = rawResponseObj.detail || rawResponseObj.message || rawResponseObj.error || rawResponseObj.msg || rawResponseObj.err;
    if (errMsg) {
      throw new Error(errMsg);
    }
  }

  const rawData = Array.isArray(rawResponseObj) 
    ? rawResponseObj 
    : (Array.isArray(rawResponseObj?.data) 
      ? rawResponseObj.data 
      : (Array.isArray(rawResponseObj?.cz)
        ? rawResponseObj.cz
        : (Array.isArray(rawResponseObj?.result) ? rawResponseObj.result : [])));
  
  return rawData.map((item) => {
    const symbol = item.symbol || "";
    const indexType = CATEGORY_LABELS[item.category] || "NON NIFTY LIQUID";

    const rawSector = item.sector || "OTHER";
    const sectorMapped = rawSector.toUpperCase() === "BANK" ? "BANKING" : rawSector;
    
    return {
      symbol: symbol,
      logo: symbol.toLowerCase(),
      sector: sectorMapped,
      range: parseFloat(item.cz_range) || 0,
      formationTime: formatDateTime(item.formation_time),
      breakoutTime: formatDateTime(item.breakout_time),
      formationTimeRaw: item.formation_time || null,
      breakoutTimeRaw: item.breakout_time || null,
      // most recent event (formation or breakout/breakdown); ISO strings sort chronologically
      lastActivityRaw: [item.formation_time, item.breakout_time].filter(Boolean).sort().pop() || null,
      // Same instant as a number, so "newest event on top" compares real time
      // (not ISO text, which mis-orders values with/without fractional secs).
      lastActivityTs: Math.max(
        0,
        ...[item.formation_time, item.breakout_time]
          .map((t) => (t ? Date.parse(t) : NaN))
          .filter((n) => !Number.isNaN(n))
      ),
      indexType,
      level: `CZ${item.cz_number || 1}`,
      status: item.status || "",
    };
  });
}

export function ConsolidationZoneScannerDashboard() {
  const router = useRouter();
  const pathname = usePathname();
  const [isCollapsed, setIsCollapsed] = useState(false);
  const [activeSidebarTab, setActiveSidebarTab] = useState("CZ Scanner");
  const currentTime = useISTClock();
  const [isRefreshing, setIsRefreshing] = useState(false);

  // Filter States
  // Same value "Clear filters" returns to, so the default view and the cleared
  // view are the same board (they disagreed before: default NIFTY, clear NIFTY,
  // but ALL treated as the no-filter state).
  const [selectedIndexTab, setSelectedIndexTab] = useState(DEFAULT_INDEX_TAB); // ALL, NIFTY, NON NIFTY, NON NIFTY LIQUID
  const [selectedCzLevels, setSelectedCzLevels] = useState([...DEFAULT_CZ_LEVELS]); // Array of numbers: 1, 2, 3
  const [selectedSectors, setSelectedSectors] = useState([]); // Array of sectors clicked, e.g. ["IT", "BANKING"]
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedStatuses, setSelectedStatuses] = useState([]); // Array of strings: "BREAKOUT", "BREAKDOWN"
  const [isInitialized, setIsInitialized] = useState(false);

  // Parse URL search parameters on mount
  useEffect(() => {
    if (typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);

    // Validate against the real tab ids: an unrecognised value (stale bookmark,
    // typo) would leave every tab unselected while the category filter silently
    // dropped, so the UI showed no active filter but the rows disagreed.
    const index = params.get("index");
    if (index && INDEX_TAB_IDS.includes(index)) {
      setSelectedIndexTab(index);
    }

    // Only CZ 1-3 exist; a junk value produced an empty result set with no
    // explanation.
    const cz = params.get("cz");
    if (cz) {
      const levels = cz
        .split(",")
        .map(Number)
        .filter((x) => Number.isInteger(x) && x >= 1 && x <= 3);
      if (levels.length) setSelectedCzLevels(levels);
    }

    const sector = params.get("sector");
    if (sector) {
      setSelectedSectors(
        sector.split(",").filter(Boolean).map((s) => (s === "BANK" ? "BANKING" : s))
      );
    }

    const status = params.get("status");
    if (status) {
      setSelectedStatuses(status.split(",").filter(Boolean));
    }

    setIsInitialized(true);
  }, []);

  // Update URL search parameters when filters change
  useEffect(() => {
    if (!isInitialized || typeof window === "undefined") return;

    const params = new URLSearchParams();
    if (selectedIndexTab) {
      params.set("index", selectedIndexTab);
    }
    if (selectedCzLevels && selectedCzLevels.length > 0) {
      params.set("cz", selectedCzLevels.join(","));
    }
    if (selectedSectors && selectedSectors.length > 0) {
      params.set("sector", selectedSectors.join(","));
    }
    if (selectedStatuses && selectedStatuses.length > 0) {
      params.set("status", selectedStatuses.join(","));
    }

    const newSearch = params.toString();
    const currentSearch = window.location.search.replace(/^\?/, "");

    if (newSearch !== currentSearch) {
      router.replace(`${pathname}?${newSearch}`, { scroll: false });
    }
  }, [selectedIndexTab, selectedCzLevels, selectedSectors, selectedStatuses, isInitialized, pathname, router]);

  // Only ALL means "no index filter". NIFTY was previously treated as a
  // no-op default, so "Clear filters" switched the board from ALL to NIFTY --
  // it quietly dropped every non-NIFTY zone instead of clearing anything, and
  // the button stayed hidden while a real NIFTY filter was active.
  const hasActiveFilters = useMemo(() => {
    return (
      selectedIndexTab !== DEFAULT_INDEX_TAB ||
      selectedSectors.length > 0 ||
      selectedStatuses.length > 0 ||
      selectedCzLevels.length !== DEFAULT_CZ_LEVELS.length ||
      !DEFAULT_CZ_LEVELS.every((lvl) => selectedCzLevels.includes(lvl))
    );
  }, [selectedIndexTab, selectedSectors, selectedStatuses, selectedCzLevels]);

  const handleClearFilters = () => {
    setSelectedIndexTab(DEFAULT_INDEX_TAB);
    setSelectedCzLevels([...DEFAULT_CZ_LEVELS]);
    setSelectedSectors([]);
    setSelectedStatuses([]);
  };

  // Dynamic list loaded from API (REST safety net; WS frames override below)
  const [restStocksData, setRestStocksData] = useState([]);
  const [restCountsData, setRestCountsData] = useState([]); // Base category-filtered data for accurate counts
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState(null);
  const [lastUpdated, setLastUpdated] = useState("");
  // Failed polls in a row -> retry sooner than the next scheduled poll, with
  // a backoff so an outage does not turn into a request flood.
  const failStreakRef = useRef(0);
  const retryTimerRef = useRef(null);

  // Sorting States
  const [sortField, setSortField] = useState("recent"); // recent, symbol, range, formationTime, breakoutTime
  const [sortDirection, setSortDirection] = useState("desc");

  // Redirect to Watchlist page if Watchlist tab is activated
  useEffect(() => {
    if (activeSidebarTab === "Watchlist") {
      router.push("/watchlist");
    }
  }, [activeSidebarTab, router]);

  // Fetch CZ data from API
  const fetchCzData = async (showLoading = false) => {
    if (showLoading) setIsLoading(true);
    // Deliberately NOT clearing `error` here. Clearing on entry made the
    // banner flash off and back on with every retry during an outage; it is
    // cleared on success instead, which is the only moment it stops being true.
    if (retryTimerRef.current) {
      clearTimeout(retryTimerRef.current);
      retryTimerRef.current = null;
    }
    try {
      // Build base params (category and cz)
      const baseParams = new URLSearchParams();
      if (selectedIndexTab) {
        const categoryMap = {
          "NIFTY": "NIFTY",
          "NON NIFTY": "NON_NIFTY",
          "NON NIFTY LIQUID": "NON_NIFTY_LIQUID"
        };
        const categoryVal = categoryMap[selectedIndexTab];
        if (categoryVal) baseParams.append("category", categoryVal);
      }
      
      if (selectedCzLevels && selectedCzLevels.length > 0) {
        baseParams.append("cz", selectedCzLevels.join(","));
      }

      // Build full params (base + sector + status)
      const fullParams = new URLSearchParams(baseParams);
      if (selectedSectors.length > 0) {
        const sectorVals = selectedSectors.map((s) => (s === "BANKING" ? "BANK" : s));
        fullParams.append("sector", sectorVals.join(","));
      }
      
      const activeStatuses = [...selectedStatuses];
      if (activeStatuses.length > 0) {
        fullParams.append("status", activeStatuses.join(","));
      }

      const isSameCall = selectedSectors.length === 0 && activeStatuses.length === 0;

      if (isSameCall) {
        const res = await apiClient.get(`/api/cz?${fullParams.toString()}`);
        const mapped = mapRawData(res.data);
        setRestStocksData(mapped);
        setRestCountsData(mapped);
      } else {
        const [countsRes, tableRes] = await Promise.all([
          apiClient.get(`/api/cz?${baseParams.toString()}`),
          apiClient.get(`/api/cz?${fullParams.toString()}`)
        ]);
        setRestCountsData(mapRawData(countsRes.data));
        setRestStocksData(mapRawData(tableRes.data));
      }
      
      const now = new Date();
      const options = {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hour12: true,
      };
      setLastUpdated(now.toLocaleTimeString("en-US", options));
      failStreakRef.current = 0;
      setError(null);
    } catch (err) {
      console.error("Error fetching CZ data:", err);
      setError(err.message || "Failed to load Consolidation Zone data.");
      // Come back sooner than the next scheduled poll (30s live / 60s closed),
      // backing off so a long outage does not become a request flood:
      // 3s, 6s, 12s, 24s, then every 30s.
      failStreakRef.current += 1;
      const delay = Math.min(30000, 3000 * 2 ** (failStreakRef.current - 1));
      retryTimerRef.current = setTimeout(() => fetchCzData(false), delay);
    } finally {
      setIsLoading(false);
      setIsRefreshing(false);
    }
  };

  // Drop any pending retry when the component goes away, so a backgrounded
  // page does not wake up and fire a stale request.
  useEffect(() => () => {
    if (retryTimerRef.current) clearTimeout(retryTimerRef.current);
  }, []);

  // Fetch data on filter changes and handle auto-refresh polling
  useEffect(() => {
    if (!isInitialized) return;
    // Debounce filter-driven refetches: clicking chips that toggle two filters
    // in the same tick used to fire two full fetches (one per setState). The
    // cleanup below cancels the pending timeout so rapid filter changes
    // collapse into a single request. The poll interval is unaffected.
    const debounce = setTimeout(() => {
      fetchCzData(true);
    }, 300);
    // Adaptive cadence (REST safety net only -- the live board comes from the
    // /ws cz_update frame): 30s while the market is live, 60s when closed.
    // The backend scans CZ every 15s, so the socket is always the faster path;
    // this poll just keeps the table moving if the socket drops.
    const intervalMs = pollInterval();
    let apiInterval = null;
    if (intervalMs > 0) {
      apiInterval = setInterval(() => {
        fetchCzData(false);
      }, intervalMs);
    }
    return () => {
      clearTimeout(debounce);
      if (apiInterval) clearInterval(apiInterval);
      // Also drop a retry queued by a failed poll: it closed over the OLD
      // filters, so letting it land would briefly paint the previous
      // filter's rows over the ones just requested.
      if (retryTimerRef.current) {
        clearTimeout(retryTimerRef.current);
        retryTimerRef.current = null;
      }
    };
  }, [selectedIndexTab, selectedCzLevels, selectedStatuses, selectedSectors, isInitialized]);

  // Hard Refresh Handler calls API directly
  const handleRefresh = () => {
    setIsRefreshing(true);
    fetchCzData(false);
  };

  // Live push: the backend broadcasts the full /api/cz array over /ws whenever
  // the engine state changes. While connected, derive the table and the BO/BD +
  // sector counts from that payload (same filters the REST route applies
  // server-side); fall back to the REST snapshot when the socket drops so a
  // flat market / dropped connection never freezes the scanner on stale rows.
  const live = useFullStateWebSocket();
  const liveCzRows = live.connected && Array.isArray(live.cz) ? live.cz : null;

  const liveData = useMemo(() => {
    if (!liveCzRows) return null;
    const { base, table } = applyCzFilters(liveCzRows, {
      indexTab: selectedIndexTab,
      czLevels: selectedCzLevels,
      sectors: selectedSectors,
      statuses: selectedStatuses,
    });
    return { countsData: mapRawData(base), stocksData: mapRawData(table) };
  }, [liveCzRows, selectedIndexTab, selectedCzLevels, selectedSectors, selectedStatuses]);

  // Effective rows: WS-derived while connected, REST snapshot otherwise.
  const countsData = liveData ? liveData.countsData : restCountsData;
  const stocksData = liveData ? liveData.stocksData : restStocksData;

  // WS data arrives before the first REST round-trip finishes, so once a frame
  // has been seen the spinner is pointless -- there are rows on screen already.
  const effectiveLoading = isLoading && !liveData;

  // A fetch failure is only worth taking the table away for when there is
  // nothing left to show. The backend is one small instance that restarts
  // from time to time; during those seconds the socket drops and the REST
  // poll fails, and the scanner used to replace every row with a red
  // "Error loading data: Network Error" and then quietly refill a few
  // seconds later. The zones on screen are still the last known truth, so
  // they stay up and are marked stale instead -- the footer's "Last updated"
  // already says how old they are.
  // Non-empty rows are themselves the proof that a fetch once succeeded --
  // restStocksData starts empty -- so this needs no extra "have we loaded"
  // flag (and a ref must not be read during render anyway).
  const hasRowsToShow = liveData ? true : restStocksData.length > 0;
  const blockingError = liveData || hasRowsToShow ? null : error;
  // Backend unreachable, but we still have zones from the last good fetch.
  const isReconnecting = !!error && !liveData && hasRowsToShow;

  // Zone count per sector, straight from the current category/CZ dataset.
  const sectorCounts = useMemo(() => {
    const counts = {};
    countsData.forEach((s) => {
      const sec = (s.sector || "").toUpperCase();
      if (!sec || sec === "OTHER") return;
      counts[sec] = (counts[sec] || 0) + 1;
    });
    return counts;
  }, [countsData]);

  // All 18 canonical sectors get a chip (zero-count included). Ordered by zone
  // count so the busiest sectors lead, empty sectors trail alphabetically.
  const sectorChips = useMemo(
    () =>
      SECTORS.map((id) => ({
        id,
        name: id,
        count: sectorCounts[id] || 0,
        icon: SECTOR_ICONS[id],
      })).sort((a, b) => b.count - a.count || a.name.localeCompare(b.name)),
    [sectorCounts]
  );

  // Header summary for the sector tiles: zones in view, sectors that have
  // any, and the busiest sector's count (the full width of each tile's bar).
  const zoneSummary = useMemo(() => {
    const counts = sectorChips.map((c) => c.count);
    return {
      total: counts.reduce((a, b) => a + b, 0),
      activeSectors: counts.filter((n) => n > 0).length,
      max: Math.max(0, ...counts),
    };
  }, [sectorChips]);

  // BO and BD KPI stats follow the active filters: when a sector is selected
  // they reflect only that sector's breakouts/breakdowns (still within the
  // chosen category + CZ levels), otherwise the whole filtered dataset. The
  // status toggle is intentionally excluded -- the BO/BD badges are the
  // filters themselves, so their counts must stay stable while toggling.
  const stats = useMemo(() => {
    let boCount = 0;
    let bdCount = 0;

    const rows = selectedSectors.length
      ? countsData.filter((s) => selectedSectors.includes((s.sector || "").toUpperCase()))
      : countsData;

    // Count on `status` ALONE -- the exact predicate the Breakout/Breakdown
    // chips send to the server (`?status=BREAKOUT`) and that applyCzFilters
    // uses for the WS rows. The old version also counted any row that merely
    // carried a breakoutTime, so a zone whose status was not BREAKOUT still
    // bumped the badge: the chip could read 29 and then show 28 rows when
    // clicked. The engine already mirrors status to the signal direction, so
    // status is the single source of truth for both.
    rows.forEach((s) => {
      const status = (s.status || "").toUpperCase();
      if (status === "BREAKOUT") {
        boCount++;
      } else if (status === "BREAKDOWN") {
        bdCount++;
      }
    });

    return {
      bo: boCount,
      bd: bdCount,
    };
  }, [countsData, selectedSectors]);

  // Time column header follows the selected BO/BD filter (BO takes priority when both are selected)
  const timeColumnLabel = selectedStatuses.includes("BREAKOUT")
    ? "BREAKOUT TIME"
    : selectedStatuses.includes("BREAKDOWN")
      ? "BREAKDOWN TIME"
      : "BO / BD TIME";

  // Sort and search query filter computation
  const filteredStocks = useMemo(() => {
    let result = stocksData.filter((stock) => {
      if (searchQuery) {
        const query = searchQuery.toLowerCase();
        return (
          stock.symbol.toLowerCase().includes(query) ||
          stock.sector.toLowerCase().includes(query)
        );
      }
      return true;
    });

    // Sorting implementation
    result.sort((a, b) => {
      let valA, valB;
      if (sortField === "recent") {
        // newest formation / breakout / breakdown first; older rows keep their order
        valA = a.lastActivityTs || 0;
        valB = b.lastActivityTs || 0;
      } else if (sortField === "symbol") {
        valA = a.symbol;
        valB = b.symbol;
      } else if (sortField === "range") {
        valA = a.range;
        valB = b.range;
      } else if (sortField === "formationTime") {
        valA = a.formationTimeRaw || ""; // raw ISO sorts chronologically
        valB = b.formationTimeRaw || "";
      } else if (sortField === "breakoutTime") {
        valA = a.breakoutTimeRaw || "9999"; // non-breakouts to bottom (ISO < "9999")
        valB = b.breakoutTimeRaw || "9999";
      }

      if (valA < valB) return sortDirection === "asc" ? -1 : 1;
      if (valA > valB) return sortDirection === "asc" ? 1 : -1;
      // Equal keys (e.g. many zones formed at the same 1H close): fixed
      // tie-break so rows never shuffle between refreshes / live frames.
      return a.symbol.localeCompare(b.symbol) || a.level.localeCompare(b.level);
    });

    return result;
  }, [stocksData, searchQuery, sortField, sortDirection]);

  // Handle Sort trigger
  const handleSort = (field) => {
    if (sortField === field) {
      setSortDirection((prev) => (prev === "asc" ? "desc" : "asc"));
    } else {
      setSortField(field);
      setSortDirection("desc");
    }
  };

  return (
    <div className="flex h-screen w-full bg-background text-foreground transition-colors duration-200 overflow-hidden font-sans">
      <Sidebar
        currentPage="cz"
        activeSidebarTab={activeSidebarTab}
        setActiveSidebarTab={setActiveSidebarTab}
        isCollapsed={isCollapsed}
        setIsCollapsed={setIsCollapsed}
      />

      {/* Main Panel Content */}
      <main className="flex-1 flex flex-col min-w-0 bg-background overflow-y-auto pb-16 md:pb-0 relative">
        <Header
          currentTime={currentTime}
          isCollapsed={isCollapsed}
          setIsCollapsed={setIsCollapsed}
          title="CZ Scanner"
          subtitle="Sectors & Consolidation Zone Scanner"
          showTimeframe={false}
          indicatorText="CZ"
          showNotifications={true}
          onRefresh={handleRefresh}
          isRefreshing={isRefreshing}
        />

        {/* Scrollable Main Content Container */}
        <div className="flex-1 overflow-y-auto p-4 xl:p-5 no-scrollbar">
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
              {/* ================= SECTORS & FILTERS CONTROLS CONTAINER ================= */}
              <section
                aria-label="CZ filters"
                className="bg-card border border-border rounded-2xl shadow-sm"
              >
                {/* Header: what the tiles below add up to */}
                <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 pt-4">
                  <div className="flex items-center gap-2.5">
                    <div className="h-8 w-8 bg-primary/10 rounded-lg flex items-center justify-center border border-primary/15 text-primary">
                      <svg className="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" aria-hidden="true">
                        <rect x="3" y="3" width="7" height="7" rx="1.5" />
                        <rect x="14" y="3" width="7" height="7" rx="1.5" />
                        <rect x="3" y="14" width="7" height="7" rx="1.5" />
                        <rect x="14" y="14" width="7" height="7" rx="1.5" />
                      </svg>
                    </div>
                    <div className="leading-tight">
                      <h2 className="text-sm font-black font-display text-foreground">
                        Sectors &amp; no. of CZ
                      </h2>
                      <p className="text-[11px] font-semibold text-muted-foreground tabular-nums">
                        {zoneSummary.total} {zoneSummary.total === 1 ? "zone" : "zones"} in{" "}
                        {zoneSummary.activeSectors} {zoneSummary.activeSectors === 1 ? "sector" : "sectors"}
                      </p>
                    </div>
                  </div>
                  {selectedSectors.length > 0 && (
                    <button
                      type="button"
                      onClick={() => setSelectedSectors([])}
                      className="text-[11px] font-bold text-primary hover:underline underline-offset-4 cursor-pointer rounded focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40"
                    >
                      Clear {selectedSectors.length} selected {selectedSectors.length === 1 ? "sector" : "sectors"}
                    </button>
                  )}
                </div>

                {/* Sector tiles: count plus a bar for its share of the busiest sector */}
                <div
                  className="grid gap-2 px-4 pt-3 pb-4"
                  style={{ gridTemplateColumns: "repeat(auto-fill, minmax(148px, 1fr))" }}
                >
                  {sectorChips.map((sector) => {
                    const isSelected = selectedSectors.includes(sector.id);
                    const zoneCount = sector.count;
                    const share = zoneSummary.max > 0 ? zoneCount / zoneSummary.max : 0;
                    const isEmpty = zoneCount === 0;

                    return (
                      <button
                        key={sector.id}
                        type="button"
                        aria-pressed={isSelected}
                        title={`${sector.name}: ${zoneCount} ${zoneCount === 1 ? "zone" : "zones"}`}
                        onClick={() =>
                          setSelectedSectors((prev) =>
                            prev.includes(sector.id)
                              ? prev.filter((x) => x !== sector.id)
                              : [...prev, sector.id]
                          )
                        }
                        className={cn(
                          "group relative flex flex-col gap-2 rounded-xl border px-3 pt-2.5 pb-2 text-left cursor-pointer transition-colors duration-150",
                          "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40",
                          isSelected
                            ? "border-primary/60 bg-primary/[0.07]"
                            : "border-border/70 bg-background/40 hover:border-border hover:bg-secondary/40",
                          isEmpty && !isSelected && "opacity-55"
                        )}
                      >
                        <span className="flex items-center gap-2 min-w-0">
                          <SectorIcon
                            type={sector.icon}
                            className={cn(
                              "w-4 h-4 shrink-0",
                              isSelected ? "text-primary" : "text-muted-foreground"
                            )}
                          />
                          <span
                            className={cn(
                              "flex-1 truncate text-[11px] font-bold uppercase tracking-tight",
                              isSelected ? "text-primary" : "text-foreground"
                            )}
                          >
                            {sector.name}
                          </span>
                          <span
                            className={cn(
                              "text-sm font-black tabular-nums",
                              isSelected ? "text-primary" : isEmpty ? "text-muted-foreground" : "text-foreground"
                            )}
                          >
                            {zoneCount}
                          </span>
                        </span>
                        <span className="block h-1 w-full rounded-full bg-secondary overflow-hidden" aria-hidden="true">
                          <span
                            className={cn(
                              "block h-full rounded-full motion-safe:transition-[width] motion-safe:duration-500",
                              isSelected ? "bg-primary" : "bg-primary/45 group-hover:bg-primary/60"
                            )}
                            style={{ width: `${Math.round(share * 100)}%` }}
                          />
                        </span>
                      </button>
                    );
                  })}
                </div>

                {/* Filter groups: index, CZ level, signal */}
                <div className="flex flex-wrap items-end gap-x-6 gap-y-4 border-t border-border/80 px-4 py-4">
                  <div className="space-y-1.5 min-w-0 max-w-full">
                    <span id="cz-filter-index" className="block text-[11px] font-semibold text-muted-foreground">
                      Index
                    </span>
                    <div role="group" aria-labelledby="cz-filter-index" className="flex max-w-full overflow-x-auto no-scrollbar bg-secondary/60 p-0.5 rounded-xl border border-border">
                      {INDEX_TABS.map((tab) => {
                        const isSel = selectedIndexTab === tab.id;
                        return (
                          <button
                            key={tab.id}
                            type="button"
                            aria-pressed={isSel}
                            onClick={() => setSelectedIndexTab(tab.id)}
                            className={cn(
                              "h-8 px-3.5 shrink-0 whitespace-nowrap text-[11px] font-black rounded-lg cursor-pointer transition-colors duration-150 flex items-center gap-1.5",
                              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40",
                              isSel
                                ? "bg-card text-primary shadow-sm border border-border"
                                : "border border-transparent text-muted-foreground hover:text-foreground"
                            )}
                          >
                            {tab.icon === "line" ? (
                              <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5" aria-hidden="true">
                                <path strokeLinecap="round" strokeLinejoin="round" d="M13 7h8m0 0v8m0-8l-8 8-4-4-6 6" />
                              </svg>
                            ) : (
                              <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5" aria-hidden="true">
                                <path strokeLinecap="round" strokeLinejoin="round" d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 002 2h2a2 2 0 002-2z" />
                              </svg>
                            )}
                            {tab.label}
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  <div className="space-y-1.5">
                    <span id="cz-filter-level" className="block text-[11px] font-semibold text-muted-foreground">
                      CZ level
                    </span>
                    <div role="group" aria-labelledby="cz-filter-level" className="flex bg-secondary/60 p-0.5 rounded-xl border border-border">
                      {[
                        { label: "CZ1", value: 1 },
                        { label: "CZ2", value: 2 },
                        { label: "CZ3", value: 3 },
                      ].map((lvl) => {
                        const isSel = selectedCzLevels.includes(lvl.value);
                        return (
                          <button
                            key={lvl.label}
                            type="button"
                            aria-pressed={isSel}
                            onClick={() =>
                              setSelectedCzLevels((prev) =>
                                prev.includes(lvl.value)
                                  ? prev.filter((x) => x !== lvl.value)
                                  : [...prev, lvl.value]
                              )
                            }
                            className={cn(
                              "h-8 min-w-[52px] px-3 text-[11px] font-black rounded-lg cursor-pointer transition-colors duration-150 text-center",
                              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40",
                              isSel
                                ? "bg-card text-primary shadow-sm border border-border"
                                : "border border-transparent text-muted-foreground hover:text-foreground"
                            )}
                          >
                            {lvl.label}
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  <div className="space-y-1.5">
                    <span id="cz-filter-signal" className="block text-[11px] font-semibold text-muted-foreground">
                      Signal
                    </span>
                    <div role="group" aria-labelledby="cz-filter-signal" className="flex gap-2">
                      {[
                        { key: "BREAKOUT", label: "Breakout", count: stats.bo, up: true },
                        { key: "BREAKDOWN", label: "Breakdown", count: stats.bd, up: false },
                      ].map((sig) => {
                        const isSel = selectedStatuses.includes(sig.key);
                        return (
                          <button
                            key={sig.key}
                            type="button"
                            aria-pressed={isSel}
                            onClick={() =>
                              setSelectedStatuses((prev) =>
                                prev.includes(sig.key)
                                  ? prev.filter((x) => x !== sig.key)
                                  : [...prev, sig.key]
                              )
                            }
                            className={cn(
                              "h-[38px] pl-2.5 pr-2 rounded-xl border text-[11px] font-black cursor-pointer transition-colors duration-150 flex items-center gap-2",
                              "focus-visible:outline-none focus-visible:ring-2",
                              sig.up ? "focus-visible:ring-emerald-500/40" : "focus-visible:ring-rose-500/40",
                              isSel
                                ? sig.up
                                  ? "border-emerald-500/50 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
                                  : "border-rose-500/50 bg-rose-500/10 text-rose-700 dark:text-rose-300"
                                : "border-border bg-secondary/40 text-foreground hover:bg-secondary/70"
                            )}
                          >
                            <span
                              className={cn(
                                "flex h-5 w-5 items-center justify-center rounded-md",
                                sig.up ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400" : "bg-rose-500/15 text-rose-600 dark:text-rose-400"
                              )}
                              aria-hidden="true"
                            >
                              <svg className="w-3 h-3" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="3">
                                {sig.up ? (
                                  <path strokeLinecap="round" strokeLinejoin="round" d="M12 19V5m0 0l-6 6m6-6l6 6" />
                                ) : (
                                  <path strokeLinecap="round" strokeLinejoin="round" d="M12 5v14m0 0l-6-6m6 6l6-6" />
                                )}
                              </svg>
                            </span>
                            <span>{sig.label}</span>
                            <span className="min-w-[26px] rounded-md bg-card px-1.5 py-0.5 text-center text-xs font-black tabular-nums text-foreground border border-border/70">
                              {sig.count}
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  {hasActiveFilters && (
                    <button
                      type="button"
                      onClick={handleClearFilters}
                      className="ml-auto h-[38px] px-3 rounded-xl text-[11px] font-bold text-muted-foreground hover:text-rose-600 hover:bg-rose-500/10 dark:hover:text-rose-400 cursor-pointer transition-colors flex items-center gap-1.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-500/40"
                    >
                      <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5" aria-hidden="true">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
                      </svg>
                      Clear filters
                    </button>
                  )}
                </div>
              </section>

              {/* ================= STOCKS SCANNER TABLE ================= */}
              <div className="bg-card border border-border rounded-2xl shadow-sm overflow-hidden flex flex-col">
                
                {/* Search / Context bar inside table container */}
                <div className="p-4 border-b border-border/70 flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-secondary/10">
                  <div className="flex items-center gap-2">
                    <span className="text-[11px] font-black uppercase text-muted-foreground tracking-wider">
                      Live Scanner Feed
                    </span>
                    {/* Says what is actually true: live, or showing the last
                        known zones while the backend is unreachable. The rows
                        stay on screen either way. */}
                    {isReconnecting ? (
                      <span
                        className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full bg-amber-500/10 border border-amber-500/30 text-amber-600 dark:text-amber-400 text-[8.5px] font-black tracking-wider uppercase"
                        title="Can't reach the scanner. Showing the last known zones and retrying automatically."
                      >
                        <span className="h-1.5 w-1.5 rounded-full bg-amber-500 animate-pulse"></span>
                        RECONNECTING
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full bg-emerald-500/10 border border-emerald-500/25 text-emerald-600 dark:text-emerald-400 text-[8.5px] font-black tracking-wider uppercase">
                        <span className="h-1.5 w-1.5 rounded-full bg-emerald-500 animate-ping"></span>
                        SCANNING
                      </span>
                    )}
                  </div>

                  {/* Stock search input box */}
                  <div className="relative max-w-xs w-full group">
                    <input
                      type="text"
                      placeholder="Search symbol, company..."
                      value={searchQuery}
                      onChange={(e) => setSearchQuery(e.target.value)}
                      className="w-full bg-secondary/35 hover:bg-secondary/55 focus:bg-background border border-border/80 rounded-xl pl-9.5 pr-8 py-2 text-xs font-extrabold text-foreground placeholder-muted-foreground/70 focus:outline-none focus:border-primary/50 focus:ring-4 focus:ring-primary/10 transition-all duration-300 shadow-2xs"
                    />
                    <span className="absolute inset-y-0 left-3 flex items-center pointer-events-none text-muted-foreground group-focus-within:text-primary transition-colors duration-300">
                      <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
                      </svg>
                    </span>
                    {searchQuery && (
                      <button
                        onClick={() => setSearchQuery("")}
                        className="absolute inset-y-0 right-3 flex items-center text-muted-foreground/60 hover:text-foreground transition-colors cursor-pointer"
                        title="Clear search"
                      >
                        <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                          <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
                        </svg>
                      </button>
                    )}
                  </div>
                </div>

                {/* Table Layout */}
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse">
                    <thead>
                      <tr className="bg-secondary/45 border-b border-border text-[10px] font-black uppercase tracking-wider text-muted-foreground select-none">
                        <th className="px-5 py-3.5 w-14">#</th>
                        
                        {/* Sortable headers */}
                        <th
                          className="px-5 py-3.5 cursor-pointer hover:text-foreground transition-colors"
                          onClick={() => handleSort("symbol")}
                        >
                          <div className="flex items-center gap-1">
                            STOCK
                            <svg className={cn("w-3 h-3 text-muted-foreground/60 transition-transform", sortField === "symbol" && "text-primary", sortField === "symbol" && sortDirection === "asc" && "rotate-180")} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                              <path strokeLinecap="round" strokeLinejoin="round" d="M19 9l-7 7-7-7" />
                            </svg>
                          </div>
                        </th>
                        
                        <th className="px-5 py-3.5">SECTOR</th>

                        {/* Fixed column order, as specified:
                            SECTOR -> BO/BD TIME -> FORMATION TIME -> % RANGE -> ACTIONS.
                            The body cells below follow this exact sequence. */}
                        <th
                          className="px-5 py-3.5 cursor-pointer hover:text-foreground transition-colors"
                          onClick={() => handleSort("breakoutTime")}
                        >
                          <div className="flex items-center gap-1">
                            {timeColumnLabel}
                            <svg className={cn("w-3 h-3 text-muted-foreground/60 transition-transform", sortField === "breakoutTime" && "text-primary", sortField === "breakoutTime" && sortDirection === "asc" && "rotate-180")} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                              <path strokeLinecap="round" strokeLinejoin="round" d="M19 9l-7 7-7-7" />
                            </svg>
                          </div>
                        </th>

                        <th
                          className="px-5 py-3.5 cursor-pointer hover:text-foreground transition-colors"
                          onClick={() => handleSort("formationTime")}
                        >
                          <div className="flex items-center gap-1">
                            FORMATION TIME
                            <svg className={cn("w-3 h-3 text-muted-foreground/60 transition-transform", sortField === "formationTime" && "text-primary", sortField === "formationTime" && sortDirection === "asc" && "rotate-180")} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                              <path strokeLinecap="round" strokeLinejoin="round" d="M19 9l-7 7-7-7" />
                            </svg>
                          </div>
                        </th>

                        <th
                          className="px-5 py-3.5 cursor-pointer hover:text-foreground transition-colors"
                          onClick={() => handleSort("range")}
                        >
                          <div className="flex items-center gap-1">
                            % RANGE (%)
                            <svg className={cn("w-3 h-3 text-muted-foreground/60 transition-transform", sortField === "range" && "text-primary", sortField === "range" && sortDirection === "asc" && "rotate-180")} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                              <path strokeLinecap="round" strokeLinejoin="round" d="M19 9l-7 7-7-7" />
                            </svg>
                          </div>
                        </th>

                        <th className="px-5 py-3.5 text-right w-24">ACTIONS</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border/60 text-xs font-bold text-foreground">
                      {effectiveLoading ? (
                        <tr>
                          <td colSpan="7" className="text-center py-12 text-muted-foreground font-semibold">
                            <div className="flex items-center justify-center gap-2">
                              <svg className="animate-spin h-5 w-5 text-primary" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                                <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle>
                                <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
                              </svg>
                              <span>Loading live scanner data...</span>
                            </div>
                          </td>
                        </tr>
                      ) : blockingError ? (
                        <tr>
                          <td colSpan="7" className="py-12 text-center">
                            <div className="flex flex-col items-center gap-2">
                              <span className="text-sm font-bold text-foreground">
                                Can&apos;t reach the scanner right now
                              </span>
                              <span className="text-xs font-semibold text-muted-foreground">
                                Retrying automatically&hellip;
                              </span>
                              <button
                                type="button"
                                onClick={handleRefresh}
                                className="mt-1 rounded-lg border border-border bg-secondary/50 px-3 py-1.5 text-[11px] font-bold text-foreground hover:bg-secondary cursor-pointer transition-colors"
                              >
                                Retry now
                              </button>
                            </div>
                          </td>
                        </tr>
                      ) : filteredStocks.length === 0 ? (
                        <tr>
                          <td colSpan="7" className="text-center py-12 text-muted-foreground font-semibold">
                            No stock matches current filters.
                          </td>
                        </tr>
                      ) : (
                        filteredStocks.map((stock, idx) => {
                          const isBroken = stock.status === "BREAKOUT" || stock.status === "BREAKDOWN" || !!stock.breakoutTime;
                          const isBreakdown = stock.status === "BREAKDOWN";
                          const isBreakout = stock.status === "BREAKOUT";
                          return (
                            // Key without the row index: with idx in it every
                            // row remounted on each sort / live frame, which
                            // re-fetched all the logos and flickered the table.
                            // symbol+level is unique (one row per CZ number).
                            <tr key={`${stock.symbol}-${stock.level}`} className={cn(
                              "transition-colors",
                              isBreakout ? "bg-emerald-500/5 hover:bg-emerald-500/10" :
                              isBreakdown ? "bg-rose-500/5 hover:bg-rose-500/10" :
                              "hover:bg-secondary/25"
                            )}>
                              {/* Row index */}
                              <td className="px-5 py-4.5 text-muted-foreground font-mono">{idx + 1}</td>
                              
                              {/* Stock logo, symbol and name */}
                              <td className="px-5 py-4.5">
                                <div className="flex items-center gap-3">
                                  <StockLogo symbol={stock.symbol} size="lg" />
                                  <span className="text-sm font-extrabold uppercase tracking-tight text-foreground">
                                    {stock.symbol}
                                  </span>
                                </div>
                              </td>

                              {/* Sector badge */}
                              <td className="px-5 py-4.5">
                                <span className={cn(
                                  "px-2.5 py-0.5 rounded text-[9px] font-black uppercase tracking-wider",
                                  getSectorPillStyles(stock.sector)
                                )}>
                                  {stock.sector}
                                </span>
                              </td>

                              {/* Breakout / Breakdown time -- the column the
                                  trader acts on, so it is set a step above the
                                  rest of the row: a direction chip (same shape
                                  as the Signal filter chips above), then the
                                  digits large, black and tabular so they align
                                  down the column, with the meridiem dropped to
                                  a small muted suffix. Never falls back to
                                  formationTime: that would read as a break
                                  that never happened. */}
                              <td className="px-5 py-4.5">
                                {isBroken && stock.breakoutTime ? (
                                  (() => {
                                    const [clock, meridiem] = splitMeridiem(stock.breakoutTime);
                                    return (
                                      <div className={cn(
                                        "flex items-center gap-2 whitespace-nowrap",
                                        isBreakdown ? "text-rose-600 dark:text-rose-400" : "text-emerald-600 dark:text-emerald-400"
                                      )}>
                                        <span
                                          className={cn(
                                            "flex h-5 w-5 shrink-0 items-center justify-center rounded-md",
                                            isBreakdown
                                              ? "bg-rose-500/15 text-rose-600 dark:text-rose-400"
                                              : "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400"
                                          )}
                                          aria-hidden="true"
                                        >
                                          <svg className="w-3 h-3" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="3">
                                            {isBreakdown ? (
                                              <path strokeLinecap="round" strokeLinejoin="round" d="M12 5v14m0 0l-6-6m6 6l6-6" />
                                            ) : (
                                              <path strokeLinecap="round" strokeLinejoin="round" d="M12 19V5m0 0l-6 6m6-6l6 6" />
                                            )}
                                          </svg>
                                        </span>
                                        <span className="flex items-baseline gap-1 font-mono">
                                          <span className="text-[15px] font-black tabular-nums tracking-tight leading-none">
                                            {clock}
                                          </span>
                                          {meridiem && (
                                            <span className="text-[10px] font-bold uppercase leading-none opacity-70">
                                              {meridiem}
                                            </span>
                                          )}
                                        </span>
                                      </div>
                                    );
                                  })()
                                ) : (
                                  <span className="font-mono text-xs font-semibold text-muted-foreground/40">--</span>
                                )}
                              </td>

                              {/* Formation Time with clock icon */}
                              <td className="px-5 py-4.5 text-muted-foreground font-semibold">
                                <div className="flex items-center gap-1.5 font-mono text-xs whitespace-nowrap">
                                  <svg className="w-3.5 h-3.5 shrink-0 text-muted-foreground/60" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                                    <circle cx="12" cy="12" r="10" />
                                    <polyline points="12 6 12 12 16 14" />
                                  </svg>
                                  {stock.formationTime || "--"}
                                </div>
                              </td>

                              {/* % Range percent and dynamic progress bar */}
                              <td className="px-5 py-4.5">
                                <div className="flex flex-col w-20">
                                  <span className={cn(
                                    "text-xs font-extrabold font-mono tabular-nums",
                                    isBreakdown ? "text-rose-600" : "text-emerald-600"
                                  )}>
                                    {stock.range.toFixed(2)}%
                                  </span>
                                  {/* Bar is the zone's width against RANGE_BAR_FULL_PCT,
                                      a fixed scale so the same zone looks the same on
                                      every refresh and between filters. */}
                                  <div className="w-full bg-secondary rounded-full h-1.5 mt-1 border border-border/30 overflow-hidden shadow-2xs">
                                    <div
                                      className={cn(
                                        "h-full rounded-full transition-all duration-500",
                                        isBreakdown ? "bg-rose-500" : "bg-emerald-500"
                                      )}
                                      style={{
                                        width: `${Math.max(0, Math.min(100, (stock.range / RANGE_BAR_FULL_PCT) * 100))}%`,
                                      }}
                                    />
                                  </div>
                                </div>
                              </td>

                              {/* Action Buttons: (Chart visual modal & Actions list) */}
                              <td className="px-5 py-4.5 text-right">
                                <div className="flex items-center justify-end gap-1.5">
                                  {/* View Chart button (opens the stock chart) */}
                                  <button
                                    onClick={() => window.open(`/stock/${stock.symbol}`, "_blank")}
                                    className="p-1.5 rounded-lg border border-border/80 bg-card text-blue-500 transition-all shadow-3xs cursor-pointer hover:scale-110 active:scale-95"
                                    title="Open Stock Chart"
                                  >
                                    {/* Line graph with magnifier overlay */}
                                    <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                                      <path strokeLinecap="round" strokeLinejoin="round" d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 002 2h2a2 2 0 002-2z" />
                                    </svg>
                                  </button>

                                  {/* Actions Menu */}
                                  <button className="p-1.5 rounded-lg border border-transparent hover:border-border hover:bg-secondary text-muted-foreground hover:text-foreground cursor-pointer transition-colors">
                                    <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                                      <circle cx="12" cy="5" r="1.5" />
                                      <circle cx="12" cy="12" r="1.5" />
                                      <circle cx="12" cy="19" r="1.5" />
                                    </svg>
                                  </button>
                                </div>
                              </td>
                            </tr>
                          );
                        })
                      )}
                    </tbody>
                  </table>
                </div>

                {/* Table Footer matching mockup bottom row */}
                <div className="p-4 border-t border-border/70 bg-secondary/15 flex items-center justify-between text-[10px] font-bold text-muted-foreground">
                  <div className="flex items-center gap-1.5">
                    {/* Circle info icon */}
                    <svg className="w-3.5 h-3.5 text-muted-foreground/70" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                      <circle cx="12" cy="12" r="10" />
                      <line x1="12" y1="16" x2="12" y2="12" />
                      <line x1="12" y1="8" x2="12.01" y2="8" />
                    </svg>
                    <span>All times are in IST</span>
                  </div>

                  <div className="flex items-center gap-2">
                    <button
                      onClick={handleRefresh}
                      className="hover:text-foreground cursor-pointer flex items-center gap-1 focus:outline-none transition-colors"
                      title="Reload scanner metrics"
                    >
                      <svg className={cn("w-3.5 h-3.5", isRefreshing && "animate-spin text-primary")} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M4 4v5h.582m15.356 2A8.001 8.001 0 1121.21 7.89M21 8h-5V3" />
                      </svg>
                      <span>Last updated: {lastUpdated || "--"}</span>
                    </button>
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>
      </main>


    </div>
  );
}
