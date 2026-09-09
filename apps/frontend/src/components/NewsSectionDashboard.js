"use client";

import React, { useState, useEffect } from "react";
import { apiGet, apiPost } from "@/lib/api";

const SENTIMENT_MAP = { positive: "Bullish", negative: "Bearish", neutral: "Neutral" };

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

const LIVE_NEWS_DATA = [
  {
    id: "n-1",
    title: "Tata Motors Q1 Net Profit Surges 74% YoY, Outperforming Street Estimations",
    category: "Earnings",
    source: "Bloomberg",
    time: "10 mins ago",
    sentiment: "Bullish",
    summary: "Tata Motors reported a stellar quarterly profit growth propelled by massive global orders for Jaguar Land Rover models and improved domestic margins in commercial electric vehicles.",
    content: "The company's EBITDA margins expanded by 240 basis points to 14.6%, driven by stable input costs and premium sales volumes. Sales of JLR vehicles grew by 18% in international markets, with North America and Europe accounting for the largest share of deliveries. Domestic commercial vehicle sales also saw a robust rebound as shipping demands improved. Forward-looking guidance remains positive, with plans to launch three new electric models in the upcoming fiscal quarter.",
    sector: "Auto",
    liquid: true,
  },
  {
    id: "n-2",
    title: "US Federal Reserve Holds Interest Rates Steady, Forecasts Single Cut in 2026",
    category: "Macro",
    source: "Reuters",
    time: "45 mins ago",
    sentiment: "Neutral",
    summary: "The FOMC maintained interest rates at 5.25%-5.50%. The updated quarterly dot plot indicates policymakers anticipate only one rate reduction this calendar year, citing sticky core inflation.",
    content: "Federal Reserve Chairman Jerome Powell emphasized that the central bank remains highly data-dependent, requiring consecutive months of declining inflation numbers before committing to ease policies. Economists suggest the Fed is taking a cautious stance to avoid reigniting service-sector inflation. Bond yields fluctuated following the announcement, with the 10-year Treasury note settling at 4.28%.",
    sector: "Macro",
    liquid: true,
  },
  {
    id: "n-3",
    title: "HDFC Bank Under Selling Pressure: Shares Drop 2.5% on NIM Compression Fears",
    category: "Banking",
    source: "Moneycontrol",
    time: "2 hours ago",
    sentiment: "Bearish",
    summary: "HDFC Bank shares faced aggressive institutional dumping following analyst revisions warning of net interest margin compressions that could persist for another two fiscal quarters.",
    content: "The banking giant reported high funding costs due to intense competition for retail deposits. Post-merger operational integrations are taking longer than initially projected, raising overhead expenses. Several major brokerages downgraded their ratings from 'Buy' to 'Neutral', leading to a selloff by domestic mutual funds. Credit growth remains stable, but profitability targets have been pushed back by six months.",
    sector: "Banking",
    liquid: true,
  },
  {
    id: "n-4",
    title: "Reliance Retail Initiates Active Talks with Sovereign Funds for $1.5B Equity Infusion",
    category: "Corporate",
    source: "Financial Times",
    time: "4 hours ago",
    sentiment: "Bullish",
    summary: "Reliance Retail Ventures is in advanced negotiations with Middle Eastern and Asian sovereign wealth funds to secure $1.5 billion in fresh funding to expand supply hubs and warehouse robotics.",
    content: "This round of funding is expected to value the retail arm at over $100 billion. The new capital will be used to scale supply chains, build massive fulfillment centers, and integrate automation technology to counter emerging quick-commerce rivals. Market share metrics indicate Reliance continues to lead the domestic brick-and-mortar footprint, but online channels require capital scaling.",
    sector: "Energy",
    liquid: true,
  },
  {
    id: "n-5",
    title: "Polycab India Announces Capital Expenditure Plans, Target Price Raised by Major Brokers",
    category: "Corporate",
    source: "Economic Times",
    time: "6 hours ago",
    sentiment: "Bullish",
    summary: "Brokers upgraded Polycab targets after the company announced a ₹1,200 Cr capex plan to expand its high-voltage cables manufacturing capabilities to meet international clean-grid demand.",
    content: "Polycab's production expansion comes at a time of record orders from central government utilities and private green-hydrogen project developers. Exports are anticipated to rise by 25% annually. Analysts highlight the company's strong brand equity and robust supply network as key differentiators that will support margin retention amidst raw material volatility.",
    sector: "Industrial",
    liquid: true,
  },
  {
    id: "n-6",
    title: "Indian Consumer Sectors Outlook Subdued Rural Demand Growth Concerns",
    category: "Sector Report",
    source: "Crisil",
    time: "1 day ago",
    sentiment: "Bearish",
    summary: "Rural FMCG consumption remains muted despite expectations of a normal monsoon, creating near-term margin headwind for majors like Hindustan Unilever and Dabur.",
    content: "The report indicates that while urban demand remains resilient, rural wages have struggled to keep pace with retail inflation. Consequently, consumers in rural districts are shifting toward smaller package sizes and local unbranded options. FMCG players are increasing advertising spend and promotional discounts, which could squeeze operating margins in the near term.",
    sector: "Consumer",
    liquid: false,
  },
];

