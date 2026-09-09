"use client";

import React, { useState, useEffect } from "react";
import { useSearchParams, useRouter } from "next/navigation";
import { cn } from "@/lib/utils";
import { StockLogo } from "@/components/ui/StockLogo";
import { useTheme } from "@/lib/ThemeContext";
import { Sidebar } from "@/components/ui/Sidebar";
import { MobileBottomNav } from "@/components/ui/MobileBottomNav";

// Custom TradingView Chart Widget Component
function ChartWidget({ symbol, theme, isFullscreen }) {
  const containerId = `tv_chart_${symbol.toLowerCase()}`;

  useEffect(() => {
    let tvWidget = null;

    const initWidget = () => {
      if (typeof window !== "undefined" && window.TradingView) {
        tvWidget = new window.TradingView.widget({
          autosize: true,
          symbol: `BSE:${symbol.toUpperCase()}`,
          interval: "D", // Use Daily interval as BSE stocks in the free widget only support D, W, or M
          timezone: "Asia/Kolkata",
          theme: theme === "dark" ? "dark" : "light",
          style: "1", // candlestick chart
          locale: "en",
          enable_publishing: false,
          hide_side_toolbar: false,
          allow_symbol_change: isFullscreen ? true : false,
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
  }, [symbol, containerId, theme, isFullscreen]);

  if (isFullscreen) {
    return (
      <div className="w-full h-full relative">
        <div id={containerId} className="w-full h-full" />
      </div>
    );
  }

  return (
    <div className="bg-card border border-border rounded-xl p-3 flex flex-col h-[350px] md:h-[380px] lg:h-[420px] shadow-sm">
      <div className="flex justify-between items-center mb-2.5 pb-2 border-b border-border/40">
        <div className="flex items-center gap-2">
          <StockLogo symbol={symbol} size="sm" />
          <span className="font-extrabold text-[12px] text-foreground tracking-wide font-mono bg-primary/10 text-primary px-2.5 py-0.5 rounded-lg border border-primary/20">
            {symbol.toUpperCase()}
          </span>
          <span className="text-[10px] text-muted-foreground font-black uppercase tracking-wider">TradingView Chart</span>
        </div>
        <span className="text-[9px] bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 font-extrabold px-2 py-0.5 rounded-full border border-emerald-500/25">
          LIVE TICKING
        </span>
      </div>
      <div className={cn(
        "flex-1 rounded-lg overflow-hidden border border-border relative min-h-0",
        theme === "dark" ? "bg-[#131722]" : "bg-white"
      )}>
        <div id={containerId} className="w-full h-full" />
      </div>
    </div>
  );
}

export function MultiChartsView() {
  const { theme } = useTheme();
  const searchParams = useSearchParams();
  const router = useRouter();
  
  // State for user layout preference: 1, 2, 3, or 4 columns per row
  const [chartsPerRow, setChartsPerRow] = useState(null);
  
  // State to track sidebar collapse status
  const [isCollapsed, setIsCollapsed] = useState(false);
  
  const symbolsQuery = searchParams.get("symbols") || "";
  const sectorName = searchParams.get("sector") || "Nifty";

  // Parse symbols array
  const symbols = symbolsQuery
    ? symbolsQuery.split(",").map((s) => s.trim()).filter(Boolean)
    : [];

  const handleBack = () => {
    router.push("/sectorscope");
  };

  const isSingleChart = symbols.length === 1;

  if (isSingleChart) {
    return (
      <div className="w-screen h-screen bg-[#131722] dark:bg-[#131722] relative overflow-hidden">
        {/* Render a single fullscreen ChartWidget */}
        <ChartWidget symbol={symbols[0]} theme={theme} isFullscreen={true} />
        
        {/* Floating Back button in top-left */}
        <button 
          onClick={handleBack}
          type="button"
          className="absolute top-4 left-4 z-50 flex items-center gap-1.5 px-3 py-1.5 text-[10px] font-black uppercase bg-[#1e293b]/90 hover:bg-[#1e293b] border border-slate-700/50 text-white rounded-lg shadow-lg cursor-pointer transition-all duration-200"
        >
          <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
            <path strokeLinecap="round" strokeLinejoin="round" d="M10 19l-7-7m0 0l7-7m-7 7h18" />
          </svg>
          <span>Back</span>
        </button>
      </div>
    );
  }

  // Sidebar navigation items
  const sidebarItems = [
    { id: "Dashboard", label: "Dashboard", onClick: () => { router.push("/"); }, icon: (active) => (
      <svg className={cn("w-5.5 h-5.5", active ? "text-primary" : "text-muted-foreground/80")} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.8">
        <path strokeLinecap="round" strokeLinejoin="round" d="M4 6a2 2 0 012-2h2a2 2 0 012 2v4a2 2 0 01-2 2H6a2 2 0 01-2-2V6zM14 6a2 2 0 012-2h2a2 2 0 012 2v4a2 2 0 01-2 2h-2a2 2 0 01-2-2V6zM4 16a2 2 0 012-2h2a2 2 0 012 2v4a2 2 0 01-2 2H6a2 2 0 01-2-2v-4zM14 16a2 2 0 012-2h2a2 2 0 012 2v4a2 2 0 01-2 2h-2a2 2 0 01-2-2v-4z" />
      </svg>
    )},
    { id: "Stocks", label: "Stocks", onClick: () => { router.push("/oianalytics"); }, icon: (active) => (
      <svg className={cn("w-5.5 h-5.5", active ? "text-primary" : "text-muted-foreground/80")} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.8">
        <path strokeLinecap="round" strokeLinejoin="round" d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 002 2h2a2 2 0 002-2z" />
      </svg>
    )},
    { id: "Options", label: "Options", onClick: () => { router.push("/oianalytics"); }, icon: (active) => (
      <svg className={cn("w-5.5 h-5.5", active ? "text-primary" : "text-muted-foreground/80")} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.8">
        <path strokeLinecap="round" strokeLinejoin="round" d="M8 7v8a2 2 0 002 2h6M8 7V5a2 2 0 012-2h4a2 2 0 012 2v2M8 7H4a2 2 0 00-2 2v10a2 2 0 002 2h16a2 2 0 002-2V9a2 2 0 00-2-2h-4" />
      </svg>
    )},
    { id: "OI Analytics", label: "OI Analytics", onClick: () => { router.push("/oianalytics"); }, icon: (active) => (
      <svg className={cn("w-5.5 h-5.5", active ? "text-primary" : "text-muted-foreground/80")} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.8">
        <path strokeLinecap="round" strokeLinejoin="round" d="M11 3.055A9.003 9.003 0 1020.945 13H11V3.055z" />
        <path strokeLinecap="round" strokeLinejoin="round" d="M20.488 9H15V3.512A9.025 9.025 0 0120.488 9z" />
      </svg>
    )},
    { id: "Scanners", label: "Scanners", onClick: () => { router.push("/sectorscope"); }, icon: (active) => (
      <svg className={cn("w-5.5 h-5.5", active ? "text-primary" : "text-muted-foreground/80")} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.8">
        <path strokeLinecap="round" strokeLinejoin="round" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
      </svg>
    )},
    { id: "Watchlist", label: "Watchlist", onClick: () => {}, icon: (active) => (
      <svg className={cn("w-5.5 h-5.5", active ? "text-primary" : "text-muted-foreground/80")} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.8">
        <path strokeLinecap="round" strokeLinejoin="round" d="M11.049 2.927c.3-.921 1.603-.921 1.902 0l1.519 4.674a1 1 0 00.95.69h4.907c.969 0 1.371 1.24.588 1.81l-3.97 2.883a1 1 0 00-.364 1.118l1.518 4.674c.3.922-.755 1.688-1.538 1.118l-3.971-2.883a1 1 0 00-1.17 0l-3.97 2.883c-.783.57-1.838-.197-1.538-1.118l1.518-4.674a1 1 0 00-.364-1.118L2.98 10.1c-.783-.57-.38-1.81.588-1.81h4.914a1 1 0 00.951-.69l1.519-4.674z" />
      </svg>
    )},
    { id: "Alerts", label: "Alerts", onClick: () => {}, icon: (active) => (
      <svg className={cn("w-5.5 h-5.5", active ? "text-primary" : "text-muted-foreground/80")} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.8">
        <path strokeLinecap="round" strokeLinejoin="round" d="M15 17h5l-1.405-1.405A2.032 2.032 0 0118 14.158V11a6.002 6.002 0 00-4-5.659V5a2 2 0 10-4 0v.341C7.67 6.165 6 8.388 6 11v3.159c0 .538-.214 1.055-.595 1.436L4 17h5m6 0v1a3 3 0 11-6 0v-1m6 0H9" />
      </svg>
    )},
    { id: "News", label: "News", onClick: () => {}, icon: (active) => (
      <svg className={cn("w-5.5 h-5.5", active ? "text-primary" : "text-muted-foreground/80")} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.8">
        <path strokeLinecap="round" strokeLinejoin="round" d="M19 20H5a2 2 0 01-2-2V6a2 2 0 012-2h10a2 2 0 012 2v1m2 13a2 2 0 01-2-2V7m2 13a2 2 0 002-2V9a2 2 0 00-2-2h-2m-4-3H9M7 16h6M7 8h6v4H7V8z" />
      </svg>
    )},
    { id: "Settings", label: "Settings", onClick: () => {}, icon: (active) => (
      <svg className={cn("w-5.5 h-5.5", active ? "text-primary" : "text-muted-foreground/80")} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.8">
        <path strokeLinecap="round" strokeLinejoin="round" d="M10.325 4.317c.426-1.756 2.924-1.756 3.35 0a1.724 1.724 0 002.573 1.066c1.543-.94 3.31.826 2.37 2.37a1.724 1.724 0 001.065 2.572c1.756.426 1.756 2.924 0 3.35a1.724 1.724 0 00-1.066 2.573c.94 1.543-.826 3.31-2.37 2.37a1.724 1.724 0 00-2.572 1.065c-.426 1.756-2.924 1.756-3.35 0a1.724 1.724 0 00-2.573-1.066c-1.543.94-3.31-.826-2.37-2.37a1.724 1.724 0 00-1.065-2.572c-1.756-.426-1.756-2.924 0-3.35a1.724 1.724 0 001.066-2.574c-.94-1.543.826-3.31 2.37-2.37.996.608 2.296.07 2.572-1.065z" />
        <path strokeLinecap="round" strokeLinejoin="round" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
      </svg>
    )}
  ];

  // Grid layout class based on number of charts and chosen column preference
  const getGridColsClass = (count) => {
    if (chartsPerRow !== null) {
      if (chartsPerRow === 1) return "grid-cols-1";
      if (chartsPerRow === 2) return "grid-cols-1 md:grid-cols-2";
      if (chartsPerRow === 3) return "grid-cols-1 md:grid-cols-2 lg:grid-cols-3";
      return "grid-cols-1 md:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4";
    }

    if (count <= 1) return "grid-cols-1";
    // Always default to exactly 2 columns/stocks per row!
    return "grid-cols-1 md:grid-cols-2";
  };


  return (
    <div className="flex h-screen w-full bg-background text-foreground transition-colors duration-200 overflow-hidden font-sans">
      
      {/* Collapsible Sidebar */}
      <Sidebar
        currentPage="sectorscope"
        activeSidebarTab="Scanners"
        setActiveSidebarTab={() => {}}
        isCollapsed={isCollapsed}
        setIsCollapsed={setIsCollapsed}
      />

      {/* Main Panel Content */}
      <main className="flex-1 flex flex-col min-w-0 bg-background overflow-y-auto pb-16 md:pb-0 relative">
        
        {/* Top Header */}
        <header className="h-16 border-b border-border bg-card/50 backdrop-blur-md flex items-center justify-between px-6 shrink-0 relative z-20">
          <div className="flex items-center gap-3">
            {isCollapsed && (
              <button 
                onClick={() => setIsCollapsed(false)}
                className="hidden md:flex p-1.5 rounded-lg bg-secondary border border-border text-muted-foreground hover:text-foreground cursor-pointer transition-colors shadow-sm focus:outline-none"
                title="Expand Sidebar"
              >
                <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                  <path strokeLinecap="round" strokeLinejoin="round" d="M13 5l7 7-7 7M5 5l7 7-7 7" />
                </svg>
              </button>
            )}
            <button 
              onClick={handleBack}
              type="button"
              className="flex items-center gap-1.5 px-3 py-1.5 text-[11px] font-extrabold uppercase bg-secondary hover:bg-secondary/80 text-foreground rounded-lg border border-border cursor-pointer transition-all duration-200"
            >
              <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                <path strokeLinecap="round" strokeLinejoin="round" d="M10 19l-7-7m0 0l7-7m-7 7h18" />
              </svg>
              <span>Back</span>
            </button>
            
            <div className="flex flex-col">
              <h1 className="text-sm font-black tracking-tight text-foreground uppercase font-display flex items-center gap-2">
                <span>{sectorName} Sector Multi-Charts</span>
              </h1>
              <p className="text-[10px] text-muted-foreground font-semibold leading-tight mt-0.5">
                Viewing charts for {symbols.length} selected stocks
              </p>
            </div>
          </div>

          <div className="flex items-center gap-4">
            {/* Dynamic Grid Layout Picker */}
            <div className="hidden sm:flex items-center gap-1.5 bg-secondary p-0.5 rounded-lg border border-border select-none shrink-0">
              <span className="text-[10px] font-black uppercase text-muted-foreground/80 px-2.5 tracking-wider">Layout:</span>
              {[1, 2, 3, 4].map((num) => {
                // Default to highlight 2 Col if nothing is clicked
                const isActive = chartsPerRow === num || (chartsPerRow === null && num === 2);
                return (
                  <button
                    key={num}
                    type="button"
                    onClick={() => setChartsPerRow(num)}
                    className={cn(
                      "px-3 py-1.5 text-[10px] font-extrabold rounded-md cursor-pointer transition-all duration-200 uppercase",
                      isActive
                        ? "bg-primary text-primary-foreground shadow-sm"
                        : "text-muted-foreground hover:text-foreground hover:bg-secondary/40"
                    )}
                  >
                    {num} Col
                  </button>
                );
              })}
            </div>

            <div className="flex items-center gap-1.5 rounded-full px-2.5 py-1 border border-emerald-200 dark:border-emerald-950 bg-emerald-50 dark:bg-emerald-950/20 text-[10px] font-extrabold text-emerald-600 dark:text-emerald-400 shrink-0">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-500 animate-pulse" />
              TradingView Web Widget
            </div>
          </div>
        </header>

        {/* Scrollable Charts Grid Content */}
        <div className="flex-1 overflow-y-auto p-4 xl:p-6 no-scrollbar">
          {symbols.length === 0 ? (
            <div className="bg-card rounded-xl border border-border p-8 text-center max-w-md mx-auto my-12 shadow-sm">
              <svg className="w-12 h-12 text-muted-foreground/50 mx-auto mb-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.5">
                <path strokeLinecap="round" strokeLinejoin="round" d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 002 2h2a2 2 0 002-2" />
              </svg>
              <h3 className="text-sm font-bold text-foreground mb-1">No Stocks Selected</h3>
              <p className="text-xs text-muted-foreground mb-4">
                Please return to the Sector Scope dashboard and check the boxes next to the stocks you want to chart.
              </p>
              <button 
                onClick={handleBack}
                type="button"
                className="px-4 py-2 text-xs font-black uppercase text-white bg-indigo-600 dark:bg-indigo-500 rounded-lg shadow-sm hover:bg-indigo-700 transition-colors cursor-pointer"
              >
                Go to Sector Scope
              </button>
            </div>
          ) : (
            <div className={cn("grid gap-4 items-stretch", getGridColsClass(symbols.length))}>
              {symbols.map((symbol) => (
                <ChartWidget key={symbol} symbol={symbol} theme={theme} />
              ))}
            </div>
          )}
        </div>

      {/* ==================== MOBILE BOTTOM NAVIGATION ==================== */}
      <MobileBottomNav activeId="Scanners" />
      </main>

    </div>
  );
}
