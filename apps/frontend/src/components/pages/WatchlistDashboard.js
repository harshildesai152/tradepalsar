"use client";

import React, { useState, useEffect, useMemo, useCallback } from "react";
import { useTheme } from "@/lib/ThemeContext";
import { Header } from "@/components/sectorscope/Header";
import { Sidebar } from "@/components/ui/Sidebar";
import { Dropdown } from "@/components/ui/Dropdown";
import { apiGet, apiPost, apiRequest } from "@/lib/api";
import { cn } from "@/lib/utils";
import { useWatchlistStore } from "@/store/useWatchlistStore";
import { pollInterval } from "@/lib/market";
import { useISTClock } from "@/hooks/useISTClock";
import { StockLogo } from "@/components/ui/StockLogo";

// ---------- Subcomponents (unchanged) ----------

function SectorBadge({ sector }) {
  const sec = (sector || "").toUpperCase();
  switch (sec) {
    case "IT":
      return (
        <div className="flex flex-col items-center justify-center py-1.5 px-3 bg-[#EEF2FF] border border-[#E0E7FF] dark:bg-blue-500/10 dark:border-blue-500/25 rounded-xl min-w-[64px] shrink-0 text-center shadow-2xs">
          <svg className="w-4 h-4 text-[#4F46E5] dark:text-blue-400 mb-0.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5"><path strokeLinecap="round" strokeLinejoin="round" d="M9.75 17L9 20l-1 1h8l-1-1-.75-3M3 13h18M5 17h14a2 2 0 002-2V5a2 2 0 00-2-2H5a2 2 0 00-2 2v10a2 2 0 002 2z" /></svg>
          <span className="text-[8px] font-black uppercase tracking-wider text-[#4F46E5] dark:text-blue-400">IT</span>
        </div>
      );
    case "BANK": case "BANKING":
      return (
        <div className="flex flex-col items-center justify-center py-1.5 px-3 bg-[#ECFDF5] border border-[#D1FAE5] dark:bg-emerald-500/10 dark:border-emerald-500/25 rounded-xl min-w-[64px] shrink-0 text-center shadow-2xs">
          <svg className="w-4 h-4 text-[#059669] dark:text-emerald-400 mb-0.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5"><path strokeLinecap="round" strokeLinejoin="round" d="M19 21V5a2 2 0 00-2-2H7a2 2 0 00-2 2v16m14 0h2m-2 0h-5m-9 0H3m2 0h5M9 7h1m-1 4h1m4-4h1m-1 4h1m-5 10v-5a1 1 0 011-1h2a1 1 0 011 1v5m-4 0h4" /></svg>
          <span className="text-[8px] font-black uppercase tracking-wider text-[#059669] dark:text-emerald-400">BANK</span>
        </div>
      );
    case "ENERGY": case "OIL & GAS":
      return (
        <div className="flex flex-col items-center justify-center py-1.5 px-3 bg-[#FFFBEB] border border-[#FEF3C7] dark:bg-amber-500/10 dark:border-amber-500/25 rounded-xl min-w-[64px] shrink-0 text-center shadow-2xs">
          <svg className="w-4 h-4 text-[#D97706] dark:text-amber-400 mb-0.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5"><path strokeLinecap="round" strokeLinejoin="round" d="M13 10V3L4 14h7v7l9-11h-7z" /></svg>
          <span className="text-[8px] font-black uppercase tracking-wider text-[#D97706] dark:text-amber-400">{sec.length > 6 ? "ENERGY" : sec}</span>
        </div>
      );
    default:
      return (
        <div className="flex flex-col items-center justify-center py-1.5 px-3 bg-secondary border border-border dark:bg-secondary/40 dark:border-border/60 rounded-xl min-w-[64px] shrink-0 text-center shadow-2xs">
          <svg className="w-4 h-4 text-muted-foreground mb-0.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5"><path strokeLinecap="round" strokeLinejoin="round" d="M19 11H5m14 0a2 2 0 012 2v6a2 2 0 01-2 2H5a2 2 0 01-2-2v-6a2 2 0 012-2m14 0V9a2 2 0 00-2-2M5 11V9a2 2 0 012-2m0 0V5a2 2 0 012-2h6a2 2 0 012 2v2M7 7h10" /></svg>
          <span className="text-[8px] font-black uppercase tracking-wider text-muted-foreground">{sec || "—"}</span>
        </div>
      );
  }
}

// ---------- SP helpers ----------

const SP_TFS = ["5M", "10M", "15M", "30M", "1H"];

// SP is the product's proprietary calculation and only the backend computes it.
// Never derive it from pct_change: the real scale is 0-100 while an arithmetic
// stand-in tops out near 5, so every invented score rendered as a red "weak"
// badge no matter how strong the stock actually was. Absent SP shows "—".
// Never substitute a neighbouring timeframe either -- that labels a 30M reading
// as 10M, which is the wrong number under the right header.
const getSpVal = (s, tf) => {
  const val = s?.sp?.[tf];
  return val == null ? null : val;
};

