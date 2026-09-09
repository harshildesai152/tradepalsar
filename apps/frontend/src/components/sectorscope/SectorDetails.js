"use client";

import React, { useState, useEffect, useRef } from "react";
import { cn } from "@/lib/utils";
import { useRouter } from "next/navigation";
import { SectorIcon } from "./SectorCards";

const CandlesIcon = ({ positive }) => (
  <div className="flex items-center gap-[2px] shrink-0 select-none">
    {/* Candle 1 */}
    <div className="flex flex-col items-center">
      <div className={cn("w-[2px] h-[3px]", positive ? "bg-emerald-500" : "bg-rose-500")} />
      <div className={cn("w-1.5 h-2.5 rounded-[1px]", positive ? "bg-emerald-500" : "bg-rose-500")} />
      <div className={cn("w-[2px] h-[3px]", positive ? "bg-emerald-500" : "bg-rose-500")} />
    </div>
    {/* Candle 2 */}
    <div className="flex flex-col items-center">
      <div className={cn("w-[2px] h-[2px]", positive ? "bg-emerald-500" : "bg-rose-500")} />
      <div className={cn("w-1.5 h-2.5 rounded-[1px]", positive ? "bg-emerald-500" : "bg-rose-500")} />
      <div className={cn("w-[2px] h-[4px]", positive ? "bg-emerald-500" : "bg-rose-500")} />
    </div>
  </div>
);

