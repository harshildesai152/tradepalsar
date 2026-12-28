"use client";

import { Fragment, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { usePathname } from "next/navigation";
import {
  Activity,
  ArrowUpRight,
  BookOpen,
  ChartPie,
  ChevronDown,
  ChevronsLeft,
  CircleUser,
  LoaderCircle,
  MessageCircle,
  Newspaper,
  Star,
  TrendingUp,
  Zap,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { apiGet } from "@/lib/api";
import { formatISTTime, isMarketHoliday, MARKET_OPEN_MIN, nowIST, setMarketHolidays } from "@/lib/market";
import { useMenuNavigation } from "@/hooks/useMenuNavigation";
import { useWatchlistStore } from "@/store/useWatchlistStore";
import styles from "./Sidebar.module.css";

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

/* ------------------------------------------------------------------ */
/* What the menu holds                                                  */
/* ------------------------------------------------------------------ */

// Two icons of our own, drawn like the lucide ones beside them.
function SectorIcon(props) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" {...props}>
      <circle cx="10.5" cy="10.5" r="7.5" />
      <path d="M16 16l5 5M7.5 13v-1.5M10.5 13V9.5M13.5 13V7.5" />
    </svg>
  );
}

function ZoneIcon(props) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" {...props}>
      <path d="M12 2.5l8.2 4.75v9.5L12 21.5l-8.2-4.75v-9.5z" />
      <path d="M8.5 15.5v-3M12 15.5v-7M15.5 15.5v-5" />
    </svg>
  );
}

// Lines separate the four parts. `page` / `pages` are the `currentPage` values of the pages themselves.
const MENU = [
  [
    {
      id: "OI Analytics",
      label: "OI Analytics",
      href: "/oianalytics",
      icon: ChartPie,
      storageKey: "sidebar_oi_open",
      pages: ["oianalytics", "buildup", "stock-oi"],
      subs: [
        { page: "oianalytics", label: "Analytics Dashboard", href: "/oianalytics" },
        { page: "buildup", label: "OI Build-Up", href: "/oianalytics/buildup" },
        { page: "stock-oi", label: "Stock OI", href: "/oianalytics/stock-oi" },
      ],
    },
    {
      id: "Scanners",
      label: "Sector Overview",
      href: "/sectorscope",
      icon: SectorIcon,
      storageKey: "sidebar_sp_open",
      pages: ["sectorscope", "spstructure", "sectorscopestructure"],
      subs: [
        { page: "sectorscope", label: "Sector Flux", href: "/sectorscope" },
        { page: "spstructure", label: "SP Structure", href: "/sectorscope/sp-structure" },
        { page: "sectorscopestructure", label: "Sector Scope & Stocks", href: "/sectorscopestructure" },
      ],
    },
  ],
  [
    { id: "CZ Scanner", label: "SCZ Scanner", href: "/cz", page: "cz", icon: ZoneIcon },
    { id: "DMPE", label: "DMPE Scanner", href: "/dmpe", page: "dmpe", icon: Zap },
  ],
  [
    { id: "Watchlist", label: "Watchlist", href: "/watchlist", page: "watchlist", icon: Star },
    { id: "Signals", label: "Trade Signals", href: "/signals", page: "signals", icon: TrendingUp },
    { id: "Tip Chat", label: "Trade Chat", href: "/oianalytics?tab=Tip Chat", inPage: true, icon: MessageCircle },
    { id: "Journal", label: "Journal", href: "/journal", page: "journal", icon: BookOpen },
    { id: "News", label: "News", href: "/oianalytics?tab=News", inPage: true, icon: Newspaper },
  ],
  [
    { id: "Account", label: "Account", href: "/account", page: "account", icon: CircleUser },
    { id: "Ops", label: "Data Health", href: "/ops", page: "ops", icon: Activity },
  ],
];

// Pages that show Trade Chat and News inside themselves (no page change).
const IN_PAGE_TAB_ROUTES = ["/oianalytics", "/signals", "/sectorscope", "/cz"];

/* ------------------------------------------------------------------ */
/* Which groups are open: kept in this browser                          */
/* ------------------------------------------------------------------ */

const noSubscription = () => () => {};

function useSavedOpen(storageKey) {
  return useSyncExternalStore(
    noSubscription,
    () => {
      try {
        return localStorage.getItem(storageKey) === "true";
      } catch {
        return false; // storage is blocked
      }
    },
    () => false,
  );
}

function saveOpen(storageKey, isOpen) {
  try {
    localStorage.setItem(storageKey, String(isOpen));
  } catch {
    // storage is blocked: open or closed for this page only
  }
}

