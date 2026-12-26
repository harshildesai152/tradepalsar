"use client";

import React, { useState, useEffect, useLayoutEffect } from "react";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";
import { apiGet } from "@/lib/api";
import { isMarketHoliday, setMarketHolidays } from "@/lib/market";
import { useMenuNavigation } from "@/hooks/useMenuNavigation";

// Page each main menu item opens (used to mark the clicked item while loading).
const ITEM_HREF = {
  "OI Analytics": "/oianalytics",
  Scanners: "/sectorscope",
  "CZ Scanner": "/cz",
  DMPE: "/dmpe",
  Watchlist: "/watchlist",
  Signals: "/signals",
  "Tip Chat": "/oianalytics?tab=Tip Chat",
  Journal: "/journal",
  News: "/oianalytics?tab=News",
  Account: "/account",
  Ops: "/ops",
};

// Pages that show Trade Chat and News inside themselves (no page change).
const IN_PAGE_TAB_ROUTES = ["/oianalytics", "/signals", "/sectorscope", "/cz"];

// A tab opened from this site (new tab or window) shows its page alone, without the menu, until ">>"
// is pressed there. Such a tab starts with no history and names this site as where it came from.
let pageAlone = null;
function showsPageAlone() {
  if (typeof window === "undefined") return false;
  pageAlone ??= window.history.length === 1 && document.referrer.startsWith(`${window.location.origin}/`);
  return pageAlone;
}

/**
 * Round ">>" button that brings a collapsed menu back. The shared Header shows
 * it next to the page title; pages with their own top bar (Sector Scope &
 * Stocks) put this one in the top-left corner of that bar.
 */
export function SidebarExpandButton({ isCollapsed, setIsCollapsed, className }) {
  if (!isCollapsed) return null;
  return (
    <button
      type="button"
      onClick={() => {
        pageAlone = false;
        setIsCollapsed(false);
      }}
      title="Show menu"
      aria-label="Show menu"
      // Inline so a page's own button reset (e.g. Sector Flux) can't square it off.
      style={{ borderRadius: 9999, padding: 0 }}
      className={cn(
        "hidden md:grid place-items-center w-9 h-9 shrink-0 rounded-full border border-slate-200 dark:border-slate-700 bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-200 hover:text-blue-600 hover:border-blue-300 dark:hover:text-blue-400 active:scale-95 shadow-sm transition-all duration-150 cursor-pointer focus-visible:outline-2 focus-visible:outline-blue-500",
        className
      )}
    >
      <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5" aria-hidden="true">
        <path strokeLinecap="round" strokeLinejoin="round" d="M13 5l7 7-7 7M5 5l7 7-7 7" />
      </svg>
    </button>
  );
}

function NavSpinner() {
  return (
    <svg className="w-3.5 h-3.5 ml-auto shrink-0 animate-spin text-blue-600 dark:text-blue-400" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <circle cx="12" cy="12" r="9" stroke="currentColor" strokeOpacity=".25" strokeWidth="3" />
      <path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
    </svg>
  );
}

/**
 * Menu entry as a real link, so the browser can open it elsewhere too: right click (new tab, new
 * window, split view), Ctrl/Cmd or middle click, or dragging it to the tab strip. A plain click runs
 * `onSelect` and stays in this tab. The arrow shown on hover opens the page in a new tab.
 */
function MenuLink({ href, label, isLoading, arrowClassName, onSelect, children, ...rest }) {
  const url = encodeURI(href);
  return (
    <div className="relative group">
      <a
        href={url}
        onClick={(e) => {
          if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
          e.preventDefault();
          onSelect();
        }}
        aria-busy={isLoading || undefined}
        // public/style.css gives every <button> the inherited font and colour, over its classes.
        // These entries were buttons: the same here keeps the menu's look.
        style={{ font: "inherit", color: "inherit" }}
        {...rest}
      >
        {children}
      </a>
      {arrowClassName && !isLoading && (
        <a
          href={url}
          target="_blank"
          rel="noopener"
          tabIndex={-1} // the keyboard has Ctrl/Cmd + Enter on the entry itself
          title="Open in new tab"
          aria-label={`Open ${label} in new tab`}
          // flex, not grid: the Sector Scope page styles every ".grid" on it, and that pushed the arrow out
          // of its circle onto the page's name.
          className={cn(
            "absolute top-1/2 -translate-y-1/2 flex items-center justify-center w-5 h-5 rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-500 dark:text-slate-300 hover:text-blue-600 hover:border-blue-300 dark:hover:text-blue-400 shadow-sm invisible group-hover:visible",
            arrowClassName
          )}
        >
          <svg className="w-3 h-3 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5" aria-hidden="true">
            <path strokeLinecap="round" strokeLinejoin="round" d="M7 17L17 7M9 7h8v8" />
          </svg>
        </a>
      )}
    </div>
  );
}