const TrendChartIcon = () => (
  <svg className="w-4.5 h-3.5 text-blue-600 hover:text-blue-700 transition-colors shrink-0 select-none cursor-pointer" viewBox="0 0 24 20" fill="none">
    <rect x="1.5" y="1.5" width="21" height="17" rx="4.5" stroke="currentColor" strokeWidth="2.2" />
    <path d="M6 14l4-4 3.5 2.5 4.5-5" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
    <path d="M14.5 7.5h3.5v3.5" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

export function SectorDetails({ sectors, selectedSector, suppressScrollRef }) {
  const router = useRouter();
  // Store refs to tables to allow scrolling to selected sector table
  const tableRefs = useRef({});
  const [logoErrors, setLogoErrors] = useState({});
  const [showBreakout, setShowBreakout] = useState(true);
  const [enabledBreakouts, setEnabledBreakouts] = useState(() => {
    const initial = {};
    Object.keys(sectors).forEach((key) => {
      initial[key] = true;
    });
    return initial;
  });
  const [dropdownOpen, setDropdownOpen] = useState(false);

  // Track checked stock symbols by sector ID
  const [selectedStocks, setSelectedStocks] = useState(() => {
    const initial = {};
    Object.keys(sectors).forEach((key) => {
      const sec = sectors[key];
      // Default check stocks with rank 1 and 3
      initial[key] = sec.stocks
        .filter((s) => s.rank === 1 || s.rank === 3)
        .map((s) => s.symbol);
    });
    return initial;
  });

  const handleToggle = (sectorId, symbol) => {
    setSelectedStocks((prev) => {
      const current = prev[sectorId] || [];
      const next = current.includes(symbol)
        ? current.filter((s) => s !== symbol)
        : [...current, symbol];
      return {
        ...prev,
        [sectorId]: next
      };
    });
  };

  const handleToggleAll = (sectorId, sectorStocks) => {
    setSelectedStocks((prev) => {
      const current = prev[sectorId] || [];
      const isAllChecked = current.length === sectorStocks.length;
      return {
        ...prev,
        [sectorId]: isAllChecked ? [] : sectorStocks.map((s) => s.symbol)
      };
    });
  };

  useEffect(() => {
    if (selectedSector && tableRefs.current[selectedSector]) {
      if (suppressScrollRef && suppressScrollRef.current) {
        suppressScrollRef.current = false;
        return;
      }
      tableRefs.current[selectedSector].scrollIntoView({
        behavior: "smooth",
        block: "center"
      });
    }
  }, [selectedSector]);

  // Color mappings for sector headers and footers
  const getSectorHeaderClass = (sectorId) => {
    switch (sectorId) {
      case "it":
        return "text-emerald-600 dark:text-emerald-400";
      case "pharma":
        return "text-blue-600 dark:text-blue-400";
      case "banking":
        return "text-emerald-600 dark:text-emerald-400";
      case "power":
        return "text-amber-600 dark:text-amber-400";
      case "auto":
        return "text-purple-600 dark:text-purple-400";
      case "fmcg":
        return "text-amber-600 dark:text-amber-400";
      case "metal":
        return "text-rose-600 dark:text-rose-400";
      case "oilgas":
        return "text-rose-600 dark:text-rose-400";
      default:
        return "text-primary";
    }
  };

  const getLinkColorClass = (sectorId) => {
    switch (sectorId) {
      case "it":
        return "text-emerald-600 hover:text-emerald-700 dark:text-emerald-400 dark:hover:text-emerald-300";
      case "pharma":
        return "text-blue-600 hover:text-blue-700 dark:text-blue-400 dark:hover:text-blue-300";
      case "banking":
        return "text-emerald-600 hover:text-emerald-700 dark:text-emerald-400 dark:hover:text-emerald-300";
      case "power":
        return "text-amber-600 hover:text-amber-700 dark:text-amber-400 dark:hover:text-amber-300";
      case "auto":
        return "text-purple-600 hover:text-purple-700 dark:text-purple-400 dark:hover:text-purple-300";
      case "fmcg":
        return "text-amber-600 hover:text-amber-700 dark:text-amber-400 dark:hover:text-amber-300";
      case "metal":
        return "text-rose-600 hover:text-rose-700 dark:text-rose-400 dark:hover:text-rose-300";
      case "oilgas":
        return "text-rose-600 hover:text-rose-700 dark:text-rose-400 dark:hover:text-rose-300";
      default:
        return "text-primary hover:text-primary-focus";
    }
  };

  const getIconBgClass = (sectorId) => {
    switch (sectorId) {
      case "it":
        return "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400";
      case "pharma":
        return "bg-blue-500/10 text-blue-600 dark:text-blue-400";
      case "banking":
        return "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400";
      case "power":
        return "bg-amber-500/10 text-amber-600 dark:text-amber-400";
      case "auto":
        return "bg-purple-500/10 text-purple-600 dark:text-purple-400";
      case "fmcg":
        return "bg-amber-500/10 text-amber-600 dark:text-amber-400";
      case "metal":
        return "bg-rose-500/10 text-rose-600 dark:text-rose-400";
      case "oilgas":
        return "bg-rose-500/10 text-rose-600 dark:text-rose-400";
      default:
        return "bg-secondary text-foreground";
    }
  };

  const renderStocksTable = (sectorId, sectorName, stocks, isGainer) => {
    const isAllChecked = stocks.every((s) => (selectedStocks[sectorId] || []).includes(s.symbol));

    return (
      <table className="w-full text-left text-[11px] font-sans border-collapse table-fixed">
        <thead>
          <tr className="bg-[#f1f5f9] dark:bg-slate-800 text-muted-foreground/65 font-black uppercase text-[9px] tracking-wider select-none">
            <th className="py-1.5 pl-2.5 pr-1.5 text-left font-mono w-8 rounded-l-md">
              <div className="flex items-center">
                <input
                  type="checkbox"
                  className="h-3 w-3 rounded border-border text-indigo-600 bg-white focus:ring-indigo-500/20 cursor-pointer shrink-0"
                  checked={isAllChecked}
                  onChange={() => handleToggleAll(sectorId, stocks)}
                />
              </div>
            </th>
            <th className="py-1.5 px-1.5 text-left w-[38%]">Symbol</th>
            <th className="py-1.5 px-1.5 text-center w-[44%]">Change %</th>
            <th className="py-1.5 pr-2.5 pl-1.5 text-right font-mono rounded-r-md w-[18%]">LTP</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border/10">
          {stocks.map((stock) => {
            const isStockPositive = stock.chg >= 0;
            const priceChange = stock.ltp * (stock.chg / 100);
            const diffVal = priceChange.toFixed(2);

            return (
              <tr key={stock.symbol} className="hover:bg-secondary/20 transition-colors group">
                <td className="py-2 pl-2.5 pr-1.5 font-semibold font-mono text-muted-foreground/80 w-8">
                  <div className="flex items-center">
                    <input
                      type="checkbox"
                      className="h-3 w-3 rounded border-border text-indigo-600 bg-white focus:ring-indigo-500/20 cursor-pointer shrink-0"
                      checked={(selectedStocks[sectorId] || []).includes(stock.symbol)}
                      onChange={() => handleToggle(sectorId, stock.symbol)}
                    />
                  </div>
                </td>
                <td className="py-2 px-1.5 font-bold text-foreground">
                  <div className="flex items-center gap-1.5">
                    {logoErrors[stock.symbol] ? (
                      <div className={cn(
                        "w-4.5 h-4.5 rounded-full flex items-center justify-center text-[8px] font-extrabold text-white shrink-0 shadow-sm transition-transform group-hover:scale-105",
                        stock.logoBg || "bg-secondary"
                      )}>
                        {stock.initials}
                      </div>
                    ) : (
                      <img
                        src={`/logos/${stock.symbol}.png`}
                        alt={stock.symbol}
                        onError={() => setLogoErrors(prev => ({ ...prev, [stock.symbol]: true }))}
                        className="w-4.5 h-4.5 rounded-full object-contain shrink-0 bg-white border border-slate-100 shadow-sm transition-transform group-hover:scale-105"
                      />
                    )}
                    <span className="truncate max-w-[60px] tracking-tight font-black text-slate-800 dark:text-slate-200 text-[10px]">{stock.symbol}</span>
                  </div>
                </td>
                <td className="py-2 px-1.5">
                  <div className="flex items-center justify-center gap-2.5">
                    <div className="flex items-center gap-1.5 shrink-0">
                      <CandlesIcon positive={isStockPositive} />
                      <div
                        onClick={(e) => {
                          e.stopPropagation();
                          window.open(`/stock/${stock.symbol}`, "_blank");
                        }}
                        className="cursor-pointer hover:scale-110 active:scale-95 transition-transform"
                        title="Open Stock Chart"
                      >
                        <TrendChartIcon />
                      </div>
                    </div>
                    <div className={cn(
                      "inline-block px-2.5 py-1 rounded-full text-[10px] font-extrabold w-16 text-center select-none shrink-0",
                      isStockPositive
                        ? "bg-emerald-100 text-emerald-850 dark:bg-emerald-950/40 dark:text-emerald-300"
                        : "bg-rose-100 text-rose-850 dark:bg-rose-950/40 dark:text-rose-300"
                    )}>
                      {isStockPositive ? "+" : ""}{stock.chg.toFixed(2)}
                    </div>
                  </div>
                </td>
                <td className="py-2 pr-2.5 pl-1.5 text-right font-black font-mono text-slate-700 dark:text-slate-350 text-[10px]">
                  {stock.ltp.toFixed(2)}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    );
  };

  return (
    <div className="space-y-4">
      {/* View Switcher Controls (Toggle & Dropdown Config) */}
      <div className="flex items-center justify-end gap-3 mb-4 pr-1 select-none relative z-50">

        {/* Toggle Switch */}
        <label className="relative inline-flex items-center cursor-pointer select-none">
          <input
            type="checkbox"
            checked={showBreakout}
            onChange={() => setShowBreakout(!showBreakout)}
            className="sr-only peer"
          />
          <div className="w-8 h-4.5 bg-secondary peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-[14px] peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-3.5 after:w-3.5 after:transition-all dark:border-gray-600 peer-checked:bg-indigo-600"></div>
          <span className="ml-2 text-[10px] font-black text-muted-foreground uppercase tracking-wider">
            1H Breakout View: {showBreakout ? "Row" : "Grid"}
          </span>
        </label>

        {showBreakout && (
          <div className="relative">
            <button
              onClick={() => setDropdownOpen(!dropdownOpen)}
              className="flex items-center gap-1.5 px-2.5 py-1 bg-card border border-border rounded-lg text-[10px] font-black uppercase tracking-wider text-muted-foreground hover:bg-secondary/40 hover:text-foreground cursor-pointer transition-all duration-200"
            >
              <span>Sector Config</span>
              <svg className={cn("w-3 h-3 transition-transform duration-200", dropdownOpen ? "rotate-180" : "")} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                <path strokeLinecap="round" strokeLinejoin="round" d="M19 9l-7 7-7-7" />
              </svg>
            </button>

            {dropdownOpen && (
              <>
                <div className="fixed inset-0 z-40" onClick={() => setDropdownOpen(false)} />
                <div className="absolute top-7 right-0 mt-1.5 bg-card border border-border rounded-xl shadow-xl p-3 z-50 min-w-[180px] flex flex-col gap-2 animate-in fade-in slide-in-from-top-1 duration-200">
                  <div className="text-[9px] font-black text-muted-foreground/60 uppercase tracking-widest border-b border-border/40 pb-1.5 mb-0.5">
                    Breakout Visibility
                  </div>
                  {Object.values(sectors).filter(sec => sec && typeof sec === 'object' && sec.stocks).map((sec) => {
                    const isEnabled = enabledBreakouts[sec.id] !== false;
                    return (
                      <label key={sec.id} className="flex items-center justify-between cursor-pointer select-none hover:bg-secondary/20 p-1 rounded-lg transition-colors group">
                        <span className="text-[10px] font-black text-foreground uppercase tracking-wide flex items-center gap-1.5">
                          <div className={cn("p-0.5 rounded bg-secondary text-muted-foreground group-hover:text-primary transition-colors")}>
                            <SectorIcon type={sec.icon} className="w-3 h-3" />
                          </div>
                          {sec.name}
                        </span>
                        <div className="relative inline-flex items-center cursor-pointer">
                          <input
                            type="checkbox"
                            checked={isEnabled}
                            onChange={() => {
                              setEnabledBreakouts((prev) => ({
                                ...prev,
                                [sec.id]: !isEnabled
                              }));
                            }}
                            className="sr-only peer"
                          />
                          <div className="w-6.5 h-3.5 bg-secondary peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-[12px] peer-checked:after:border-white after:content-[''] after:absolute after:top-[1px] after:left-[1px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-2.5 after:w-2.5 after:transition-all dark:border-gray-600 peer-checked:bg-indigo-600"></div>
                        </div>
                      </label>
                    );
                  })}
                </div>
              </>
            )}
          </div>
        )}
      </div>

      {showBreakout ? (
        /* SIDE-BY-SIDE LAYOUT WITH BREAKOUT PANEL (ON) */
        <div className="flex flex-wrap gap-5">
          {/* First: Sectors with Breakout Panel ON (Displayed First) */}
          {Object.values(sectors).filter(sec => sec && typeof sec === 'object' && sec.stocks)
            .filter((sec) => enabledBreakouts[sec.id] !== false)
            .map((sec) => {
              const isSectorActive = selectedSector === sec.id;

              // Calculate gainers, losers, and breakout stocks dynamically
              const sortedStocks = [...sec.stocks].sort((a, b) => b.chg - a.chg);
              const gainers = sortedStocks.slice(0, 3);
              const losers = [...sortedStocks].reverse().slice(0, 3).reverse();

              // Real 1H-SP breakouts for this sector: stocks that have an actual
              // breakout event today, ranked by their engine 1H SP value.
              const breakoutStocks = [...sec.stocks]
                .filter((s) => Boolean(s.breakout_time))
                .map((s) => ({
                  ...s,
                  sp: (() => {
                    const v = s.sp && s.sp["1H"];
                    return typeof v === "number" && Number.isFinite(v) ? v : null;
                  })(),
                  time: s.breakout_time,
                  candlePct: s.chg
                }))
                .sort((a, b) => (b.sp ?? -1) - (a.sp ?? -1))
                .slice(0, 5);

              return (
                <div
                  key={sec.id}
                  ref={(el) => (tableRefs.current[sec.id] = el)}
                  className={cn(
                    "w-full grid grid-cols-1 xl:grid-cols-2 gap-5 items-stretch scroll-mt-20 p-2 rounded-2xl transition-all duration-300",
                    isSectorActive ? "bg-emerald-500/[0.03] dark:bg-emerald-950/10 ring-1 ring-emerald-500/30 border border-emerald-500/20" : ""
                  )}
                >
                  {/* Left Card: Sector Stocks - Top Gainers & Top Losers (Side-by-Side) */}
                  <div className="bg-card rounded-xl border border-border p-4 shadow-sm flex flex-col justify-between min-h-[350px]">
                    {/* Card Header */}
                    <div className="flex items-center justify-between pb-3.5 border-b border-border/40 mb-3">
                      <div className="flex items-center gap-2">
                        <div className={cn("p-1.5 rounded-lg flex items-center justify-center shrink-0", getIconBgClass(sec.id))}>
                          <SectorIcon type={sec.icon} className="w-4 h-4" />
                        </div>
                        <h3 className="text-xs font-black tracking-wider uppercase text-foreground">
                          {sec.name} SECTOR
                        </h3>

                        {/* show more badge/button next to sector title */}
                        {selectedStocks[sec.id] && selectedStocks[sec.id].length > 0 && (
                          <a
                            href="#"
                            onClick={(e) => {
                              e.preventDefault();
                              const symbolsQuery = selectedStocks[sec.id].join(",");
                              window.open(`/sectorscope/charts?symbols=${symbolsQuery}&sector=${sec.name}`, "_blank");
                            }}
                            className="text-[10px] font-black bg-indigo-50 dark:bg-indigo-950/40 text-indigo-600 dark:text-indigo-400 hover:bg-indigo-100 dark:hover:bg-indigo-900/40 px-2 py-0.5 rounded border border-indigo-200 dark:border-indigo-900/50 cursor-pointer transition-all duration-200 shrink-0 ml-1.5"
                            title={selectedStocks[sec.id].join(", ")}
                          >
                            show more
                          </a>
                        )}
                      </div>
                      <span className={cn(
                        "text-sm font-black font-mono",
                        sec.pct >= 0 ? "text-emerald-600 dark:text-emerald-400" : "text-rose-600 dark:text-rose-400"
                      )}>
                        {sec.pct >= 0 ? "+" : ""}{sec.pct.toFixed(2)}%
                      </span>
                    </div>

                    {/* Stacked Tables (Top Gainers first, Top Losers below) */}
                    <div className="flex flex-col gap-6 flex-1 w-full">
                      {/* TOP GAINERS */}
                      <div className="flex flex-col">
                        <div className="flex items-center gap-1.5 mb-2 select-none">
                          <svg className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-500 stroke-[2.5]" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                            <path strokeLinecap="round" strokeLinejoin="round" d="M13 7h8m0 0v8m0-8l-8 8-4-4-6 6" />
                          </svg>
                          <span className="text-[10px] font-black text-emerald-600 dark:text-emerald-500 uppercase tracking-wider">Top Gainers</span>
                        </div>
                        {renderStocksTable(sec.id, sec.name, gainers, true)}
                      </div>

                      {/* TOP LOSERS */}
                      <div className="flex flex-col">
                        <div className="flex items-center gap-1.5 mb-2 select-none">
                          <svg className="w-3.5 h-3.5 text-rose-600 dark:text-rose-500 stroke-[2.5]" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                            <path strokeLinecap="round" strokeLinejoin="round" d="M13 17h8m0 0v-8m0 8l-8-8-4 4-6-6" />
                          </svg>
                          <span className="text-[10px] font-black text-rose-600 dark:text-rose-500 uppercase tracking-wider">Top Losers</span>
                        </div>
                        {renderStocksTable(sec.id, sec.name, losers, false)}
                      </div>
                    </div>

                    {/* View All Footer Link */}
                    <div className="border-t border-border/40 pt-3 mt-3">
                      <a
                        href="#"
                        onClick={(e) => e.preventDefault()}
                        className={cn(
                          "inline-flex items-center gap-1 text-[11px] font-black uppercase tracking-wider transition-all duration-200 hover:translate-x-0.5",
                          getLinkColorClass(sec.id)
                        )}
                      >
                        <span>View All Stocks</span>
                        <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                          <path strokeLinecap="round" strokeLinejoin="round" d="M17 8l4 4m0 0l-4 4m4-4H3" />
                        </svg>
                      </a>
                    </div>
                  </div>

                  {/* Right Card: 1H SP Breakout Panel for this Sector */}
                  <div className="bg-card rounded-xl border border-border p-4 shadow-sm flex flex-col justify-between min-h-[350px]">
                    {/* Header */}
                    <div className="flex items-center justify-between pb-3.5 border-b border-border/40 mb-3">
                      <div className="flex items-center gap-2.5">
                        <h3 className="text-xs font-black tracking-wider uppercase text-foreground">
                          1H SP BREAKOUT PANEL ({sec.name} SECTOR)
                        </h3>
                      </div>
                      <a
                        href="#"
                        onClick={(e) => e.preventDefault()}
                        className="text-[11px] font-black text-indigo-600 hover:text-indigo-700 dark:text-indigo-400 dark:hover:text-indigo-300 uppercase tracking-wider transition-all duration-200"
                      >
                        view all &rarr;
                      </a>
                    </div>

                    {/* Table wrapper */}
                    <div className="overflow-x-auto no-scrollbar rounded-lg border border-border flex-1">
                      <table className="w-full text-left text-[11px] font-sans border-collapse">
                        <thead>
                          <tr className="bg-[#0f172a] text-white font-extrabold uppercase text-[10px]">
                            <th className="py-2.5 px-3 text-left font-mono rounded-tl-lg">Rank</th>
                            <th className="py-2.5 px-2 text-left">Stock</th>
                            <th className="py-2.5 px-2 text-right font-mono">1H SP</th>
                            <th className="py-2.5 px-2 text-center font-mono">Breakout Time</th>
                            <th className="py-2.5 px-3 text-right font-mono rounded-tr-lg">Day %</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-border/10 bg-card">
                          {breakoutStocks.map((item, idx) => {
                            return (
                              <tr key={item.symbol} className="hover:bg-secondary/15 transition-colors group">
                                {/* Rank */}
                                <td className="py-2.5 px-3 font-semibold font-mono text-muted-foreground/80 w-10">
                                  {idx + 1}
                                </td>
                                {/* Logo + Name */}
                                <td className="py-2.5 px-2 font-bold text-foreground">
                                  <div className="flex items-center gap-2">
                                    {logoErrors[item.symbol] ? (
                                      <div className={cn(
                                        "w-5 h-5 rounded-full flex items-center justify-center text-[9px] font-extrabold text-white shrink-0 shadow-sm",
                                        item.logoBg || "bg-secondary"
                                      )}>
                                        {item.initials}
                                      </div>
                                    ) : (
                                      <img
                                        src={`/logos/${item.symbol}.png`}
                                        alt={item.symbol}
                                        onError={() => setLogoErrors(prev => ({ ...prev, [item.symbol]: true }))}
                                        className="w-5 h-5 rounded-full object-contain shrink-0 bg-white border border-slate-100 shadow-sm"
                                      />
                                    )}
                                    <span className="truncate tracking-tight">{item.symbol}</span>
                                  </div>
                                </td>
                                {/* 1H SP percentage value */}
                                <td className="py-2.5 px-2 text-right font-mono">
                                  {item.sp === null ? (
                                    <span className="inline-flex items-center justify-center text-[11px] font-bold text-muted-foreground/50" title="1H SP not yet computed">
                                      —
                                    </span>
                                  ) : (
                                    <div className="inline-flex items-center justify-center w-9 h-9 rounded-full bg-indigo-50 dark:bg-indigo-950/40 text-indigo-600 dark:text-indigo-400 font-extrabold text-[11px] border border-indigo-200/50 dark:border-indigo-900/50 shadow-3xs">
                                      {Math.round(item.sp)}
                                    </div>
                                  )}
                                </td>
                                {/* Breakout time */}
                                <td className="py-2.5 px-2 text-center font-semibold text-muted-foreground flex items-center justify-center gap-1.5 font-mono">
                                  <svg className="w-3.5 h-3.5 text-muted-foreground/75" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                                    <path strokeLinecap="round" strokeLinejoin="round" d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" />
                                  </svg>
                                  <span>{item.time}</span>
                                </td>
                                {/* Candle bar graphic driven by the real 1H SP */}
                                <td className="py-2.5 px-3 text-right font-bold font-mono">
                                  <div className="inline-flex items-center gap-3">
                                    <span className="text-foreground">{item.candlePct >= 0 ? "+" : ""}{item.candlePct.toFixed(2)}%</span>
                                    <div className="w-16 h-2 bg-secondary/80 rounded-full overflow-hidden shrink-0 border border-border/10">
                                      <div
                                        className="h-full bg-emerald-500 rounded-full transition-all duration-300"
                                        style={{ width: `${Math.max(4, Math.min(100, item.sp ?? 0))}%` }}
                                      />
                                    </div>
                                  </div>
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>

                    {/* Footer Info details */}
                    <div className="pt-3 mt-3 flex flex-wrap items-center gap-x-5 gap-y-1.5 text-[9px] font-black text-muted-foreground uppercase tracking-wider">
                      <div className="flex items-center gap-1">
                        <svg className="w-3.5 h-3.5 text-muted-foreground/75" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                          <path strokeLinecap="round" strokeLinejoin="round" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
                        </svg>
                        <span>SP: Strength Percentage</span>
                      </div>
                      <div className="flex items-center gap-1.5">
                        <svg className="w-3.5 h-3.5 text-muted-foreground/75" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                          <path strokeLinecap="round" strokeLinejoin="round" d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" />
                        </svg>
                        <span>Based on candle length % of timeframe</span>
                      </div>
                    </div>
                  </div>
                </div>
              );
            })}

          {/* Second: Sectors with Breakout Panel OFF (Displayed at the End) */}
          {Object.values(sectors).filter(sec => sec && typeof sec === 'object' && sec.stocks)
            .filter((sec) => enabledBreakouts[sec.id] === false)
            .map((sec) => {
              const isSectorActive = selectedSector === sec.id;
              const sortedStocks = [...sec.stocks].sort((a, b) => b.chg - a.chg);
              const gainers = sortedStocks.slice(0, 3);
              const losers = [...sortedStocks].reverse().slice(0, 3).reverse();
              const visibleStocks = [...gainers, ...losers];

              return (
                <div
                  key={sec.id}
                  ref={(el) => (tableRefs.current[sec.id] = el)}
                  className={cn(
                    "w-full md:w-[calc(50%-10px)] xl:w-[calc(25%-15px)] items-start scroll-mt-20 p-2 rounded-2xl transition-all duration-300",
                    isSectorActive ? "bg-emerald-500/[0.03] dark:bg-emerald-950/10 ring-1 ring-emerald-500/30 border border-emerald-500/20" : ""
                  )}
                >
                  {/* Single Compact Vertical Card */}
                  <div className="bg-card rounded-xl border border-border p-4 shadow-sm flex flex-col justify-between min-h-[350px] w-full">
                    {/* Table Card Header */}
                    <div className="flex items-center justify-between pb-3.5 border-b border-border/40 mb-3">
                      <div className="flex items-center gap-2">
                        <div className={cn("p-1.5 rounded-lg flex items-center justify-center shrink-0", getIconBgClass(sec.id))}>
                          <SectorIcon type={sec.icon} className="w-4 h-4" />
                        </div>
                        <h3 className="text-xs font-black tracking-wider uppercase text-foreground">
                          {sec.name} SECTOR
                        </h3>

                        {/* show more badge/button */}
                        {selectedStocks[sec.id] && selectedStocks[sec.id].length > 0 && (
                          <a
                            href="#"
                            onClick={(e) => {
                              e.preventDefault();
                              const symbolsQuery = selectedStocks[sec.id].join(",");
                              window.open(`/sectorscope/charts?symbols=${symbolsQuery}&sector=${sec.name}`, "_blank");
                            }}
                            className="text-[10px] font-black bg-indigo-50 dark:bg-indigo-950/40 text-indigo-600 dark:text-indigo-400 hover:bg-indigo-100 dark:hover:bg-indigo-900/40 px-2 py-0.5 rounded border border-indigo-200 dark:border-indigo-900/50 cursor-pointer transition-all duration-200 shrink-0 ml-1.5"
                            title={selectedStocks[sec.id].join(", ")}
                          >
                            show more
                          </a>
                        )}
                      </div>
                      <span className={cn(
                        "text-sm font-black font-mono",
                        sec.pct >= 0 ? "text-emerald-600 dark:text-emerald-400" : "text-rose-600 dark:text-rose-400"
                      )}>
                        {sec.pct >= 0 ? "+" : ""}{sec.pct.toFixed(2)}%
                      </span>
                    </div>

                    {/* Stocks Table with Top Gainers & Top Losers Stacked Vertically */}
                    <div className="flex-1 space-y-4 overflow-y-auto no-scrollbar">
                      <div>
                        <div className="text-[9px] font-black text-emerald-600 dark:text-emerald-500 uppercase tracking-wider mb-1.5 select-none">Top Gainers</div>
                        {renderStocksTable(sec.id, sec.name, gainers, true)}
                      </div>
                      <div>
                        <div className="text-[9px] font-black text-rose-600 dark:text-rose-500 uppercase tracking-wider mb-1.5 select-none">Top Losers</div>
                        {renderStocksTable(sec.id, sec.name, losers, false)}
                      </div>
                    </div>

                    {/* View All Footer Link */}
                    <div className="border-t border-border/40 pt-3.5 mt-3">
                      <a
                        href="#"
                        onClick={(e) => e.preventDefault()}
                        className={cn(
                          "inline-flex items-center gap-1 text-[11px] font-black uppercase tracking-wider transition-all duration-200 hover:translate-x-0.5",
                          getLinkColorClass(sec.id)
                        )}
                      >
                        <span>View All Stocks</span>
                        <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                          <path strokeLinecap="round" strokeLinejoin="round" d="M17 8l4 4m0 0l-4 4m4-4H3" />
                        </svg>
                      </a>
                    </div>
                  </div>
                </div>
              );
            })}
        </div>
      ) : (
        /* 4-COLUMN COMPACT GRID LAYOUT (SWITCH IS OFF) */
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
          {Object.values(sectors).filter(sec => sec && typeof sec === 'object' && sec.stocks).map((sec) => {
            const isSectorActive = selectedSector === sec.id;
            const sortedStocks = [...sec.stocks].sort((a, b) => b.chg - a.chg);
            const gainers = sortedStocks.slice(0, 3);
            const losers = [...sortedStocks].reverse().slice(0, 3).reverse();
            const visibleStocks = [...gainers, ...losers];

            return (
              <div
                key={sec.id}
                ref={(el) => (tableRefs.current[sec.id] = el)}
                className={cn(
                  "bg-card rounded-xl border p-4 shadow-sm transition-all duration-300 flex flex-col justify-between scroll-mt-20 min-h-[350px]",
                  isSectorActive
                    ? "border-primary ring-1 ring-primary/20 shadow-md bg-primary/[0.005]"
                    : "border-border hover:shadow-md"
                )}
              >
                {/* Table Card Header */}
                <div className="flex items-center justify-between pb-3.5 border-b border-border/40 mb-3">
                  <div className="flex items-center gap-2">
                    <div className={cn("p-1.5 rounded-lg flex items-center justify-center shrink-0", getIconBgClass(sec.id))}>
                      <SectorIcon type={sec.icon} className="w-4 h-4" />
                    </div>
                    <h3 className="text-xs font-black tracking-wider uppercase text-foreground">
                      {sec.name} SECTOR
                    </h3>

                    {/* show more badge/button */}
                    {selectedStocks[sec.id] && selectedStocks[sec.id].length > 0 && (
                      <a
                        href="#"
                        onClick={(e) => {
                          e.preventDefault();
                          const symbolsQuery = selectedStocks[sec.id].join(",");
                          window.open(`/sectorscope/charts?symbols=${symbolsQuery}&sector=${sec.name}`, "_blank");
                        }}
                        className="text-[10px] font-black bg-indigo-50 dark:bg-indigo-950/40 text-indigo-600 dark:text-indigo-400 hover:bg-indigo-100 dark:hover:bg-indigo-900/40 px-2 py-0.5 rounded border border-indigo-200 dark:border-indigo-900/50 cursor-pointer transition-all duration-200 shrink-0 ml-1.5"
                        title={selectedStocks[sec.id].join(", ")}
                      >
                        show more
                      </a>
                    )}
                  </div>
                  <span className={cn(
                    "text-sm font-black font-mono",
                    sec.pct >= 0 ? "text-emerald-600 dark:text-emerald-400" : "text-rose-600 dark:text-rose-400"
                  )}>
                    {sec.pct >= 0 ? "+" : ""}{sec.pct.toFixed(2)}%
                  </span>
                </div>

                {/* Stocks Table with Top Gainers & Top Losers Stacked Vertically */}
                <div className="flex-1 space-y-4 overflow-y-auto no-scrollbar">
                  <div>
                    <div className="text-[9px] font-black text-emerald-600 dark:text-emerald-500 uppercase tracking-wider mb-1.5 select-none">Top Gainers</div>
                    {renderStocksTable(sec.id, sec.name, gainers, true)}
                  </div>
                  <div>
                    <div className="text-[9px] font-black text-rose-600 dark:text-rose-500 uppercase tracking-wider mb-1.5 select-none">Top Losers</div>
                    {renderStocksTable(sec.id, sec.name, losers, false)}
                  </div>
                </div>

                {/* View All Footer Link */}
                <div className="border-t border-border/40 pt-3.5 mt-3">
                  <a
                    href="#"
                    onClick={(e) => e.preventDefault()}
                    className={cn(
                      "inline-flex items-center gap-1 text-[11px] font-black uppercase tracking-wider transition-all duration-200 hover:translate-x-0.5",
                      getLinkColorClass(sec.id)
                    )}
                  >
                    <span>View All Stocks</span>
                    <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                      <path strokeLinecap="round" strokeLinejoin="round" d="M17 8l4 4m0 0l-4 4m4-4H3" />
                    </svg>
                  </a>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