function SpBadge({ value }) {
  if (value == null) {
    return (
      <div className="w-[52px] h-[30px] flex items-center justify-center rounded-full border border-blue-100/60 dark:border-blue-900/20 bg-[#F4F7FC]/80 dark:bg-blue-950/10 text-[#B0C4DE] dark:text-blue-400/40 text-[11px] font-black font-mono select-none">
        —
      </div>
    );
  }

  const val = Number(value);
  let classes = "";

  if (val >= 75) {
    classes = "bg-emerald-50/65 dark:bg-emerald-500/10 border-emerald-200 dark:border-emerald-500/20 text-emerald-600 dark:text-emerald-400";
  } else if (val >= 50) {
    classes = "bg-amber-50/65 dark:bg-amber-500/10 border-amber-200 dark:border-amber-500/20 text-amber-600 dark:text-amber-400";
  } else {
    classes = "bg-rose-50/65 dark:bg-rose-500/10 border-rose-200 dark:border-rose-500/20 text-rose-600 dark:text-rose-400";
  }

  return (
    <div
      className={cn(
        "w-[52px] h-[30px] flex items-center justify-center rounded-full border text-[11.5px] font-bold font-mono transition-all duration-200 shadow-3xs",
        classes
      )}
      title={`Strength: ${val.toFixed(0)}%`}
    >
      {val.toFixed(0)}
    </div>
  );
}

const spColor = (v) =>
  v == null ? "text-muted-foreground/40"
    : v >= 75 ? "text-emerald-600 dark:text-emerald-400"
      : v >= 50 ? "text-amber-600 dark:text-amber-400"
        : "text-rose-600 dark:text-rose-400";

const spBadgeClasses = (v) => {
  if (v == null) return "bg-secondary text-muted-foreground/30 border-border/50";
  if (v >= 75) return "bg-emerald-500/10 dark:bg-emerald-500/20 border-emerald-500/30 text-emerald-600 dark:text-emerald-400 font-extrabold shadow-3xs";
  if (v >= 50) return "bg-amber-500/10 dark:bg-amber-500/20 border-amber-500/30 text-amber-600 dark:text-amber-400 font-extrabold shadow-3xs";
  return "bg-rose-500/10 dark:bg-rose-500/20 border-rose-500/30 text-rose-600 dark:text-rose-400 font-extrabold shadow-3xs";
};

function BiasBadge({ bias }) {
  if (!bias) return <span className="text-[10px] text-muted-foreground">—</span>;
  const b = bias.toLowerCase();
  const cls = b === "bullish"
    ? "bg-emerald-500/10 border-emerald-500/25 text-emerald-600 dark:text-emerald-400"
    : b === "bearish"
      ? "bg-rose-500/10 border-rose-500/25 text-rose-600 dark:text-rose-400"
      : "bg-secondary border-border text-muted-foreground";
  return <span className={cn("px-2 py-0.5 rounded-md text-[9px] font-black uppercase tracking-wider border", cls)}>{b}</span>;
}

// ---------- Main Dashboard ----------

