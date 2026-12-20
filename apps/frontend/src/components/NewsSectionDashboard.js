"use client";

/**
 * Market Intelligence Center — the News tab on /oianalytics.
 *
 * Every row here comes from our own backend:
 *   GET  /api/calendar/economic?from&to   BLS / Fed / RBI release schedules
 *   GET  /api/calendar/stocks?from&to     NSE board meetings + corporate actions
 *   GET  /api/calendar/holidays           NSE holiday-master
 *   GET  /api/news                        Indian financial RSS feeds
 *
 * There is no fallback sample data on purpose: an empty table is honest,
 * stale invented rows are not.
 */

import React, { useState, useEffect, useCallback, useMemo } from "react";
import { apiGet, apiPost } from "@/lib/api";

const SENTIMENT_MAP = { positive: "Bullish", negative: "Bearish", neutral: "Neutral" };
const PAGE_SIZE = 12;

const NEWS_VIEW_KEY = "tp.news.view";

const SUB_TABS = ["Economic Calendar", "Stock Results Calendar", "Holiday Calendar"];

/* ───────────────────────── helpers ───────────────────────── */

function relativeTime(iso) {
  if (!iso) return "";
  const diff = Date.now() - new Date(iso).getTime();
  const m = Math.floor(diff / 60000);
  if (m < 1) return "just now";
  if (m < 60) return `${m} min ago`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h ago`;
  return `${Math.floor(h / 24)}d ago`;
}

const toISO = (d) => {
  const z = new Date(d.getTime() - d.getTimezoneOffset() * 60000);
  return z.toISOString().slice(0, 10);
};

const addDays = (d, n) => new Date(d.getTime() + n * 86400000);

/** "2026-12-22" -> "22 Dec" for the compact range label. */
function shortDate(iso) {
  if (!iso) return "";
  const d = new Date(`${iso}T00:00:00`);
  if (Number.isNaN(d.getTime())) return iso;
  return `${d.getDate()} ${d.toLocaleString("en-GB", { month: "short" })}`;
}

function formatPrice(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return null;
  return Number(value).toLocaleString("en-IN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

/* Event chip colours, keyed by the backend's `event` value. */
const EVENT_STYLE = {
  "Stock Results": "bg-teal-500/10 text-teal-700 dark:text-teal-300 border-teal-500/25",
  Dividend: "bg-violet-500/10 text-violet-700 dark:text-violet-300 border-violet-500/25",
  Split: "bg-amber-500/10 text-amber-700 dark:text-amber-300 border-amber-500/25",
  Bonus: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border-emerald-500/25",
  Rights: "bg-sky-500/10 text-sky-700 dark:text-sky-300 border-sky-500/25",
  Buyback: "bg-rose-500/10 text-rose-700 dark:text-rose-300 border-rose-500/25",
  Merger: "bg-indigo-500/10 text-indigo-700 dark:text-indigo-300 border-indigo-500/25",
  "Board Meeting": "bg-slate-500/10 text-slate-700 dark:text-slate-300 border-slate-500/25",
  Holiday: "bg-orange-500/10 text-orange-700 dark:text-orange-300 border-orange-500/25",
};
const eventStyle = (e) =>
  EVENT_STYLE[e] || "bg-primary/10 text-primary border-primary/25";

const IMPACT_STYLE = {
  High: "bg-red-500/10 text-red-700 dark:text-red-300 border-red-500/25",
  Medium: "bg-amber-500/10 text-amber-700 dark:text-amber-300 border-amber-500/25",
  Low: "bg-slate-500/10 text-slate-600 dark:text-slate-300 border-slate-500/25",
};

const SENTIMENT_STYLE = {
  Bullish: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border-emerald-500/25",
  Bearish: "bg-red-500/10 text-red-700 dark:text-red-300 border-red-500/25",
  Neutral: "bg-slate-500/10 text-slate-600 dark:text-slate-300 border-slate-500/25",
};

/* ───────────────────────── small UI pieces ───────────────────────── */

function Chip({ className = "", children }) {
  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-[11px] font-bold whitespace-nowrap ${className}`}
    >
      {children}
    </span>
  );
}

function SkeletonRows({ cols, rows = 6 }) {
  return Array.from({ length: rows }).map((_, r) => (
    <tr key={r} className="border-b border-border/40">
      {Array.from({ length: cols }).map((__, c) => (
        <td key={c} className="px-4 py-4">
          <div className="h-3 rounded bg-muted-foreground/15 animate-pulse" style={{ width: `${45 + ((r + c) % 4) * 14}%` }} />
        </td>
      ))}
    </tr>
  ));
}

