"use client";

import React, { useState, useEffect, useCallback, useRef } from "react";
import { apiGet, apiPost } from "@/lib/api";

// --- Mock Data Databases ---

const ECONOMIC_CALENDAR_DATA = [
  {
    id: "ec-1",
    date: "19th Jun, Friday",
    time: "17:30",
    event: "India CPI Inflation YoY",
    category: "Macro",
    impact: "High",
    details: "May Inflation Rate (YoY)",
    forecast: "4.80%",
    previous: "4.83%",
    sector: "Macro",
    liquid: true,
  },
  {
    id: "ec-2",
    date: "19th Jun, Friday",
    time: "18:00",
    event: "US Core Retail Sales MoM",
    category: "Macro",
    impact: "Medium",
    details: "Retail Sales Monthly Change",
    forecast: "0.2%",
    previous: "0.1%",
    sector: "Macro",
    liquid: true,
  },
  {
    id: "ec-3",
    date: "23rd Jun, Tuesday",
    time: "19:30",
    event: "US Existing Home Sales",
    category: "Macro",
    impact: "Low",
    details: "Existing Home Sales MoM",
    forecast: "-0.5%",
    previous: "0.7%",
    sector: "Macro",
    liquid: false,
  },
  {
    id: "ec-4",
    date: "24th Jun, Wednesday",
    time: "20:00",
    event: "US Crude Oil Inventories",
    category: "Macro",
    impact: "Medium",
    details: "Weekly change in crude barrels",
    forecast: "-1.2M",
    previous: "0.8M",
    sector: "Macro",
    liquid: true,
  },
  {
    id: "ec-5",
    date: "25th Jun, Thursday",
    time: "18:00",
    event: "US GDP Growth Rate Q1 (Final)",
    category: "Macro",
    impact: "High",
    details: "Annualized quarterly economic growth",
    forecast: "1.3%",
    previous: "1.3%",
    sector: "Macro",
    liquid: true,
  },
];

const STOCK_CALENDAR_DATA = [
  {
    id: "sc-1",
    date: "19th Jun, Friday",
    stockName: "HDFC Bank Ltd. (HDFCBANK)",
    event: "Dividend",
    price: "779.80",
    change: "+0.00%",
    details: "Dividend of ₹13 Per Share",
    sector: "Banking",
    liquid: true,
  },
  {
    id: "sc-2",
    date: "19th Jun, Friday",
    stockName: "HDFC Life Insurance Co. Ltd. (HDFCLIFE)",
    event: "Dividend",
    price: "591.85",
    change: "+0.00%",
    details: "Dividend of ₹2.10 Per Share",
    sector: "Banking",
    liquid: false,
  },
  {
    id: "sc-3",
    date: "19th Jun, Friday",
    stockName: "Tata Motors Passenger Vehicles Ltd. (TMPV)",
    event: "Dividend",
    price: "359.50",
    change: "+0.00%",
    details: "Dividend of ₹3 Per Share",
    sector: "Auto",
    liquid: true,
  },
  {
    id: "sc-4",
    date: "19th Jun, Friday",
    stockName: "Polycab India Ltd. (POLYCAB)",
    event: "Dividend",
    price: "10083.00",
    change: "+0.00%",
    details: "Dividend of ₹47 Per Share",
    sector: "Industrial",
    liquid: true,
  },
  {
    id: "sc-5",
    date: "23rd Jun, Tuesday",
    stockName: "Hindustan Unilever Ltd. (HINDUNILVR)",
    event: "Dividend",
    price: "2194.60",
    change: "+0.00%",
    details: "Dividend of ₹22 Per Share",
    sector: "Consumer",
    liquid: true,
  },
  {
    id: "sc-6",
    date: "23rd Jun, Tuesday",
    stockName: "Tata Power Co. Ltd. (TATAPOWER)",
    event: "Dividend",
    price: "402.35",
    change: "+0.00%",
    details: "Dividend of ₹2.50 Per Share",
    sector: "Energy",
    liquid: true,
  },
  {
    id: "sc-7",
    date: "23rd Jun, Tuesday",
    stockName: "The Indian Hotels Co. Ltd. (INDHOTEL)",
    event: "Dividend",
    price: "724.75",
    change: "+0.00%",
    details: "Dividend of ₹3.25 Per Share",
    sector: "Consumer",
    liquid: false,
  },
  {
    id: "sc-8",
    date: "23rd Jun, Tuesday",
    stockName: "Asian Paints Ltd. (ASIANPAINT)",
    event: "Dividend",
    price: "2732.90",
    change: "+0.00%",
    details: "Dividend of ₹23 Per Share",
    sector: "Consumer",
    liquid: true,
  },
  {
    id: "sc-9",
    date: "23rd Jun, Tuesday",
    stockName: "Dalmia Bharat Ltd. (DALBHARAT)",
    event: "Dividend",
    price: "1717.20",
    change: "+0.00%",
    details: "Dividend of ₹5 Per Share",
    sector: "Industrial",
    liquid: false,
  },
  {
    id: "sc-10",
    date: "23rd Jun, Tuesday",
    stockName: "IndusInd Bank Ltd. (INDUSINDBK)",
    event: "Dividend",
    price: "947.45",
    change: "+0.00%",
    details: "Dividend of ₹1.50 Per Share",
    sector: "Banking",
    liquid: true,
  },
  {
    id: "sc-11",
    date: "24th Jun, Wednesday",
    stockName: "Reliance Industries Ltd. (RELIANCE)",
    event: "Board Meeting",
    price: "2945.60",
    change: "+0.00%",
    details: "Board Meeting to discuss Capital Raising",
    sector: "Energy",
    liquid: true,
  },
  {
    id: "sc-12",
    date: "25th Jun, Thursday",
    stockName: "Wipro Ltd. (WIPRO)",
    event: "Split",
    price: "485.10",
    change: "+0.00%",
    details: "10:1 Stock Split Record Date",
    sector: "Tech",
    liquid: true,
  },
];