// PREVIEW ONLY: three designs to choose from, switched with the buttons at the bottom of the screen.
// Once one is chosen, the other two and the switch go.
const DESIGN_KEY = "menu_design_preview";
const designListeners = new Set();
let design = null;

function readDesign() {
  if (design === null) {
    try {
      design = Number(localStorage.getItem(DESIGN_KEY)) || 1;
    } catch {
      design = 1;
    }
  }
  return design;
}

function pickDesign(next) {
  design = next;
  try {
    localStorage.setItem(DESIGN_KEY, String(next));
  } catch {
    // storage is blocked: kept until the page is reloaded
  }
  designListeners.forEach((listener) => listener());
}

function useDesign() {
  return useSyncExternalStore(
    (listener) => {
      designListeners.add(listener);
      return () => designListeners.delete(listener);
    },
    readDesign,
    () => 1,
  );
}

function DesignSwitch({ current }) {
  return (
    <div className={styles.switch} role="group" aria-label="Menu design">
      <span>Menu design</span>
      {[1, 2, 3].map((n) => (
        <button key={n} type="button" aria-pressed={n === current} onClick={() => pickDesign(n)}>
          {n}
        </button>
      ))}
    </div>
  );
}

// Designs 2 and 3 keep these as buttons at the bottom instead of rows in the list.
const QUICK_IDS = ["Watchlist", "News", "Account", "Ops"];
const QUICK_ITEMS = QUICK_IDS.map((id) => MENU.flat().find((item) => item.id === id));
const SHORT_MENU = MENU.map((part) => part.filter((item) => !QUICK_IDS.includes(item.id))).filter((part) => part.length);

// Every page mounts its own menu: the next one starts scrolled to where this one was.
let lastScrollTop = 0;

/* ------------------------------------------------------------------ */
/* Rows                                                                 */
/* ------------------------------------------------------------------ */

/**
 * Menu entry as a real link, so the browser can open it elsewhere too: right click (new tab, new
 * window, split view), Ctrl/Cmd or middle click, or dragging it to the tab strip. A plain click runs
 * `onSelect` and stays in this tab.
 */
function MenuLink({ href, onSelect, children, ...rest }) {
  return (
    <a
      href={encodeURI(href)}
      onClick={(e) => {
        if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
        e.preventDefault();
        onSelect();
      }}
      {...rest}
    >
      {children}
    </a>
  );
}

// The arrow shown on hover: opens the page in a new tab.
function NewTabLink({ href, label }) {
  return (
    <a
      href={encodeURI(href)}
      target="_blank"
      rel="noopener"
      tabIndex={-1} // the keyboard has Ctrl/Cmd + Enter on the entry itself
      title="Open in new tab"
      aria-label={`Open ${label} in new tab`}
      className={cn(styles.end, styles.newTab)}
    >
      <ArrowUpRight aria-hidden="true" />
    </a>
  );
}

function PageRow({ href, label, icon: Icon, count, isSub, isOnPath, isActive, isLoading, onSelect }) {
  return (
    <div className={cn(styles.item, isOnPath && styles.path, isSub && (isActive || isLoading) && styles.pathEnd)}>
      <MenuLink
        href={href}
        onSelect={onSelect}
        aria-current={isActive ? "page" : undefined}
        aria-busy={isLoading || undefined}
        className={cn(isSub ? styles.sub : styles.row, (isActive || isLoading) && styles.on)}
      >
        {Icon && <Icon aria-hidden="true" />}
        <span className={styles.label}>{label}</span>
        {count > 0 && !isLoading && (
          <span className={styles.count} title={`${count} stocks in your watchlists`}>
            {count}
          </span>
        )}
      </MenuLink>
      {isLoading ? <LoaderCircle className={styles.spin} aria-hidden="true" /> : <NewTabLink href={href} label={label} />}
    </div>
  );
}