function SubMenuLink({ href, label, isActive, pendingHref, onSelect }) {
  const isLoading = pendingHref === href;
  return (
    <MenuLink
      href={href}
      label={label}
      isLoading={isLoading}
      arrowClassName="-left-4.5" // the longest label leaves no room on the right
      onSelect={onSelect}
      className={cn(
        "w-full flex items-center gap-2 text-left py-1.5 px-2.5 text-[10px] leading-tight font-extrabold uppercase tracking-wider rounded-lg transition-colors cursor-pointer whitespace-nowrap active:scale-[0.98] active:bg-blue-100/60 dark:active:bg-blue-950/40 group-hover:bg-slate-100/70 dark:group-hover:bg-slate-800/40",
        isActive || isLoading
          ? "text-blue-600 dark:text-blue-400 font-extrabold"
          : "text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200"
      )}
    >
      {label}
      {isLoading && <NavSpinner />}
    </MenuLink>
  );
}

export function Sidebar({
  currentPage, // "oianalytics" | "signals" | "sectorscope" | "sectorscopestructure" | "journal"
  activeSidebarTab,
  setActiveSidebarTab,
  isCollapsed,
  setIsCollapsed
}) {
  // Instant click feedback + background prefetch of every menu page.
  const { go, pendingHref } = useMenuNavigation();
  const pathname = usePathname();
  const opensTabsInPage = IN_PAGE_TAB_ROUTES.includes(pathname);
  // Trade Chat / News is covering this page's own content.
  const isInPageTabOpen = activeSidebarTab === "Tip Chat" || activeSidebarTab === "News";
  const [time, setTime] = useState("");
  const [isMarketOpen, setIsMarketOpen] = useState(false);
  const [isOiDropdownOpen, setIsOiDropdownOpen] = useState(
    currentPage === "oianalytics" || currentPage === "buildup"
  );
  const [isSpDropdownOpen, setIsSpDropdownOpen] = useState(
    currentPage === "sectorscope" || currentPage === "spstructure" || currentPage === "sectorscopestructure"
  );

  // Closed from the very first frame, or the menu would show up and slide shut.
  const isClosed = isCollapsed || showsPageAlone();
  useLayoutEffect(() => {
    if (showsPageAlone()) setIsCollapsed(true);
  }, [setIsCollapsed]);

  // Load/restore persisted dropdown states from localStorage on client-side mount and routing changes
  useEffect(() => {
    const savedOi = localStorage.getItem("sidebar_oi_open");
    const savedSp = localStorage.getItem("sidebar_sp_open");
    const timer = setTimeout(() => {
      if (currentPage === "oianalytics" || currentPage === "buildup") {
        setIsOiDropdownOpen(true);
      } else if (savedOi !== null) {
        setIsOiDropdownOpen(savedOi === "true");
      }

      if (currentPage === "sectorscope" || currentPage === "spstructure" || currentPage === "sectorscopestructure") {
        setIsSpDropdownOpen(true);
      } else if (savedSp !== null) {
        setIsSpDropdownOpen(savedSp === "true");
      }
    }, 0);
    return () => clearTimeout(timer);
  }, [currentPage]);

  // Adjust state during render if currentPage changes to ensure active section is expanded
  const [prevCurrentPage, setPrevCurrentPage] = useState(currentPage);
  if (currentPage !== prevCurrentPage) {
    setPrevCurrentPage(currentPage);
    if (currentPage === "oianalytics" || currentPage === "buildup") {
      setIsOiDropdownOpen(true);
      if (typeof window !== "undefined") {
        localStorage.setItem("sidebar_oi_open", "true");
      }
    }
    if (currentPage === "sectorscope" || currentPage === "spstructure" || currentPage === "sectorscopestructure") {
      setIsSpDropdownOpen(true);
      if (typeof window !== "undefined") {
        localStorage.setItem("sidebar_sp_open", "true");
      }
    }
  }

  // Trade Chat and News open inside other pages: name the browser tab after them meanwhile.
  useEffect(() => {
    if (!isInPageTabOpen) return undefined;
    const title = `${activeSidebarTab === "News" ? "News" : "Trade Chat"} | Trade Pulsar`;
    let pageTitle = title;
    const name = () => {
      if (document.title === title) return;
      pageTitle = document.title;
      document.title = title;
    };
    name();
    // The page's own title often arrives after this, above all in a newly opened tab.
    const watch = new MutationObserver(name);
    watch.observe(document.head, { childList: true, subtree: true, characterData: true });
    return () => {
      watch.disconnect();
      document.title = pageTitle; // the page's own again, or the next page's if that is in already
    };
  }, [isInPageTabOpen, activeSidebarTab]);

  // The NSE holidays come with the market status; not every page has the Header that asks for it.
  useEffect(() => {
    apiGet("/api/market-status").then((status) => setMarketHolidays(status?.holidays)).catch(() => {});
  }, []);

  // Live ticking clock and Indian stock market status check
  useEffect(() => {
    const updateTimeAndStatus = () => {
      const options = {
        timeZone: "Asia/Kolkata",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hour12: true
      };
      try {
        const now = new Date();
        const formatted = new Intl.DateTimeFormat("en-US", options).format(now);
        setTime(formatted);

        // Indian market hours are Monday to Friday, 9:15 AM to 3:30 PM (IST), except NSE holidays
        const marketTimeOptions = { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hour12: false };
        const timeStr = new Intl.DateTimeFormat('en-US', marketTimeOptions).format(now);
        const [hour, minute] = timeStr.split(':').map(Number);

        const dayFormatter = new Intl.DateTimeFormat('en-US', { timeZone: 'Asia/Kolkata', weekday: 'short' });
        const day = dayFormatter.format(now);

        const isDayOff = day === 'Sat' || day === 'Sun' || isMarketHoliday(now);
        const totalMinutes = hour * 60 + minute;
        const startMinutes = 9 * 60 + 15; // 09:15
        const endMinutes = 15 * 60 + 30; // 15:30

        setIsMarketOpen(!isDayOff && totalMinutes >= startMinutes && totalMinutes < endMinutes);
      } catch (e) {
        // Fallback if timezone formatting fails
        const now = new Date();
        setTime(now.toLocaleTimeString("en-US", { hour12: true }));
        setIsMarketOpen(true);
      }
    };
    updateTimeAndStatus();
    const interval = setInterval(updateTimeAndStatus, 1000);
    return () => clearInterval(interval);
  }, []);

  const sidebarItems = [
    {
      id: "OI Analytics",
      label: "OI ANALYTICS",
      number: "01",
      onClick: () => {
        if ((currentPage === "oianalytics" || currentPage === "buildup") && !isInPageTabOpen) {
          const nextState = !isOiDropdownOpen;
          setIsOiDropdownOpen(nextState);
          localStorage.setItem("sidebar_oi_open", String(nextState));
        } else {
          setIsOiDropdownOpen(true);
          localStorage.setItem("sidebar_oi_open", "true");
          go("/oianalytics", () => setActiveSidebarTab("OI Analytics"));
        }
      },
      icon: (active) => (
        <svg className="w-[22px] h-[22px]" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
          <defs>
            <linearGradient id="oi-grad-bg" x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor={active ? "#93c5fd" : "#cbd5e1"} />
              <stop offset="100%" stopColor={active ? "#1e40af" : "#475569"} />
            </linearGradient>
            <linearGradient id="oi-grad-pie" x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor="#3b82f6" />
              <stop offset="100%" stopColor="#1d4ed8" />
            </linearGradient>
            <filter id="oi-shadow" x="-20%" y="-20%" width="140%" height="140%">
              <feDropShadow dx="0" dy="1.5" stdDeviation="1.2" floodOpacity="0.25" />

            </filter>
          </defs>
          {/* Base gloss ring */}
          <circle cx="12" cy="12" r="8" stroke="url(#oi-grad-bg)" strokeWidth="2.5" opacity="0.85" />
          {/* Active 3D progress cutout segment */}
          <path d="M12 4 A8 8 0 0 1 20 12 L17 12 A5 5 0 0 0 12 7 Z" fill="url(#oi-grad-pie)" filter="url(#oi-shadow)" />
        </svg>
      )
    },
    {
      id: "Scanners",
      label: "Sector Overview",
      number: "02",
      onClick: () => {
        if ((currentPage === "sectorscope" || currentPage === "spstructure" || currentPage === "sectorscopestructure") && !isInPageTabOpen) {
          const nextState = !isSpDropdownOpen;
          setIsSpDropdownOpen(nextState);
          localStorage.setItem("sidebar_sp_open", String(nextState));
        } else {
          setIsSpDropdownOpen(true);
          localStorage.setItem("sidebar_sp_open", "true");
          go("/sectorscope", () => setActiveSidebarTab("Scanners"));
        }
      },
      icon: (active) => (
        <svg className="w-[22px] h-[22px]" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
          <defs>
            <linearGradient id="sp-grad" x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor={active ? "#3b82f6" : "#475569"} />
              <stop offset="100%" stopColor={active ? "#1d4ed8" : "#1e293b"} />
            </linearGradient>
          </defs>
          <circle cx="10" cy="10" r="5.5" stroke="url(#sp-grad)" strokeWidth="2" />
          <rect x="7.5" y="11" width="1.5" height="3" rx="0.3" fill={active ? "#60a5fa" : "#94a3b8"} />
          <rect x="9.5" y="9.5" width="1.5" height="4.5" rx="0.3" fill={active ? "#3b82f6" : "#475569"} />
          <rect x="11.5" y="8" width="1.5" height="6" rx="0.3" fill={active ? "#2563eb" : "#334155"} />
          <path d="M14.5 14.5 L20 20" stroke="url(#sp-grad)" strokeWidth="2.5" strokeLinecap="round" />
        </svg>
      )
    },
    {
      id: "CZ Scanner",
      label: "SCZ SCANNER",
      number: "03",
      onClick: () => {
        if (currentPage === "cz") {
          setActiveSidebarTab("CZ Scanner");
        } else {
          go("/cz");
        }
      },
      icon: (active) => (
        <svg className="w-[22px] h-[22px]" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
          <defs>
            <linearGradient id="scz-grad" x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor={active ? "#3b82f6" : "#475569"} />
              <stop offset="100%" stopColor={active ? "#1d4ed8" : "#1e293b"} />
            </linearGradient>
          </defs>
          <path d="M12 2.5 L19.5 6.8 L19.5 17.2 L12 21.5 L4.5 17.2 L4.5 6.8 Z" stroke="url(#scz-grad)" strokeWidth="2" strokeLinejoin="round" />
          <rect x="8" y="13" width="1.8" height="4" rx="0.3" fill={active ? "#93c5fd" : "#94a3b8"} />
          <rect x="11.1" y="9" width="1.8" height="8" rx="0.3" fill={active ? "#3b82f6" : "#475569"} />
          <rect x="14.2" y="11" width="1.8" height="6" rx="0.3" fill={active ? "#2563eb" : "#334155"} />
        </svg>
      )
    },
    {
      id: "DMPE",
      label: "DMPE SCANNER",
      number: "04",
      onClick: () => {
        if (currentPage === "dmpe") {
          setActiveSidebarTab("DMPE");
        } else {
          go("/dmpe");
        }
      },
      icon: (active) => (
        <svg className="w-[22px] h-[22px]" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
          <defs>
            <linearGradient id="dmpe-grad" x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor={active ? "#60a5fa" : "#64748b"} />
              <stop offset="100%" stopColor={active ? "#1d4ed8" : "#1e293b"} />
            </linearGradient>
          </defs>
          <polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2" stroke="url(#dmpe-grad)" strokeWidth="2" strokeLinejoin="round" fill={active ? "url(#dmpe-grad)" : "none"} fillOpacity={active ? "0.15" : "0"} />
        </svg>
      )
    },
    {
      id: "Watchlist",
      label: "WATCHLIST",
      number: "05",
      onClick: () => {
        if (currentPage === "watchlist") {
          setActiveSidebarTab("Watchlist");
        } else {
          go("/watchlist");
        }
      },
      icon: (active) => (
        <svg className="w-[22px] h-[22px]" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
          <defs>
            <linearGradient id="star-grad" x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor={active ? "#60a5fa" : "#64748b"} />
              <stop offset="100%" stopColor={active ? "#2563eb" : "#1e293b"} />
            </linearGradient>
          </defs>
          <path d="M12 2 L15.09 8.26 L22 9.27 L17 14.14 L18.18 21.02 L12 17.77 L5.82 21.02 L7 14.14 L2 9.27 L8.91 8.26 Z" stroke="url(#star-grad)" strokeWidth="2" fill={active ? "url(#star-grad)" : "none"} fillOpacity={active ? "0.15" : "0"} strokeLinejoin="round" />
        </svg>
      )
    },
    {
      id: "Signals",
      label: "TRADE SIGNALS",
      number: "06",
      onClick: () => {
        if (currentPage === "signals") {
          setActiveSidebarTab("Signals");
        } else {
          go("/signals");
        }
      },
      icon: (active) => (
        <svg className="w-[22px] h-[22px]" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
          <defs>
            <linearGradient id="sig-grad" x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor={active ? "#3b82f6" : "#64748b"} />
              <stop offset="100%" stopColor={active ? "#1d4ed8" : "#1e293b"} />
            </linearGradient>
          </defs>
          <path d="M3 17 L8 12 L13 14 L20.5 6.5" stroke="url(#sig-grad)" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
          <path d="M16 6.5 H20.5 V11" stroke="url(#sig-grad)" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
          <rect x="3.5" y="19" width="1.5" height="2" rx="0.3" fill={active ? "#93c5fd" : "#cbd5e1"} />
          <rect x="7" y="15" width="1.5" height="6" rx="0.3" fill={active ? "#60a5fa" : "#94a3b8"} />
          <rect x="10.5" y="16" width="1.5" height="5" rx="0.3" fill={active ? "#3b82f6" : "#64748b"} />
          <rect x="14" y="11" width="1.5" height="10" rx="0.3" fill={active ? "#2563eb" : "#475569"} />
          <rect x="17.5" y="9" width="1.5" height="12" rx="0.3" fill={active ? "#1e40af" : "#334155"} />
        </svg>
      )
    },
    {
      id: "Tip Chat",
      label: "TRADE CHAT",
      number: "07",
      onClick: () => {
        if (opensTabsInPage) {
          setActiveSidebarTab("Tip Chat");
        } else {
          go("/oianalytics?tab=Tip Chat");
        }
      },
      icon: (active) => (
        <svg className="w-[22px] h-[22px]" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
          <defs>
            <linearGradient id="chat-grad" x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor={active ? "#3b82f6" : "#475569"} />
              <stop offset="100%" stopColor={active ? "#1d4ed8" : "#1e293b"} />
            </linearGradient>
          </defs>
          <path d="M20 11.5 C20 15.5 16.5 18.5 12 18.5 C10.5 18.5 9 18.1 7.8 17.4 L4 18.5 L5.1 14.9 C4.4 13.9 4 12.7 4 11.5 C4 7.5 7.5 4.5 12 4.5 C16.5 4.5 20 7.5 20 11.5 Z" stroke="url(#chat-grad)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
          <circle cx="8.5" cy="11.5" r="1" fill={active ? "#2563eb" : "#475569"} />
          <circle cx="12" cy="11.5" r="1" fill={active ? "#2563eb" : "#475569"} />
          <circle cx="15.5" cy="11.5" r="1" fill={active ? "#2563eb" : "#475569"} />
        </svg>
      )
    },
    {
      id: "Journal",
      label: "JOURNAL",
      number: "08",
      onClick: () => {
        if (currentPage === "journal") {
          setActiveSidebarTab("Journal");
        } else {
          go("/journal");
        }
      },
      icon: (active) => (
        <svg className="w-[22px] h-[22px]" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
          <defs>
            <linearGradient id="book-grad" x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor={active ? "#3b82f6" : "#475569"} />
              <stop offset="100%" stopColor={active ? "#1d4ed8" : "#1e293b"} />
            </linearGradient>
          </defs>
          <path d="M12 6.25 C10.83 5.48 9.25 5 7.5 5 C5.75 5 4.17 5.48 3 6.25 V19.25 C4.17 18.48 5.75 18 7.5 18 C9.25 18 10.83 18.48 12 19.25 C13.17 18.48 14.75 18 16.5 18 C18.25 18 19.83 18.48 21 19.25 V6.25 C19.83 5.48 18.25 5 16.5 5 C14.75 5 13.17 5.48 12 6.25 Z" stroke="url(#book-grad)" strokeWidth="2" strokeLinejoin="round" />
          <path d="M12 5 V20" stroke="url(#book-grad)" strokeWidth="2" />
          <path d="M14.5 5 V11 L16.5 9.5 L18.5 11 V5" fill={active ? "#3b82f6" : "#475569"} fillOpacity="0.85" />
        </svg>
      )
    },
    {
      id: "News",
      label: "NEWS",
      number: "09",
      onClick: () => {
        if (opensTabsInPage) {
          setActiveSidebarTab("News");
        } else {
          go("/oianalytics?tab=News");
        }
      },
      icon: (active) => (
        <svg className="w-[22px] h-[22px]" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
          <defs>
            <linearGradient id="news-grad" x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor={active ? "#3b82f6" : "#475569"} />
              <stop offset="100%" stopColor={active ? "#1d4ed8" : "#1e293b"} />
            </linearGradient>
          </defs>
          <rect x="4" y="4" width="16" height="16" rx="1.5" stroke="url(#news-grad)" strokeWidth="2" />
          <path d="M7 8 H17" stroke={active ? "#2563eb" : "#475569"} strokeWidth="2" strokeLinecap="round" />
          <path d="M7 12 H13" stroke={active ? "#60a5fa" : "#64748b"} strokeWidth="2" strokeLinecap="round" />
          <path d="M7 16 H11" stroke={active ? "#93c5fd" : "#94a3b8"} strokeWidth="2" strokeLinecap="round" />
          <rect x="14" y="11" width="3" height="5" rx="0.3" fill={active ? "#3b82f6" : "#475569"} fillOpacity="0.25" stroke="url(#news-grad)" strokeWidth="1" />
        </svg>
      )
    },
    {
      id: "Account",
      label: "ACCOUNT",
      number: "10",
      onClick: () => {
        if (currentPage === "account") {
          setActiveSidebarTab("Account");
        } else {
          go("/account");
        }
      },
      icon: (active) => (
        <svg className="w-[22px] h-[22px]" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
          <defs>
            <linearGradient id="account-grad" x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor={active ? "#60a5fa" : "#64748b"} />
              <stop offset="100%" stopColor={active ? "#2563eb" : "#1e293b"} />
            </linearGradient>
          </defs>
          <circle cx="12" cy="8" r="4" stroke="url(#account-grad)" strokeWidth="2" />
          <path d="M3 20.5 C3 16.5 6.5 13.5 12 13.5 C17.5 13.5 21 16.5 21 20.5" stroke="url(#account-grad)" strokeWidth="2" strokeLinecap="round" />
        </svg>
      )
    },
    {
      id: "Ops",
      label: "DATA HEALTH",
      number: "11",
      onClick: () => {
        if (currentPage === "ops") {
          setActiveSidebarTab("Ops");
        } else {
          go("/ops");
        }
      },
      icon: (active) => (
        <svg className="w-[22px] h-[22px]" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
          <path d="M3 12 H7 L9.5 6 L14.5 18 L17 12 H21" stroke={active ? "#2563eb" : "#475569"} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      )
    }
  ];

  return (
    <>
    {pendingHref && (
      <div className="fixed top-0 left-0 right-0 h-[3px] z-[100] overflow-hidden pointer-events-none" role="progressbar" aria-label="Opening page">
        <div className="h-full w-1/3 bg-gradient-to-r from-blue-400 via-blue-600 to-indigo-500 rounded-r-full nav-progress-bar" />
      </div>
    )}
    <aside
      className={cn(
        "hidden md:flex flex-col border-r border-border bg-white dark:bg-card z-30 shrink-0 transition-all duration-300 ease-in-out overflow-hidden shadow-sm",
        isClosed ? "w-0 opacity-0 border-r-0" : "w-60 opacity-100"
      )}
    >
      {/* Brand Header */}
      <div className="flex items-center gap-2.5 px-4 py-5 border-b border-slate-100 dark:border-slate-800/80">
        {/* Slanted Astroid Star Logo */}
        <div
          onClick={() => go("/")}
          className="cursor-pointer shrink-0 transition-transform duration-300 hover:scale-105"
          style={{ transform: "rotate(-10deg)" }}
        >
          <svg className="w-10 h-10" viewBox="0 0 100 100" fill="none" xmlns="http://www.w3.org/2000/svg">
            <defs>
              <linearGradient id="logo-star-grad1" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stopColor="#60a5fa" />
                <stop offset="40%" stopColor="#3b82f6" />
                <stop offset="100%" stopColor="#1e40af" />
              </linearGradient>
              <linearGradient id="logo-star-grad2" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stopColor="#1d4ed8" />
                <stop offset="100%" stopColor="#0f172a" />
              </linearGradient>
            </defs>
            {/* Smooth 4-point star astroid base */}
            <path d="M50 10 C50 35 65 50 90 50 C65 50 50 65 50 90 C50 65 35 50 10 50 C35 50 50 35 50 10 Z" fill="url(#logo-star-grad1)" />
            {/* 3D split design shading */}
            <path d="M50 10 C50 35 65 50 90 50 L50 50 Z" fill="url(#logo-star-grad2)" opacity="0.35" />
            <path d="M50 90 C50 65 35 50 10 50 L50 50 Z" fill="url(#logo-star-grad2)" opacity="0.35" />
            <circle cx="50" cy="50" r="3" fill="#ffffff" />
          </svg>
        </div>

        {/* Brand Text Stack */}
        <div className="flex flex-col select-none">
          <div className="flex items-baseline gap-1">
            <span className="font-extrabold italic text-[15px] tracking-wide text-slate-800 dark:text-slate-200 uppercase leading-none font-display">TRADE</span>
            <span className="font-extrabold italic text-[17px] tracking-wide text-blue-600 dark:text-blue-400 uppercase leading-none font-display">PULSAR</span>
          </div>
          <span className="text-[7px] font-extrabold tracking-[0.2em] text-slate-400 dark:text-slate-500 uppercase mt-1 leading-none">SMART TRADING EDGE</span>
        </div>
      </div>

      {/* Menu Navigation Items */}
      <nav className="flex-1 py-3 overflow-y-auto no-scrollbar flex flex-col w-full">
        {sidebarItems.map((item, index) => {
          const isActive = item.id === activeSidebarTab;
          const isLoading = pendingHref !== null && pendingHref === ITEM_HREF[item.id];

          return (
            <React.Fragment key={item.id}>
              <MenuLink
                href={ITEM_HREF[item.id]}
                label={item.label}
                isLoading={isLoading}
                // The two groups have their caret there; their pages below have the arrow.
                arrowClassName={item.id !== "OI Analytics" && item.id !== "Scanners" ? "right-1" : undefined}
                onSelect={item.onClick}
                className={cn(
                  "w-full flex items-center py-3 px-4 cursor-pointer transition-all duration-150 relative select-none active:scale-[0.98] active:bg-blue-50 dark:active:bg-blue-950/30 focus-visible:outline-2 focus-visible:outline-blue-500 focus-visible:-outline-offset-2",
                  isActive || isLoading
                    ? "bg-gradient-to-r from-blue-50/70 to-transparent dark:from-blue-950/25 dark:to-transparent"
                    : "group-hover:bg-slate-100/70 dark:group-hover:bg-slate-800/40"
                )}
                title={item.label}
              >
                {/* Active left blue vertical indicator bar */}
                {(isActive || isLoading) && (
                  <div className={cn(
                    "absolute left-0 top-0 bottom-0 w-[4.5px] rounded-r-md animate-fade-in",
                    isLoading ? "bg-blue-400 animate-pulse" : "bg-blue-600 dark:bg-blue-500"
                  )} />
                )}

                {/* Icon + Label Row */}
                <div className="flex items-center gap-2.5">
                  <span className={cn(
                    "transition-transform duration-200 group-hover:scale-105 shrink-0",
                    isActive || isLoading ? "text-blue-600 dark:text-blue-400" : "text-slate-500 dark:text-slate-400"
                  )}>
                    {item.icon(isActive || isLoading)}
                  </span>
                  <span className={cn(
                    "text-[10.5px] font-extrabold tracking-wider font-sans uppercase transition-colors duration-200",
                    isActive || isLoading
                      ? "text-blue-600 dark:text-blue-400 font-extrabold"
                      : "text-slate-700 dark:text-slate-350"
                  )}>
                    {item.label}
                  </span>
                </div>

                {isLoading && <NavSpinner />}

                {/* Dropdown caret for OI Analytics */}
                {item.id === "OI Analytics" && !isLoading && (
                  <svg
                    className={cn(
                      "w-3.5 h-3.5 ml-auto text-slate-400 transition-transform duration-200",
                      isOiDropdownOpen ? "transform rotate-180 text-blue-500" : ""
                    )}
                    fill="none"
                    viewBox="0 0 24 24"
                    stroke="currentColor"
                    strokeWidth="2.5"
                  >
                    <path strokeLinecap="round" strokeLinejoin="round" d="M19 9l-7 7-7-7" />
                  </svg>
                )}

                {/* Dropdown caret for SP ENGINE */}
                {item.id === "Scanners" && !isLoading && (
                  <svg
                    className={cn(
                      "w-3.5 h-3.5 ml-auto text-slate-400 transition-transform duration-200",
                      isSpDropdownOpen ? "transform rotate-180 text-blue-500" : ""
                    )}
                    fill="none"
                    viewBox="0 0 24 24"
                    stroke="currentColor"
                    strokeWidth="2.5"
                  >
                    <path strokeLinecap="round" strokeLinejoin="round" d="M19 9l-7 7-7-7" />
                  </svg>
                )}
              </MenuLink>

              {/* Sub-menu dropdown list for OI Analytics */}
              {item.id === "OI Analytics" && isOiDropdownOpen && (
                <div className="flex flex-col pl-7 pr-3 py-1.5 gap-1 bg-slate-50/20 dark:bg-slate-900/10 border-l-[3px] border-blue-500/30 ml-4 animate-fade-in">
                  <SubMenuLink
                    href="/oianalytics"
                    label="Analytics Dashboard"
                    isActive={currentPage === "oianalytics" && !isInPageTabOpen}
                    pendingHref={pendingHref}
                    onSelect={() => go("/oianalytics", () => setActiveSidebarTab("OI Analytics"))}
                  />
                  <SubMenuLink
                    href="/oianalytics/buildup"
                    label="OI Build-Up"
                    isActive={currentPage === "buildup"}
                    pendingHref={pendingHref}
                    onSelect={() => go("/oianalytics/buildup")}
                  />
                  <SubMenuLink
                    href="/oianalytics/stock-oi"
                    label="Stock OI"
                    isActive={currentPage === "stock-oi"}
                    pendingHref={pendingHref}
                    onSelect={() => go("/oianalytics/stock-oi")}
                  />
                </div>
              )}

              {/* Sub-menu dropdown list for SP ENGINE */}
              {item.id === "Scanners" && isSpDropdownOpen && (
                <div className="flex flex-col pl-7 pr-3 py-1.5 gap-1 bg-slate-50/20 dark:bg-slate-900/10 border-l-[3px] border-blue-500/30 ml-4 animate-fade-in">
                  <SubMenuLink
                    href="/sectorscope"
                    label="Sector Flux"
                    isActive={currentPage === "sectorscope" && !isInPageTabOpen}
                    pendingHref={pendingHref}
                    onSelect={() => go("/sectorscope", () => setActiveSidebarTab("Scanners"))}
                  />
                  <SubMenuLink
                    href="/sectorscope/sp-structure"
                    label="SP Structure"
                    isActive={currentPage === "spstructure"}
                    pendingHref={pendingHref}
                    onSelect={() => currentPage !== "spstructure" && go("/sectorscope/sp-structure")}
                  />
                  <SubMenuLink
                    href="/sectorscopestructure"
                    label="Sector Scope & Stocks"
                    isActive={currentPage === "sectorscopestructure"}
                    pendingHref={pendingHref}
                    onSelect={() => currentPage !== "sectorscopestructure" && go("/sectorscopestructure")}
                  />
                </div>
              )}

              {/* Dividers between tabs */}
              {index < sidebarItems.length - 1 && (
                <div className="h-[1px] w-[85%] mx-auto bg-slate-100/60 dark:bg-slate-800/30" />
              )}
            </React.Fragment>
          );
        })}
      </nav>

      {/* Footer Widget Area */}
      <div className="p-3.5 border-t border-slate-100 dark:border-slate-800/50 flex flex-col gap-2.5">
        {/* Status widget panel */}
        <div className="bg-slate-50/60 dark:bg-slate-900/40 border border-slate-100 dark:border-slate-800/60 rounded-xl p-2.5 flex items-center justify-between">

          {/* Market Status (Left) */}
          <div className="flex items-center gap-1.5">
            <span className="relative flex h-2 w-2 shrink-0">
              {isMarketOpen ? (
                <>
                  <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
                  <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500"></span>
                </>
              ) : (
                <span className="relative inline-flex rounded-full h-2 w-2 bg-rose-500"></span>
              )}
            </span>
            <div className="flex flex-col">
              <span className="text-[7.5px] text-slate-400 dark:text-slate-500 font-extrabold uppercase tracking-wider leading-none">MARKET STATUS</span>
              <span className={cn(
                "text-[10px] font-extrabold uppercase mt-1 leading-none select-none",
                isMarketOpen ? "text-emerald-600 dark:text-emerald-500" : "text-rose-600 dark:text-rose-500"
              )}>
                {isMarketOpen ? "OPEN" : "CLOSED"}
              </span>
            </div>
          </div>

          {/* Separator Line */}
          <div className="w-[1px] h-6 bg-slate-200 dark:bg-slate-800" />

          {/* Clock Time (Right) */}
          <div className="flex items-center gap-1 select-none">
            <svg className="w-3.5 h-3.5 text-slate-500 dark:text-slate-400 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
              <path strokeLinecap="round" strokeLinejoin="round" d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" />
            </svg>
            <span className="text-[10px] font-extrabold font-mono text-slate-700 dark:text-slate-350 tracking-wider">
              {time || "03:15:22 PM"}
            </span>
          </div>
        </div>

        {/* Collapsible toggle menu button */}
        <button
          type="button"
          onClick={() => setIsCollapsed(!isCollapsed)}
          className="w-full flex items-center justify-center gap-2 py-2 rounded-xl border border-dashed border-slate-200 dark:border-slate-800 text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800/30 transition-all cursor-pointer select-none"
          title="Collapse Sidebar"
        >
          <svg className="w-4 h-4 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
            <path strokeLinecap="round" strokeLinejoin="round" d="M11 19l-7-7 7-7m8 14l-7-7 7-7" />
          </svg>
          <span className="text-[10px] tracking-wider font-extrabold uppercase">Collapse Menu</span>
        </button>
      </div>
    </aside>
    </>
  );
}
