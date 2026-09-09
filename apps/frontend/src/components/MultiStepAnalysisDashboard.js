"use client";

import React, { useState, useEffect, useCallback } from "react";
import { useIndicesWebSocket } from "@/hooks/useIndicesWebSocket";

// Historic price data for generating sparklines
const INITIAL_INDEX_HISTORY = {
  "NIFTY 50": [24520, 24550, 24510, 24580, 24620, 24600, 24630, 24650.80],
  "BANK NIFTY": [51050, 51100, 51080, 51150, 51200, 51180, 51220, 51243.15],
  "SENSEX": [80320, 80450, 80410, 80580, 80690, 80620, 80720, 80757.68],
  "INDIA VIX": [14.2, 14.5, 14.1, 14.8, 15.1, 14.9, 15.2, 15.31],
  "FINNIFTY": [23510, 23540, 23520, 23580, 23610, 23590, 23630, 23654.10]
};

// Initial sectors
const INITIAL_SECTORS = [
  { id: "it", name: "Nifty IT", change: 1.35, base: 43000 },
  { id: "bank", name: "Nifty Bank", change: 1.12, base: 51200 },
  { id: "finance", name: "Nifty Finance", change: 0.98, base: 23600 },
  { id: "pharma", name: "Nifty Pharma", change: 0.68, base: 19800 },
  { id: "fmcg", name: "Nifty FMCG", change: 0.45, base: 56000 },
  { id: "auto", name: "Nifty Auto", change: 0.35, base: 22100 },
  { id: "metal", name: "Nifty Metal", change: 0.29, base: 9200 },
  { id: "realty", name: "Nifty Realty", change: 0.15, base: 980 }
];

// Map of stocks grouped by Sector ID
const SECTOR_STOCKS = {
  it: [
    { name: "TCS", ltp: 4156.80, change: 1.62 },
    { name: "INFY", ltp: 1475.60, change: 1.35 },
    { name: "HCLTECH", ltp: 1543.20, change: 1.28 },
    { name: "WIPRO", ltp: 512.30, change: 0.95 },
    { name: "TECHM", ltp: 1278.90, change: 0.82 },
    { name: "LTIM", ltp: 5123.40, change: 0.75 },
    { name: "MPHASIS", ltp: 2645.80, change: 0.62 },
    { name: "COFORGE", ltp: 7165.50, change: 0.48 }
  ],
  bank: [
    { name: "HDFCBANK", ltp: 1620.40, change: 0.85 },
    { name: "ICICIBANK", ltp: 1050.20, change: 1.20 },
    { name: "SBIN", ltp: 830.15, change: 2.10 },
    { name: "KOTAKBANK", ltp: 1750.60, change: 0.15 },
    { name: "AXISBANK", ltp: 1120.30, change: -1.10 },
    { name: "INDUSINDBK", ltp: 1480.50, change: 1.55 },
    { name: "BANKBARODA", ltp: 274.60, change: 0.65 },
    { name: "PNB", ltp: 124.50, change: 1.11 }
  ],
  finance: [
    { name: "HDFCBANK", ltp: 1620.40, change: 0.85 },
    { name: "ICICIBANK", ltp: 1050.20, change: 1.20 },
    { name: "BAJFINANCE", ltp: 7120.50, change: -2.10 },
    { name: "CHOLAFIN", ltp: 1215.30, change: 3.40 },
    { name: "RECLTD", ltp: 512.40, change: 2.30 },
    { name: "PFC", ltp: 465.10, change: 1.80 },
    { name: "MUTHOOTFIN", ltp: 1650.00, change: 0.90 },
    { name: "SHRIRAMFIN", ltp: 2340.20, change: 1.15 }
  ],
  pharma: [
    { name: "SUNPHARMA", ltp: 1540.20, change: 1.15 },
    { name: "CIPLA", ltp: 1480.30, change: 0.85 },
    { name: "DRREDDY", ltp: 6120.40, change: -0.40 },
    { name: "APOLLOHOSP", ltp: 6250.00, change: 1.62 },
    { name: "DIVISLAB", ltp: 3820.50, change: 0.95 },
    { name: "MANKIND", ltp: 2150.20, change: 0.52 }
  ],
  fmcg: [
    { name: "ITC", ltp: 425.40, change: -0.30 },
    { name: "HINDUNILVR", ltp: 2450.80, change: 0.62 },
    { name: "NESTLEIND", ltp: 2510.30, change: 0.88 },
    { name: "BRITANNIA", ltp: 5320.40, change: 0.95 },
    { name: "TATACONSUM", ltp: 1120.15, change: 1.12 },
    { name: "DABUR", ltp: 542.30, change: 0.25 }
  ],
  auto: [
    { name: "TATAMOTORS", ltp: 1022.45, change: 0.85 },
    { name: "M&M", ltp: 2840.50, change: 1.45 },
    { name: "MARUTI", ltp: 12150.30, change: -0.65 },
    { name: "BAJAJ-AUTO", ltp: 9850.20, change: 1.12 },
    { name: "HEROMOTOCO", ltp: 5540.60, change: 1.85 },
    { name: "EICHERMOT", ltp: 4720.00, change: 0.98 }
  ],
  metal: [
    { name: "TATASTEEL", ltp: 172.40, change: 0.85 },
    { name: "JSWSTEEL", ltp: 890.30, change: 1.12 },
    { name: "HINDALCO", ltp: 645.20, change: 0.45 },
    { name: "COALINDIA", ltp: 480.15, change: -0.35 },
    { name: "VEDL", ltp: 440.60, change: 1.95 },
    { name: "NATIONALUM", ltp: 182.40, change: 2.10 }
  ],
  realty: [
    { name: "DLF", ltp: 850.40, change: 1.12 },
    { name: "LODHA", ltp: 1240.20, change: 0.65 },
    { name: "OBEROIRLTY", ltp: 1650.30, change: 0.85 },
    { name: "GODREJPROP", ltp: 2750.50, change: -1.25 },
    { name: "PHOENIXLTD", ltp: 3120.40, change: 1.45 },
    { name: "SOBHA", ltp: 1840.00, change: 0.35 }
  ]
};