function MenuGroup({ group, currentPage, isActive, isInPageTabOpen, pendingHref, go, setActiveSidebarTab }) {
  const saved = useSavedOpen(group.storageKey);
  const [toggled, setToggled] = useState(null); // open or closed by hand on this page; null: not touched
  const isHere = group.pages.includes(currentPage) && !isInPageTabOpen;
  const isOpen = toggled ?? (group.pages.includes(currentPage) || saved);
  const Icon = group.icon;
  const listId = `menu-${group.storageKey}`;

  const setOpen = (next) => {
    setToggled(next);
    saveOpen(group.storageKey, next);
  };
  const openMainPage = () => go(group.href, () => setActiveSidebarTab(group.id));

  // While a page loads, the mark is on the row that was clicked.
  const isLoading = pendingHref === group.href && !isOpen;
  const holdsOpenPage = isActive && !pendingHref;
  const markedSub = group.subs.findIndex((sub) => (pendingHref ? sub.href === pendingHref : isHere && sub.page === currentPage));

  return (
    <div>
      <div className={styles.item}>
        <MenuLink
          href={group.href}
          onSelect={() => {
            if (isHere) return setOpen(!isOpen);
            setOpen(true);
            openMainPage();
          }}
          aria-busy={isLoading || undefined}
          className={cn(
            styles.row,
            ((holdsOpenPage && !isOpen) || isLoading) && styles.on,
            holdsOpenPage && isOpen && styles.holds,
          )}
        >
          <Icon aria-hidden="true" />
          <span className={styles.label}>{group.label}</span>
        </MenuLink>
        {/* Shows or hides the pages below without leaving the open one. */}
        <button
          type="button"
          onClick={() => setOpen(!isOpen)}
          aria-expanded={isOpen}
          aria-controls={listId}
          aria-label={`${isOpen ? "Hide" : "Show"} ${group.label} pages`}
          title={isOpen ? "Hide pages" : "Show pages"}
          className={cn(styles.end, styles.caret)}
        >
          <ChevronDown aria-hidden="true" />
        </button>
      </div>
      <div id={listId} className={cn(styles.fold, isOpen && styles.open, toggled !== null && styles.moves)}>
        <div className={styles.foldIn}>
          <div className={styles.subs}>
            {group.subs.map((sub, index) => (
              <PageRow
                key={sub.href}
                isSub
                isOnPath={index < markedSub}
                href={sub.href}
                label={sub.label}
                isActive={isHere && sub.page === currentPage && !pendingHref}
                isLoading={pendingHref === sub.href}
                onSelect={() => (sub.href === group.href ? openMainPage() : go(sub.href))}
              />
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Market status and clock (its own component: only it renders each second) */
/* ------------------------------------------------------------------ */

// NSE cash session: Monday to Friday, 09:15 to 15:30 IST, except NSE holidays (as /api/market-status).
const SESSION_CLOSE_MIN = 15 * 60 + 30;
function isSessionOpen(now) {
  const ist = nowIST(); // its UTC fields read as the clock in India
  const day = ist.getUTCDay();
  const minutes = ist.getUTCHours() * 60 + ist.getUTCMinutes();
  return day !== 0 && day !== 6 && !isMarketHoliday(now) && minutes >= MARKET_OPEN_MIN && minutes < SESSION_CLOSE_MIN;
}

function MarketClock({ showSession }) {
  const [now, setNow] = useState(null);

  // The NSE holidays come with the market status; not every page has the Header that asks for it.
  useEffect(() => {
    apiGet("/api/market-status").then((status) => setMarketHolidays(status?.holidays)).catch(() => {});
  }, []);

  useEffect(() => {
    const tick = () => setNow(new Date());
    const first = setTimeout(tick, 0);
    const interval = setInterval(tick, 1000);
    return () => {
      clearTimeout(first);
      clearInterval(interval);
    };
  }, []);

  if (!now) return <div className={styles.market} />;
  const isOpen = isSessionOpen(now);
  const ist = nowIST();
  const passed = (ist.getUTCHours() * 60 + ist.getUTCMinutes() - MARKET_OPEN_MIN) / (SESSION_CLOSE_MIN - MARKET_OPEN_MIN);
  return (
    <div className={cn(styles.market, isOpen && styles.isOpen)}>
      <span className={styles.dot} aria-hidden="true" />
      <div>
        <strong>{isOpen ? "Market open" : "Market closed"}</strong>
        <time>{formatISTTime(now, true)}</time>
      </div>
      {showSession && isOpen && (
        <div className={styles.session} title="Trading day, 9:15 AM to 3:30 PM">
          <i style={{ width: `${passed * 100}%` }} />
        </div>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* The menu                                                             */
/* ------------------------------------------------------------------ */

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
  // Loaded once after login by AuthInitializer. A stock in two lists counts once.
  const watchlists = useWatchlistStore((state) => state.watchlists);
  const watchedCount = useMemo(
    () => new Set(watchlists.flatMap((list) => (list.symbols || []).map((s) => s.symbol))).size,
    [watchlists],
  );

  // Closed from the very first frame, or the menu would show up and slide shut.
  const isClosed = isCollapsed || showsPageAlone();
  useLayoutEffect(() => {
    if (showsPageAlone()) setIsCollapsed(true);
  }, [setIsCollapsed]);

  // Same place in the list as on the page before, with the open page always in view.
  const navRef = useRef(null);
  useLayoutEffect(() => {
    const nav = navRef.current;
    nav.scrollTop = lastScrollTop;
    const open = nav.querySelector('[aria-current="page"]');
    if (!open) return;
    const box = nav.getBoundingClientRect();
    const row = open.getBoundingClientRect();
    if (row.bottom > box.bottom) nav.scrollTop += row.bottom - box.bottom + 12;
    else if (row.top < box.top) nav.scrollTop -= box.top - row.top + 12;
  }, []);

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

  const design = useDesign();
  const hasQuickBar = design > 1;

  const openPage = (item) => {
    if (item.inPage ? opensTabsInPage : item.page === currentPage) setActiveSidebarTab(item.id);
    else go(item.href);
  };

  return (
    <>
      {pendingHref && (
        <div className="fixed top-0 left-0 right-0 h-[3px] z-[100] overflow-hidden pointer-events-none" role="progressbar" aria-label="Opening page">
          <div className="h-full w-1/3 bg-gradient-to-r from-blue-400 via-blue-600 to-indigo-500 rounded-r-full nav-progress-bar" />
        </div>
      )}
      <aside data-design={design} className={cn(styles.menu, isClosed && styles.closed)} inert={isClosed}>
        <div className={styles.brand}>
          <MenuLink href="/" onSelect={() => go("/")} className={styles.brandLink} title="Home">
            <svg className={styles.logo} aria-hidden="true" viewBox="0 0 100 100" fill="none" xmlns="http://www.w3.org/2000/svg">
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
            <span>
              <span className={styles.word}>
                TRADE <b>PULSAR</b>
              </span>
              <span className={styles.tag}>Smart trading edge</span>
            </span>
          </MenuLink>
        </div>

        <nav
          ref={navRef}
          className={styles.nav}
          aria-label="Main menu"
          onScroll={(e) => {
            lastScrollTop = e.currentTarget.scrollTop;
          }}
        >
          {(hasQuickBar ? SHORT_MENU : MENU).map((part, index) => (
            <Fragment key={part[0].id}>
              {index > 0 && <div className={styles.split} />}
              {part.map((item) =>
                item.subs ? (
                  <MenuGroup
                    key={item.id}
                    group={item}
                    currentPage={currentPage}
                    isActive={item.id === activeSidebarTab}
                    isInPageTabOpen={isInPageTabOpen}
                    pendingHref={pendingHref}
                    go={go}
                    setActiveSidebarTab={setActiveSidebarTab}
                  />
                ) : (
                  <PageRow
                    key={item.id}
                    href={item.href}
                    label={item.label}
                    icon={item.icon}
                    count={item.id === "Watchlist" ? watchedCount : 0}
                    isActive={item.id === activeSidebarTab && !pendingHref}
                    isLoading={pendingHref === item.href}
                    onSelect={() => openPage(item)}
                  />
                ),
              )}
            </Fragment>
          ))}
        </nav>

        <div className={styles.foot}>
          <MarketClock showSession={design === 3} />
          {hasQuickBar ? (
            <div className={styles.quick}>
              {QUICK_ITEMS.map((item) => {
                const Icon = item.icon;
                const isMarked = pendingHref ? pendingHref === item.href : item.id === activeSidebarTab;
                const count = item.id === "Watchlist" ? watchedCount : 0;
                return (
                  <MenuLink
                    key={item.id}
                    href={item.href}
                    onSelect={() => openPage(item)}
                    title={count ? `${item.label}: ${count} stocks` : item.label}
                    aria-label={item.label}
                    aria-current={isMarked && !pendingHref ? "page" : undefined}
                    className={cn(styles.quickItem, isMarked && styles.quickOn)}
                  >
                    <Icon aria-hidden="true" />
                    <span>{item.id === "Ops" ? "Health" : item.label}</span>
                    {count > 0 && <b>{count}</b>}
                  </MenuLink>
                );
              })}
              <button type="button" onClick={() => setIsCollapsed(true)} className={styles.quickItem} title="Hide menu" aria-label="Hide menu">
                <ChevronsLeft aria-hidden="true" />
                <span>Hide</span>
              </button>
            </div>
          ) : (
            <button type="button" onClick={() => setIsCollapsed(true)} className={styles.hide} title="Hide menu" aria-label="Hide menu">
              <ChevronsLeft aria-hidden="true" />
            </button>
          )}
        </div>
      </aside>
      <DesignSwitch current={design} />
    </>
  );
}