const HOLIDAY_CALENDAR_DATA = [
  {
    id: "hc-1",
    date: "17th Jun, Wednesday",
    exchange: "NSE / BSE (India)",
    event: "Bakri Id / Eid al-Adha",
    status: "Market Closed",
    details: "Clearing & Settlement remains closed. Equity & F&O segments inactive.",
    sector: "Holiday",
    liquid: true,
  },
  {
    id: "hc-2",
    date: "4th Jul, Saturday",
    exchange: "NYSE / NASDAQ (US)",
    event: "US Independence Day",
    status: "Market Closed",
    details: "Federal holiday observation. Bond & Equity markets closed.",
    sector: "Holiday",
    liquid: true,
  },
  {
    id: "hc-3",
    date: "17th Jul, Friday",
    exchange: "NSE / BSE (India)",
    event: "Muharram",
    status: "Market Closed",
    details: "Trading closed for Equity, Derivatives, and SLB segments.",
    sector: "Holiday",
    liquid: true,
  },
  {
    id: "hc-4",
    date: "15th Aug, Saturday",
    exchange: "NSE / BSE (India)",
    event: "Independence Day",
    status: "Weekend Obs.",
    details: "National Holiday observed on Saturday.",
    sector: "Holiday",
    liquid: true,
  },
];

const NEWS_CATEGORIES = [
  { key: "all", label: "All" },
  { key: "market", label: "Market" },
  { key: "macro", label: "Macro" },
  { key: "corporate", label: "Corporate" },
  { key: "fii_dii", label: "FII/DII" },
  { key: "sector", label: "Sector" },
  { key: "global", label: "Global" },
];

function relativeTime(isoString) {
  const diff = (Date.now() - new Date(isoString)) / 1000;
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  return `${Math.floor(diff / 86400)}d ago`;
}