// Initial strength factor stocks data mapped by filters
const STRENGTH_STOCKS_DATA = {
  nifty: [
    { name: "TCS", s5m: 0.82, s10m: 1.15, s15m: 1.35, s30m: 1.62, s1h: 2.45 },
    { name: "INFY", s5m: 0.65, s10m: 1.02, s15m: 1.18, s30m: 1.45, s1h: 2.10 },
    { name: "HCLTECH", s5m: 0.58, s10m: 0.88, s15m: 1.10, s30m: 1.28, s1h: 1.95 },
    { name: "WIPRO", s5m: 0.48, s10m: 0.75, s15m: 0.95, s30m: 1.15, s1h: 1.72 },
    { name: "TECHM", s5m: 0.45, s10m: 0.68, s15m: 0.85, s30m: 1.05, s1h: 1.55 },
    { name: "RELIANCE", s5m: 0.38, s10m: 0.52, s15m: 0.78, s30m: 0.98, s1h: 1.42 },
    { name: "TATAMOTORS", s5m: 0.42, s10m: 0.65, s15m: 0.82, s30m: 1.12, s1h: 1.68 },
    { name: "HDFCBANK", s5m: 0.30, s10m: 0.48, s15m: 0.65, s30m: 0.85, s1h: 1.25 }
  ],
  nonNifty: [
    { name: "MAXHEALTH", s5m: 1.12, s10m: 1.45, s15m: 1.75, s30m: 2.10, s1h: 3.20 },
    { name: "FEDERALBNK", s5m: 0.95, s10m: 1.20, s15m: 1.48, s30m: 1.95, s1h: 2.80 },
    { name: "TATAELXSI", s5m: 0.88, s10m: 1.12, s15m: 1.30, s30m: 1.65, s1h: 2.40 },
    { name: "POLYCAB", s5m: 0.78, s10m: 1.05, s15m: 1.25, s30m: 1.55, s1h: 2.25 },
    { name: "PERSISTENT", s5m: 0.72, s10m: 0.98, s15m: 1.18, s30m: 1.42, s1h: 2.10 },
    { name: "COFORGE", s5m: 0.68, s10m: 0.90, s15m: 1.12, s30m: 1.35, s1h: 1.95 },
    { name: "DIXON", s5m: 0.55, s10m: 0.78, s15m: 1.02, s30m: 1.28, s1h: 1.80 },
    { name: "IPCALAB", s5m: 0.48, s10m: 0.65, s15m: 0.88, s30m: 1.15, s1h: 1.60 }
  ],
  nonNiftyLiquid: [
    { name: "SUZLON", s5m: 2.45, s10m: 3.20, s15m: 4.10, s30m: 5.50, s1h: 7.80 },
    { name: "ZOMATO", s5m: 1.62, s10m: 2.15, s15m: 2.70, s30m: 3.60, s1h: 5.10 },
    { name: "PAYTM", s5m: 1.45, s10m: 1.95, s15m: 2.40, s30m: 3.20, s1h: 4.60 },
    { name: "JIOFIN", s5m: 1.25, s10m: 1.70, s15m: 2.15, s30m: 2.85, s1h: 3.95 },
    { name: "GMRINFRA", s5m: 1.15, s10m: 1.55, s15m: 1.98, s30m: 2.60, s1h: 3.65 },
    { name: "YESBANK", s5m: 1.05, s10m: 1.42, s15m: 1.82, s30m: 2.35, s1h: 3.20 },
    { name: "IDEA", s5m: 0.95, s10m: 1.30, s15m: 1.65, s30m: 2.15, s1h: 2.95 },
    { name: "IRFC", s5m: 0.85, s10m: 1.15, s15m: 1.48, s30m: 1.95, s1h: 2.70 }
  ]
};

// Initial Call/Put OI data for strike prices
const INITIAL_OI_DATA = [
  { strike: 24500, call: 45000, put: 85000 },
  { strike: 24600, call: 72000, put: 55000 },
  { strike: 24700, call: 95000, put: 32000 }
];