export function WatchlistDashboard() {
  const [isCollapsed, setIsCollapsed] = useState(false);
  const currentTime = useISTClock();
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [viewMode, setViewMode] = useState("table");
  // Timeline (SP timeframe bars) visibility toggle
  const [showTimeline, setShowTimeline] = useState(true);
  // Timeframe selection (persisted)
  const [selectedTimeframe, setSelectedTimeframe] = useState("1H");

  // Watchlist API state
  const [watchlists, setWatchlists] = useState([]);
  const [loading, setLoading] = useState(true);
  const [activeWlId, setActiveWlId] = useState(null);

  const [availableStocks, setAvailableStocks] = useState([]);
  const [isStocksLoading, setIsStocksLoading] = useState(true);

  // Filters
  const [searchQuery, setSearchQuery] = useState("");

  // Create watchlist
  const [isCreating, setIsCreating] = useState(false);
  const [newName, setNewName] = useState("");
  const [createError, setCreateError] = useState("");

  // Rename
  const [renamingId, setRenamingId] = useState(null);
  const [renameValue, setRenameValue] = useState("");

  // Tab ⋮ menu
  const [menuOpenId, setMenuOpenId] = useState(null);

  // Delete confirm
  const [deleteTarget, setDeleteTarget] = useState(null);

  // Toast
  const [toast, setToast] = useState(null);

  // Drag-and-drop
  const [dragIdx, setDragIdx] = useState(null);
  const [dropIdx, setDropIdx] = useState(null);

  // Add stock static dropdown
  const [addStockSymbol, setAddStockSymbol] = useState("");

  // Global store sync
  const storeSetWatchlists = useWatchlistStore(s => s.setWatchlists);

  const showToast = useCallback((msg, type = "error") => {
    setToast({ msg, type });
    setTimeout(() => setToast(null), 3500);
  }, []);

  const loadWatchlists = useCallback(async () => {
    try {
      const data = await apiGet("/api/watchlists");
      if (Array.isArray(data)) {
        setWatchlists(data);
        setActiveWlId(prev => {
          if (prev && data.some(w => w.id === prev)) return prev;
          return (data.find(w => w.is_default) || data[0])?.id ?? null;
        });
      } else {
        showToast("Unexpected response loading watchlists.");
      }
    } catch (e) {
      // Swallowing this rendered a permanent "add stocks using +" empty state,
      // so a failed load was indistinguishable from an empty watchlist.
      showToast(e?.message || "Failed to load watchlists.");
    }
  }, [showToast]);

  // On mount: load watchlists
  useEffect(() => {
    loadWatchlists().then(() => setLoading(false));
  }, [loadWatchlists]);

  // Auto-refresh so the "LIVE" badge is truthful. Skips while the user is
  // mid-interaction (rename, create, ⋮ menu) so a refetch never clobbers the
  // optimistic local state those flows rely on.
  useEffect(() => {
    const id = setInterval(() => {
      if (menuOpenId || renamingId || isCreating) return;
      loadWatchlists();
    }, pollInterval());
    return () => clearInterval(id);
  }, [loadWatchlists, menuOpenId, renamingId, isCreating]);

  // Restore persisted selected timeframe
  useEffect(() => {
    try {
      const savedTf = localStorage.getItem("watchlist_timeframe");
      if (savedTf && SP_TFS.includes(savedTf)) setSelectedTimeframe(savedTf);
    } catch (_) { }
  }, []);

  // Persist selected timeframe
  useEffect(() => {
    try { localStorage.setItem("watchlist_timeframe", selectedTimeframe); } catch (_) { }
  }, [selectedTimeframe]);

  // Keep global store in sync
  useEffect(() => {
    storeSetWatchlists(watchlists);
  }, [watchlists, storeSetWatchlists]);

  // Fetch stock universe (normalizes the response shape) for the add-stock dropdown
  const fetchStocks = useCallback(() => {
    return apiGet("/api/stocks")
      .then(stocks => {
        const list = Array.isArray(stocks)
          ? stocks
          : Array.isArray(stocks?.stocks)
            ? stocks.stocks
            : Array.isArray(stocks?.data)
              ? stocks.data
              : Array.isArray(stocks?.results)
                ? stocks.results
                : [];
        const arr = Array.isArray(list) ? list : [];
        setAvailableStocks(arr);
        return arr;
      })
      .catch(() => []);
  }, []);

  // Fetch stock universe with retries for cold-start / auth timing
  useEffect(() => {
    let cancelled = false;
    let attempts = 0;
    let timer;
    const run = () => {
      fetchStocks().then(list => {
        if (cancelled) return;
        if (list.length === 0 && attempts < 3) {
          attempts++;
          timer = setTimeout(run, 2500);
        } else {
          setIsStocksLoading(false);
        }
      });
    };
    run();
    return () => { cancelled = true; clearTimeout(timer); };
  }, [fetchStocks]);

  // Close ⋮ menu on outside click
  useEffect(() => {
    if (!menuOpenId) return;
    const handler = (e) => {
      if (!e.target.closest("[data-wl-menu]")) setMenuOpenId(null);
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [menuOpenId]);

  // Derived
  const activeWl = watchlists.find(w => w.id === activeWlId) || watchlists[0];

  const displaySymbols = useMemo(() => {
    const syms = (activeWl?.symbols || [])
      .slice()
      .sort((a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0));
    if (!searchQuery) return syms;
    const q = searchQuery.toLowerCase();
    return syms.filter(s => s.symbol.toLowerCase().includes(q) || (s.sector || "").toLowerCase().includes(q));
  }, [activeWl, searchQuery]);

  // List of stocks available to add, fetched from GET /api/stocks (excludes ones already in the active watchlist)
  const addableStocks = useMemo(() => {
    const existing = new Set((activeWl?.symbols || []).map(s => s.symbol));
    return availableStocks.filter(s => !existing.has(s.symbol));
  }, [availableStocks, activeWl]);

  // Operations
  const handleCreate = async (e) => {
    e.preventDefault();
    const name = newName.trim();
    if (!name) return;
    setCreateError("");
    try {
      const wl = await apiPost("/api/watchlists", { name });
      setWatchlists(prev => [...prev, wl]);
      setActiveWlId(wl.id);
      setIsCreating(false);
      setNewName("");
    } catch (err) {
      setCreateError(
        (err.message?.includes("taken") || err.message?.includes("NAME_TAKEN"))
          ? "A watchlist with that name already exists"
          : (err.message || "Failed to create")
      );
    }
  };

  const handleRename = async (id) => {
    const name = renameValue.trim();
    setRenamingId(null);
    if (!name) return;
    try {
      await apiRequest(`/api/watchlists/${id}`, { method: "PATCH", body: { name } });
      setWatchlists(prev => prev.map(w => w.id === id ? { ...w, name } : w));
    } catch (err) {
      showToast(err.message || "Failed to rename");
    }
  };

  const handleSetDefault = async (id) => {
    setMenuOpenId(null);
    try {
      await apiRequest(`/api/watchlists/${id}`, { method: "PATCH", body: { is_default: true } });
      setWatchlists(prev => prev.map(w => ({ ...w, is_default: w.id === id })));
    } catch (err) {
      showToast(err.message || "Failed to set default");
    }
  };

  const handleDelete = async () => {
    if (!deleteTarget) return;
    const { id } = deleteTarget;
    setDeleteTarget(null);
    try {
      await apiRequest(`/api/watchlists/${id}`, { method: "DELETE" });
      const remaining = watchlists.filter(w => w.id !== id);
      setWatchlists(remaining);
      if (activeWlId === id) {
        setActiveWlId((remaining.find(w => w.is_default) || remaining[0])?.id ?? null);
      }
    } catch (err) {
      showToast(
        err.message?.includes("LAST_WATCHLIST") || err.message?.includes("last")
          ? "Can't delete your only watchlist"
          : (err.message || "Failed to delete")
      );
    }
  };

  const handleRemoveSymbol = async (symbol) => {
    if (!activeWl) return;
    setWatchlists(prev => prev.map(w =>
      w.id === activeWl.id
        ? { ...w, symbols: (w.symbols || []).filter(s => s.symbol !== symbol), count: Math.max(0, (w.count || 0) - 1) }
        : w
    ));
    try {
      await apiRequest(`/api/watchlists/${activeWl.id}/symbols/${symbol}`, { method: "DELETE" });
    } catch (_) {
      loadWatchlists();
    }
  };

  const handleAddSymbol = async (symbol) => {
    if (!activeWl) return;
    setAddStockSymbol("");
    try {
      await apiPost(`/api/watchlists/${activeWl.id}/symbols`, {
        symbol,
        sort_order: activeWl.symbols?.length ?? 0,
      });
      await loadWatchlists();
    } catch (err) {
      if (!err.message?.includes("ALREADY") && !err.message?.includes("409")) {
        showToast(
          err.message?.includes("404") || err.message?.includes("universe")
            ? "Symbol not in F&O universe"
            : (err.message || "Failed to add symbol")
        );
      }
    }
  };

  // Drag-and-drop
  const handleDragStart = (idx) => setDragIdx(idx);
  const handleDragOver = (e, idx) => { e.preventDefault(); setDropIdx(idx); };
  const handleDragEnd = () => { setDragIdx(null); setDropIdx(null); };
  const handleDrop = async (e, toIdx) => {
    e.preventDefault();
    if (dragIdx === null || dragIdx === toIdx || !activeWl) {
      setDragIdx(null); setDropIdx(null); return;
    }
    const reordered = [...displaySymbols];
    const [moved] = reordered.splice(dragIdx, 1);
    reordered.splice(toIdx, 0, moved);
    const withOrder = reordered.map((s, i) => ({ ...s, sort_order: i }));
    setWatchlists(prev => prev.map(w =>
      w.id === activeWl.id ? { ...w, symbols: withOrder } : w
    ));
    setDragIdx(null); setDropIdx(null);
    try {
      await apiRequest(`/api/watchlists/${activeWl.id}/reorder`, {
        method: "PATCH",
        body: withOrder.map(s => ({ symbol: s.symbol, sort_order: s.sort_order })),
      });
    } catch (_) {
      loadWatchlists();
    }
  };

  const handleRefresh = () => {
    setIsRefreshing(true);
    loadWatchlists();
    fetchStocks();
    setTimeout(() => setIsRefreshing(false), 700);
  };

  return (
    <div className="flex h-screen w-full bg-background text-foreground transition-colors duration-200 overflow-hidden font-sans">
      <Sidebar
        currentPage="watchlist"
        activeSidebarTab="Watchlist"
        setActiveSidebarTab={() => { }}
        isCollapsed={isCollapsed}
        setIsCollapsed={setIsCollapsed}
      />

      <main className="flex-1 flex flex-col min-w-0 bg-background overflow-y-auto relative">
        <Header
          currentTime={currentTime}
          isCollapsed={isCollapsed}
          setIsCollapsed={setIsCollapsed}
          title="Stock Watchlist"
          subtitle="Multi-list portfolio tracking"
          showTimeframe={false}
          indicatorText="★"
          showNotifications={true}
          onRefresh={handleRefresh}
          isRefreshing={isRefreshing}
        />

        {/* Toast */}
        {toast && (
          <div className="fixed top-4 right-4 z-[500] px-4 py-3 rounded-xl shadow-xl text-xs font-bold bg-rose-600 text-white animate-in slide-in-from-right-4 duration-200">
            {toast.msg}
          </div>
        )}

        <div className="flex flex-col p-4 xl:p-5 gap-4">

          {/* ===== WATCHLIST TOP BAR (TABS & ACTIONS) ===== */}
          <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4 select-none pb-1.5 flex-shrink-0">
            {/* Left: Watchlist Circular Tabs */}
            <div className="flex items-end gap-5 flex-wrap">
              {watchlists.map((wl, idx) => {
                const isActive = wl.id === activeWl?.id;
                const isRenaming = renamingId === wl.id;
                return (
                  <div key={wl.id} className="flex flex-col items-center gap-1.5 group relative" data-wl-menu>
                    {/* Circular Tab button */}
                    <button
                      onClick={() => { setActiveWlId(wl.id); setMenuOpenId(null); }}
                      className={cn(
                        "w-11 h-11 rounded-full flex items-center justify-center font-black text-xs border transition-all cursor-pointer shadow-xs relative",
                        isActive
                          ? "bg-primary/10 border-primary text-primary dark:bg-primary/20"
                          : "bg-card text-muted-foreground border-border hover:text-foreground hover:bg-secondary/40"
                      )}
                    >
                      W{idx + 1}

                      {/* Tiny Hover ⋮ menu trigger indicator */}
                      <span
                        onClick={e => { e.stopPropagation(); setMenuOpenId(menuOpenId === wl.id ? null : wl.id); }}
                        className="absolute -top-1 -right-1 w-5 h-5 rounded-full bg-card border border-border shadow-3xs flex items-center justify-center opacity-0 group-hover:opacity-100 transition-opacity text-muted-foreground hover:text-foreground cursor-pointer z-20"
                      >
                        <svg className="w-2.5 h-2.5" fill="currentColor" viewBox="0 0 24 24">
                          <circle cx="12" cy="5" r="1.5" /><circle cx="12" cy="12" r="1.5" /><circle cx="12" cy="19" r="1.5" />
                        </svg>
                      </span>
                    </button>

                    {/* Label below the circle */}
                    <div className="text-[10px] font-black uppercase tracking-wider text-center max-w-[85px] leading-tight h-4">
                      {isRenaming ? (
                        <form onSubmit={(e) => { e.preventDefault(); handleRename(wl.id); }} onClick={e => e.stopPropagation()}>
                          <input
                            autoFocus
                            value={renameValue}
                            onChange={e => setRenameValue(e.target.value)}
                            onBlur={() => handleRename(wl.id)}
                            className="bg-transparent text-center focus:outline-none w-16 border-b border-primary/50 text-[10px] font-black uppercase tracking-wider text-foreground"
                          />
                        </form>
                      ) : (
                        <span className={cn(isActive ? "text-primary font-black" : "text-muted-foreground")}>
                          {wl.name}
                        </span>
                      )}
                    </div>

                    {/* Menu Dropdown */}
                    {menuOpenId === wl.id && (
                      <div className="absolute top-12 left-0 z-50 mt-1 min-w-[140px] bg-card border border-border rounded-xl shadow-xl overflow-hidden">
                        <button
                          onClick={() => { setRenamingId(wl.id); setRenameValue(wl.name); setMenuOpenId(null); }}
                          className="w-full flex items-center gap-2 px-3 py-2.5 hover:bg-secondary/50 text-xs font-semibold text-foreground cursor-pointer transition-colors text-left"
                        >
                          Rename
                        </button>
                        {!wl.is_default && (
                          <button
                            onClick={() => handleSetDefault(wl.id)}
                            className="w-full flex items-center gap-2 px-3 py-2.5 hover:bg-secondary/50 text-xs font-semibold text-foreground cursor-pointer transition-colors text-left"
                          >
                            Set default
                          </button>
                        )}
                        <button
                          onClick={() => { setDeleteTarget({ id: wl.id, name: wl.name }); setMenuOpenId(null); }}
                          className="w-full flex items-center gap-2 px-3 py-2.5 hover:bg-rose-50 dark:hover:bg-rose-950/20 text-xs font-semibold text-rose-600 cursor-pointer transition-colors text-left border-t border-border"
                        >
                          Delete
                        </button>
                      </div>
                    )}
                  </div>
                );
              })}

              {/* Inline Create Watchlist */}
              {isCreating ? (
                <form
                  onSubmit={handleCreate}
                  className="flex items-center gap-1 bg-card border border-primary/45 rounded-xl px-2.5 py-1.5 shadow-xs animate-in zoom-in-95 duration-200 h-11 self-start"
                >
                  <input
                    autoFocus
                    type="text"
                    placeholder="New list..."
                    value={newName}
                    onChange={e => { setNewName(e.target.value); setCreateError(""); }}
                    className="bg-transparent text-xs font-bold text-foreground focus:outline-none w-24 pl-1 placeholder:text-muted-foreground/60"
                    required
                  />
                  <button type="submit" className="p-1 text-emerald-500 hover:text-emerald-400 cursor-pointer">
                    <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="3"><path strokeLinecap="round" strokeLinejoin="round" d="M5 13l4 4L19 7" /></svg>
                  </button>
                  <button type="button" onClick={() => { setIsCreating(false); setNewName(""); setCreateError(""); }} className="p-1 text-muted-foreground hover:text-foreground cursor-pointer">
                    <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="3"><path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" /></svg>
                  </button>
                </form>
              ) : (
                <button
                  onClick={() => setIsCreating(true)}
                  className="w-11 h-11 rounded-full border border-dashed border-border hover:border-primary/50 hover:bg-primary/5 text-muted-foreground hover:text-primary cursor-pointer transition-all flex items-center justify-center shadow-3xs self-start"
                  title="Create New Watchlist"
                >
                  <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.8"><path strokeLinecap="round" strokeLinejoin="round" d="M12 4v16m8-8H4" /></svg>
                </button>
              )}
            </div>

            {/* Right: Toggle Actions */}
            <div className="flex items-center gap-3 self-end sm:self-auto">
              {/* Grid/List Toggle */}
              <div className="flex bg-secondary/60 p-0.5 rounded-xl border border-border">
                <button
                  type="button"
                  className={cn(
                    "p-1.5 rounded-lg text-muted-foreground hover:text-foreground transition-all cursor-pointer",
                    viewMode === "grid" ? "bg-white dark:bg-slate-900 shadow-3xs text-primary" : ""
                  )}
                  onClick={() => setViewMode("grid")}
                  title="Grid view"
                >
                  <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                    <path strokeLinecap="round" strokeLinejoin="round" d="M4 6a2 2 0 012-2h2a2 2 0 012 2v4a2 2 0 01-2 2H6a2 2 0 01-2-2V6zM14 6a2 2 0 012-2h2a2 2 0 012 2v4a2 2 0 01-2 2h-2a2 2 0 01-2-2V6zM4 16a2 2 0 012-2h2a2 2 0 012 2v4a2 2 0 01-2 2H6a2 2 0 01-2-2v-4zM14 16a2 2 0 012-2h2a2 2 0 012 2v4a2 2 0 01-2 2h-2a2 2 0 01-2-2v-4z" />
                  </svg>
                </button>
                <button
                  type="button"
                  className={cn(
                    "p-1.5 rounded-lg text-muted-foreground hover:text-foreground transition-all cursor-pointer",
                    viewMode === "table" ? "bg-white dark:bg-slate-900 shadow-3xs text-primary" : ""
                  )}
                  onClick={() => setViewMode("table")}
                  title="List view"
                >
                  <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                    <path strokeLinecap="round" strokeLinejoin="round" d="M4 6h16M4 12h16M4 18h16" />
                  </svg>
                </button>
              </div>

              {/* Timeline show/hide switch */}
              <button
                type="button"
                role="switch"
                aria-checked={showTimeline}
                onClick={() => setShowTimeline(v => !v)}
                title={showTimeline ? "Hide timeline" : "Show timeline"}
                className="flex items-center gap-2 bg-card border border-border rounded-xl px-3 py-1.5 shadow-3xs cursor-pointer transition-colors hover:border-primary/40"
              >
                <span className={cn("text-[10px] font-black uppercase tracking-wider", showTimeline ? "text-primary" : "text-muted-foreground")}>
                  Timeline
                </span>
                <span className={cn(
                  "relative w-8 h-4.5 rounded-full transition-colors",
                  showTimeline ? "bg-primary" : "bg-secondary border border-border"
                )}>
                  <span className={cn(
                    "absolute top-0.5 left-0.5 w-3.5 h-3.5 rounded-full bg-white shadow-3xs transition-transform",
                    showTimeline && "translate-x-3.5"
                  )} />
                </span>
              </button>

              {/* Add stock static dropdown + Add button */}
              <div className="flex items-center gap-2">
                <Dropdown
                  options={addableStocks.map(s => ({
                    value: s.symbol,
                    label: s.name ? `${s.symbol} · ${s.name}` : s.symbol,
                  }))}
                  value={addStockSymbol}
                  onChange={setAddStockSymbol}
                  placeholder={isStocksLoading ? "Loading stocks..." : "Select stock..."}
                  searchable
                  className="w-52 shrink-0"
                />
                <button
                  type="button"
                  onClick={() => addStockSymbol && handleAddSymbol(addStockSymbol)}
                  disabled={!addStockSymbol}
                  className={cn(
                    "flex items-center gap-1.5 text-xs font-black uppercase tracking-wider px-4.5 py-2.5 rounded-full transition-all cursor-pointer",
                    addStockSymbol
                      ? "bg-primary hover:opacity-95 text-primary-foreground shadow-sm shadow-primary/20 hover:scale-[1.02] active:scale-[0.98]"
                      : "bg-secondary text-muted-foreground/60 cursor-not-allowed"
                  )}
                >
                  <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="3">
                    <path strokeLinecap="round" strokeLinejoin="round" d="M12 4v16m8-8H4" />
                  </svg>
                  Add
                </button>
                {!isStocksLoading && addableStocks.length === 0 && (
                  <span className="text-[10px] font-bold text-muted-foreground/70">No stocks available</span>
                )}
              </div>
            </div>
          </div>

          {/* ===== TIMEFRAME SELECTOR ===== */}
          <div className="flex flex-wrap items-center gap-2 flex-shrink-0 select-none">

          </div>

          {/* ===== MAIN SYMBOLS DATA PANEL ===== */}
          <div className="bg-card border border-border rounded-2xl shadow-sm flex flex-col">

            {/* Table top bar */}
            <div className="p-4 border-b border-border/70 flex items-center justify-between gap-3 bg-secondary/10 flex-shrink-0">
              <div className="flex items-center gap-2">
                <span className="text-[11px] font-black uppercase text-muted-foreground tracking-wider">
                  {activeWl?.name || "Watchlist"}
                </span>
                <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-emerald-500/10 border border-emerald-500/25 text-emerald-600 dark:text-emerald-400 text-[8.5px] font-black tracking-wider uppercase">
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-500 animate-ping" />
                  LIVE
                </span>
              </div>

              {/* Filter */}
              <div className="relative">
                <svg className="absolute left-2.5 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-muted-foreground/70" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5"><path strokeLinecap="round" strokeLinejoin="round" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" /></svg>
                <input
                  type="text"
                  placeholder="Filter rows..."
                  value={searchQuery}
                  onChange={e => setSearchQuery(e.target.value)}
                  className="bg-secondary/35 border border-border/80 rounded-xl pl-7.5 pr-3 py-1.5 text-xs font-semibold text-foreground placeholder-muted-foreground/60 focus:outline-none focus:border-primary/50 focus:ring-2 focus:ring-primary/10 w-36 transition-all"
                />
              </div>
            </div>

            {/* Symbols grid or table display */}
            <div>
              {loading ? (
                <div className="flex items-center justify-center h-32 text-muted-foreground text-xs font-bold">
                  <div className="animate-spin rounded-full h-5 w-5 border-t-2 border-primary mr-2" />
                  Loading...
                </div>
              ) : displaySymbols.length === 0 ? (
                <div className="flex flex-col items-center justify-center h-48 gap-3 px-6 text-center">
                  <svg className="w-10 h-10 text-muted-foreground/25" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.2">
                    <path strokeLinecap="round" strokeLinejoin="round" d="M12 2l3.09 6.26L22 9.27l-5 4.87 1.18 6.88L12 17.77l-6.18 3.25L7 14.14 2 9.27l6.91-1.01L12 2z" />
                  </svg>
                  <p className="text-sm font-bold text-muted-foreground">
                    {searchQuery ? "No stocks match your filter." : "Add stocks using the + button."}
                  </p>
                </div>
              ) : viewMode === "grid" ? (
                /* ==================== GRID VIEW ==================== */
                <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-4 p-4">
                  {displaySymbols.map((s, idx) => {
                    const up = (s.pct_change ?? 0) >= 0;
                    const chgVal = s.last_price && s.pct_change != null ? s.last_price * (s.pct_change / 100) : 0;
                    return (
                      <div
                        key={s.symbol}
                        className="bg-card border border-border rounded-2xl p-4 shadow-3xs hover:shadow-2xs transition-all relative group flex flex-col justify-between min-h-[145px]"
                      >
                        {/* Top: Logo, Ticker & Remove Option */}
                        <div className="flex items-start justify-between gap-3">
                          <div className="flex items-center gap-3">
                            <StockLogo symbol={s.symbol} size="lg" />
                            <div className="flex flex-col">
                              <span className="text-sm font-black text-foreground">{s.symbol}</span>
                              <span className="text-[10px] text-muted-foreground font-semibold">NSE • EQ</span>
                            </div>
                          </div>

                          <button
                            onClick={() => handleRemoveSymbol(s.symbol)}
                            className="p-1 rounded bg-secondary/60 text-muted-foreground hover:text-rose-500 hover:bg-rose-50 dark:hover:bg-rose-950/20 transition-all cursor-pointer opacity-0 group-hover:opacity-100"
                            title={`Remove ${s.symbol}`}
                          >
                            <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="3">
                              <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
                            </svg>
                          </button>
                        </div>

                        {/* Middle: Price & Change */}
                        <div className="mt-4 flex items-baseline justify-between">
                          <span className="text-lg font-black font-mono text-foreground">
                            {s.last_price ? `₹${s.last_price.toLocaleString("en-IN", { minimumFractionDigits: 2 })}` : "—"}
                          </span>
                          <span className={cn("text-xs font-black font-mono", up ? "text-emerald-600 dark:text-emerald-400" : "text-rose-600 dark:text-rose-400")}>
                            {up ? "+" : ""}{chgVal.toFixed(2)} ({s.pct_change != null ? `${up ? "+" : ""}${s.pct_change.toFixed(2)}%` : "—"})
                          </span>
                        </div>

                        {/* Bottom: TFs bar indicators */}
                        {showTimeline && (
                          <div className="mt-4 pt-3 border-t border-border/40 grid grid-cols-5 gap-1.5 text-center">
                            {SP_TFS.map(tf => (
                              <div key={tf} className="flex flex-col items-center gap-1">
                                <span className="text-[8px] font-black text-muted-foreground/80 font-mono uppercase">{tf}</span>
                                <SpBadge value={getSpVal(s, tf)} />
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              ) : (
                /* ==================== LIST / TABLE VIEW ==================== */
                <table className="w-full text-left border-collapse">
                  <thead className="bg-secondary/20 border-b border-border sticky top-0 z-10">
                    <tr className="text-[10px] font-black uppercase tracking-wider text-muted-foreground">
                      <th className="px-4 py-3 w-8" />
                      <th className="px-4 py-3">
                        <div className="flex items-center gap-1 cursor-pointer select-none">
                          <span>Symbol</span>
                          <span className="text-[8px] text-muted-foreground/60">▲▼</span>
                        </div>
                      </th>
                      <th className="px-4 py-3 text-right">
                        <div className="flex items-center justify-end gap-1 cursor-pointer select-none">
                          <span>LTP</span>
                          <span className="text-[8px] text-muted-foreground/60">▲▼</span>
                        </div>
                      </th>
                      {showTimeline && SP_TFS.map(tf => <th key={tf} className="px-3 py-3 text-center">{tf}</th>)}
                      <th className="px-4 py-3 w-10" />
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/40">
                    {displaySymbols.map((s, idx) => {
                      const up = (s.pct_change ?? 0) >= 0;
                      const isDragOver = dropIdx === idx && dragIdx !== null && dragIdx !== idx;
                      const chgVal = s.last_price && s.pct_change != null ? s.last_price * (s.pct_change / 100) : 0;

                      return (
                        <tr
                          key={s.symbol}
                          draggable
                          onDragStart={() => handleDragStart(idx)}
                          onDragOver={(e) => handleDragOver(e, idx)}
                          onDragEnd={handleDragEnd}
                          onDrop={(e) => handleDrop(e, idx)}
                          className={cn(
                            "group hover:bg-secondary/20 transition-colors",
                            dragIdx === idx && "opacity-40",
                            isDragOver && "border-t-2 border-t-primary"
                          )}
                        >
                          {/* Drag handle */}
                          <td className="px-4 py-3.5 text-center w-8">
                            <span className="text-muted-foreground/30 group-hover:text-muted-foreground/60 cursor-grab active:cursor-grabbing select-none text-sm">⠿</span>
                          </td>

                          {/* Symbol */}
                          <td className="px-4 py-3.5">
                            <div className="flex items-center gap-3">
                              <StockLogo symbol={s.symbol} size="lg" />
                              <div className="flex flex-col">
                                <span className="text-sm font-extrabold text-foreground leading-tight">{s.symbol}</span>
                                <span className="text-[10px] text-muted-foreground font-semibold">NSE • EQ</span>
                              </div>
                            </div>
                          </td>

                          {/* Combined LTP (Price & Change Underneath) */}
                          <td className="px-4 py-3.5 text-right">
                            <div className="flex flex-col items-end">
                              <span className="text-sm font-extrabold font-mono text-foreground leading-tight">
                                {s.last_price ? s.last_price.toLocaleString("en-IN", { minimumFractionDigits: 2 }) : "—"}
                              </span>
                              <span className={cn("text-[10px] font-black font-mono mt-0.5", up ? "text-emerald-600 dark:text-emerald-400" : "text-rose-600 dark:text-rose-400")}>
                                {up ? "+" : ""}{chgVal.toFixed(2)} ({s.pct_change != null ? `${up ? "+" : ""}${s.pct_change.toFixed(2)}%` : "—"})
                              </span>
                            </div>
                          </td>

                          {/* SP signal bars */}
                          {showTimeline && SP_TFS.map(tf => (
                            <td key={tf} className="px-2.5 py-3.5 text-center">
                              <div className="flex justify-center">
                                <SpBadge value={getSpVal(s, tf)} />
                              </div>
                            </td>
                          ))}

                          {/* Remove option */}
                          <td className="px-4 py-3.5 text-center w-10">
                            <button
                              onClick={() => handleRemoveSymbol(s.symbol)}
                              title={`Remove ${s.symbol}`}
                              className="p-1 rounded text-transparent group-hover:text-muted-foreground hover:!text-rose-500 hover:bg-rose-50 dark:hover:bg-rose-950/20 transition-all cursor-pointer"
                            >
                              <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="3"><path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" /></svg>
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        </div>

        {/* Delete confirm modal */}
        {deleteTarget && (
          <div className="fixed inset-0 bg-black/60 backdrop-blur-xs flex items-center justify-center z-[999] p-4 animate-in fade-in duration-200">
            <div className="bg-card border border-border rounded-2xl max-w-sm w-full p-6 shadow-xl space-y-4 text-center animate-in zoom-in-95 duration-200">
              <div className="w-12 h-12 rounded-full bg-rose-50 dark:bg-rose-950/20 text-rose-600 flex items-center justify-center mx-auto">

                <svg className="w-6 h-6" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5"><path strokeLinecap="round" strokeLinejoin="round" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" /></svg>
              </div>
              <div className="space-y-1.5 select-none">
                <h3 className="text-sm font-black uppercase text-foreground">Delete Watchlist</h3>
                <p className="text-xs text-muted-foreground font-medium">
                  Delete <span className="font-extrabold text-foreground">&quot;{deleteTarget.name}&quot;</span>? This cannot be undone.
                </p>
              </div>
              <div className="flex items-center justify-center gap-3 pt-2">
                <button onClick={() => setDeleteTarget(null)} className="px-4 py-2 bg-secondary text-foreground border border-border rounded-xl cursor-pointer text-[10.5px] font-black uppercase tracking-wider transition-colors">Cancel</button>
                <button onClick={handleDelete} className="px-4 py-2 bg-rose-600 hover:bg-rose-500 text-white rounded-xl cursor-pointer text-[10.5px] font-black uppercase tracking-wider transition-colors">Delete</button>
              </div>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
