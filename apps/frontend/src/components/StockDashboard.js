"use client";

import React, { useState, useEffect, useRef } from "react";

// Initial stocks list with their weights and base price changes by index
const INDEX_STOCKS = {
  BANKNIFTY: [
    { name: "HDFCBANK", change: 0.85, size: 28 },
    { name: "ICICIBANK", change: 1.20, size: 23 },
    { name: "SBIN", change: -0.45, size: 12 },
    { name: "KOTAKBANK", change: 0.15, size: 10 },
    { name: "AXISBANK", change: -1.10, size: 9 },
    { name: "INDUSINDBK", change: 1.55, size: 6 },
    { name: "BANKBARODA", change: 6.67, size: 5 },
    { name: "BANDHANBNK", change: 9.60, size: 4 },
    { name: "PNB", change: 1.11, size: 3 }
  ],
  NIFTY: [
    { name: "RELIANCE", change: 1.42, size: 25 },
    { name: "TCS", change: -0.52, size: 15 },
    { name: "HDFCBANK", change: 0.85, size: 15 },
    { name: "BHARTIARTL", change: 2.31, size: 12 },
    { name: "INFY", change: -1.25, size: 10 },
    { name: "ICICIBANK", change: 1.20, size: 10 },
    { name: "L&T", change: 0.90, size: 7 },
    { name: "ITC", change: -0.30, size: 6 }
  ],
  SENSEX: [
    { name: "RELIANCE", change: 1.42, size: 28 },
    { name: "TCS", change: -0.52, size: 18 },
    { name: "HDFCBANK", change: 0.85, size: 16 },
    { name: "INFY", change: -1.25, size: 12 },
    { name: "ICICIBANK", change: 1.20, size: 10 },
    { name: "ITC", change: -0.30, size: 8 },
    { name: "L&T", change: 0.90, size: 8 }
  ],
  FINNIFTY: [
    { name: "HDFCBANK", change: 0.85, size: 30 },
    { name: "ICICIBANK", change: 1.20, size: 25 },
    { name: "SBIN", change: -0.45, size: 15 },
    { name: "KOTAKBANK", change: 0.15, size: 15 },
    { name: "BAJFINANCE", change: -2.10, size: 10 },
    { name: "CHOLAFIN", change: 3.40, size: 5 }
  ],
  MIDCAP: [
    { name: "MAXHEALTH", change: 4.20, size: 20 },
    { name: "FEDERALBNK", change: 1.80, size: 20 },
    { name: "TATAELXSI", change: -2.40, size: 18 },
    { name: "POLYCAB", change: 3.10, size: 15 },
    { name: "PERSISTENT", change: 0.50, size: 15 },
    { name: "COFORGE", change: -1.80, size: 12 }
  ]
};

// Generate realistic initial candlestick series data
function generateInitialCandles(indexName, count = 28) {
  let basePrice = 51200;
  if (indexName === "NIFTY") basePrice = 23450;
  if (indexName === "FINNIFTY") basePrice = 22000;
  if (indexName === "MIDCAP") basePrice = 11700;
  if (indexName === "SENSEX") basePrice = 76900;

  const data = [];
  const now = new Date();

  for (let i = count; i > 0; i--) {
    const time = new Date(now.getTime() - i * 3 * 60 * 1000); // 3m spacing
    const timeStr = time.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

    const change = (Math.random() - 0.46) * (basePrice * 0.0018);
    const open = basePrice;
    const close = basePrice + change;
    const high = Math.max(open, close) + Math.random() * (basePrice * 0.0008);
    const low = Math.min(open, close) - Math.random() * (basePrice * 0.0008);
    const volume = Math.floor(Math.random() * 600000) + 150000;

    data.push({
      date: timeStr,
      open: parseFloat(open.toFixed(2)),
      high: parseFloat(high.toFixed(2)),
      low: parseFloat(low.toFixed(2)),
      close: parseFloat(close.toFixed(2)),
      volume: volume
    });

    basePrice = close;
  }
  return data;
}