export function NewsSection() {
  const [activeTab, setActiveTab] = useState("calendar"); // 'calendar' | 'news'
  const [calendarSubTab, setCalendarSubTab] = useState("Stock Results Calendar"); // 'Economic Calendar' | 'Stock Results Calendar' | 'Holiday Calendar'
  const [calendarPage, setCalendarPage] = useState(1);
  const [newsPage, setNewsPage] = useState(1);

  // Filtering States
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedSector, setSelectedSector] = useState("All");
  const [selectedEventType, setSelectedEventType] = useState("All");
  const [selectedSentiment, setSelectedSentiment] = useState("All");
  const [liquidOnly, setLiquidOnly] = useState(false);
  const [newsCategory, setNewsCategory] = useState("all");

  // Lists for Dropdowns
  const sectors = ["All", "Banking", "Auto", "Energy", "Tech", "Consumer", "Industrial", "Macro"];
  const eventTypes = ["All", "Dividend", "Board Meeting", "Split", "Macro", "Holiday"];
  const sentiments = ["All", "positive", "negative", "neutral"];

  // Live news API state
  const [newsItems, setNewsItems] = useState([]);
  const [newsLoading, setNewsLoading] = useState(false);
  const [newsError, setNewsError] = useState(null);
  const [newsWarning, setNewsWarning] = useState(null);
  const pollRef = useRef(null);
  const fetchNewsRef = useRef(null);

  const fetchNews = useCallback(async () => {
    setNewsLoading(true);
    setNewsError(null);
    try {
      const data = await apiGet("/api/news");
      setNewsItems(data.items || []);
      setNewsWarning(data.warning || null);
      const delay = (data.next_refresh_minutes || 30) * 60 * 1000;
      clearTimeout(pollRef.current);
      pollRef.current = setTimeout(() => fetchNewsRef.current?.(), delay);
    } catch (err) {
      setNewsError(err.message || "Failed to load news.");
    } finally {
      setNewsLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchNewsRef.current = fetchNews;
  }, [fetchNews]);

  const handleNewsRefresh = useCallback(async () => {
    try {
      await apiPost("/api/news/refresh");
    } catch (_) {}
    fetchNews();
  }, [fetchNews]);

  useEffect(() => {
    fetchNews();
    return () => clearTimeout(pollRef.current);
  }, [fetchNews]);

  // Reset filters when changing views
  const handleTabChange = (tab) => {
    setActiveTab(tab);
    setSearchQuery("");
    setSelectedSector("All");
    setSelectedEventType("All");
    setSelectedSentiment("All");
    setLiquidOnly(false);
    setNewsCategory("all");
    setCalendarPage(1);
    setNewsPage(1);
  };

  // Filter Calendar Data
  const getFilteredCalendarData = () => {
    let rawData = [];
    if (calendarSubTab === "Economic Calendar") rawData = ECONOMIC_CALENDAR_DATA;
    else if (calendarSubTab === "Stock Results Calendar") rawData = STOCK_CALENDAR_DATA;
    else rawData = HOLIDAY_CALENDAR_DATA;

    return rawData.filter((item) => {
      // Search matches Stock Name, Event title, or details
      const matchesSearch =
        (item.stockName && item.stockName.toLowerCase().includes(searchQuery.toLowerCase())) ||
        (item.event && item.event.toLowerCase().includes(searchQuery.toLowerCase())) ||
        (item.details && item.details.toLowerCase().includes(searchQuery.toLowerCase())) ||
        (item.exchange && item.exchange.toLowerCase().includes(searchQuery.toLowerCase()));

      // Sector Filter
      const matchesSector = selectedSector === "All" || item.sector === selectedSector;

      // Event Type Filter
      const matchesEvent = selectedEventType === "All" || item.event === selectedEventType;

      // Liquid Only Filter
      const matchesLiquid = !liquidOnly || item.liquid === true;

      return matchesSearch && matchesSector && matchesEvent && matchesLiquid;
    });
  };

  // Filter News Data
  const getFilteredNewsData = () => {
    return newsItems.filter((story) => {
      const q = searchQuery.toLowerCase();
      const matchesSearch =
        story.headline.toLowerCase().includes(q) ||
        story.summary.toLowerCase().includes(q) ||
        story.source.toLowerCase().includes(q);
      const matchesCategory = newsCategory === "all" || story.category === newsCategory;
      const matchesSentiment = selectedSentiment === "All" || story.sentiment === selectedSentiment;
      return matchesSearch && matchesCategory && matchesSentiment;
    });
  };

  const filteredCalendarItems = getFilteredCalendarData();
  const filteredNewsItems = getFilteredNewsData();

  const itemsPerPage = 5;
  const totalCalendarPages = Math.ceil(filteredCalendarItems.length / itemsPerPage);
  const totalNewsPages = Math.ceil(filteredNewsItems.length / itemsPerPage);

  const paginatedCalendarItems = filteredCalendarItems.slice(
    (calendarPage - 1) * itemsPerPage,
    calendarPage * itemsPerPage
  );
  const paginatedNewsItems = filteredNewsItems.slice(
    (newsPage - 1) * itemsPerPage,
    newsPage * itemsPerPage
  );

  return (
    <div className="w-full bg-white relative z-20">
      <section className="relative mx-auto max-w-7xl px-4 md:px-6 py-12 lg:py-10">

        {/* Header Container */}
        <div className="flex flex-col md:flex-row md:items-end justify-between gap-6 mb-8">
          <div>
            {/* Tagline */}
            <span className="inline-flex items-center gap-2 rounded-full border border-blue-500/10 bg-blue-500/5 px-3 py-1 text-xs font-semibold uppercase tracking-wider text-blue-600 shadow-sm">
              <span className="h-1.5 w-1.5 rounded-full bg-blue-500 animate-pulse" />
              Live Intel Hub
            </span>
            <h2 className="mt-3 text-balance text-3xl font-black tracking-tight text-slate-900 sm:text-4xl">
              Market Intelligence Center
            </h2>
            <p className="mt-2 text-slate-500 font-medium max-w-xl">
              Keep track of corporate events, global macroeconomic reports, and institutional-grade news coverage.
            </p>
          </div>

          {/* View Toggle (Calendar / Live News) */}
          <div className="flex bg-slate-100 p-1 rounded-xl border border-slate-200 self-start md:self-end">
            <button
              onClick={() => handleTabChange("calendar")}
              className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-bold transition-all cursor-pointer ${activeTab === "calendar"
                ? "bg-white text-slate-900 shadow-sm border border-slate-200/50 font-black"
                : "text-slate-500 hover:text-slate-900"
                }`}
            >
              <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                <path strokeLinecap="round" strokeLinejoin="round" d="M8 7V3m8 4V3m-9 8h10M5 21h14a2 2 0 002-2V7a2 2 0 00-2-2H5a2 2 0 00-2 2v12a2 2 0 002 2z" />
              </svg>
              Calendar
            </button>
            <button
              onClick={() => handleTabChange("news")}
              className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-bold transition-all cursor-pointer ${activeTab === "news"
                ? "bg-white text-slate-900 shadow-sm border border-slate-200/50 font-black"
                : "text-slate-500 hover:text-slate-900"
                }`}
            >
              <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                <path strokeLinecap="round" strokeLinejoin="round" d="M19 20H5a2 2 0 01-2-2V6a2 2 0 012-2h10a2 2 0 012 2v1m2 4a2 2 0 012 2v8a2 2 0 01-2 2h-3m3-11L19 9m-5 0h4" />
              </svg>
              Live News
              <span className="flex h-2 w-2 relative">
                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-red-400 opacity-75"></span>
                <span className="relative inline-flex rounded-full h-2 w-2 bg-red-500"></span>
              </span>
            </button>
          </div>
        </div>

        {/* Main Transparent Wrapper */}
        <div className="w-full relative overflow-hidden">

          {/* Filter Controls Row */}
          <div className="flex flex-col xl:flex-row gap-4 items-start xl:items-center justify-between pb-6 mb-6 border-b border-slate-200">

            {/* Sub Tabs for Calendar (if calendar view active) */}
            {activeTab === "calendar" ? (
              <div className="flex flex-wrap gap-2">
                {["Economic Calendar", "Stock Results Calendar", "Holiday Calendar"].map((subTab) => (
                  <button
                    key={subTab}
                    onClick={() => {
                      setCalendarSubTab(subTab);
                      setSearchQuery("");
                      setCalendarPage(1);
                    }}
                    className={`px-4 py-2 rounded-lg text-xs font-extrabold transition-all cursor-pointer border ${calendarSubTab === subTab
                      ? "bg-blue-600 border-blue-600 text-white shadow-sm"
                      : "bg-white border-slate-200 text-slate-600 hover:bg-slate-50 hover:text-slate-900"
                      }`}
                  >
                    {subTab}
                  </button>
                ))}
              </div>
            ) : (
              <div className="flex flex-wrap items-center gap-2">
                <span className="h-2 w-2 rounded-full bg-emerald-500 animate-pulse" />
                {NEWS_CATEGORIES.map((cat) => (
                  <button
                    key={cat.key}
                    onClick={() => { setNewsCategory(cat.key); setNewsPage(1); }}
                    className={`px-3 py-1.5 rounded-lg text-xs font-extrabold transition-all cursor-pointer border ${newsCategory === cat.key
                      ? "bg-blue-600 border-blue-600 text-white shadow-sm"
                      : "bg-white border-slate-200 text-slate-600 hover:bg-slate-50 hover:text-slate-900"
                    }`}
                  >
                    {cat.label}
                  </button>
                ))}
                <button
                  onClick={handleNewsRefresh}
                  disabled={newsLoading}
                  className="ml-2 px-3 py-1.5 rounded-lg text-xs font-extrabold border border-slate-200 bg-white text-slate-600 hover:bg-slate-50 disabled:opacity-50 cursor-pointer transition-all flex items-center gap-1"
                  title="Force refresh"
                >
                  <svg className={`w-3.5 h-3.5 ${newsLoading ? "animate-spin" : ""}`} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                    <path strokeLinecap="round" strokeLinejoin="round" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
                  </svg>
                  Refresh
                </button>
              </div>
            )}

            {/* Core Interactive Filters */}
            <div className="flex flex-wrap items-center gap-3 w-full xl:w-auto">

              {/* Search Input */}
              <div className="relative flex-grow sm:flex-grow-0 sm:w-64">
                <span className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none text-slate-400">
                  <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                    <path strokeLinecap="round" strokeLinejoin="round" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
                  </svg>
                </span>
                <input
                  type="text"
                  placeholder={activeTab === "calendar" ? "Search stock/details..." : "Search news stories..."}
                  value={searchQuery}
                  onChange={(e) => {
                    setSearchQuery(e.target.value);
                    setCalendarPage(1);
                    setNewsPage(1);
                  }}
                  className="w-full bg-white border border-slate-200 rounded-xl py-2 pl-9 pr-4 text-sm text-slate-800 placeholder-slate-400 focus:outline-none focus:border-blue-500/80 transition-colors"
                />
              </div>

              {/* Sector Dropdown Filter */}
              <div className="relative">
                <select
                  value={selectedSector}
                  onChange={(e) => {
                    setSelectedSector(e.target.value);
                    setCalendarPage(1);
                    setNewsPage(1);
                  }}
                  className="appearance-none bg-white border border-slate-200 rounded-xl py-2 pl-4 pr-10 text-sm text-slate-700 hover:text-slate-900 focus:outline-none focus:border-blue-500/80 transition-colors cursor-pointer"
                >
                  <option value="All">Sectors: All</option>
                  {sectors.slice(1).map((sec) => (
                    <option key={sec} value={sec}>{sec}</option>
                  ))}
                </select>
                <span className="absolute inset-y-0 right-0 pr-3 flex items-center pointer-events-none text-slate-400 text-xs">▼</span>
              </div>

              {/* Event Type Filter (for Calendar) */}
              {activeTab === "calendar" && (
                <div className="relative">
                  <select
                    value={selectedEventType}
                    onChange={(e) => {
                      setSelectedEventType(e.target.value);
                      setCalendarPage(1);
                    }}
                    className="appearance-none bg-white border border-slate-200 rounded-xl py-2 pl-4 pr-10 text-sm text-slate-700 hover:text-slate-900 focus:outline-none focus:border-blue-500/80 transition-colors cursor-pointer"
                  >
                    <option value="All">Events: All</option>
                    {eventTypes.slice(1).map((evt) => (
                      <option key={evt} value={evt}>{evt}</option>
                    ))}
                  </select>
                  <span className="absolute inset-y-0 right-0 pr-3 flex items-center pointer-events-none text-slate-400 text-xs">▼</span>
                </div>
              )}

              {/* Sentiment Filter (for News) */}
              {activeTab === "news" && (
                <div className="relative">
                  <select
                    value={selectedSentiment}
                    onChange={(e) => {
                      setSelectedSentiment(e.target.value);
                      setNewsPage(1);
                    }}
                    className="appearance-none bg-white border border-slate-200 rounded-xl py-2 pl-4 pr-10 text-sm text-slate-700 hover:text-slate-900 focus:outline-none focus:border-blue-500/80 transition-colors cursor-pointer"
                  >
                    <option value="All">Sentiment: All</option>
                    <option value="positive">Positive</option>
                    <option value="negative">Negative</option>
                    <option value="neutral">Neutral</option>
                  </select>
                  <span className="absolute inset-y-0 right-0 pr-3 flex items-center pointer-events-none text-slate-400 text-xs">▼</span>
                </div>
              )}

              {/* Liquid Only Toggle Switch */}
              <div className="flex items-center gap-2 ml-2">
                <label className="text-xs font-extrabold text-slate-500 cursor-pointer select-none" htmlFor="liquid-toggle">
                  Liquid Only
                </label>
                <button
                  id="liquid-toggle"
                  onClick={() => {
                    setLiquidOnly(!liquidOnly);
                    setCalendarPage(1);
                    setNewsPage(1);
                  }}
                  className={`relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none ${liquidOnly ? "bg-blue-600" : "bg-slate-300"
                    }`}
                >
                  <span
                    className={`pointer-events-none inline-block h-4 w-4 transform rounded-full bg-white shadow ring-0 transition duration-200 ease-in-out ${liquidOnly ? "translate-x-4" : "translate-x-0"
                      }`}
                  />
                </button>
              </div>

            </div>
          </div>

          {/* Dynamic Display Area */}
          {activeTab === "calendar" ? (

            /* Calendar Sub-Views */
            filteredCalendarItems.length > 0 ? (
              <div className="overflow-hidden w-full">

                {/* Desktop Table View */}
                <table className="hidden md:table w-full table-fixed text-left border-collapse">
                  <thead>
                    <tr className="border-b border-slate-200/60 text-slate-400 font-extrabold text-[11px] uppercase tracking-wider">
                      <th className="pb-3 pl-2 w-[18%]">Date</th>
                      <th className="pb-3 w-[27%]">
                        {calendarSubTab === "Holiday Calendar" ? "Exchange" : calendarSubTab === "Economic Calendar" ? "Economic Event" : "Stock Name"}
                      </th>
                      <th className="pb-3 w-[15%]">Event</th>
                      <th className="pb-3 w-[15%] font-extrabold">
                        {calendarSubTab === "Holiday Calendar" ? "Status" : calendarSubTab === "Economic Calendar" ? "Forecast / Prev" : "Price (Chg%)"}
                      </th>
                      <th className="pb-3 pr-2 w-[25%]">Details</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 text-slate-700 text-sm">
                    {filteredCalendarItems.map((item) => (
                      <tr
                        key={item.id}
                        className="hover:bg-slate-50 hover:translate-x-0.5 transition-all duration-300 group"
                      >
                        {/* Date */}
                        <td className="py-4 pl-2 font-bold text-slate-400 group-hover:text-slate-700 transition-colors">
                          {item.date}
                          {item.time && <span className="block text-[10px] text-slate-400 font-semibold font-mono mt-0.5">{item.time} UTC</span>}
                        </td>

                        {/* Stock Name / Exchange */}
                        <td className="py-4 font-extrabold text-slate-900 group-hover:text-blue-600 transition-colors">
                          {calendarSubTab === "Holiday Calendar"
                            ? item.exchange
                            : calendarSubTab === "Economic Calendar"
                              ? item.event
                              : item.stockName}
                        </td>

                        {/* Event Badge */}
                        <td className="py-4">
                          <span
                            className={`inline-flex items-center rounded-md px-2.5 py-0.5 text-xs font-semibold ${item.event === "Dividend"
                              ? "bg-purple-50 text-purple-700 border border-purple-100"
                              : item.event === "Split" || item.event === "Bonus"
                                ? "bg-emerald-50 text-emerald-700 border border-emerald-100"
                                : item.event === "Board Meeting"
                                  ? "bg-amber-50 text-amber-700 border border-amber-100"
                                  : item.event === "Market Closed" || item.status === "Market Closed"
                                    ? "bg-rose-50 text-rose-700 border border-rose-100"
                                    : "bg-blue-50 text-blue-700 border border-blue-100"
                              }`}
                          >
                            {calendarSubTab === "Holiday Calendar" ? item.event : item.event}
                          </span>
                        </td>

                        {/* Price / Forecast */}
                        <td className="py-4 font-mono">
                          {calendarSubTab === "Holiday Calendar" ? (
                            <span className="text-rose-600 font-extrabold">{item.status}</span>
                          ) : calendarSubTab === "Economic Calendar" ? (
                            <div className="flex flex-col">
                              <span className="text-slate-900 font-bold">F: {item.forecast}</span>
                              <span className="text-slate-400 text-[10px]">P: {item.previous}</span>
                            </div>
                          ) : (
                            <div className="flex items-center gap-1.5">
                              <span className="text-slate-900 font-extrabold">₹{item.price}</span>
                              <span className="text-[11px] font-bold text-emerald-600">
                                {item.change}
                              </span>
                            </div>
                          )}
                        </td>

                        {/* Details */}
                        <td className="py-4 pr-2 text-slate-500 font-medium">
                          {item.details}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>

                {/* Mobile List View (Accordion/Card style) */}
                <div className="md:hidden space-y-4">
                  {paginatedCalendarItems.map((item) => (
                    <div
                      key={item.id}
                      className="p-4 rounded-xl bg-white border border-slate-200 flex flex-col gap-3 shadow-sm"
                    >
                      <div className="flex items-center justify-between border-b border-slate-100 pb-2">
                        <span className="text-xs font-bold text-slate-400">{item.date}</span>
                        <span
                          className={`inline-flex items-center rounded-md px-2 py-0.5 text-[10px] font-semibold ${item.event === "Dividend"
                            ? "bg-purple-50 text-purple-700 border border-purple-100"
                            : item.event === "Split" || item.event === "Bonus"
                              ? "bg-emerald-50 text-emerald-700 border border-emerald-100"
                              : item.event === "Board Meeting"
                                ? "bg-amber-50 text-amber-700 border border-amber-100"
                                : item.event === "Market Closed" || item.status === "Market Closed"
                                  ? "bg-rose-50 text-rose-700 border border-rose-100"
                                  : "bg-blue-50 text-blue-700 border border-blue-100"
                            }`}
                        >
                          {item.event}
                        </span>
                      </div>

                      <div className="flex flex-col gap-1">
                        <span className="text-xs text-slate-400 font-bold uppercase tracking-wider">
                          {calendarSubTab === "Holiday Calendar" ? "Exchange" : "Name"}
                        </span>
                        <span className="text-sm font-extrabold text-slate-900">
                          {calendarSubTab === "Holiday Calendar"
                            ? item.exchange
                            : calendarSubTab === "Economic Calendar"
                              ? item.event
                              : item.stockName}
                        </span>
                      </div>

                      <div className="grid grid-cols-2 gap-3 bg-slate-50 p-2.5 rounded-lg border border-slate-100">
                        <div className="flex flex-col">
                          <span className="text-[10px] text-slate-400 font-bold uppercase">
                            {calendarSubTab === "Holiday Calendar" ? "Status" : calendarSubTab === "Economic Calendar" ? "Forecast" : "Price"}
                          </span>
                          <span className="text-xs font-extrabold font-mono text-slate-900">
                            {calendarSubTab === "Holiday Calendar"
                              ? item.status
                              : calendarSubTab === "Economic Calendar"
                                ? item.forecast
                                : `₹${item.price}`}
                          </span>
                        </div>
                        <div className="flex flex-col">
                          <span className="text-[10px] text-slate-400 font-bold uppercase">
                            {calendarSubTab === "Holiday Calendar" ? "Clearance" : calendarSubTab === "Economic Calendar" ? "Previous" : "Change"}
                          </span>
                          <span className="text-xs font-extrabold font-mono text-slate-500">
                            {calendarSubTab === "Holiday Calendar"
                              ? "T+1"
                              : calendarSubTab === "Economic Calendar"
                                ? item.previous
                                : item.change}
                          </span>
                        </div>
                      </div>

                      <div className="flex flex-col gap-1">
                        <span className="text-[10px] text-slate-400 font-bold uppercase">Details</span>
                        <p className="text-xs text-slate-500 leading-relaxed font-medium">{item.details}</p>
                      </div>
                    </div>
                  ))}

                  {/* Mobile Pagination Controls */}
                  {totalCalendarPages > 1 && (
                    <div className="flex items-center justify-between pt-4 mt-6 border-t border-slate-200">
                      <button
                        disabled={calendarPage === 1}
                        onClick={() => setCalendarPage((prev) => Math.max(prev - 1, 1))}
                        className="flex items-center gap-1.5 px-4 py-2.5 rounded-xl text-xs font-bold transition-all border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 active:scale-95 disabled:opacity-50 disabled:cursor-not-allowed shadow-sm select-none"
                      >
                        <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                          <path strokeLinecap="round" strokeLinejoin="round" d="M15 19l-7-7 7-7" />
                        </svg>
                        Prev
                      </button>
                      <span className="text-xs font-extrabold text-slate-500">
                        Page {calendarPage} of {totalCalendarPages}
                      </span>
                      <button
                        disabled={calendarPage === totalCalendarPages}
                        onClick={() => setCalendarPage((prev) => Math.min(prev + 1, totalCalendarPages))}
                        className="flex items-center gap-1.5 px-4 py-2.5 rounded-xl text-xs font-bold transition-all border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 active:scale-95 disabled:opacity-50 disabled:cursor-not-allowed shadow-sm select-none"
                      >
                        Next
                        <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                          <path strokeLinecap="round" strokeLinejoin="round" d="M9 5l7 7-7 7" />
                        </svg>
                      </button>
                    </div>
                  )}
                </div>

              </div>
            ) : (
              <div className="py-12 text-center text-slate-400 font-bold">
                No calendar events matching the selected filters.
              </div>
            )

          ) : (

            /* Live News Sub-View */
            <div className="w-full">
              {/* Warning banner */}
              {newsWarning && (
                <div className="mb-4 px-4 py-2.5 rounded-xl bg-amber-50 border border-amber-200 text-xs font-semibold text-amber-700">
                  {newsWarning}
                </div>
              )}

              {newsLoading && newsItems.length === 0 ? (
                /* Skeleton */
                <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-6">
                  {Array.from({ length: 6 }).map((_, i) => (
                    <div key={i} className="p-5 rounded-2xl border border-slate-200 animate-pulse space-y-3">
                      <div className="flex justify-between">
                        <div className="h-3 w-20 bg-slate-200 rounded" />
                        <div className="h-3 w-14 bg-slate-200 rounded-full" />
                      </div>
                      <div className="h-4 w-full bg-slate-200 rounded" />
                      <div className="h-4 w-4/5 bg-slate-200 rounded" />
                      <div className="h-3 w-full bg-slate-100 rounded" />
                      <div className="h-3 w-3/4 bg-slate-100 rounded" />
                    </div>
                  ))}
                </div>
              ) : newsError ? (
                <div className="py-12 text-center text-rose-500 font-bold">{newsError}</div>
              ) : filteredNewsItems.length === 0 ? (
                <div className="py-12 text-center text-slate-400 font-bold">No news available.</div>
              ) : (
                <>
                  <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-6">
                    {filteredNewsItems.map((story) => {
                      const sentimentCls = story.sentiment === "positive"
                        ? "bg-emerald-50 text-emerald-700 border-emerald-100"
                        : story.sentiment === "negative"
                          ? "bg-rose-50 text-rose-700 border-rose-100"
                          : "bg-slate-100 text-slate-600 border-slate-200";
                      const sentimentLabel = story.sentiment === "positive" ? "Positive" : story.sentiment === "negative" ? "Negative" : "Neutral";
                      const impactCls = story.impact === "high"
                        ? "bg-orange-50 text-orange-700 border-orange-100"
                        : story.impact === "medium"
                          ? "bg-amber-50 text-amber-700 border-amber-100"
                          : "bg-slate-100 text-slate-500 border-slate-200";

                      return (
                        <div
                          key={story.id}
                          className="group relative flex flex-col justify-between p-5 rounded-2xl bg-white border border-slate-200 hover:border-slate-300 transition-all duration-300 hover:-translate-y-1 shadow-sm hover:shadow-md"
                        >
                          <div>
                            <div className="flex items-center justify-between gap-3 mb-3">
                              <div className="flex items-center gap-2 text-xs font-bold text-slate-400">
                                <span className="text-slate-800 uppercase tracking-wider">{story.source}</span>
                                <span>•</span>
                                <span>{relativeTime(story.published_at)}</span>
                              </div>
                              <span className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-[10px] font-extrabold border ${sentimentCls}`}>
                                {sentimentLabel}
                              </span>
                            </div>

                            <h3 className="text-base font-extrabold text-slate-900 leading-snug group-hover:text-blue-600 transition-colors duration-300">
                              {story.headline}
                            </h3>

                            <p className="mt-2 text-xs text-slate-500 leading-relaxed font-medium">
                              {story.summary}
                            </p>

                            {story.symbols?.length > 0 && (
                              <div className="flex flex-wrap gap-1 mt-2">
                                {story.symbols.map((sym) => (
                                  <span key={sym} className="text-[10px] font-bold bg-blue-50 text-blue-600 border border-blue-100 rounded px-1.5 py-0.5">{sym}</span>
                                ))}
                              </div>
                            )}
                          </div>

                          <div className="flex items-center justify-between mt-4 pt-3 border-t border-slate-100">
                            <div className="flex items-center gap-2">
                              <span className="text-[10px] font-extrabold uppercase tracking-widest text-slate-400">{story.category}</span>
                              <span className={`text-[10px] font-bold border rounded px-1.5 py-0.5 ${impactCls}`}>{story.impact}</span>
                            </div>
                            {story.url && (
                              <a
                                href={story.url}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="text-blue-500 hover:text-blue-700 transition-colors"
                                title="Open article"
                              >
                                <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                                  <path strokeLinecap="round" strokeLinejoin="round" d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14" />
                                </svg>
                              </a>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>

                  {/* Pagination (mobile) */}
                  {totalNewsPages > 1 && (
                    <div className="flex md:hidden items-center justify-between pt-4 mt-4 border-t border-slate-200">
                      <button
                        disabled={newsPage === 1}
                        onClick={() => setNewsPage((prev) => Math.max(prev - 1, 1))}
                        className="flex items-center gap-1.5 px-4 py-2.5 rounded-xl text-xs font-bold transition-all border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 active:scale-95 disabled:opacity-50 disabled:cursor-not-allowed shadow-sm select-none"
                      >
                        <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                          <path strokeLinecap="round" strokeLinejoin="round" d="M15 19l-7-7 7-7" />
                        </svg>
                        Prev
                      </button>
                      <span className="text-xs font-extrabold text-slate-500">Page {newsPage} of {totalNewsPages}</span>
                      <button
                        disabled={newsPage === totalNewsPages}
                        onClick={() => setNewsPage((prev) => Math.min(prev + 1, totalNewsPages))}
                        className="flex items-center gap-1.5 px-4 py-2.5 rounded-xl text-xs font-bold transition-all border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 active:scale-95 disabled:opacity-50 disabled:cursor-not-allowed shadow-sm select-none"
                      >
                        Next
                        <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                          <path strokeLinecap="round" strokeLinejoin="round" d="M9 5l7 7-7 7" />
                        </svg>
                      </button>
                    </div>
                  )}
                </>
              )}
            </div>

          )}

        </div>
      </section>

    </div>
  );
}