export function NewsSectionDashboard() {
  const [activeTab, setActiveTab] = useState("calendar"); // 'calendar' | 'news'
  const [calendarSubTab, setCalendarSubTab] = useState("Stock Results Calendar"); // 'Economic Calendar' | 'Stock Results Calendar' | 'Holiday Calendar'
  const [activeNewsStory, setActiveNewsStory] = useState(null);
  const [calendarPage, setCalendarPage] = useState(1);
  const [newsPage, setNewsPage] = useState(1);

  // API data state — initialized empty, falls back to mock constants below if API fails
  const [economicCalendar, setEconomicCalendar] = useState(ECONOMIC_CALENDAR_DATA);
  const [stockCalendar, setStockCalendar] = useState(STOCK_CALENDAR_DATA);
  const [holidays, setHolidays] = useState(HOLIDAY_CALENDAR_DATA);
  const [newsData, setNewsData] = useState(LIVE_NEWS_DATA);
  const [newsGrounded, setNewsGrounded] = useState(false);
  const [newsRefreshing, setNewsRefreshing] = useState(false);

  const applyNews = (d) => {
    const items = Array.isArray(d) ? d : (d?.items ?? []);
    if (!items.length) return;
    setNewsData(items.map(s => ({
      ...s,
      title: s.headline ?? s.title,
      sentiment: SENTIMENT_MAP[s.sentiment] ?? s.sentiment ?? "Neutral",
      time: s.time ?? relativeTime(s.published_at),
    })));
    setNewsGrounded(!!d?.grounded);
  };

  const fetchNews = (force = false) => {
    const req = force ? apiPost("/api/news/refresh") : apiGet("/api/news");
    return req.then(applyNews).catch(() => {});
  };

  useEffect(() => {
    const fmt = (d) => d.toISOString().slice(0, 10);
    const from = fmt(new Date());
    const to = fmt(new Date(Date.now() + 30 * 86400 * 1000));
    const qs = `?from=${from}&to=${to}`;
    apiGet(`/api/calendar/economic${qs}`)
      .then(d => { if (Array.isArray(d) && d.length) setEconomicCalendar(d); })
      .catch(() => {});
    apiGet(`/api/calendar/stocks${qs}`)
      .then(d => { if (Array.isArray(d) && d.length) setStockCalendar(d.map(s => ({ ...s, stockName: s.stock_name ?? s.stockName }))); })
      .catch(() => {});
    apiGet(`/api/calendar/holidays${qs}`)
      .then(d => { if (Array.isArray(d) && d.length) setHolidays(d); })
      .catch(() => {});
    fetchNews();
    // ponytail: 30-min poll matches backend cache TTL
    const id = setInterval(fetchNews, 30 * 60 * 1000);
    return () => clearInterval(id);
  }, []);

  // Filtering States
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedSector, setSelectedSector] = useState("All");
  const [selectedEventType, setSelectedEventType] = useState("All");
  const [selectedSentiment, setSelectedSentiment] = useState("All");
  const [liquidOnly, setLiquidOnly] = useState(false);

  // Lists for Dropdowns
  const sectors = ["All", "Banking", "Auto", "Energy", "Tech", "Consumer", "Industrial", "Macro"];
  const eventTypes = ["All", "Dividend", "Board Meeting", "Split", "Macro", "Holiday"];
  const sentiments = ["All", "Bullish", "Bearish", "Neutral"];

  // Reset filters when changing views
  const handleTabChange = (tab) => {
    setActiveTab(tab);
    setSearchQuery("");
    setSelectedSector("All");
    setSelectedEventType("All");
    setSelectedSentiment("All");
    setLiquidOnly(false);
    setCalendarPage(1);
    setNewsPage(1);
  };

  // Filter Calendar Data
  const getFilteredCalendarData = () => {
    let rawData = [];
    if (calendarSubTab === "Economic Calendar") rawData = economicCalendar;
    else if (calendarSubTab === "Stock Results Calendar") rawData = stockCalendar;
    else rawData = holidays;

    return rawData.filter((item) => {
      const matchesSearch =
        (item.stockName && item.stockName.toLowerCase().includes(searchQuery.toLowerCase())) ||
        (item.event && item.event.toLowerCase().includes(searchQuery.toLowerCase())) ||
        (item.details && item.details.toLowerCase().includes(searchQuery.toLowerCase())) ||
        (item.exchange && item.exchange.toLowerCase().includes(searchQuery.toLowerCase()));

      const matchesSector = selectedSector === "All" || item.sector === selectedSector;
      const matchesEvent = selectedEventType === "All" || item.event === selectedEventType;
      const matchesLiquid = !liquidOnly || item.liquid === true;

      return matchesSearch && matchesSector && matchesEvent && matchesLiquid;
    });
  };

  // Filter News Data
  const getFilteredNewsData = () => {
    return newsData.filter((story) => {
      const matchesSearch =
        story.title.toLowerCase().includes(searchQuery.toLowerCase()) ||
        story.summary.toLowerCase().includes(searchQuery.toLowerCase()) ||
        story.source.toLowerCase().includes(searchQuery.toLowerCase());

      const matchesSector = selectedSector === "All" || story.sector === selectedSector;
      const matchesSentiment = selectedSentiment === "All" || story.sentiment === selectedSentiment;
      const matchesLiquid = !liquidOnly || story.liquid === true;

      return matchesSearch && matchesSector && matchesSentiment && matchesLiquid;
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
    <div className="w-full bg-card rounded-2xl border border-border p-4 xl:p-6 shadow-sm space-y-6">
      {/* Header Container */}
      <div className="flex flex-col md:flex-row md:items-end justify-between gap-6 pb-2 border-b border-border/60">
        <div>
          {/* Tagline */}
          <span className="inline-flex items-center gap-2 rounded-full border border-primary/10 bg-primary/5 px-3 py-1 text-xs font-semibold uppercase tracking-wider text-primary shadow-sm">
            <span className="h-1.5 w-1.5 rounded-full bg-primary animate-pulse" />
            Live Intel Hub
          </span>
          <h2 className="mt-3 text-balance text-2xl font-black tracking-tight text-foreground sm:text-3xl">
            Market Intelligence Center
          </h2>
          <p className="mt-2 text-muted-foreground text-xs font-medium max-w-xl">
            Keep track of corporate events, global macroeconomic reports, and institutional-grade news coverage.
          </p>
        </div>

        {/* View Toggle (Calendar / Live News) */}
        <div className="flex bg-secondary p-1 rounded-xl border border-border self-start md:self-end">
          <button
            onClick={() => handleTabChange("calendar")}
            className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-bold transition-all cursor-pointer ${
              activeTab === "calendar"
                ? "bg-card text-foreground shadow-sm border border-border/50 font-black"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            <svg className="w-4 h-4 text-primary" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
              <path strokeLinecap="round" strokeLinejoin="round" d="M8 7V3m8 4V3m-9 8h10M5 21h14a2 2 0 002-2V7a2 2 0 00-2-2H5a2 2 0 00-2 2v12a2 2 0 002 2z" />
            </svg>
            Calendar
          </button>
          <button
            onClick={() => handleTabChange("news")}
            className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-bold transition-all cursor-pointer ${
              activeTab === "news"
                ? "bg-card text-foreground shadow-sm border border-border/50 font-black"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            <svg className="w-4 h-4 text-primary" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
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

      {/* Main Container */}
      <div className="w-full relative overflow-hidden">
        {/* Filter Controls Row */}
        <div className="flex flex-col xl:flex-row gap-4 items-start xl:items-center justify-between pb-6 mb-6 border-b border-border/60">
          {/* Sub Tabs for Calendar */}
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
                  className={`px-4 py-2 rounded-lg text-xs font-extrabold transition-all cursor-pointer border ${
                    calendarSubTab === subTab
                      ? "bg-primary border-primary text-primary-foreground shadow-sm"
                      : "bg-card border-border text-muted-foreground hover:bg-secondary/40 hover:text-foreground"
                  }`}
                >
                  {subTab}
                </button>
              ))}
            </div>
          ) : (
            <div className="flex items-center gap-3">
              <span className="h-2 w-2 rounded-full bg-emerald-500 animate-pulse" />
              <span className="text-xs font-extrabold text-muted-foreground uppercase tracking-widest">Realtime Feed</span>
              {newsGrounded && (
                <span className="text-[10px] font-bold text-emerald-600 dark:text-emerald-400 bg-emerald-500/10 border border-emerald-500/20 rounded-full px-2 py-0.5">Web Grounded</span>
              )}
              <button
                onClick={() => { setNewsRefreshing(true); fetchNews(true).finally(() => setNewsRefreshing(false)); }}
                disabled={newsRefreshing}
                className="flex items-center gap-1 text-[10px] font-bold text-muted-foreground hover:text-foreground border border-border rounded-lg px-2 py-1 bg-card hover:bg-secondary transition-colors cursor-pointer disabled:opacity-50"
                title="Force refresh news from web"
              >
                <svg className={`w-3 h-3 ${newsRefreshing ? "animate-spin" : ""}`} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                  <path strokeLinecap="round" strokeLinejoin="round" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
                </svg>
                {newsRefreshing ? "Refreshing…" : "Refresh"}
              </button>
            </div>
          )}

          {/* Interactive Filters */}
          <div className="flex flex-wrap items-center gap-3 w-full xl:w-auto">
            {/* Search Input */}
            <div className="relative flex-grow sm:flex-grow-0 sm:w-64">
              <span className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none text-muted-foreground">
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
                className="w-full bg-card border border-border rounded-xl py-2 pl-9 pr-4 text-sm text-foreground placeholder-muted-foreground focus:outline-none focus:border-primary/80 transition-colors"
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
                className="appearance-none bg-card border border-border rounded-xl py-2 pl-4 pr-10 text-sm text-muted-foreground hover:text-foreground focus:outline-none focus:border-primary/80 transition-colors cursor-pointer"
              >
                <option value="All">Sectors: All</option>
                {sectors.slice(1).map((sec) => (
                  <option key={sec} value={sec}>{sec}</option>
                ))}
              </select>
              <span className="absolute inset-y-0 right-0 pr-3 flex items-center pointer-events-none text-muted-foreground text-xs">▼</span>
            </div>

            {/* Event Type Filter (Calendar only) */}
            {activeTab === "calendar" && (
              <div className="relative">
                <select
                  value={selectedEventType}
                  onChange={(e) => {
                    setSelectedEventType(e.target.value);
                    setCalendarPage(1);
                  }}
                  className="appearance-none bg-card border border-border rounded-xl py-2 pl-4 pr-10 text-sm text-muted-foreground hover:text-foreground focus:outline-none focus:border-primary/80 transition-colors cursor-pointer"
                >
                  <option value="All">Events: All</option>
                  {eventTypes.slice(1).map((evt) => (
                    <option key={evt} value={evt}>{evt}</option>
                  ))}
                </select>
                <span className="absolute inset-y-0 right-0 pr-3 flex items-center pointer-events-none text-muted-foreground text-xs">▼</span>
              </div>
            )}

            {/* Sentiment Filter (News only) */}
            {activeTab === "news" && (
              <div className="relative">
                <select
                  value={selectedSentiment}
                  onChange={(e) => {
                    setSelectedSentiment(e.target.value);
                    setNewsPage(1);
                  }}
                  className="appearance-none bg-card border border-border rounded-xl py-2 pl-4 pr-10 text-sm text-muted-foreground hover:text-foreground focus:outline-none focus:border-primary/80 transition-colors cursor-pointer"
                >
                  <option value="All">Sentiment: All</option>
                  {sentiments.slice(1).map((sent) => (
                    <option key={sent} value={sent}>{sent}</option>
                  ))}
                </select>
                <span className="absolute inset-y-0 right-0 pr-3 flex items-center pointer-events-none text-muted-foreground text-xs">▼</span>
              </div>
            )}

            {/* Liquid Only Toggle */}
            <div className="flex items-center gap-2 ml-2">
              <label className="text-xs font-extrabold text-muted-foreground cursor-pointer select-none" htmlFor="liquid-toggle">
                Liquid Only
              </label>
              <button
                id="liquid-toggle"
                onClick={() => {
                  setLiquidOnly(!liquidOnly);
                  setCalendarPage(1);
                  setNewsPage(1);
                }}
                className={`relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none ${
                  liquidOnly ? "bg-primary" : "bg-secondary"
                }`}
              >
                <span
                  className={`pointer-events-none inline-block h-4 w-4 transform rounded-full bg-white dark:bg-foreground shadow ring-0 transition duration-200 ease-in-out ${
                    liquidOnly ? "translate-x-4" : "translate-x-0"
                  }`}
                />
              </button>
            </div>
          </div>
        </div>

        {/* Dynamic Display Area */}
        {activeTab === "calendar" ? (
          filteredCalendarItems.length > 0 ? (
            <div className="overflow-hidden w-full">
              {/* Desktop Table View */}
              <div className="hidden md:block overflow-x-auto">
                <table className="w-full table-fixed text-left border-collapse min-w-[700px]">
                  <thead>
                    <tr className="border-b border-border/60 text-muted-foreground font-extrabold text-[11px] uppercase tracking-wider">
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
                  <tbody className="divide-y divide-border/40 text-foreground text-sm">
                    {filteredCalendarItems.map((item) => (
                      <tr
                        key={item.id}
                        className="hover:bg-secondary/20 hover:translate-x-0.5 transition-all duration-300 group"
                      >
                        <td className="py-4 pl-2 font-bold text-muted-foreground group-hover:text-foreground transition-colors">
                          {item.date}
                          {item.time && <span className="block text-[10px] text-muted-foreground font-semibold font-mono mt-0.5">{item.time} UTC</span>}
                        </td>
                        <td className="py-4 font-extrabold text-foreground group-hover:text-primary transition-colors">
                          {calendarSubTab === "Holiday Calendar"
                            ? item.exchange
                            : calendarSubTab === "Economic Calendar"
                              ? item.event
                              : item.stockName}
                        </td>
                        <td className="py-4">
                          <span
                            className={`inline-flex items-center rounded-md px-2.5 py-0.5 text-xs font-semibold ${
                              item.event === "Dividend"
                                ? "bg-purple-500/10 text-purple-600 dark:text-purple-400 border border-purple-500/20"
                                : item.event === "Split" || item.event === "Bonus"
                                  ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20"
                                  : item.event === "Board Meeting"
                                    ? "bg-amber-500/10 text-amber-600 dark:text-amber-400 border border-amber-500/20"
                                    : item.event === "Market Closed" || item.status === "Market Closed"
                                      ? "bg-rose-500/10 text-rose-600 dark:text-rose-400 border border-rose-500/20"
                                      : "bg-primary/10 text-primary border border-primary/20"
                            }`}
                          >
                            {item.event}
                          </span>
                        </td>
                        <td className="py-4 font-mono">
                          {calendarSubTab === "Holiday Calendar" ? (
                            <span className="text-rose-500 font-extrabold">{item.status}</span>
                          ) : calendarSubTab === "Economic Calendar" ? (
                            <div className="flex flex-col">
                              <span className="text-foreground font-bold">F: {item.forecast}</span>
                              <span className="text-muted-foreground text-[10px]">P: {item.previous}</span>
                            </div>
                          ) : (
                            <div className="flex items-center gap-1.5">
                              <span className="text-foreground font-extrabold">₹{item.price}</span>
                              <span className="text-[11px] font-bold text-emerald-500">
                                {item.change}
                              </span>
                            </div>
                          )}
                        </td>
                        <td className="py-4 pr-2 text-muted-foreground font-medium">
                          {item.details}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {/* Mobile List View */}
              <div className="md:hidden space-y-4">
                {paginatedCalendarItems.map((item) => (
                  <div
                    key={item.id}
                    className="p-4 rounded-xl bg-card border border-border flex flex-col gap-3 shadow-sm text-left"
                  >
                    <div className="flex items-center justify-between border-b border-border/60 pb-2">
                      <span className="text-xs font-bold text-muted-foreground">{item.date}</span>
                      <span
                        className={`inline-flex items-center rounded-md px-2 py-0.5 text-[10px] font-semibold ${
                          item.event === "Dividend"
                            ? "bg-purple-500/10 text-purple-600 dark:text-purple-400 border border-purple-500/20"
                            : item.event === "Split" || item.event === "Bonus"
                              ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20"
                              : item.event === "Board Meeting"
                                ? "bg-amber-500/10 text-amber-600 dark:text-amber-400 border border-amber-500/20"
                                : item.event === "Market Closed" || item.status === "Market Closed"
                                  ? "bg-rose-500/10 text-rose-600 dark:text-rose-400 border border-rose-500/20"
                                  : "bg-primary/10 text-primary border border-primary/20"
                        }`}
                      >
                        {item.event}
                      </span>
                    </div>

                    <div className="flex flex-col gap-1">
                      <span className="text-xs text-muted-foreground font-bold uppercase tracking-wider">
                        {calendarSubTab === "Holiday Calendar" ? "Exchange" : "Name"}
                      </span>
                      <span className="text-sm font-extrabold text-foreground">
                        {calendarSubTab === "Holiday Calendar"
                          ? item.exchange
                          : calendarSubTab === "Economic Calendar"
                            ? item.event
                            : item.stockName}
                      </span>
                    </div>

                    <div className="grid grid-cols-2 gap-3 bg-secondary/35 p-2.5 rounded-lg border border-border">
                      <div className="flex flex-col">
                        <span className="text-[10px] text-muted-foreground font-bold uppercase">
                          {calendarSubTab === "Holiday Calendar" ? "Status" : calendarSubTab === "Economic Calendar" ? "Forecast" : "Price"}
                        </span>
                        <span className="text-xs font-extrabold font-mono text-foreground">
                          {calendarSubTab === "Holiday Calendar"
                            ? item.status
                            : calendarSubTab === "Economic Calendar"
                              ? item.forecast
                              : `₹${item.price}`}
                        </span>
                      </div>
                      <div className="flex flex-col">
                        <span className="text-[10px] text-muted-foreground font-bold uppercase">
                          {calendarSubTab === "Holiday Calendar" ? "Clearance" : calendarSubTab === "Economic Calendar" ? "Previous" : "Change"}
                        </span>
                        <span className="text-xs font-extrabold font-mono text-muted-foreground">
                          {calendarSubTab === "Holiday Calendar"
                            ? "T+1"
                            : calendarSubTab === "Economic Calendar"
                              ? item.previous
                              : item.change}
                        </span>
                      </div>
                    </div>

                    <div className="flex flex-col gap-1">
                      <span className="text-[10px] text-muted-foreground font-bold uppercase">Details</span>
                      <p className="text-xs text-muted-foreground leading-relaxed font-medium">{item.details}</p>
                    </div>
                  </div>
                ))}

                {/* Mobile Pagination Controls */}
                {totalCalendarPages > 1 && (
                  <div className="flex items-center justify-between pt-4 mt-6 border-t border-border/60">
                    <button
                      disabled={calendarPage === 1}
                      onClick={() => setCalendarPage((prev) => Math.max(prev - 1, 1))}
                      className="flex items-center gap-1.5 px-4 py-2.5 rounded-xl text-xs font-bold transition-all border border-border bg-card text-foreground hover:bg-secondary active:scale-95 disabled:opacity-50 disabled:cursor-not-allowed shadow-sm select-none"
                    >
                      <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M15 19l-7-7 7-7" />
                      </svg>
                      Prev
                    </button>
                    <span className="text-xs font-extrabold text-muted-foreground">
                      Page {calendarPage} of {totalCalendarPages}
                    </span>
                    <button
                      disabled={calendarPage === totalCalendarPages}
                      onClick={() => setCalendarPage((prev) => Math.min(prev + 1, totalCalendarPages))}
                      className="flex items-center gap-1.5 px-4 py-2.5 rounded-xl text-xs font-bold transition-all border border-border bg-card text-foreground hover:bg-secondary active:scale-95 disabled:opacity-50 disabled:cursor-not-allowed shadow-sm select-none"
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
            <div className="py-12 text-center text-muted-foreground font-bold">
              No calendar events matching the selected filters.
            </div>
          )
        ) : (
          /* Live News Sub-View */
          filteredNewsItems.length > 0 ? (
            <div className="w-full">
              {/* Desktop News View */}
              <div className="hidden md:grid md:grid-cols-2 lg:grid-cols-3 gap-6">
                {filteredNewsItems.map((story) => (
                  <div
                    key={story.id}
                    className="group relative flex flex-col justify-between p-5 rounded-2xl bg-card border border-border hover:border-primary/30 transition-all duration-300 hover:-translate-y-1 shadow-sm hover:shadow-md text-left"
                  >
                    <div>
                      <div className="flex items-center justify-between gap-3 mb-4">
                        <div className="flex items-center gap-2 text-xs font-bold text-muted-foreground">
                          <span className="text-foreground uppercase tracking-wider">{story.source}</span>
                          <span>•</span>
                          <span>{story.time}</span>
                        </div>

                        <span
                          className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[10px] font-extrabold border ${
                            story.sentiment === "Bullish"
                              ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/20"
                              : story.sentiment === "Bearish"
                                ? "bg-rose-500/10 text-rose-600 dark:text-rose-400 border-rose-500/20"
                                : "bg-secondary text-muted-foreground border-border"
                          }`}
                        >
                          {story.sentiment === "Bullish" ? "📈 Bullish" : story.sentiment === "Bearish" ? "📉 Bearish" : "⚖️ Neutral"}
                        </span>
                      </div>

                      <h3 className="text-base font-extrabold text-foreground leading-snug group-hover:text-primary transition-colors duration-300">
                        {story.title}
                      </h3>

                      <p className="mt-3 text-xs text-muted-foreground leading-relaxed font-medium">
                        {story.summary}
                      </p>
                    </div>

                    <div className="flex items-center justify-between mt-5 pt-3 border-t border-border w-full">
                      <span className="text-[10px] font-extrabold uppercase tracking-widest text-muted-foreground">
                        {story.category}
                      </span>
                      <button
                        onClick={() => setActiveNewsStory(story)}
                        className="text-xs font-extrabold text-primary hover:text-primary/80 transition-colors flex items-center gap-1 group-hover:translate-x-0.5 cursor-pointer bg-transparent border-none p-0 outline-none"
                      >
                        Read full report
                        <span>&rarr;</span>
                      </button>
                    </div>
                  </div>
                ))}
              </div>

              {/* Mobile News View */}
              <div className="md:hidden flex flex-col gap-6">
                {paginatedNewsItems.map((story) => (
                  <div
                    key={story.id}
                    className="group relative flex flex-col justify-between p-5 rounded-2xl bg-card border border-border hover:border-primary/30 transition-all duration-300 hover:-translate-y-1 shadow-sm hover:shadow-md text-left"
                  >
                    <div>
                      <div className="flex items-center justify-between gap-3 mb-4">
                        <div className="flex items-center gap-2 text-xs font-bold text-muted-foreground">
                          <span className="text-foreground uppercase tracking-wider">{story.source}</span>
                          <span>•</span>
                          <span>{story.time}</span>
                        </div>

                        <span
                          className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[10px] font-extrabold border ${
                            story.sentiment === "Bullish"
                              ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/20"
                              : story.sentiment === "Bearish"
                                ? "bg-rose-500/10 text-rose-600 dark:text-rose-400 border-rose-500/20"
                                : "bg-secondary text-muted-foreground border-border"
                          }`}
                        >
                          {story.sentiment === "Bullish" ? "📈 Bullish" : story.sentiment === "Bearish" ? "📉 Bearish" : "⚖️ Neutral"}
                        </span>
                      </div>

                      <h3 className="text-base font-extrabold text-foreground leading-snug group-hover:text-primary transition-colors duration-300">
                        {story.title}
                      </h3>

                      <p className="mt-3 text-xs text-muted-foreground leading-relaxed font-medium">
                        {story.summary}
                      </p>
                    </div>

                    <div className="flex items-center justify-between mt-5 pt-3 border-t border-border w-full">
                      <span className="text-[10px] font-extrabold uppercase tracking-widest text-muted-foreground">
                        {story.category}
                      </span>
                      <button
                        onClick={() => setActiveNewsStory(story)}
                        className="text-xs font-extrabold text-primary hover:text-primary/80 transition-colors flex items-center gap-1 group-hover:translate-x-0.5 cursor-pointer bg-transparent border-none p-0 outline-none"
                      >
                        Read full report
                        <span>&rarr;</span>
                      </button>
                    </div>
                  </div>
                ))}

                {/* Mobile Pagination Controls */}
                {totalNewsPages > 1 && (
                  <div className="flex items-center justify-between pt-4 mt-2 border-t border-border/60">
                    <button
                      disabled={newsPage === 1}
                      onClick={() => setNewsPage((prev) => Math.max(prev - 1, 1))}
                      className="flex items-center gap-1.5 px-4 py-2.5 rounded-xl text-xs font-bold transition-all border border-border bg-card text-foreground hover:bg-secondary active:scale-95 disabled:opacity-50 disabled:cursor-not-allowed shadow-sm select-none"
                    >
                      <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M15 19l-7-7 7-7" />
                      </svg>
                      Prev
                    </button>
                    <span className="text-xs font-extrabold text-muted-foreground">
                      Page {newsPage} of {totalNewsPages}
                    </span>
                    <button
                      disabled={newsPage === totalNewsPages}
                      onClick={() => setNewsPage((prev) => Math.min(prev + 1, totalNewsPages))}
                      className="flex items-center gap-1.5 px-4 py-2.5 rounded-xl text-xs font-bold transition-all border border-border bg-card text-foreground hover:bg-secondary active:scale-95 disabled:opacity-50 disabled:cursor-not-allowed shadow-sm select-none"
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
            <div className="py-12 text-center text-muted-foreground font-bold">
              No news items matching the selected filters.
            </div>
          )
        )}
      </div>

      {/* Premium News Detail Modal */}
      {activeNewsStory && (
        <div className="fixed inset-0 z-[100] flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-sm animate-fade-in">
          {/* Custom modal style keyframes inline */}
          <style dangerouslySetInnerHTML={{
            __html: `
              @keyframes fadeIn {
                from { opacity: 0; }
                to { opacity: 1; }
              }
              @keyframes scaleUp {
                from { opacity: 0; transform: scale(0.96); }
                to { opacity: 1; transform: scale(1); }
              }
              .animate-fade-in {
                animation: fadeIn 0.18s ease-out forwards;
              }
              .animate-scale-up {
                animation: scaleUp 0.22s cubic-bezier(0.16, 1, 0.3, 1) forwards;
              }
            `
          }} />
          <div className="relative w-full max-w-2xl bg-card rounded-2xl border border-border shadow-2xl p-6 md:p-8 flex flex-col gap-4 animate-scale-up text-left text-foreground">
            {/* Close Button */}
            <button
              onClick={() => setActiveNewsStory(null)}
              className="absolute top-4 right-4 text-muted-foreground hover:text-foreground transition-colors p-1.5 rounded-lg hover:bg-secondary cursor-pointer border-none outline-none bg-transparent"
              aria-label="Close modal"
            >
              <svg className="w-5 h-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
              </svg>
            </button>

            {/* Header info */}
            <div className="flex items-center gap-3">
              <span className="text-xs font-extrabold text-foreground uppercase tracking-widest bg-secondary px-2.5 py-1 rounded-md border border-border">
                {activeNewsStory.source}
              </span>
              <span className="text-xs text-muted-foreground font-bold">{activeNewsStory.time}</span>
              <span
                className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[10px] font-extrabold border ${
                  activeNewsStory.sentiment === "Bullish"
                    ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/20"
                    : activeNewsStory.sentiment === "Bearish"
                      ? "bg-rose-500/10 text-rose-600 dark:text-rose-400 border-rose-500/20"
                      : "bg-secondary text-muted-foreground border-border"
                }`}
              >
                {activeNewsStory.sentiment === "Bullish" ? "📈 Bullish" : activeNewsStory.sentiment === "Bearish" ? "📉 Bearish" : "⚖️ Neutral"}
              </span>
            </div>

            {/* Title */}
            <h3 className="text-xl md:text-2xl font-black text-foreground leading-snug pr-8 mt-2">
              {activeNewsStory.title}
            </h3>

            {/* Sub-header / Category */}
            <div className="flex items-center justify-between text-xs font-bold text-muted-foreground border-b border-border/60 pb-3">
              <span>Category: <span className="text-foreground">{activeNewsStory.category}</span></span>
              <span>Sector: <span className="text-foreground">{activeNewsStory.sector}</span></span>
            </div>

            {/* Article Content */}
            <div className="text-muted-foreground text-sm md:text-base leading-relaxed font-medium overflow-y-auto max-h-[300px] pr-2 space-y-4 my-2">
              <p className="font-extrabold text-foreground">{activeNewsStory.summary}</p>
              <p className="text-muted-foreground/90">{activeNewsStory.content}</p>
            </div>

            {/* Footer */}
            <div className="flex justify-end gap-3 border-t border-border pt-4 mt-2">
              <button
                onClick={() => setActiveNewsStory(null)}
                className="px-5 py-2.5 rounded-xl border border-border hover:bg-secondary text-sm font-bold text-foreground transition-colors cursor-pointer bg-card outline-none"
              >
                Close Report
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