const TRADINGVIEW_SYMBOLS = {
  NIFTY: "OANDA:IN50USD",         // Tracks Nifty 50 index price exactly, loads directly
  BANKNIFTY: "NYSE:HDB",          // HDFC Bank ADR (largest BankNifty component), loads directly
  FINNIFTY: "NYSE:IBN",           // ICICI Bank ADR (leading financials constituent), loads directly
  MIDCAP: "NYSE:EPI",             // WisdomTree India ETF (broad Indian market tracker), loads directly
  SENSEX: "NYSE:INDA"             // iShares MSCI India ETF (tracks major large-cap indices), loads directly
};

const timeframeToInterval = (tf) => {
  if (tf === "1m") return "1";
  if (tf === "3m") return "3";
  if (tf === "5m") return "5";
  if (tf === "15m") return "15";
  return "3";
};

export function StockDashboard() {
  const [mounted, setMounted] = useState(false);
  const [activeTab, setActiveTab] = useState("BANKNIFTY");
  const [timeframe, setTimeframe] = useState("3m");
  const [expiry, setExpiry] = useState("Jun-25 mo");

  // Dashboard state values
  const [candles, setCandles] = useState([]);
  const [sentiment, setSentiment] = useState(68); // 0 to 100
  const [pcr, setPcr] = useState(1.15); // 0.5 to 1.8 range
  const [stocks, setStocks] = useState([]);

  // Active hover details
  const [hoveredStock, setHoveredStock] = useState(null);

  const containerId = "tradingview_chart_container";

  useEffect(() => {
    let tvWidget = null;

    const initWidget = () => {
      const container = document.getElementById(containerId);
      if (container) {
        container.innerHTML = ""; // Clear previous widget if any
      }

      if (typeof window !== "undefined" && window.TradingView) {
        tvWidget = new window.TradingView.widget({
          autosize: true,
          symbol: TRADINGVIEW_SYMBOLS[activeTab] || "NSE:NIFTY",
          interval: timeframeToInterval(timeframe),
          timezone: "Asia/Kolkata",
          theme: "light",
          style: "1",
          locale: "en",
          enable_publishing: false,
          hide_side_toolbar: false,
          allow_symbol_change: true,
          container_id: containerId,
        });
      }
    };

    const scriptId = "tradingview-widget-script";
    let script = document.getElementById(scriptId);

    if (!script) {
      script = document.createElement("script");
      script.id = scriptId;
      script.src = "https://s3.tradingview.com/tv.js";
      script.type = "text/javascript";
      script.onload = initWidget;
      document.head.appendChild(script);
    } else {
      if (window.TradingView) {
        initWidget();
      } else {
        script.addEventListener("load", initWidget);
      }
    }

    return () => {
      if (script) {
        script.removeEventListener("load", initWidget);
      }
    };
  }, [activeTab, timeframe]);

  // Initialize data on mounting and index tab changes
  useEffect(() => {
    setMounted(true);
    const initialCandles = generateInitialCandles(activeTab, 28);
    setCandles(initialCandles);

    // Initial values
    if (activeTab === "BANKNIFTY") {
      setSentiment(72);
      setPcr(1.24);
    } else if (activeTab === "NIFTY") {
      setSentiment(58);
      setPcr(1.08);
    } else if (activeTab === "SENSEX") {
      setSentiment(60);
      setPcr(1.10);
    } else if (activeTab === "FINNIFTY") {
      setSentiment(65);
      setPcr(1.18);
    } else {
      setSentiment(48);
      setPcr(0.92);
    }

    setStocks(INDEX_STOCKS[activeTab] || []);
  }, [activeTab]);

  // Live simulation tick updates
  useEffect(() => {
    if (!mounted || candles.length === 0) return;

    const interval = setInterval(() => {
      setCandles((prevCandles) => {
        if (prevCandles.length === 0) return prevCandles;
        const next = [...prevCandles];
        const lastIndex = next.length - 1;
        const last = next[lastIndex];

        // Fluctuate price
        const spread = last.close * 0.0004;
        const tick = (Math.random() - 0.48) * spread;
        const newClose = parseFloat((last.close + tick).toFixed(2));
        const newHigh = parseFloat(Math.max(last.high, newClose).toFixed(2));
        const newLow = parseFloat(Math.min(last.low, newClose).toFixed(2));
        const newVol = last.volume + Math.floor(Math.random() * 5000);

        next[lastIndex] = {
          ...last,
          close: newClose,
          high: newHigh,
          low: newLow,
          volume: newVol
        };

        // Occasionally (approx every 15s) push a new candle
        if (Math.random() > 0.88) {
          const now = new Date();
          const timeStr = now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

          next.shift(); // remove oldest
          next.push({
            date: timeStr,
            open: newClose,
            high: newClose,
            low: newClose,
            close: newClose,
            volume: Math.floor(Math.random() * 400000) + 100000
          });
        }

        return next;
      });

      // Update Sentiment & PCR slowly
      setSentiment((prev) => {
        const drift = (Math.random() - 0.5) * 2;
        return Math.max(10, Math.min(90, Math.round(prev + drift)));
      });

      setPcr((prev) => {
        const drift = (Math.random() - 0.5) * 0.03;
        return parseFloat(Math.max(0.6, Math.min(1.7, prev + drift)).toFixed(2));
      });

      // Update stock changes slightly
      setStocks((prevStocks) =>
        prevStocks.map((s) => {
          const drift = (Math.random() - 0.48) * 0.15;
          return {
            ...s,
            change: parseFloat((s.change + drift).toFixed(2))
          };
        })
      );
    }, 1500);

    return () => clearInterval(interval);
  }, [mounted, candles]);

  // Compute metrics from current candle data
  const currentPrice = candles.length > 0 ? candles[candles.length - 1].close : 0;
  const initialPrice = candles.length > 0 ? candles[0].open : 0;
  const priceChangeVal = parseFloat((currentPrice - initialPrice).toFixed(2));
  const priceChangePercent = parseFloat(((priceChangeVal / (initialPrice || 1)) * 100).toFixed(2));

  // Determine sentiment zones and labels
  const getSentimentText = (val) => {
    if (val < 25) return "Strong Sell";
    if (val < 45) return "Sell";
    if (val < 55) return "Neutral";
    if (val < 75) return "Buy";
    return "Strong Buy";
  };

  const getPcrText = (val) => {
    if (val < 0.8) return "Strong Sell";
    if (val < 0.95) return "Sell";
    if (val < 1.05) return "Neutral";
    if (val < 1.3) return "Buy";
    return "Strong Buy";
  };



  return (
    <div
      className="w-full relative z-20 border-t border-slate-100"
      style={{
        backgroundColor: "#f8fafc",
        backgroundImage: "radial-gradient(#cbd5e1 1.2px, transparent 1.2px)",
        backgroundSize: "24px 24px"
      }}
    >
      {/* Soft ambient glow behind the dashboard */}
      <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[80%] h-[80%] bg-blue-500/5 rounded-full blur-[120px] pointer-events-none z-0" />

      <section className="relative w-full max-w-7xl mx-auto px-4 py-12 md:py-20 z-10" style={{ border: "none", borderWidth: 0, outline: "none" }}>
        <div className="text-center mb-8 max-w-2xl mx-auto">
          <span className="inline-flex items-center gap-2 rounded-full border border-primary/20 bg-primary/5 px-3 py-1 text-xs font-semibold uppercase tracking-wider text-primary">
            <span className="h-1.5 w-1.5 rounded-full bg-primary animate-pulse" />
            Live Interactive Feed
          </span>
          <h2 className="mt-3 text-balance text-3xl font-extrabold tracking-tight text-foreground sm:text-4xl">
            Real-Time Markets Dashboard
          </h2>
          <p className="mt-3 text-sm text-muted-foreground">
            Track index movements, options sentiment flow, and weight distributions in one unified and seamless interface.
          </p>
        </div>

        {/* Main Dashboard Panel */}
        <div className="flex bg-card rounded-2xl border border-border shadow-xl overflow-hidden min-h-[580px] w-full">
          {/* Left Vertical Sidebar */}
          <div className="hidden sm:flex flex-col items-center justify-between py-6 w-16 border-r border-border bg-slate-50/50">
            <div className="flex flex-col gap-6 items-center">
              {/* Top Active App Icon */}
              <div className="h-9 w-9 rounded-lg bg-primary/10 flex items-center justify-center text-primary shadow-sm">
                <svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                  <path strokeLinecap="round" strokeLinejoin="round" d="M7 12l3-3 3 3 4-4M8 21h8a2 2 0 002-2V5a2 2 0 00-2-2H8a2 2 0 00-2 2v14a2 2 0 002 2z" />
                </svg>
              </div>

              {/* Nav Icons */}
              <div className="flex flex-col gap-5 text-muted-foreground/60">
                <button className="h-8 w-8 rounded-md flex items-center justify-center hover:bg-slate-200/50 hover:text-foreground transition-all cursor-pointer">
                  <svg className="h-4.5 w-4.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                    <path strokeLinecap="round" strokeLinejoin="round" d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2m0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 002 2h2a2 2 0 002-2" />
                  </svg>
                </button>
                <button className="h-8 w-8 rounded-md flex items-center justify-center hover:bg-slate-200/50 hover:text-foreground transition-all cursor-pointer">
                  <svg className="h-4.5 w-4.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                    <path strokeLinecap="round" strokeLinejoin="round" d="M12 11c0 3.517-1.009 6.799-2.753 9.571m-3.44-2.04l.054-.09A13.916 13.916 0 009 11V5a2 2 0 00-2-2H5a2 2 0 00-2 2v6a13.978 13.978 0 003.07 9.043m14.07-9.043L17 9m0 0a2 2 0 100 4m0-4a2 2 0 110 4m0 0v6a2 2 0 01-2 2h-3m3 0a2 2 0 100-4m0 4a2 2 0 110-4m0 0V9m0-4a2 2 0 100 4m0-4a2 2 0 110 4" />
                  </svg>
                </button>
                <button className="h-8 w-8 rounded-md flex items-center justify-center hover:bg-slate-200/50 hover:text-foreground transition-all cursor-pointer">
                  <svg className="h-4.5 w-4.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                    <path strokeLinecap="round" strokeLinejoin="round" d="M8 7V3m8 4V3m-9 8h10M5 21h14a2 2 0 002-2V7a2 2 0 00-2-2H5a2 2 0 00-2 2v12a2 2 0 002 2z" />
                  </svg>
                </button>
                <button className="h-8 w-8 rounded-md flex items-center justify-center hover:bg-slate-200/50 hover:text-foreground transition-all cursor-pointer">
                  <svg className="h-4.5 w-4.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                    <path strokeLinecap="round" strokeLinejoin="round" d="M10.325 4.317c.426-1.756 2.924-1.756 3.35 0a1.724 1.724 0 002.573 1.066c1.543-.94 3.31.826 2.37 2.37a1.724 1.724 0 001.065 2.572c1.756.426 1.756 2.924 0 3.35a1.724 1.724 0 00-1.066 2.573c.94 1.543-.826 3.31-2.37 2.37a1.724 1.724 0 00-2.572 1.065c-.426 1.756-2.924 1.756-3.35 0a1.724 1.724 0 00-2.573-1.066c-1.543.94-3.31-.826-2.37-2.37a1.724 1.724 0 00-1.065-2.572c-1.756-.426-1.756-2.924 0-3.35a1.724 1.724 0 001.066-2.574c-.94-1.543.826-3.31 2.37-2.37.996.608 2.296.07 2.572-1.065z" />
                    <path strokeLinecap="round" strokeLinejoin="round" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
                  </svg>
                </button>
              </div>
            </div>

            {/* Bottom Profile icon */}
            <div className="h-8 w-8 rounded-full bg-slate-200 border border-slate-300 flex items-center justify-center text-xs font-bold text-slate-600">
              TR
            </div>
          </div>

          {/* Dashboard Main Workspace */}
          <div className="flex-1 flex flex-col p-4 md:p-6 overflow-hidden">
            {/* Dashboard Header Bar */}
            <div className="flex flex-col lg:flex-row lg:items-center justify-between pb-4 border-b border-border gap-4">
              {/* Index Tabs selector */}
              <div className="flex flex-wrap items-center gap-1.5">
                {["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCAP", "SENSEX"].map((tab) => {
                  const isActive = tab === activeTab;
                  return (
                    <button
                      key={tab}
                      onClick={() => setActiveTab(tab)}
                      className={`px-3 py-1.5 text-xs font-bold rounded-lg border transition-all cursor-pointer ${isActive
                        ? "bg-primary/10 text-primary border-primary/30 font-extrabold shadow-sm"
                        : "bg-transparent text-muted-foreground border-border hover:bg-slate-100 hover:text-foreground"
                        }`}
                    >
                      {tab}
                    </button>
                  );
                })}
              </div>

              {/* Time / Expiry / Info selectors */}
              <div className="flex flex-wrap items-center gap-3 self-end lg:self-auto">
                <div className="flex items-center gap-1.5 text-[11px] font-bold text-slate-500">
                  <span>Time</span>
                  <select
                    value={timeframe}
                    onChange={(e) => setTimeframe(e.target.value)}
                    className="bg-slate-100/80 border border-slate-200 rounded-md px-1.5 py-1 text-slate-800 text-[11px] font-bold outline-none"
                  >
                    <option value="1m">1m</option>
                    <option value="3m">3m</option>
                    <option value="5m">5m</option>
                    <option value="15m">15m</option>
                  </select>
                </div>

                <div className="flex items-center gap-1.5 text-[11px] font-bold text-slate-500">
                  <span>Expiry</span>
                  <select
                    value={expiry}
                    onChange={(e) => setExpiry(e.target.value)}
                    className="bg-slate-100/80 border border-slate-200 rounded-md px-1.5 py-1 text-slate-800 text-[11px] font-bold outline-none"
                  >
                    <option value="Jun-25 mo">Jun-25 mo</option>
                    <option value="Jun-25 wk">Jun-25 wk</option>
                    <option value="Jul-25 mo">Jul-25 mo</option>
                  </select>
                </div>

                {/* Glowing LIVE dot */}
                <div className="flex items-center gap-1.5 rounded-full px-2 py-0.5 border border-emerald-200 bg-emerald-50 text-[10px] font-extrabold text-emerald-600">
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-500 animate-live-pulse" />
                  LIVE
                </div>
              </div>
            </div>

            {/* Grid Layout of the Dashboard */}
            <div className="grid grid-cols-1 lg:grid-cols-[1.6fr_1fr] gap-6 mt-6 flex-1">
              {/* Left Side: Candlestick stock chart */}
              <div className="flex flex-col border border-border bg-slate-50/30 rounded-xl p-4 min-h-[350px] lg:min-h-auto relative">
                <div className="flex items-center justify-between mb-4">
                  <div>
                    <h3 className="text-sm font-bold text-slate-800">
                      {activeTab === "BANKNIFTY"
                        ? "Nifty Bank Index"
                        : activeTab === "NIFTY"
                          ? "Nifty 50 Index"
                          : activeTab === "SENSEX"
                            ? "BSE Sensex"
                            : activeTab === "FINNIFTY"
                              ? "Nifty Financial Services"
                              : "Nifty Midcap Select"}
                    </h3>
                    <p className="text-[10px] text-muted-foreground font-semibold">Ticking at {timeframe} interval</p>
                  </div>

                  {/* Real-time Ticker Value */}
                  <div className="text-right">
                    <div className="text-base font-black font-mono tracking-tight text-slate-800">
                      {currentPrice.toLocaleString("en-IN", { minimumFractionDigits: 2 })}
                    </div>
                    <div className={`text-xs font-bold font-mono ${priceChangeVal >= 0 ? "text-emerald-500" : "text-rose-500"}`}>
                      {priceChangeVal >= 0 ? "+" : ""}
                      {priceChangeVal.toLocaleString("en-IN", { minimumFractionDigits: 2 })} ({priceChangePercent >= 0 ? "+" : ""}
                      {priceChangePercent}%)
                    </div>
                  </div>
                </div>

                {/* TradingView Advanced Chart Widget */}
                <div className="flex-1 w-full relative min-h-[350px] rounded-xl overflow-hidden border border-slate-200 bg-white">
                  <div id="tradingview_chart_container" className="w-full h-full" />
                </div>

                {/* Legend metric bar */}
                <div className="flex justify-between text-[10px] text-slate-500 font-bold border-t border-border mt-3 pt-3">
                  <span>Avg Volume: 382.4K</span>
                  <span>PE Ratio: 24.8</span>
                  <span>M-Cap Weight: 100%</span>
                </div>
              </div>

              {/* Right Side: Dials & Money Flux */}
              <div className="flex flex-col gap-6">
                {/* Top Row: Two Sentiment / PCR Gauges */}
                <div className="grid grid-cols-2 gap-4">
                  {/* Sentiment Dial */}
                  <div className="border border-border bg-slate-50/20 rounded-xl p-3.5 flex flex-col items-center relative">
                    <div className="flex items-center gap-1 self-start mb-2">
                      <span className="text-[11px] font-bold text-slate-600">Sentiment Dial</span>
                      <span className="group relative cursor-pointer text-slate-400">
                        <svg className="h-3 w-3" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                          <path strokeLinecap="round" strokeLinejoin="round" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
                        </svg>
                        {/* Tooltip */}
                        <span className="absolute bottom-4 left-1/2 -translate-x-1/2 scale-0 group-hover:scale-100 transition-all bg-slate-800 text-white text-[9px] p-1.5 rounded shadow-lg w-28 text-center leading-normal z-35 font-semibold">
                          Aggregated live option & volume buyer sentiment.
                        </span>
                      </span>
                    </div>

                    {/* SVG Gauge */}
                    <div className="relative w-full h-24 mt-2 flex justify-center overflow-hidden">
                      <svg className="w-32 h-24" viewBox="0 0 120 88">
                        <defs>
                          {/* Sentiment Arc Gradient: Red (Sell) -> Gray -> Green (Buy) */}
                          <linearGradient id="sentimentGrad" x1="0" y1="0" x2="1" y2="0">
                            <stop offset="0%" stopColor="#fca5a5" /> {/* Red */}
                            <stop offset="35%" stopColor="#fde047" /> {/* Yellow */}
                            <stop offset="65%" stopColor="#a7f3d0" /> {/* Green-teal */}
                            <stop offset="100%" stopColor="#3b82f6" /> {/* Blue */}
                          </linearGradient>
                        </defs>

                        {/* Meter Arc */}
                        <path
                          d="M 15,65 A 45,45 0 0,1 105,65"
                          fill="none"
                          stroke="#e2e8f0"
                          strokeWidth="8"
                          strokeLinecap="round"
                        />
                        <path
                          d="M 15,65 A 45,45 0 0,1 105,65"
                          fill="none"
                          stroke="url(#sentimentGrad)"
                          strokeWidth="8"
                          strokeLinecap="round"
                          strokeDasharray="142"
                          strokeDashoffset={142 - (142 * sentiment) / 100}
                          style={{ transition: "stroke-dashoffset 0.8s cubic-bezier(0.4, 0, 0.2, 1)" }}
                        />

                        {/* Labels */}
                        <text x="12" y="60" fontSize="6.5" fill="#f87171" fontWeight="800" textAnchor="end">SELL</text>
                        <text x="60" y="16" fontSize="6.5" fill="#64748b" fontWeight="800" textAnchor="middle">NEUTRAL</text>
                        <text x="108" y="60" fontSize="6.5" fill="#3b82f6" fontWeight="800" textAnchor="start">BUY</text>

                        {/* Needle Pointer */}
                        <g
                          transform={`translate(60, 65) rotate(${180 * (sentiment / 100) - 90})`}
                          style={{ transition: "transform 0.8s cubic-bezier(0.4, 0, 0.2, 1)" }}
                        >
                          <line x1="0" y1="0" x2="0" y2="-44" stroke="#334155" strokeWidth="2.5" strokeLinecap="round" />
                          <circle cx="0" cy="0" r="4" fill="#1e293b" stroke="#ffffff" strokeWidth="1" />
                        </g>

                        {/* Pivot Cover */}
                        <circle cx="60" cy="65" r="3.5" fill="#334155" />

                        {/* Numeric Sentiment */}
                        <text
                          x="60"
                          y="77"
                          fill="#1e293b"
                          fontSize="9.5"
                          fontWeight="900"
                          fontFamily="var(--font-sans)"
                          textAnchor="middle"
                        >
                          {sentiment}%
                        </text>
                        <text
                          x="60"
                          y="85"
                          fill="#64748b"
                          fontSize="6"
                          fontWeight="800"
                          fontFamily="var(--font-sans)"
                          textAnchor="middle"
                          letterSpacing="0.03em"
                        >
                          {getSentimentText(sentiment).toUpperCase()}
                        </text>
                      </svg>
                    </div>
                  </div>

                  {/* PCR Dial */}
                  <div className="border border-border bg-slate-50/20 rounded-xl p-3.5 flex flex-col items-center relative">
                    <div className="flex items-center gap-1 self-start mb-2">
                      <span className="text-[11px] font-bold text-slate-600">PCR Flow</span>
                      <span className="group relative cursor-pointer text-slate-400">
                        <svg className="h-3 w-3" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                          <path strokeLinecap="round" strokeLinejoin="round" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
                        </svg>
                        {/* Tooltip */}
                        <span className="absolute bottom-4 left-1/2 -translate-x-1/2 scale-0 group-hover:scale-100 transition-all bg-slate-800 text-white text-[9px] p-1.5 rounded shadow-lg w-28 text-center leading-normal z-35 font-semibold">
                          Put-Call Ratio (PCR). Ratios &gt; 1.0 signal bullish bias.
                        </span>
                      </span>
                    </div>

                    {/* SVG Gauge */}
                    <div className="relative w-full h-24 mt-2 flex justify-center overflow-hidden">
                      <svg className="w-32 h-24" viewBox="0 0 120 88">
                        <defs>
                          {/* PCR Arc Gradient: Red (Bullish/Oversold) -> Blue/Green */}
                          <linearGradient id="pcrGrad" x1="0" y1="0" x2="1" y2="0">
                            <stop offset="0%" stopColor="#fca5a5" /> {/* Red */}
                            <stop offset="40%" stopColor="#fde047" /> {/* Yellow */}
                            <stop offset="70%" stopColor="#93c5fd" /> {/* Light Blue */}
                            <stop offset="100%" stopColor="#3b82f6" /> {/* Deep Blue */}
                          </linearGradient>
                        </defs>

                        {/* Meter Arc */}
                        <path
                          d="M 15,65 A 45,45 0 0,1 105,65"
                          fill="none"
                          stroke="#e2e8f0"
                          strokeWidth="8"
                          strokeLinecap="round"
                        />
                        <path
                          d="M 15,65 A 45,45 0 0,1 105,65"
                          fill="none"
                          stroke="url(#pcrGrad)"
                          strokeWidth="8"
                          strokeLinecap="round"
                          strokeDasharray="142"
                          strokeDashoffset={142 - (142 * (pcr - 0.5)) / 1.3} // Map pcr range 0.5-1.8 to 0-100%
                          style={{ transition: "stroke-dashoffset 0.8s cubic-bezier(0.4, 0, 0.2, 1)" }}
                        />

                        {/* Labels */}
                        <text x="12" y="60" fontSize="6.5" fill="#f87171" fontWeight="800" textAnchor="end">0.50</text>
                        <text x="60" y="16" fontSize="6.5" fill="#64748b" fontWeight="800" textAnchor="middle">1.15</text>
                        <text x="108" y="60" fontSize="6.5" fill="#3b82f6" fontWeight="800" textAnchor="start">1.80</text>

                        {/* Needle Pointer */}
                        <g
                          transform={`translate(60, 65) rotate(${180 * ((pcr - 0.5) / 1.3) - 90})`}
                          style={{ transition: "transform 0.8s cubic-bezier(0.4, 0, 0.2, 1)" }}
                        >
                          <line x1="0" y1="0" x2="0" y2="-44" stroke="#334155" strokeWidth="2.5" strokeLinecap="round" />
                          <circle cx="0" cy="0" r="4" fill="#1e293b" stroke="#ffffff" strokeWidth="1" />
                        </g>

                        {/* Pivot Cover */}
                        <circle cx="60" cy="65" r="3.5" fill="#334155" />

                        {/* Numeric PCR */}
                        <text
                          x="60"
                          y="77"
                          fill="#1e293b"
                          fontSize="9.5"
                          fontWeight="900"
                          fontFamily="var(--font-sans)"
                          textAnchor="middle"
                        >
                          {pcr}
                        </text>
                        <text
                          x="60"
                          y="85"
                          fill="#64748b"
                          fontSize="6"
                          fontWeight="800"
                          fontFamily="var(--font-sans)"
                          textAnchor="middle"
                          letterSpacing="0.03em"
                        >
                          {getPcrText(pcr).toUpperCase()}
                        </text>
                      </svg>
                    </div>
                  </div>
                </div>

                {/* Bottom Panel: Money Flux Treemap */}
                <div className="flex-1 border border-border bg-slate-50/20 rounded-xl p-4 flex flex-col">
                  <div className="flex items-center justify-between mb-4">
                    <div className="flex items-center gap-1">
                      <span className="text-sm font-bold text-slate-800">Money Flux</span>
                      <span className="group relative cursor-pointer text-slate-400">
                        <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                          <path strokeLinecap="round" strokeLinejoin="round" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
                        </svg>
                        {/* Tooltip */}
                        <span className="absolute bottom-4 left-1/2 -translate-x-1/2 scale-0 group-hover:scale-100 transition-all bg-slate-800 text-white text-[9px] p-2 rounded shadow-lg w-36 text-center leading-normal z-35 font-semibold">
                          Constituent weights and price changes. Sized by index weight.
                        </span>
                      </span>
                    </div>

                    <span className="text-[10px] font-bold text-slate-400">Total Flux Weight: 100%</span>
                  </div>

                  {/* Heatmap/Treemap Container Grid */}
                  <div className="grid grid-cols-6 gap-1.5 flex-1 min-h-[220px]">
                    {stocks.map((stock, idx) => {
                      const isPositive = stock.change >= 0;

                      // Col and row spans representing sizes/weights
                      let spanClass = "col-span-2 row-span-1";
                      if (idx === 0) spanClass = "col-span-3 row-span-2";
                      else if (idx === 1) spanClass = "col-span-3 row-span-2";
                      else if (idx === 2) spanClass = "col-span-2 row-span-2";
                      else if (idx === 3) spanClass = "col-span-2 row-span-1";
                      else if (idx === 4) spanClass = "col-span-2 row-span-1";

                      return (
                        <div
                          key={stock.name}
                          onMouseEnter={() => setHoveredStock(stock)}
                          onMouseLeave={() => setHoveredStock(null)}
                          className={`rounded-lg p-2.5 flex flex-col justify-between items-center text-center transition-all duration-300 relative cursor-pointer group shadow-sm border border-white/10 ${spanClass} ${isPositive
                            ? "bg-emerald-500/10 hover:bg-emerald-500/20 text-emerald-800"
                            : "bg-rose-500/10 hover:bg-rose-500/20 text-rose-800"
                            }`}
                        >
                          <div className="my-auto">
                            <div className="text-[11px] md:text-xs font-black tracking-tight group-hover:scale-105 transition-transform duration-300">
                              {stock.name}
                            </div>
                            <div className={`text-[10px] md:text-[11px] font-mono font-bold mt-0.5 ${isPositive ? "text-emerald-600" : "text-rose-600"
                              }`}>
                              {isPositive ? "+" : ""}
                              {stock.change.toFixed(2)}%
                            </div>
                          </div>

                          {/* Hover detail indicator */}
                          {hoveredStock?.name === stock.name && (
                            <div className="absolute -top-10 left-1/2 -translate-x-1/2 bg-slate-800 text-white text-[9px] py-1 px-2 rounded shadow-md z-40 w-max pointer-events-none font-bold">
                              Weight: {stock.size}% | Net: {stock.change > 0 ? "+" : ""}{stock.change}%
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