export function MultiStepAnalysisDashboard() {
  const [mounted, setMounted] = useState(false);

  // Step 1 states
  const [step1Tab, setStep1Tab] = useState("indices"); // 'indices' | 'oi'
  const [indices, setIndices] = useState(
    Object.keys(INITIAL_INDEX_HISTORY).map((name) => {
      const history = INITIAL_INDEX_HISTORY[name];
      const currentPrice = history[history.length - 1];
      const initialPrice = history[0];
      const changeVal = currentPrice - initialPrice;
      const changePct = (changeVal / initialPrice) * 100;
      return { name, currentPrice, changePct, history };
    })
  );

  // Connect to live WebSocket stream using a callback to safely update state and history sparklines
  const { connected: wsConnected, feedSource: wsFeedSource, lastUpdated: wsLastUpdated } = useIndicesWebSocket(
    "/ws",
    null,
    useCallback((liveIndices) => {
      setIndices((prevIndices) =>
        prevIndices.map((ind) => {
          const liveInd = liveIndices.find((x) => x.name === ind.name);
          if (liveInd) {
            const nextPrice = liveInd.ltp ?? liveInd.price ?? ind.currentPrice;
            const nextHistory = [...ind.history.slice(1), nextPrice];
            return {
              ...ind,
              currentPrice: nextPrice,
              changePct: liveInd.pct_change ?? liveInd.pct ?? ind.changePct,
              history: nextHistory
            };
          }
          return ind;
        })
      );
    }, [])
  );

  const [oiData, setOiData] = useState(INITIAL_OI_DATA);

  // Step 2 states
  const [sectors, setSectors] = useState(INITIAL_SECTORS);
  const [selectedSectorId, setSelectedSectorId] = useState("it");

  // Step 3 states
  const [sectorStocks, setSectorStocks] = useState(SECTOR_STOCKS);
  // Store flashing stock rows to trigger background flash animations
  const [flashingStocks, setFlashingStocks] = useState({});

  // Step 4 states
  const [activeTimeframe, setActiveTimeframe] = useState("5M"); // '5M' | '10M' | '15M' | '30M' | '1H'
  const [activeFilter, setActiveFilter] = useState("nifty"); // 'nifty' | 'nonNifty' | 'nonNiftyLiquid'
  const [strengthStocks, setStrengthStocks] = useState(STRENGTH_STOCKS_DATA);

  // Effect to mark component as mounted
  useEffect(() => {
    setMounted(true);
  }, []);

  // Live simulation loop for price ticks and S.Factor fluctuations
  useEffect(() => {
    if (!mounted) return;

    const interval = setInterval(() => {
      // 1. Tick Index prices & sparkline history (only if live WebSocket is not active)
      if (!wsConnected) {
        setIndices((prevIndices) =>
          prevIndices.map((ind) => {
            const drift = (Math.random() - 0.48) * (ind.currentPrice * 0.0006);
            const newPrice = ind.currentPrice + drift;
            const newHistory = [...ind.history.slice(1), newPrice];
            const initialPrice = newHistory[0];
            const changePct = ((newPrice - initialPrice) / initialPrice) * 100;
            return {
              ...ind,
              currentPrice: parseFloat(newPrice.toFixed(2)),
              changePct: parseFloat(changePct.toFixed(2)),
              history: newHistory
            };
          })
        );
      }

      // 2. Tick Sector changes slightly
      setSectors((prevSectors) =>
        prevSectors.map((sec) => {
          const drift = (Math.random() - 0.47) * 0.04;
          return {
            ...sec,
            change: parseFloat(Math.max(0.01, sec.change + drift).toFixed(2))
          };
        })
      );

      // 3. Tick Step 3 Stocks and track flashing
      setSectorStocks((prevStocks) => {
        const nextStocks = { ...prevStocks };
        const flashTracker = {};

        Object.keys(nextStocks).forEach((sectorId) => {
          nextStocks[sectorId] = nextStocks[sectorId].map((stock) => {
            const isTicked = Math.random() > 0.6; // 40% tick probability per stock
            if (!isTicked) return stock;

            const driftPct = (Math.random() - 0.485) * 0.0012; // small drift
            const nextLtp = parseFloat(Math.max(1, stock.ltp * (1 + driftPct)).toFixed(2));
            const nextChg = parseFloat((stock.change + driftPct * 100).toFixed(2));
            const direction = nextLtp > stock.ltp ? "up" : "down";

            // Track flash for active sector
            if (sectorId === selectedSectorId) {
              flashTracker[stock.name] = direction;
            }

            return {
              ...stock,
              ltp: nextLtp,
              change: nextChg
            };
          });
        });

        // Set flashes and trigger their cleanup after 600ms
        if (Object.keys(flashTracker).length > 0) {
          setFlashingStocks((prev) => ({ ...prev, ...flashTracker }));
          setTimeout(() => {
            setFlashingStocks((prev) => {
              const cleaned = { ...prev };
              Object.keys(flashTracker).forEach((name) => {
                delete cleaned[name];
              });
              return cleaned;
            });
          }, 600);
        }

        return nextStocks;
      });

      // 4. Tick Call/Put OI slightly
      setOiData((prevOi) =>
        prevOi.map((item) => {
          const callDrift = Math.floor((Math.random() - 0.5) * 800);
          const putDrift = Math.floor((Math.random() - 0.5) * 900);
          return {
            ...item,
            call: Math.max(5000, item.call + callDrift),
            put: Math.max(5000, item.put + putDrift)
          };
        })
      );

      // 5. Tick S.Factors slightly
      setStrengthStocks((prevStrength) => {
        const nextStrength = {};
        Object.keys(prevStrength).forEach((key) => {
          nextStrength[key] = prevStrength[key].map((stock) => {
            const drift = (Math.random() - 0.48) * 0.03;
            return {
              ...stock,
              s5m: parseFloat(Math.max(0.01, stock.s5m + drift).toFixed(2)),
              s10m: parseFloat(Math.max(0.01, stock.s10m + drift).toFixed(2)),
              s15m: parseFloat(Math.max(0.01, stock.s15m + drift).toFixed(2)),
              s30m: parseFloat(Math.max(0.01, stock.s30m + drift).toFixed(2)),
              s1h: parseFloat(Math.max(0.01, stock.s1h + drift).toFixed(2))
            };
          });
        });
        return nextStrength;
      });

    }, 2000);

    return () => clearInterval(interval);
  }, [mounted, selectedSectorId]);

  // Generate SVG Path for Sparkline
  const generateSparklinePath = (history) => {
    if (!history || history.length === 0) return "";
    const minVal = Math.min(...history);
    const maxVal = Math.max(...history);
    const range = maxVal - minVal || 1;

    const width = 100;
    const height = 24;
    const padding = 2;

    const points = history.map((val, idx) => {
      const x = (idx / (history.length - 1)) * width;
      const y = height - padding - ((val - minVal) / range) * (height - 2 * padding);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    });

    return `M ${points.join(" L ")}`;
  };

  // Helper to get active timeframe key in state
  const getTimeframeKey = (tf) => {
    switch (tf) {
      case "5M": return "s5m";
      case "10M": return "s10m";
      case "15M": return "s15m";
      case "30M": return "s30m";
      case "1H": return "s1h";
      default: return "s5m";
    }
  };

  // Get active sector object
  const activeSector = sectors.find((s) => s.id === selectedSectorId) || sectors[0];

  // Get current stocks for Step 3
  const currentStocks = sectorStocks[selectedSectorId] || [];

  // Get current Strength stocks, sort them by active timeframe, and assign rank
  const currentStrengthKey = getTimeframeKey(activeTimeframe);
  const sortedStrengthStocks = [...(strengthStocks[activeFilter] || [])]
    .sort((a, b) => b[currentStrengthKey] - a[currentStrengthKey])
    .map((stock, idx) => ({
      ...stock,
      rank: idx + 1
    }));

  return (
    <div className="w-full relative z-20 border-t border-slate-100 bg-[#f8fafc] py-10">
      <div className="absolute top-0 inset-x-0 h-40 bg-gradient-to-b from-white to-transparent pointer-events-none" />

      <section className="relative w-full max-w-7xl mx-auto px-4 z-10">
        {/* Section Header */}
        <div className="text-center mb-10 max-w-3xl mx-auto">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-[11px] font-bold uppercase tracking-wider text-emerald-700">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-500 animate-pulse" />
            Active Workflow Panel
          </span>
          <h2 className="mt-3 text-balance text-3xl font-black tracking-tight text-slate-800 sm:text-4xl">
            Live 4-Step Analysis Dashboard
          </h2>
          <p className="mt-3 text-sm text-slate-500 leading-relaxed">
            Follow the quantitative trading funnel in real time. Move from high-level market indices down to strength factor rankings of individual liquid stocks.
          </p>
        </div>

        {/* 2x2 Grid Layout with White Background Cards */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-8">
          
          {/* ==================== STEP 1: INDICES CHART + OI ==================== */}
          <div className="bg-white rounded-2xl border border-slate-200/80 shadow-sm p-5 flex flex-col min-h-[460px] hover:shadow-md transition-all duration-300 relative group/card">
            {/* Corner badge to denote step */}
            <div className="flex items-center justify-between pb-4 border-b border-slate-100">
              <div className="flex items-center gap-2.5">
                <span className="h-7 w-7 rounded-full bg-emerald-500 text-white font-extrabold text-xs flex items-center justify-center shadow-sm">
                  1
                </span>
                <h3 className="font-extrabold text-sm text-slate-800 uppercase tracking-wider">
                  Indices Chart + OI
                </h3>
              </div>

              {/* Toggles */}
              <div className="flex bg-slate-100 p-0.5 rounded-lg border border-slate-200">
                <button
                  onClick={() => setStep1Tab("indices")}
                  className={`px-3 py-1 text-xs font-bold rounded-md transition-all cursor-pointer ${
                    step1Tab === "indices"
                      ? "bg-white text-emerald-600 shadow-sm font-extrabold"
                      : "text-slate-500 hover:text-slate-800"
                  }`}
                >
                  Indices
                </button>
                <button
                  onClick={() => setStep1Tab("oi")}
                  className={`px-3 py-1 text-xs font-bold rounded-md transition-all cursor-pointer ${
                    step1Tab === "oi"
                      ? "bg-white text-emerald-600 shadow-sm font-extrabold"
                      : "text-slate-500 hover:text-slate-800"
                  }`}
                >
                  OI Data
                </button>
              </div>
            </div>

            <div className="flex-1 flex flex-col justify-between pt-4">
              {step1Tab === "indices" ? (
                // Sparkline indices list view
                <div className="space-y-3.5 flex-1">
                  {indices.map((ind) => {
                    const isPositive = ind.changePct >= 0;
                    return (
                      <div
                        key={ind.name}
                        className="flex items-center justify-between p-2.5 rounded-xl hover:bg-slate-50 transition-all border border-transparent hover:border-slate-100 group"
                      >
                        <div className="w-1/4">
                          <div className="text-xs font-black text-slate-700 tracking-tight">{ind.name}</div>
                          <span className="text-[10px] text-slate-400 font-bold">NSE Index</span>
                        </div>

                        {/* Sparkline Graphic */}
                        <div className="w-1/3 flex justify-center">
                          <svg className="w-24 h-8 overflow-visible" viewBox="0 0 100 24">
                            <defs>
                              <linearGradient id={`grad-${ind.name}`} x1="0" y1="0" x2="0" y2="1">
                                <stop offset="0%" stopColor={isPositive ? "#10b981" : "#f43f5e"} stopOpacity="0.25" />
                                <stop offset="100%" stopColor={isPositive ? "#10b981" : "#f43f5e"} stopOpacity="0.0" />
                              </linearGradient>
                            </defs>
                            {/* Gradient Fill under path */}
                            <path
                              d={`${generateSparklinePath(ind.history)} L 100,24 L 0,24 Z`}
                              fill={`url(#grad-${ind.name})`}
                            />
                            {/* Sparkline Stroke */}
                            <path
                              d={generateSparklinePath(ind.history)}
                              fill="none"
                              stroke={isPositive ? "#10b981" : "#f43f5e"}
                              strokeWidth="1.8"
                              strokeLinecap="round"
                              strokeLinejoin="round"
                            />
                            {/* Ticking pulse point */}
                            <circle
                              cx="100"
                              cy={
                                ind.history.length > 0
                                  ? (24 - 2 - ((ind.currentPrice - Math.min(...ind.history)) / (Math.max(...ind.history) - Math.min(...ind.history) || 1)) * 20).toFixed(1)
                                  : "12"
                              }
                              r="2.5"
                              fill={isPositive ? "#10b981" : "#f43f5e"}
                              className="animate-ping"
                            />
                            <circle
                              cx="100"
                              cy={
                                ind.history.length > 0
                                  ? (24 - 2 - ((ind.currentPrice - Math.min(...ind.history)) / (Math.max(...ind.history) - Math.min(...ind.history) || 1)) * 20).toFixed(1)
                                  : "12"
                              }
                              r="1.8"
                              fill={isPositive ? "#10b981" : "#f43f5e"}
                            />
                          </svg>
                        </div>

                        {/* Price & Change */}
                        <div className="text-right w-1/3">
                          <div className="text-xs font-mono font-black text-slate-800">
                            {ind.currentPrice.toLocaleString("en-IN", { minimumFractionDigits: 2 })}
                          </div>
                          <span
                            className={`inline-block text-[10px] font-extrabold font-mono mt-0.5 ${
                              isPositive ? "text-emerald-600" : "text-rose-600"
                            }`}
                          >
                            {isPositive ? "+" : ""}
                            {ind.changePct.toFixed(2)}%
                          </span>
                        </div>
                      </div>
                    );
                  })}
                </div>
              ) : (
                // OI Data Bar Chart view
                <div className="flex-1 flex flex-col justify-between py-2">
                  <div className="text-slate-500 font-bold text-xs mb-3">OI in Crores (Strike Wise)</div>
                  
                  {/* Visual Bar chart inside step 1 */}
                  <div className="space-y-6 flex-1 flex flex-col justify-center px-4">
                    {oiData.map((data) => {
                      const total = data.call + data.put;
                      const callPct = (data.call / total) * 100;
                      const putPct = (data.put / total) * 100;

                      return (
                        <div key={data.strike} className="flex flex-col gap-2">
                          <div className="flex items-center justify-between text-xs font-bold">
                            <span className="text-slate-400">Strike Price</span>
                            <span className="text-slate-800 font-black font-mono bg-slate-100 px-2 py-0.5 rounded border border-slate-200">{data.strike}</span>
                            <span className="text-slate-450 text-[10px]">Ratio: {(data.call / data.put).toFixed(2)}</span>
                          </div>

                          <div className="flex items-center gap-1.5 h-6 w-full">
                            {/* Left call bar */}
                            <div className="w-1/2 flex justify-end items-center bg-slate-50 rounded-l-lg border-l border-y border-slate-100 overflow-hidden pr-0.5">
                              <div
                                style={{ width: `${callPct}%`, transition: "width 0.8s cubic-bezier(0.4, 0, 0.2, 1)" }}
                                className="bg-emerald-500 h-4 rounded-l shadow-sm relative group flex items-center justify-end px-1.5 min-w-[20px]"
                              >
                                <span className="text-[9px] font-black text-white font-mono opacity-0 group-hover:opacity-100 transition-opacity whitespace-nowrap">
                                  {(data.call / 1000).toFixed(1)}k
                                </span>
                              </div>
                            </div>

                            {/* Right put bar */}
                            <div className="w-1/2 flex justify-start items-center bg-slate-50 rounded-r-lg border-r border-y border-slate-100 overflow-hidden pl-0.5">
                              <div
                                style={{ width: `${putPct}%`, transition: "width 0.8s cubic-bezier(0.4, 0, 0.2, 1)" }}
                                className="bg-rose-500 h-4 rounded-r shadow-sm relative group flex items-center justify-start px-1.5 min-w-[20px]"
                              >
                                <span className="text-[9px] font-black text-white font-mono opacity-0 group-hover:opacity-100 transition-opacity whitespace-nowrap">
                                  {(data.put / 1000).toFixed(1)}k
                                </span>
                              </div>
                            </div>
                          </div>

                          <div className="flex justify-between text-[9px] font-bold text-slate-400 font-mono px-1">
                            <span>Call OI: {(data.call / 1000).toFixed(1)}K Cr</span>
                            <span>Put OI: {(data.put / 1000).toFixed(1)}K Cr</span>
                          </div>
                        </div>
                      );
                    })}
                  </div>

                  {/* Bottom legend */}
                  <div className="flex justify-center items-center gap-6 text-[10px] font-extrabold text-slate-500 border-t border-slate-100 pt-3.5 mt-2">
                    <div className="flex items-center gap-1.5">
                      <span className="h-2.5 w-2.5 rounded bg-emerald-500 shadow-sm" />
                      <span>Call OI (Bullish Force)</span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <span className="h-2.5 w-2.5 rounded bg-rose-500 shadow-sm" />
                      <span>Put OI (Bearish Resistance)</span>
                    </div>
                  </div>
                </div>
              )}

              {/* Bottom Nav Link */}
              <div className="border-t border-slate-100 pt-3.5 mt-2 flex justify-between items-center">
                <button className="text-xs font-bold text-emerald-600 hover:text-emerald-700 hover:underline cursor-pointer transition-all flex items-center gap-1">
                  View All Indices
                  <svg className="w-3 h-3" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                    <path strokeLinecap="round" strokeLinejoin="round" d="M9 5l7 7-7 7" />
                  </svg>
                </button>
                <div className="flex items-center gap-1.5 px-2 py-0.5 rounded-full bg-slate-50 border border-slate-200 text-[9px] font-black uppercase font-mono select-none">
                  <span className="relative flex h-1.5 w-1.5">
                    <span className={`animate-ping absolute inline-flex h-full w-full rounded-full ${wsConnected ? "bg-emerald-500" : "bg-amber-500"} opacity-75`}></span>
                    <span className={`relative inline-flex rounded-full h-1.5 w-1.5 ${wsConnected ? "bg-emerald-500" : "bg-amber-500"}`}></span>
                  </span>
                  <span className="text-slate-400">
                    {wsConnected ? `Live: ${wsFeedSource || "WebSocket"}` : "Simulated"}
                  </span>
                  {wsLastUpdated && (
                    <span className="text-[8px] text-slate-450 normal-case border-l border-slate-200 pl-1.5 ml-1">
                      {wsLastUpdated.toLocaleTimeString()}
                    </span>
                  )}
                </div>
              </div>
            </div>

            {/* Connecting Connector for visual helper */}
            <div className="hidden lg:flex absolute top-1/2 -right-6 -translate-y-1/2 z-30 h-10 w-10 bg-white border border-slate-200/80 rounded-full shadow-sm items-center justify-center text-slate-400 group-hover/card:border-emerald-250 transition-colors">
              <svg className="w-4 h-4 text-emerald-500 animate-pulse" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="3">
                <path strokeLinecap="round" strokeLinejoin="round" d="M14 5l7 7m0 0l-7 7m7-7H3" />
              </svg>
            </div>
          </div>

          {/* ==================== STEP 2: SECTOR SCOPE ==================== */}
          <div className="bg-white rounded-2xl border border-slate-200/80 shadow-sm p-5 flex flex-col min-h-[460px] hover:shadow-md transition-all duration-300 relative">
            <div className="flex items-center justify-between pb-4 border-b border-slate-100">
              <div className="flex items-center gap-2.5">
                <span className="h-7 w-7 rounded-full bg-emerald-500 text-white font-extrabold text-xs flex items-center justify-center shadow-sm">
                  2
                </span>
                <h3 className="font-extrabold text-sm text-slate-800 uppercase tracking-wider">
                  Sector Scope
                </h3>
              </div>
              <span className="text-[10px] font-black text-slate-400 uppercase bg-slate-50 px-2.5 py-1 rounded border border-slate-200">
                Sorted by Strength
              </span>
            </div>

            <div className="flex-1 flex flex-col justify-between pt-4">
              <div className="text-slate-500 font-bold text-xs mb-2">Select Sector</div>

              {/* Grid list of sectors */}
              <div className="grid grid-cols-2 gap-3.5 flex-1 items-center py-2">
                {sectors.map((sec) => {
                  const isSelected = sec.id === selectedSectorId;
                  return (
                    <button
                      key={sec.id}
                      onClick={() => setSelectedSectorId(sec.id)}
                      className={`p-3 rounded-xl border text-left cursor-pointer transition-all duration-300 relative overflow-hidden group/btn ${
                        isSelected
                          ? "bg-gradient-to-br from-emerald-500/10 to-emerald-600/5 border-emerald-500/30 text-emerald-950 font-extrabold shadow-sm ring-1 ring-emerald-500/20"
                          : "bg-white border-slate-200 hover:border-slate-300 text-slate-700 hover:bg-slate-50/50"
                      }`}
                    >
                      <div className="text-xs font-black tracking-tight">{sec.name}</div>
                      <div className="flex justify-between items-center mt-2.5">
                        <span className={`text-[11px] font-black font-mono ${
                          isSelected ? "text-emerald-600" : "text-emerald-500"
                        }`}>
                          +{sec.change.toFixed(2)}%
                        </span>
                        
                        {/* Interactive selection bubble */}
                        <div className={`h-4 w-4 rounded-full border flex items-center justify-center transition-all ${
                          isSelected 
                            ? "bg-emerald-500 border-emerald-500 text-white" 
                            : "border-slate-300 bg-white group-hover/btn:border-emerald-400"
                        }`}>
                          {isSelected && (
                            <svg className="w-2.5 h-2.5 text-white" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="4">
                              <path strokeLinecap="round" strokeLinejoin="round" d="M5 13l4 4L19 7" />
                            </svg>
                          )}
                        </div>
                      </div>

                      {/* Small visual accent glow for active sector */}
                      {isSelected && (
                        <div className="absolute top-0 right-0 w-8 h-8 bg-emerald-500/10 rounded-bl-full pointer-events-none" />
                      )}
                    </button>
                  );
                })}
              </div>

              {/* Bottom indicators */}
              <div className="border-t border-slate-100 pt-3.5 mt-2 flex justify-between items-center">
                <button className="text-xs font-bold text-emerald-600 hover:text-emerald-700 hover:underline cursor-pointer transition-all flex items-center gap-1">
                  View All Sectors
                  <svg className="w-3 h-3" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                    <path strokeLinecap="round" strokeLinejoin="round" d="M9 5l7 7-7 7" />
                  </svg>
                </button>
                <div className="text-[10px] text-slate-400 font-bold">
                  Active Sector: <span className="text-emerald-600 font-black">{activeSector.name}</span>
                </div>
              </div>
            </div>
          </div>

          {/* ==================== STEP 3: SELECT SECTOR & SHOW STOCKS ==================== */}
          <div className="bg-white rounded-2xl border border-slate-200/80 shadow-sm p-5 flex flex-col min-h-[490px] hover:shadow-md transition-all duration-300 relative group/card">
            <div className="flex items-center justify-between pb-4 border-b border-slate-100">
              <div className="flex items-center gap-2.5">
                <span className="h-7 w-7 rounded-full bg-emerald-500 text-white font-extrabold text-xs flex items-center justify-center shadow-sm">
                  3
                </span>
                <h3 className="font-extrabold text-sm text-slate-800 uppercase tracking-wider">
                  Select Sector & Show Stocks
                </h3>
              </div>
              <span className="text-xs font-black text-emerald-600 bg-emerald-50 border border-emerald-100 px-3 py-1 rounded-full">
                {activeSector.name}
              </span>
            </div>

            <div className="flex-1 flex flex-col justify-between pt-4">
              <div className="overflow-x-auto overflow-y-auto max-h-[330px] pr-1.5 flex-1">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="border-b border-slate-100 text-[11px] uppercase text-slate-400 font-black tracking-wider">
                      <th className="py-2.5 font-extrabold">Stock</th>
                      <th className="py-2.5 text-right font-extrabold">LTP (₹)</th>
                      <th className="py-2.5 text-right font-extrabold">Chg %</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 text-xs">
                    {currentStocks.map((stock) => {
                      const isPositive = stock.change >= 0;
                      const flashDir = flashingStocks[stock.name];
                      
                      // Highlight flashing rows with animation colors
                      let bgClass = "hover:bg-slate-50/70";
                      if (flashDir === "up") bgClass = "bg-emerald-50/70 transition-colors duration-200";
                      if (flashDir === "down") bgClass = "bg-rose-50/70 transition-colors duration-200";

                      return (
                        <tr
                          key={stock.name}
                          className={`transition-colors duration-350 ${bgClass}`}
                        >
                          <td className="py-3 font-extrabold text-slate-800">
                            {stock.name}
                          </td>
                          <td className="py-3 text-right font-mono font-bold text-slate-700">
                            {stock.ltp.toLocaleString("en-IN", { minimumFractionDigits: 2 })}
                          </td>
                          <td className="py-3 text-right font-mono">
                            <span
                              className={`inline-block font-black px-2 py-0.5 rounded text-[11px] ${
                                isPositive
                                  ? "text-emerald-600 bg-emerald-50 border border-emerald-100/50"
                                  : "text-rose-600 bg-rose-50 border border-rose-100/50"
                              }`}
                            >
                              {isPositive ? "+" : ""}
                              {stock.change.toFixed(2)}%
                            </span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              {/* Bottom statistics summaries */}
              <div className="border-t border-slate-100 pt-3.5 mt-2 flex justify-between items-center text-[10px] text-slate-450 font-bold">
                <span>Constituents: {currentStocks.length} Stocks</span>
                <span>Updates live every 2s</span>
              </div>
            </div>

            {/* Connecting Connector for visual helper */}
            <div className="hidden lg:flex absolute top-1/2 -right-6 -translate-y-1/2 z-30 h-10 w-10 bg-white border border-slate-200/80 rounded-full shadow-sm items-center justify-center text-slate-400 group-hover/card:border-emerald-250 transition-colors">
              <svg className="w-4 h-4 text-emerald-500 animate-pulse" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="3">
                <path strokeLinecap="round" strokeLinejoin="round" d="M14 5l7 7m0 0l-7 7m7-7H3" />
              </svg>
            </div>
          </div>

          {/* ==================== STEP 4: STOCKS RANK WITH STRENGTH FACTOR ==================== */}
          <div className="bg-white rounded-2xl border border-slate-200/80 shadow-sm p-5 flex flex-col min-h-[490px] hover:shadow-md transition-all duration-300 relative">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between pb-4 border-b border-slate-100 gap-3">
              <div className="flex items-center gap-2.5">
                <span className="h-7 w-7 rounded-full bg-emerald-500 text-white font-extrabold text-xs flex items-center justify-center shadow-sm">
                  4
                </span>
                <h3 className="font-extrabold text-sm text-slate-800 uppercase tracking-wider">
                  Stocks Rank & Strength Factor
                </h3>
              </div>

              {/* Timeframe Toggles */}
              <div className="flex bg-slate-100 p-0.5 rounded-lg border border-slate-200 self-start sm:self-auto">
                {["5M", "10M", "15M", "30M", "1H"].map((tf) => (
                  <button
                    key={tf}
                    onClick={() => setActiveTimeframe(tf)}
                    className={`px-2 py-0.5 text-[10px] font-black rounded-md cursor-pointer transition-all ${
                      activeTimeframe === tf
                        ? "bg-white text-emerald-600 shadow-sm font-black"
                        : "text-slate-500 hover:text-slate-800"
                    }`}
                  >
                    {tf}
                  </button>
                ))}
              </div>
            </div>

            <div className="flex-1 flex flex-col justify-between pt-4">
              <div>
                <div className="text-slate-450 font-bold text-[10px] tracking-wide mb-2 flex justify-between uppercase">
                  <span>Strength Factor (Candle Length % of Timeframe)</span>
                  <span className="text-emerald-600 font-extrabold">Sorted by {activeTimeframe} Strength</span>
                </div>

                <div className="overflow-x-auto max-h-[290px] overflow-y-auto pr-1 flex-1">
                  <table className="w-full text-left border-collapse">
                    <thead>
                      <tr className="border-b border-slate-100 text-[10px] uppercase text-slate-400 font-black tracking-wider">
                        <th className="py-2.5 text-center font-extrabold">Rank</th>
                        <th className="py-2.5 font-extrabold">Stock</th>
                        {["5M", "10M", "15M", "30M", "1H"].map((tf) => (
                          <th
                            key={tf}
                            className={`py-2.5 text-right font-extrabold px-1.5 transition-all ${
                              activeTimeframe === tf ? "text-emerald-700 bg-emerald-50/50 rounded-t" : ""
                            }`}
                          >
                            {tf}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 text-xs">
                      {sortedStrengthStocks.map((stock) => (
                        <tr key={stock.name} className="hover:bg-slate-50/70">
                          <td className="py-2.5 text-center font-mono font-black text-slate-400">
                            {stock.rank}
                          </td>
                          <td className="py-2.5 font-extrabold text-slate-800">
                            {stock.name}
                          </td>
                          <td className={`py-2.5 text-right font-mono font-bold px-1.5 ${
                            activeTimeframe === "5M" ? "bg-emerald-50/20 text-emerald-600 font-black" : "text-slate-600"
                          }`}>
                            {stock.s5m.toFixed(2)}%
                          </td>
                          <td className={`py-2.5 text-right font-mono font-bold px-1.5 ${
                            activeTimeframe === "10M" ? "bg-emerald-50/20 text-emerald-600 font-black" : "text-slate-600"
                          }`}>
                            {stock.s10m.toFixed(2)}%
                          </td>
                          <td className={`py-2.5 text-right font-mono font-bold px-1.5 ${
                            activeTimeframe === "15M" ? "bg-emerald-50/20 text-emerald-600 font-black" : "text-slate-600"
                          }`}>
                            {stock.s15m.toFixed(2)}%
                          </td>
                          <td className={`py-2.5 text-right font-mono font-bold px-1.5 ${
                            activeTimeframe === "30M" ? "bg-emerald-50/20 text-emerald-600 font-black" : "text-slate-600"
                          }`}>
                            {stock.s30m.toFixed(2)}%
                          </td>
                          <td className={`py-2.5 text-right font-mono font-bold px-1.5 ${
                            activeTimeframe === "1H" ? "bg-emerald-50/20 text-emerald-600 font-black animate-pulse" : "text-slate-600"
                          }`}>
                            {stock.s1h.toFixed(2)}%
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              {/* Bottom stock list filters */}
              <div className="border-t border-slate-100 pt-3.5 mt-3 flex flex-wrap gap-2 justify-center">
                <button
                  onClick={() => setActiveFilter("nifty")}
                  className={`px-3 py-1.5 rounded-lg border text-xs font-black cursor-pointer transition-all ${
                    activeFilter === "nifty"
                      ? "bg-emerald-50 text-emerald-700 border-emerald-500/30 font-black shadow-sm"
                      : "bg-white border-slate-200 text-slate-500 hover:text-slate-800"
                  }`}
                >
                  Nifty Stocks
                </button>
                <button
                  onClick={() => setActiveFilter("nonNifty")}
                  className={`px-3 py-1.5 rounded-lg border text-xs font-black cursor-pointer transition-all ${
                    activeFilter === "nonNifty"
                      ? "bg-emerald-50 text-emerald-700 border-emerald-500/30 font-black shadow-sm"
                      : "bg-white border-slate-200 text-slate-500 hover:text-slate-800"
                  }`}
                >
                  Non Nifty Stocks
                </button>
                <button
                  onClick={() => setActiveFilter("nonNiftyLiquid")}
                  className={`px-3 py-1.5 rounded-lg border text-xs font-black cursor-pointer transition-all ${
                    activeFilter === "nonNiftyLiquid"
                      ? "bg-emerald-50 text-emerald-700 border-emerald-500/30 font-black shadow-sm"
                      : "bg-white border-slate-200 text-slate-500 hover:text-slate-800"
                  }`}
                >
                  Non Nifty Liquid
                </button>
              </div>
            </div>
          </div>

        </div>
      </section>
    </div>
  );
}
