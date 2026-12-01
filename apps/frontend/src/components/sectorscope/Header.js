"use client";

import React, { useState, useEffect, useRef } from "react";
import { ThemeToggle } from "@/components/ui/ThemeToggle";
import { NotificationsDropdown } from "./NotificationsDropdown";
import { useAuthStore } from "@/store/useAuthStore";
import { apiClient, apiGet, deleteCookie, getCookie } from "@/lib/api";
import { useRouter } from "next/navigation";
import { cn } from "@/lib/utils";

export function Header({
  currentTime,
  timeframe,
  setTimeframe,
  onRefresh,
  isRefreshing,
  isCollapsed,
  setIsCollapsed,
  title = "Sector Scope & Stocks",
  subtitle = "All Nifty Sectors Overview & Live Stocks",
  showTimeframe = true,
  indicatorText = "1",
  showNotifications = false,
  isMarketOpen: isMarketOpenProp,
  marketStatus: marketStatusProp,
}) {
  const [showNotificationsDropdown, setShowNotificationsDropdown] = useState(false);
  const dropdownRef = useRef(null);
  const router = useRouter();
  const [isMarketOpen, setIsMarketOpen] = useState(false);
  const [marketStatus, setMarketStatus] = useState(null); // Full status object from API

  // Fetch /api/market-status if not provided as prop
  useEffect(() => {
    if (marketStatusProp !== undefined && marketStatusProp !== null) {
      setMarketStatus(marketStatusProp);
      setIsMarketOpen(marketStatusProp.status === "open" || marketStatusProp.status === "pre-open");
      return;
    }

    let statusTimeout = null;
    let isSubscribed = true;

    const pollMarketStatus = async () => {
      try {
        const res = await apiGet("/api/market-status");
        if (!isSubscribed) return;

        // apiGet unwraps response.data directly
        const data = (res && typeof res === "object" && res.status) ? res : (res?.data || res);

        if (data && data.status) {
          setMarketStatus(data);
          setIsMarketOpen(data.status === "open" || data.status === "pre-open");
        }

        let delay = 30000;
        if (data?.next_change) {
          const nextChange = new Date(data.next_change).getTime();
          const now = Date.now();
          delay = Math.max(15000, Math.min(300000, nextChange - now + 2000));
        } else {
          const { isMarketOpenIST } = await import("@/lib/market");
          delay = isMarketOpenIST() ? 30000 : 300000;
        }

        if (isSubscribed) {
          statusTimeout = setTimeout(pollMarketStatus, delay);
        }
      } catch (e) {
        console.warn("Market status polling error:", e);
        if (isSubscribed) {
          statusTimeout = setTimeout(pollMarketStatus, 30000);
        }
      }
    };

    pollMarketStatus();

    return () => {
      isSubscribed = false;
      if (statusTimeout) clearTimeout(statusTimeout);
    };
  }, [marketStatusProp]);

  const clearAuth = useAuthStore((state) => state.clearAuth);
  const [isLoggingOut, setIsLoggingOut] = useState(false);

  const handleLogout = async () => {
    setIsLoggingOut(true);
    try {
      const rfToken = getCookie("refresh_token") || getCookie("refreshToken");
      await apiClient.post("/api/auth/logout", {
        refreshToken: rfToken,
        refresh_token: rfToken
      });
    } catch (err) {
      console.error("Logout request failed:", err);
    } finally {
      if (typeof window !== "undefined") {
        localStorage.setItem("explicit_logout", "true");
      }
      clearAuth();
      deleteCookie("accessToken");
      deleteCookie("refresh_token");
      deleteCookie("refreshToken");
      deleteCookie("logged_in");
      router.push("/login");
      setIsLoggingOut(false);
    }
  };

  useEffect(() => {
    function handleClickOutside(event) {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target)) {
        setShowNotificationsDropdown(false);
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  return (
    <header className="bg-white dark:bg-card border-b border-border p-4 flex flex-col md:flex-row md:items-center md:justify-between gap-4 sticky top-0 z-20 shadow-sm">
      
      {/* Title Area */}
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
        {/* Circled Indicator */}
        {indicatorText && (
          <div className="h-6 w-6 rounded-full bg-emerald-600 dark:bg-emerald-500 text-white font-extrabold flex items-center justify-center text-xs shrink-0 shadow-sm">
            {indicatorText}
          </div>
        )}
        <div>
          <h1 className="text-base font-black tracking-tight text-foreground font-display flex items-center gap-1.5 uppercase">
            {title}
          </h1>
          <p className="text-[11px] text-muted-foreground font-bold tracking-wide">
            {subtitle}
          </p>
        </div>
      </div>

      {/* Control Area */}
      <div className="flex flex-col sm:flex-row sm:items-center gap-3 sm:gap-4 ml-auto">
        
        {/* Market Status and Clock */}
        <div className="flex items-center gap-3">
          {/* pulsating market status indicator - shows detailed status from NSE API */}
          <div className={cn(
            "flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[10px] font-extrabold uppercase select-none border",
            (() => {
              if (!marketStatus) return "bg-amber-500/10 border-amber-500/20 text-amber-600 dark:text-amber-400";
              switch (marketStatus.status) {
                case "open": return "bg-emerald-500/10 border-emerald-500/20 text-emerald-600 dark:text-emerald-400";
                case "pre-open": return "bg-blue-500/10 border-blue-500/20 text-blue-600 dark:text-blue-400";
                case "post-close": return "bg-purple-500/10 border-purple-500/20 text-purple-600 dark:text-purple-400";
                case "halted": return "bg-amber-500/10 border-amber-500/20 text-amber-600 dark:text-amber-400";
                case "closed":
                  return marketStatus.source === "holiday"
                    ? "bg-gray-500/10 border-gray-500/20 text-gray-600 dark:text-gray-400"
                    : "bg-rose-500/10 border-rose-500/20 text-rose-600 dark:text-rose-500";
                default: return "bg-amber-500/10 border-amber-500/20 text-amber-600 dark:text-amber-400";
              }
            })()
          )}>
            <span className="relative flex h-1.5 w-1.5">
              {marketStatus?.status === "open" ? (
                <>
                  <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-500 opacity-75"></span>
                  <span className="relative inline-flex rounded-full h-1.5 w-1.5 bg-emerald-500"></span>
                </>
              ) : marketStatus?.status === "pre-open" ? (
                <span className="relative inline-flex rounded-full h-1.5 w-1.5 bg-blue-500 animate-pulse"></span>
              ) : marketStatus?.status === "halted" ? (
                <span className="relative inline-flex rounded-full h-1.5 w-1.5 bg-amber-500 animate-pulse"></span>
              ) : (
                <span className="relative inline-flex rounded-full h-1.5 w-1.5 bg-rose-500"></span>
              )}
            </span>
            <span className="ml-1.5">
              {marketStatus ? (
                <>
                  {marketStatus.status === "open" && "Market Open"}
                  {marketStatus.status === "pre-open" && "Pre-Open"}
                  {marketStatus.status === "post-close" && "Post-Close"}
                  {marketStatus.status === "halted" && "Halted / No Data"}
                  {marketStatus.status === "closed" && (
                    marketStatus.source === "holiday" ? "Holiday" : "Market Closed"
                  )}
                </>
              ) : (
                isMarketOpen ? "Market Open" : "Market Closed"
              )}
            </span>
          </div>

          {/* Source indicator (NSE API vs fallback) */}
          {marketStatus && (
            <span className="text-[9px] font-bold text-muted-foreground uppercase tracking-wider">
              {(() => {
                const baseSource = marketStatus.source.replace("_cached", "");
                if (baseSource === "nse_api") return "[NSE]";
                if (baseSource === "fallback_schedule") return "[SCHED]";
                return `[${baseSource.toUpperCase()}]`;
              })()}
            </span>
          )}

          {/* Live ticking clock */}
          <span className="text-[11px] font-bold font-mono text-muted-foreground uppercase tracking-wider">
            {currentTime || "—"}
          </span>
        </div>

        {/* Action icons & timeframe toggle */}
        <div className="flex items-center gap-2 border-t sm:border-t-0 pt-2 sm:pt-0 border-border/60">
          
          {/* Timeframe pill selector */}
          {showTimeframe && timeframe && setTimeframe && (
            <div className="flex bg-secondary p-0.5 rounded-lg border border-border mr-1.5 select-none shrink-0">
              {["1H", "1D"].map((tf) => (
                <button
                  key={tf}
                  type="button"
                  onClick={() => setTimeframe(tf)}
                  className={`px-3 py-1 text-[10px] font-extrabold rounded-md cursor-pointer transition-all duration-200 ${
                    timeframe === tf
                      ? "bg-primary text-primary-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground"
                  }`}
                >
                  {tf}
                </button>
              ))}
            </div>
          )}

          {/* Refresh button */}
          {onRefresh && (
            <button
              onClick={onRefresh}
              type="button"
              className="group relative w-9 h-9 flex items-center justify-center rounded-lg border border-border/80 bg-card hover:bg-secondary text-muted-foreground hover:text-foreground cursor-pointer transition-all duration-300 shadow-sm hover:scale-105 active:scale-95 focus:outline-none"
              title="Refresh Data"
            >
              <svg
                className={`w-[18px] h-[18px] transition-transform duration-700 ease-out ${
                  isRefreshing ? "animate-spin text-primary" : "group-hover:rotate-[360deg]"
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
          )}

          {/* Notifications Bell with Popover Dropdown */}
          {showNotifications && (
            <div className="relative" ref={dropdownRef}>
              <button 
                type="button"
                onClick={() => setShowNotificationsDropdown(!showNotificationsDropdown)}
                className="group relative w-9 h-9 flex items-center justify-center rounded-lg border border-border/80 bg-card hover:bg-secondary text-muted-foreground hover:text-foreground cursor-pointer transition-all duration-300 shadow-sm hover:scale-105 active:scale-95 focus:outline-none"
                title="Notifications"
              >
                <svg
                  xmlns="http://www.w3.org/2000/svg"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  className="w-[18px] h-[18px] transition-transform duration-300 ease-out group-hover:rotate-12"
                >
                  <path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9" />
                  <path d="M10.3 21a1.94 1.94 0 0 0 3.4 0" />
                </svg>
                <span className="absolute top-1.5 right-1.5 h-2 w-2 bg-rose-500 rounded-full animate-pulse shadow-sm" />
              </button>

              {/* Notification Popover Dropdown Component */}
              {showNotificationsDropdown && (
                <NotificationsDropdown onClose={() => setShowNotificationsDropdown(false)} />
              )}
            </div>
          )}

          {/* Logout button */}
          <button 
            onClick={handleLogout}
            type="button"
            className="group relative w-9 h-9 flex items-center justify-center rounded-lg border border-border/80 bg-card hover:bg-secondary text-muted-foreground hover:text-rose-500 cursor-pointer transition-all duration-300 shadow-sm hover:scale-105 active:scale-95 focus:outline-none"
            title="Sign Out"
            disabled={isLoggingOut}
          >
            {isLoggingOut ? (
              <div className="animate-spin rounded-full h-4.5 w-4.5 border-t-2 border-rose-500"></div>
            ) : (
              <svg 
                className="w-[18px] h-[18px]" 
                viewBox="0 0 24 24"
                fill="none" 
                stroke="currentColor" 
                strokeWidth="2"
                strokeLinecap="round" 
                strokeLinejoin="round"
              >
                <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
                <polyline points="16 17 21 12 16 7" />
                <line x1="21" y1="12" x2="9" y2="12" />
              </svg>
            )}
          </button>

          {/* Theme toggle switcher */}
          <ThemeToggle />
        </div>
      </div>
    </header>
  );
}