function EmptyState({ colSpan, title, hint, onRetry }) {
  return (
    <tr>
      <td colSpan={colSpan} className="px-4 py-14 text-center">
        <div className="mx-auto flex max-w-sm flex-col items-center gap-2">
          <svg className="h-8 w-8 text-muted-foreground/40" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.5">
            <path strokeLinecap="round" strokeLinejoin="round" d="M8 7V3m8 4V3m-9 8h10M5 21h14a2 2 0 002-2V7a2 2 0 00-2-2H5a2 2 0 00-2 2v12a2 2 0 002 2z" />
          </svg>
          <p className="text-sm font-bold text-foreground">{title}</p>
          {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
          {onRetry && (
            <button
              onClick={onRetry}
              className="mt-2 rounded-lg border border-border bg-card px-3 py-1.5 text-xs font-bold text-foreground hover:bg-secondary transition-colors cursor-pointer"
            >
              Try again
            </button>
          )}
        </div>
      </td>
    </tr>
  );
}

function Pagination({ page, totalPages, total, onPage }) {
  if (totalPages <= 1) return null;
  return (
    <div className="flex items-center justify-between gap-3 border-t border-border/60 px-1 pt-4">
      <p className="text-xs font-medium text-muted-foreground">
        Page <span className="font-bold text-foreground">{page}</span> of {totalPages}
        <span className="hidden sm:inline"> · {total} entries</span>
      </p>
      <div className="flex gap-2">
        <button
          onClick={() => onPage(Math.max(1, page - 1))}
          disabled={page === 1}
          className="rounded-lg border border-border bg-card px-3 py-1.5 text-xs font-bold text-foreground hover:bg-secondary disabled:opacity-40 disabled:cursor-not-allowed transition-colors cursor-pointer"
        >
          Previous
        </button>
        <button
          onClick={() => onPage(Math.min(totalPages, page + 1))}
          disabled={page === totalPages}
          className="rounded-lg border border-border bg-card px-3 py-1.5 text-xs font-bold text-foreground hover:bg-secondary disabled:opacity-40 disabled:cursor-not-allowed transition-colors cursor-pointer"
        >
          Next
        </button>
      </div>
    </div>
  );
}

/* ───────────────────────── main component ───────────────────────── */

export function NewsSectionDashboard() {
  const [activeTab, setActiveTab] = useState("calendar"); // 'calendar' | 'news'
  const [calendarSubTab, setCalendarSubTab] = useState("Stock Results Calendar");
  const [activeNewsStory, setActiveNewsStory] = useState(null);
  // 'list' = full-width rows (default), 'grid' = the older card layout.
  // Remembered per browser so the reader keeps the shape they prefer.
  const [newsView, setNewsView] = useState("list");

  useEffect(() => {
    try {
      const saved = window.localStorage.getItem(NEWS_VIEW_KEY);
      if (saved === "list" || saved === "grid") setNewsView(saved);
    } catch {
      /* private mode / storage disabled — the default is fine */
    }
  }, []);

  const chooseNewsView = (view) => {
    setNewsView(view);
    try {
      window.localStorage.setItem(NEWS_VIEW_KEY, view);
    } catch {
      /* ignore — the choice just will not persist */
    }
  };
  const [calendarPage, setCalendarPage] = useState(1);
  const [newsPage, setNewsPage] = useState(1);

  // Date range — defaults to today .. +45d, same spirit as Sensibull's picker.
  const [fromDate, setFromDate] = useState(() => toISO(new Date()));
  const [toDate, setToDate] = useState(() => toISO(addDays(new Date(), 45)));

  // Server data. Empty means empty — there is no sample fallback.
  const [economicCalendar, setEconomicCalendar] = useState([]);
  const [stockCalendar, setStockCalendar] = useState([]);
  const [holidays, setHolidays] = useState([]);
  const [newsData, setNewsData] = useState([]);

  const [calLoading, setCalLoading] = useState(true);
  const [calError, setCalError] = useState(null);
  const [newsLoading, setNewsLoading] = useState(true);
  const [newsError, setNewsError] = useState(null);
  const [newsGrounded, setNewsGrounded] = useState(false);
  const [newsRefreshing, setNewsRefreshing] = useState(false);
  const [calRefreshing, setCalRefreshing] = useState(false);
  const [updatedAt, setUpdatedAt] = useState(null);

  // Filters
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedSector, setSelectedSector] = useState("All");
  const [selectedEventType, setSelectedEventType] = useState("All");
  const [selectedImpact, setSelectedImpact] = useState("All");
  const [selectedSentiment, setSelectedSentiment] = useState("All");
  const [liquidOnly, setLiquidOnly] = useState(false);

  /* ---------- fetching ---------- */

  const applyNews = useCallback((d) => {
    const items = Array.isArray(d) ? d : d?.items ?? [];
    setNewsData(
      items.map((s) => ({
        ...s,
        title: s.headline ?? s.title ?? "",
        summary: s.summary ?? "",
        source: s.source ?? "",
        sentiment: SENTIMENT_MAP[s.sentiment] ?? s.sentiment ?? "Neutral",
        time: s.time ?? relativeTime(s.published_at),
      }))
    );
    setNewsGrounded(!!d?.grounded);
    if (d?.updated_at) setUpdatedAt(d.updated_at);
  }, []);

  const fetchNews = useCallback(
    async (force = false) => {
      // Yield first: when this is called from an effect body, setting state
      // synchronously there would cascade an extra render.
      await Promise.resolve();
      setNewsError(null);
      try {
        applyNews(await (force ? apiPost("/api/news/refresh") : apiGet("/api/news")));
      } catch (e) {
        setNewsError(e?.message || "Could not load the news feed.");
      } finally {
        setNewsLoading(false);
      }
    },
    [applyNews]
  );

  const fetchCalendars = useCallback(
    async (force = false) => {
      // See fetchNews — yield before the first setState so an effect-body
      // call does not trigger a cascading render.
      await Promise.resolve();
      setCalLoading(true);
      setCalError(null);
      const qs = `?from=${fromDate}&to=${toDate}`;
      try {
        if (force) await apiPost("/api/calendar/refresh").catch(() => {});
        const [econ, stocks, hols] = await Promise.allSettled([
          apiGet(`/api/calendar/economic${qs}`),
          apiGet(`/api/calendar/stocks${qs}`),
          apiGet(`/api/calendar/holidays`),
        ]);
        const arr = (r) => (r.status === "fulfilled" && Array.isArray(r.value) ? r.value : []);
        setEconomicCalendar(arr(econ));
        setStockCalendar(arr(stocks).map((s2) => ({ ...s2, stockName: s2.stock_name ?? s2.stockName })));
        setHolidays(arr(hols));
        if ([econ, stocks, hols].every((r) => r.status === "rejected")) {
          setCalError("Could not reach the calendar service.");
        }
        setUpdatedAt(new Date().toISOString());
      } finally {
        setCalLoading(false);
      }
    },
    [fromDate, toDate]
  );

  useEffect(() => {
    fetchCalendars();
  }, [fetchCalendars]);

  useEffect(() => {
    fetchNews();
    const id = setInterval(() => fetchNews(), 30 * 60 * 1000); // matches backend TTL
    return () => clearInterval(id);
  }, [fetchNews]);

  /* ---------- derived ---------- */

  const activeRows = useMemo(() => {
    if (calendarSubTab === "Economic Calendar") return economicCalendar;
    if (calendarSubTab === "Stock Results Calendar") return stockCalendar;
    return holidays;
  }, [calendarSubTab, economicCalendar, stockCalendar, holidays]);

  // Filter options are built from the data actually on screen, so they can
  // never offer a sector or event type that has no rows behind it.
  const sectors = useMemo(() => {
    const set = new Set();
    [...economicCalendar, ...stockCalendar, ...newsData].forEach((r) => r.sector && set.add(r.sector));
    return ["All", ...Array.from(set).sort()];
  }, [economicCalendar, stockCalendar, newsData]);

  const eventTypes = useMemo(() => {
    const set = new Set();
    activeRows.forEach((r) => r.event && set.add(r.event));
    return ["All", ...Array.from(set).sort()];
  }, [activeRows]);

  const filteredCalendarItems = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return activeRows.filter((item) => {
      const haystack = [
        item.stockName, item.symbol, item.event, item.details,
        item.name, item.exchange, item.country, item.source,
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      if (q && !haystack.includes(q)) return false;
      if (selectedSector !== "All" && item.sector !== selectedSector) return false;
      if (selectedEventType !== "All" && item.event !== selectedEventType) return false;
      if (selectedImpact !== "All" && item.impact !== selectedImpact) return false;
      if (liquidOnly && item.liquid !== true) return false;
      return true;
    });
  }, [activeRows, searchQuery, selectedSector, selectedEventType, selectedImpact, liquidOnly]);

  const filteredNewsItems = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return newsData.filter((story) => {
      const haystack = `${story.title} ${story.summary} ${story.source}`.toLowerCase();
      if (q && !haystack.includes(q)) return false;
      if (selectedSector !== "All" && story.sector !== selectedSector) return false;
      if (selectedSentiment !== "All" && story.sentiment !== selectedSentiment) return false;
      return true;
    });
  }, [newsData, searchQuery, selectedSector, selectedSentiment]);

  const totalCalendarPages = Math.max(1, Math.ceil(filteredCalendarItems.length / PAGE_SIZE));
  const totalNewsPages = Math.max(1, Math.ceil(filteredNewsItems.length / PAGE_SIZE));
  const pagedCalendar = filteredCalendarItems.slice((calendarPage - 1) * PAGE_SIZE, calendarPage * PAGE_SIZE);
  const pagedNews = filteredNewsItems.slice((newsPage - 1) * PAGE_SIZE, newsPage * PAGE_SIZE);

  /* Group consecutive rows that share a date, so the date cell spans them
     the way Sensibull's calendar does. */
  const dateSpans = useMemo(() => {
    const spans = {};
    let i = 0;
    while (i < pagedCalendar.length) {
      const key = pagedCalendar[i].date_iso ?? pagedCalendar[i].date;
      let n = 1;
      while (i + n < pagedCalendar.length && (pagedCalendar[i + n].date_iso ?? pagedCalendar[i + n].date) === key) n += 1;
      spans[i] = n;
      i += n;
    }
    return spans;
  }, [pagedCalendar]);

  /* ---------- handlers ---------- */

  const resetFilters = () => {
    setSearchQuery("");
    setSelectedSector("All");
    setSelectedEventType("All");
    setSelectedImpact("All");
    setSelectedSentiment("All");
    setLiquidOnly(false);
    setCalendarPage(1);
    setNewsPage(1);
  };

  const handleTabChange = (tab) => {
    setActiveTab(tab);
    resetFilters();
  };

  const handleSubTab = (subTab) => {
    setCalendarSubTab(subTab);
    resetFilters();
  };

  const setRangePreset = (days) => {
    const today = new Date();
    setFromDate(toISO(today));
    setToDate(toISO(addDays(today, days)));
    setCalendarPage(1);
  };

  const isEconomic = calendarSubTab === "Economic Calendar";
  const isStocks = calendarSubTab === "Stock Results Calendar";
  const isHolidays = calendarSubTab === "Holiday Calendar";
  const colCount = isEconomic ? 6 : isStocks ? 5 : 4;

  /* ───────────────────────── render ───────────────────────── */

  return (
    <div className="w-full bg-card rounded-2xl border border-border p-4 xl:p-6 shadow-sm space-y-6">
      {/* Header */}
      <div className="flex flex-col md:flex-row md:items-end justify-between gap-6 pb-2 border-b border-border/60">
        <div>
          <span className="inline-flex items-center gap-2 rounded-full border border-primary/10 bg-primary/5 px-3 py-1 text-xs font-semibold uppercase tracking-wider text-primary shadow-sm">
            <span className="h-1.5 w-1.5 rounded-full bg-primary animate-pulse" />
            Live Intel Hub
          </span>
          <h2 className="mt-3 text-balance text-2xl font-black tracking-tight text-foreground sm:text-3xl">
            Market Intelligence Center
          </h2>
          <p className="mt-2 max-w-xl text-xs font-medium text-muted-foreground">
            Corporate events straight from NSE, global macro release schedules, and a live Indian
            market news feed.
            {updatedAt && (
              <span className="ml-1 text-muted-foreground/80">Updated {relativeTime(updatedAt)}.</span>
            )}
          </p>
        </div>

        <div className="flex self-start rounded-xl border border-border bg-secondary p-1 md:self-end">
          <button
            onClick={() => handleTabChange("calendar")}
            className={`flex cursor-pointer items-center gap-2 rounded-lg px-4 py-2 text-sm font-bold transition-all ${
              activeTab === "calendar"
                ? "border border-border/50 bg-card font-black text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            <svg className="h-4 w-4 text-primary" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
              <path strokeLinecap="round" strokeLinejoin="round" d="M8 7V3m8 4V3m-9 8h10M5 21h14a2 2 0 002-2V7a2 2 0 00-2-2H5a2 2 0 00-2 2v12a2 2 0 002 2z" />
            </svg>
            Calendar
          </button>
          <button
            onClick={() => handleTabChange("news")}
            className={`flex cursor-pointer items-center gap-2 rounded-lg px-4 py-2 text-sm font-bold transition-all ${
              activeTab === "news"
                ? "border border-border/50 bg-card font-black text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            <svg className="h-4 w-4 text-primary" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
              <path strokeLinecap="round" strokeLinejoin="round" d="M19 20H5a2 2 0 01-2-2V6a2 2 0 012-2h10a2 2 0 012 2v1m2 4a2 2 0 012 2v8a2 2 0 01-2 2h-3m3-11L19 9m-5 0h4" />
            </svg>
            Live News
            <span className="relative flex h-2 w-2">
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-red-400 opacity-75" />
              <span className="relative inline-flex h-2 w-2 rounded-full bg-red-500" />
            </span>
          </button>
        </div>
      </div>

      {/* Controls */}
      <div className="space-y-4">
        <div className="flex flex-col gap-4 xl:flex-row xl:items-center xl:justify-between">
          {activeTab === "calendar" ? (
            <div className="flex flex-wrap gap-2">
              {SUB_TABS.map((subTab) => (
                <button
                  key={subTab}
                  onClick={() => handleSubTab(subTab)}
                  className={`cursor-pointer rounded-lg border px-4 py-2 text-xs font-extrabold transition-all ${
                    calendarSubTab === subTab
                      ? "border-primary bg-primary text-primary-foreground shadow-sm"
                      : "border-border bg-card text-muted-foreground hover:bg-secondary/40 hover:text-foreground"
                  }`}
                >
                  {subTab}
                </button>
              ))}
            </div>
          ) : (
            <div className="flex flex-wrap items-center gap-3">
              <span className="h-2 w-2 animate-pulse rounded-full bg-emerald-500" />
              <span className="text-xs font-extrabold uppercase tracking-widest text-muted-foreground">
                Realtime Feed
              </span>
              {newsGrounded && (
                <Chip className="bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/20">
                  Live sources
                </Chip>
              )}
              <div className="flex rounded-lg border border-border bg-secondary p-0.5" role="group" aria-label="News layout">
                {[
                  ["list", "List", "M4 6h16M4 12h16M4 18h16"],
                  ["grid", "Cards", "M4 5h6v6H4V5zm10 0h6v6h-6V5zM4 13h6v6H4v-6zm10 0h6v6h-6v-6z"],
                ].map(([view, label, path]) => (
                  <button
                    key={view}
                    onClick={() => chooseNewsView(view)}
                    aria-pressed={newsView === view}
                    title={`${label} view`}
                    className={`flex cursor-pointer items-center gap-1 rounded-md px-2 py-1 text-[10px] font-bold transition-colors ${
                      newsView === view
                        ? "bg-card text-foreground shadow-sm"
                        : "text-muted-foreground hover:text-foreground"
                    }`}
                  >
                    <svg className="h-3 w-3" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                      <path strokeLinecap="round" strokeLinejoin="round" d={path} />
                    </svg>
                    {label}
                  </button>
                ))}
              </div>
              <button
                onClick={() => {
                  setNewsRefreshing(true);
                  fetchNews(true).finally(() => setNewsRefreshing(false));
                }}
                disabled={newsRefreshing}
                className="flex cursor-pointer items-center gap-1 rounded-lg border border-border bg-card px-2 py-1 text-[10px] font-bold text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground disabled:opacity-50"
              >
                <svg className={`h-3 w-3 ${newsRefreshing ? "animate-spin" : ""}`} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                  <path strokeLinecap="round" strokeLinejoin="round" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
                </svg>
                {newsRefreshing ? "Refreshing…" : "Refresh"}
              </button>
            </div>
          )}

          {/* Search */}
          <div className="relative w-full sm:w-72">
            <span className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3 text-muted-foreground">
              <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                <path strokeLinecap="round" strokeLinejoin="round" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
              </svg>
            </span>
            <input
              type="text"
              placeholder={activeTab === "calendar" ? "Search company / event…" : "Search news stories…"}
              value={searchQuery}
              onChange={(e) => {
                setSearchQuery(e.target.value);
                setCalendarPage(1);
                setNewsPage(1);
              }}
              className="w-full rounded-xl border border-border bg-card py-2 pl-9 pr-4 text-sm text-foreground placeholder-muted-foreground transition-colors focus:border-primary/80 focus:outline-none"
            />
          </div>
        </div>

        {/* Filter row */}
        <div className="flex flex-wrap items-center gap-3 border-b border-border/60 pb-5">
          {activeTab === "calendar" && !isHolidays && (
            <div className="flex flex-wrap items-center gap-2 rounded-xl border border-border bg-card px-3 py-1.5">
              <svg className="h-4 w-4 text-primary" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                <path strokeLinecap="round" strokeLinejoin="round" d="M8 7V3m8 4V3m-9 8h10M5 21h14a2 2 0 002-2V7a2 2 0 00-2-2H5a2 2 0 00-2 2v12a2 2 0 002 2z" />
              </svg>
              <input
                type="date"
                value={fromDate}
                max={toDate}
                onChange={(e) => {
                  setFromDate(e.target.value);
                  setCalendarPage(1);
                }}
                className="cursor-pointer bg-transparent text-xs font-bold text-foreground focus:outline-none"
                aria-label="From date"
              />
              <span className="text-xs font-bold text-muted-foreground">to</span>
              <input
                type="date"
                value={toDate}
                min={fromDate}
                onChange={(e) => {
                  setToDate(e.target.value);
                  setCalendarPage(1);
                }}
                className="cursor-pointer bg-transparent text-xs font-bold text-foreground focus:outline-none"
                aria-label="To date"
              />
              <span className="hidden text-[10px] font-semibold text-muted-foreground sm:inline">
                ({shortDate(fromDate)} – {shortDate(toDate)})
              </span>
              <span className="mx-1 h-4 w-px bg-border" />
              {[
                ["7D", 7],
                ["1M", 30],
                ["3M", 90],
              ].map(([label, days]) => (
                <button
                  key={label}
                  onClick={() => setRangePreset(days)}
                  className="cursor-pointer rounded-md px-1.5 py-0.5 text-[10px] font-extrabold text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground"
                >
                  {label}
                </button>
              ))}
            </div>
          )}

          {sectors.length > 1 && (
            <SelectFilter
              value={selectedSector}
              onChange={(v) => {
                setSelectedSector(v);
                setCalendarPage(1);
                setNewsPage(1);
              }}
              allLabel="Sectors: All"
              options={sectors.slice(1)}
            />
          )}

          {activeTab === "calendar" && eventTypes.length > 1 && (
            <SelectFilter
              value={selectedEventType}
              onChange={(v) => {
                setSelectedEventType(v);
                setCalendarPage(1);
              }}
              allLabel="Events: All"
              options={eventTypes.slice(1)}
            />
          )}

          {activeTab === "calendar" && isEconomic && (
            <SelectFilter
              value={selectedImpact}
              onChange={(v) => {
                setSelectedImpact(v);
                setCalendarPage(1);
              }}
              allLabel="Impact: All"
              options={["High", "Medium", "Low"]}
            />
          )}

          {activeTab === "news" && (
            <SelectFilter
              value={selectedSentiment}
              onChange={(v) => {
                setSelectedSentiment(v);
                setNewsPage(1);
              }}
              allLabel="Sentiment: All"
              options={["Bullish", "Bearish", "Neutral"]}
            />
          )}

          {activeTab === "calendar" && isStocks && (
            <label className="flex cursor-pointer select-none items-center gap-2">
              <button
                type="button"
                role="switch"
                aria-checked={liquidOnly}
                onClick={() => {
                  setLiquidOnly((v) => !v);
                  setCalendarPage(1);
                }}
                className={`relative h-5 w-9 cursor-pointer rounded-full transition-colors ${
                  liquidOnly ? "bg-primary" : "bg-muted-foreground/25"
                }`}
              >
                <span
                  className={`absolute left-0.5 top-0.5 h-4 w-4 rounded-full bg-white shadow transition-transform ${
                    liquidOnly ? "translate-x-4" : "translate-x-0"
                  }`}
                />
              </button>
              <span className="text-xs font-bold text-muted-foreground">F&amp;O Only</span>
            </label>
          )}

          {activeTab === "calendar" && (
            <button
              onClick={() => {
                setCalRefreshing(true);
                fetchCalendars(true).finally(() => setCalRefreshing(false));
              }}
              disabled={calRefreshing}
              className="ml-auto flex cursor-pointer items-center gap-1.5 rounded-lg border border-border bg-card px-3 py-1.5 text-[11px] font-bold text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground disabled:opacity-50"
            >
              <svg className={`h-3 w-3 ${calRefreshing ? "animate-spin" : ""}`} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                <path strokeLinecap="round" strokeLinejoin="round" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
              </svg>
              {calRefreshing ? "Refreshing…" : "Refresh"}
            </button>
          )}
        </div>
      </div>

      {/* Calendar table */}
      {activeTab === "calendar" ? (
        <div className="space-y-4">
          <div className="overflow-x-auto rounded-xl border border-border">
            <table className="w-full min-w-[720px] border-collapse text-left">
              <thead>
                <tr className="bg-secondary/50">
                  <Th className="w-40">Date</Th>
                  {isEconomic && <Th className="w-20">Time</Th>}
                  <Th>{isEconomic ? "Event" : isStocks ? "Stock Name" : "Holiday"}</Th>
                  {isEconomic && <Th className="w-24">Impact</Th>}
                  {isStocks && <Th className="w-36">Event</Th>}
                  {isStocks && <Th className="w-36 text-right">Price (Chg%)</Th>}
                  {isHolidays && <Th className="w-28">Exchange</Th>}
                  <Th>{isEconomic ? "Details" : isStocks ? "Details" : "Segment"}</Th>
                </tr>
              </thead>
              <tbody>
                {calLoading ? (
                  <SkeletonRows cols={colCount} />
                ) : calError ? (
                  <EmptyState
                    colSpan={colCount}
                    title="Calendar service unreachable"
                    hint={calError}
                    onRetry={() => fetchCalendars(true)}
                  />
                ) : pagedCalendar.length === 0 ? (
                  <EmptyState
                    colSpan={colCount}
                    title="No events in this range"
                    hint={
                      isHolidays
                        ? "NSE has not published holidays for this period yet."
                        : `Nothing scheduled between ${shortDate(fromDate)} and ${shortDate(toDate)} for the filters you picked.`
                    }
                    onRetry={() => fetchCalendars(true)}
                  />
                ) : (
                  pagedCalendar.map((item, idx) => {
                    const span = dateSpans[idx];
                    const price = formatPrice(item.price);
                    const chg = item.change_pct;
                    return (
                      <tr
                        key={item.id ?? `${item.date_iso}-${idx}`}
                        className="border-t border-border/50 transition-colors hover:bg-secondary/30"
                      >
                        {span !== undefined && (
                          <td
                            rowSpan={span}
                            className="whitespace-nowrap border-r border-border/40 px-4 py-4 align-middle text-sm font-semibold text-foreground"
                          >
                            {item.date}
                          </td>
                        )}

                        {isEconomic && (
                          <td className="px-4 py-4 text-xs font-bold text-muted-foreground">
                            {item.time || "—"}
                          </td>
                        )}

                        <td className="px-4 py-4">
                          <p className="text-sm font-bold text-foreground">
                            {isStocks ? item.stockName : item.event || item.name}
                          </p>
                          {isEconomic && item.country && (
                            <p className="mt-0.5 text-[11px] font-semibold text-muted-foreground">
                              {item.country} · {item.source}
                            </p>
                          )}
                          {isStocks && item.sector && (
                            <p className="mt-0.5 text-[11px] font-semibold text-muted-foreground">{item.sector}</p>
                          )}
                        </td>

                        {isEconomic && (
                          <td className="px-4 py-4">
                            <Chip className={IMPACT_STYLE[item.impact] || IMPACT_STYLE.Low}>
                              {item.impact}
                            </Chip>
                          </td>
                        )}

                        {isStocks && (
                          <td className="px-4 py-4">
                            <Chip className={eventStyle(item.event)}>{item.event}</Chip>
                          </td>
                        )}

                        {isStocks && (
                          <td className="whitespace-nowrap px-4 py-4 text-right">
                            {price ? (
                              <>
                                <span className="font-mono text-sm font-bold text-foreground">₹{price}</span>
                                {typeof chg === "number" && (
                                  <span
                                    className={`ml-1.5 font-mono text-xs font-bold ${
                                      chg > 0
                                        ? "text-emerald-600 dark:text-emerald-400"
                                        : chg < 0
                                          ? "text-red-600 dark:text-red-400"
                                          : "text-muted-foreground"
                                    }`}
                                  >
                                    {chg > 0 ? "+" : ""}
                                    {chg.toFixed(2)}%
                                  </span>
                                )}
                              </>
                            ) : (
                              <span className="text-xs font-semibold text-muted-foreground">—</span>
                            )}
                          </td>
                        )}

                        {isHolidays && (
                          <td className="px-4 py-4">
                            <Chip className={eventStyle("Holiday")}>{item.exchange || "—"}</Chip>
                          </td>
                        )}

                        <td className="px-4 py-4 text-sm text-muted-foreground">
                          {isHolidays
                            ? item.exchange === "BOTH"
                              ? "Equity & Derivatives"
                              : item.exchange
                            : item.details || "—"}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>

          <Pagination
            page={calendarPage}
            totalPages={totalCalendarPages}
            total={filteredCalendarItems.length}
            onPage={setCalendarPage}
          />
        </div>
      ) : (
        /* News list */
        <div className="space-y-4">
          {newsLoading ? (
            <div className="space-y-3">
              {Array.from({ length: 5 }).map((_, i) => (
                <div key={i} className="rounded-xl border border-border p-4">
                  <div className="h-3 w-2/3 animate-pulse rounded bg-muted-foreground/15" />
                  <div className="mt-3 h-2 w-full animate-pulse rounded bg-muted-foreground/10" />
                  <div className="mt-2 h-2 w-4/5 animate-pulse rounded bg-muted-foreground/10" />
                </div>
              ))}
            </div>
          ) : newsError ? (
            <div className="rounded-xl border border-border py-14 text-center">
              <p className="text-sm font-bold text-foreground">News feed unavailable</p>
              <p className="mt-1 text-xs text-muted-foreground">{newsError}</p>
              <button
                onClick={() => fetchNews(true)}
                className="mt-3 cursor-pointer rounded-lg border border-border bg-card px-3 py-1.5 text-xs font-bold text-foreground transition-colors hover:bg-secondary"
              >
                Try again
              </button>
            </div>
          ) : pagedNews.length === 0 ? (
            <div className="rounded-xl border border-border py-14 text-center">
              <p className="text-sm font-bold text-foreground">No stories match these filters</p>
              <p className="mt-1 text-xs text-muted-foreground">Clear the search or sentiment filter to see the full feed.</p>
            </div>
          ) : (
            <div
              className={
                newsView === "grid"
                  ? "grid gap-5 md:grid-cols-2 lg:grid-cols-3"
                  : "space-y-3"
              }
            >
              {pagedNews.map((story) => (
                <NewsCard
                  key={story.id}
                  story={story}
                  grid={newsView === "grid"}
                  expanded={activeNewsStory === story.id}
                  onToggle={() =>
                    setActiveNewsStory(activeNewsStory === story.id ? null : story.id)
                  }
                />
              ))}
            </div>
          )}

          <Pagination
            page={newsPage}
            totalPages={totalNewsPages}
            total={filteredNewsItems.length}
            onPage={setNewsPage}
          />
        </div>
      )}
    </div>
  );
}

/* ───────────────────────── sub-components ───────────────────────── */

function Th({ className = "", children }) {
  return (
    <th
      className={`px-4 py-3 text-[11px] font-extrabold uppercase tracking-wider text-muted-foreground ${className}`}
    >
      {children}
    </th>
  );
}

function SelectFilter({ value, onChange, allLabel, options }) {
  return (
    <div className="relative">
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="cursor-pointer appearance-none rounded-xl border border-border bg-card py-2 pl-4 pr-10 text-sm font-medium text-muted-foreground transition-colors hover:text-foreground focus:border-primary/80 focus:outline-none"
      >
        <option value="All">{allLabel}</option>
        {options.map((opt) => (
          <option key={opt} value={opt}>
            {opt}
          </option>
        ))}
      </select>
      <span className="pointer-events-none absolute inset-y-0 right-0 flex items-center pr-3 text-xs text-muted-foreground">
        ▼
      </span>
    </div>
  );
}

/**
 * One story. `grid` switches between the two layouts the reader can pick:
 * a full-width row, or the taller card that this page used previously.
 */
function NewsCard({ story, grid, expanded, onToggle }) {
  const sentiment = (
    <Chip className={SENTIMENT_STYLE[story.sentiment] || SENTIMENT_STYLE.Neutral}>
      {story.sentiment}
    </Chip>
  );
  const longEnoughToClamp = (story.summary || "").length > 160;

  if (grid) {
    return (
      <article className="group flex flex-col justify-between rounded-2xl border border-border bg-card p-5 text-left shadow-sm transition-all duration-300 hover:-translate-y-1 hover:border-primary/30 hover:shadow-md">
        <div>
          <div className="mb-4 flex items-center justify-between gap-3">
            <div className="flex min-w-0 items-center gap-2 text-xs font-bold text-muted-foreground">
              <span className="truncate uppercase tracking-wider text-foreground">{story.source}</span>
              <span>•</span>
              <span className="whitespace-nowrap">{story.time}</span>
            </div>
            {sentiment}
          </div>
          <h3 className="text-base font-extrabold leading-snug text-foreground transition-colors duration-300 group-hover:text-primary">
            {story.title}
          </h3>
          <p className={`mt-3 text-xs font-medium leading-relaxed text-muted-foreground ${expanded ? "" : "line-clamp-4"}`}>
            {story.summary}
          </p>
          {(story.symbols || []).length > 0 && (
            <div className="mt-3 flex flex-wrap gap-1.5">
              {story.symbols.slice(0, 3).map((sym) => (
                <Chip key={sym} className="border-primary/25 bg-primary/10 text-primary">
                  {sym}
                </Chip>
              ))}
            </div>
          )}
        </div>
        <div className="mt-5 flex w-full items-center justify-between gap-3 border-t border-border pt-3">
          <span className="truncate text-[10px] font-extrabold uppercase tracking-widest text-muted-foreground">
            {story.sector || "Markets"}
          </span>
          <div className="flex items-center gap-3">
            {longEnoughToClamp && (
              <button
                onClick={onToggle}
                className="cursor-pointer border-none bg-transparent p-0 text-xs font-extrabold text-primary outline-none transition-colors hover:text-primary/80"
              >
                {expanded ? "Show less" : "Read more"}
              </button>
            )}
            {story.url && (
              <a
                href={story.url}
                target="_blank"
                rel="noopener noreferrer"
                className="flex items-center gap-1 text-xs font-extrabold text-primary transition-transform group-hover:translate-x-0.5 hover:text-primary/80"
              >
                Open <span>&rarr;</span>
              </a>
            )}
          </div>
        </div>
      </article>
    );
  }

  return (
    <article className="rounded-xl border border-border bg-card p-4 transition-colors hover:border-primary/40">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          {sentiment}
          {story.sector && (
            <Chip className="border-border bg-secondary/60 text-muted-foreground">{story.sector}</Chip>
          )}
          {(story.symbols || []).slice(0, 3).map((sym) => (
            <Chip key={sym} className="border-primary/25 bg-primary/10 text-primary">
              {sym}
            </Chip>
          ))}
        </div>
        <h3 className="mt-2 text-sm font-black leading-snug text-foreground">{story.title}</h3>
        <p className={`mt-1.5 text-xs leading-relaxed text-muted-foreground ${expanded ? "" : "line-clamp-2"}`}>
          {story.summary}
        </p>
        <div className="mt-2.5 flex flex-wrap items-center gap-3 text-[11px] font-semibold text-muted-foreground">
          <span className="text-foreground/70">{story.source}</span>
          <span>{story.time}</span>
          {longEnoughToClamp && (
            <button onClick={onToggle} className="cursor-pointer font-bold text-primary hover:underline">
              {expanded ? "Show less" : "Read more"}
            </button>
          )}
          {story.url && (
            <a
              href={story.url}
              target="_blank"
              rel="noopener noreferrer"
              className="font-bold text-primary hover:underline"
            >
              Open source ↗
            </a>
          )}
        </div>
      </div>
    </article>
  );
}
