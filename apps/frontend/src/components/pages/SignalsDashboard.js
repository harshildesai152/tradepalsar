"use client";

import React, { useState, useEffect, useCallback, useRef } from "react";
import { useTheme } from "@/lib/ThemeContext";
import { Header } from "@/components/sectorscope/Header";
import { cn } from "@/lib/utils";
import { StockLogo } from "@/components/ui/StockLogo";
import { useRouter } from "next/navigation";
import { SetTradeSetup } from "@/components/tradesignal/SetTradeSetup";
import { SignalsBroadcastRegistry } from "@/components/tradesignal/SignalsBroadcastRegistry";
import { useAuthStore } from "@/store/useAuthStore";
import { apiClient, apiGet, apiPost, deleteCookie, getCookie, unwrapStocks } from "@/lib/api";
import { TipChat } from "@/components/ui/TipChat";
import { Sidebar } from "@/components/ui/Sidebar";
import { NewsSectionDashboard } from "@/components/NewsSectionDashboard";
import { useISTClock } from "@/hooks/useISTClock";
import { ErrorBanner } from "@/components/ui/ErrorBanner";

// GET /api/signals returns { count, page, signals: [...] }. Tolerate a bare
// array too; without the unwrap the registry would stay empty forever because
// the object fails the Array.isArray check.
const mapSignalRows = (res) => {
  const list = Array.isArray(res) ? res : Array.isArray(res?.signals) ? res.signals : [];
  return list.map((s) => ({
    id: s.id,
    date: new Date(s.created_at).toLocaleDateString("en-IN"),
    time: new Date(s.created_at).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit" }),
    stock: s.symbol,
    buyingValue: s.entry,
    sl: s.sl,
    tp: s.tp,
    // String() guard: an unrecognised or null status used to crash the
    // whole map on .toUpperCase(), killing the render.
    status: s.status === "active" ? "PENDING" : s.status === "hit_tp" ? "TP_HIT" : s.status === "hit_sl" ? "SL_HIT" : String(s.status ?? "").toUpperCase() || "UNKNOWN",
    executionPrice: null,
    executionTime: null,
    views: [],
  }));
};

export function SignalsDashboard() {
  const router = useRouter();
  const { theme } = useTheme();
  const [isCollapsed, setIsCollapsed] = useState(false);
  const currentTime = useISTClock();
  const [activeSidebarTab, setActiveSidebarTab] = useState("Signals");

  // State Management
  const [stocks, setStocks] = useState({});
  const [priceError, setPriceError] = useState(null);
  const [signalsError, setSignalsError] = useState(null);
  // Never seed fixtures: the old DEFAULT_SIGNALS rendered two fabricated
  // "EXECUTED" trades, complete with invented subscriber names, in the same
  // registry rows as real broadcast signals.
  const [signals, setSignals] = useState([]);
  const [selectedStock, setSelectedStock] = useState("");
  const [buyingValueInput, setBuyingValueInput] = useState("");
  const [slInput, setSlInput] = useState("");
  const [tpInput, setTpInput] = useState("");

  const [viewedModalSignal, setViewedModalSignal] = useState(null);
  const [toast, setToast] = useState(null);
  const dialogRef = useRef(null);

  // Drive the native <dialog> from the selected-signal state
  useEffect(() => {
    const dlg = dialogRef.current;
    if (!dlg) return;
    if (viewedModalSignal && !dlg.open) dlg.showModal();
    else if (!viewedModalSignal && dlg.open) dlg.close();
  }, [viewedModalSignal]);

  // Live Clock

  // Redirect to Watchlist page if Watchlist tab is activated
  useEffect(() => {
    if (activeSidebarTab === "Watchlist") {
      router.push("/watchlist");
    }
  }, [activeSidebarTab, router]);

  // Fetch live stock prices every 30s
  useEffect(() => {
    const fetchStocks = () => {
      apiGet("/api/stocks")
        .then(res => {
          const data = unwrapStocks(res);
          const map = {};
          if (data.length > 0) {
            data.slice(0, 6).forEach(s => {
              map[s.symbol] = {
                name: s.name ?? s.symbol,
                price: s.last_price ?? s.ltp ?? 0,
                prevPrice: s.last_price ?? s.ltp ?? 0,
                change: s.pct_change ?? s.chg ?? 0,
              };
            });
          }

          // No hardcoded price backfill. The old TCS/INFY/RELIANCE defaults were
          // injected even on a successful fetch and rendered as live ticking
          // quotes -- they had drifted 32-87% from the real market.

          setStocks(prev => {
            // preserve prevPrice from previous fetch
            const next = {};
            Object.keys(map).forEach(sym => {
              next[sym] = { ...map[sym], prevPrice: prev[sym]?.price ?? map[sym].price };
            });
            return next;
          });
          setSelectedStock(prev => prev || Object.keys(map)[0] || "");
          setPriceError(null);
        })
        .catch(() => {
          // Show nothing rather than invented quotes: a failed fetch used to
          // render three stale hardcoded prices as a live ticking board.
          setStocks({});
          setPriceError("Couldn't load live prices.");
        });
    };
    fetchStocks();
    const interval = setInterval(fetchStocks, 30000);
    return () => clearInterval(interval);
  }, []);

  // Fetch active signals on mount
  useEffect(() => {
    apiGet("/api/signals?status=active")
      .then((data) => {
        const loaded = mapSignalRows(data);
        // The API is the source of truth. The old merge re-appended local
        // fixtures after every successful fetch, so fabricated "EXECUTED"
        // trades survived indefinitely.
        setSignals(loaded);
        setSignalsError(null);
      })
      .catch(() => setSignalsError("Couldn't load signals."));
  }, []);

  const showToast = useCallback((message) => {
    setToast(message);
    setTimeout(() => setToast(null), 4500);
  }, []);

  const executeSignal = useCallback((signalId, triggerPrice) => {
    setSignals((prev) =>
      prev.map((sig) => {
        if (sig.id === signalId) {
          showToast(`🔔 SIGNAL TRIGGERED: ${sig.stock} crossed ₹${sig.buyingValue.toFixed(2)} entry target.`);
          return {
            ...sig,
            status: "EXECUTED",
            executionPrice: triggerPrice,
            executionTime: new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit" })
          };
        }
        return sig;
      })
    );
  }, [showToast]);

  const triggerExit = useCallback((signalId, exitType, triggerPrice) => {
    setSignals((prev) =>
      prev.map((sig) => {
        if (sig.id === signalId) {
          const exitText = exitType === "SL_HIT" ? "STOP LOSS" : "TAKE PROFIT";
          showToast(`⚠️ ${sig.stock} ${exitText} level ₹${triggerPrice.toFixed(2)} crossed.`);
          return {
            ...sig,
            status: exitType
          };
        }
        return sig;
      })
    );
  }, [showToast]);

  // Monitor stock prices against trade setups for triggering
  useEffect(() => {
    signals.forEach((sig) => {
      const quote = stocks[sig.stock];
      // Without this guard an unpriced symbol read as 0, and `0 <= sig.sl` is
      // always true -- every EXECUTED signal instantly reported "STOP LOSS HIT
      // at ₹0.00". Only ~6 symbols are ever priced, so this fired constantly.
      if (!quote || !Number.isFinite(quote.price)) return;
      if (!Number.isFinite(sig.sl) || !Number.isFinite(sig.tp) || !sig.buyingValue) return;

      const currentPrice = quote.price;
      const prevPrice = Number.isFinite(quote.prevPrice) ? quote.prevPrice : currentPrice;

      if (sig.status === "PENDING") {
        const hitBuyingValue =
          (prevPrice <= sig.buyingValue && currentPrice >= sig.buyingValue) ||
          (prevPrice >= sig.buyingValue && currentPrice <= sig.buyingValue) ||
          Math.abs(currentPrice - sig.buyingValue) / sig.buyingValue < 0.0005;

        if (hitBuyingValue) {
          executeSignal(sig.id, currentPrice);
        }
      } else if (sig.status === "EXECUTED") {
        if (currentPrice <= sig.sl) {
          triggerExit(sig.id, "SL_HIT", currentPrice);
        } else if (currentPrice >= sig.tp) {
          triggerExit(sig.id, "TP_HIT", currentPrice);
        }
      }
    });
  }, [stocks, signals, executeSignal, triggerExit]);


  const handleStockChange = (stockName) => {
    setSelectedStock(stockName);
    const stockPrice = stocks[stockName]?.price ?? 0;
    if (stockPrice) {
      setBuyingValueInput(stockPrice.toFixed(2));
      setSlInput((stockPrice * 0.98).toFixed(2));
      setTpInput((stockPrice * 1.05).toFixed(2));
    }
  };

  const applyPreset = (slPct, tpPct) => {
    const buyVal = parseFloat(buyingValueInput) || stocks[selectedStock]?.price || 0;
    if (!buyVal) return;
    setSlInput((buyVal * (1 - slPct / 100)).toFixed(2));
    setTpInput((buyVal * (1 + tpPct / 100)).toFixed(2));
  };

  const handleSetSignal = async (e) => {
    e.preventDefault();
    const buyVal = parseFloat(buyingValueInput);
    const slVal = parseFloat(slInput);
    const tpVal = parseFloat(tpInput);

    if (isNaN(buyVal) || isNaN(slVal) || isNaN(tpVal)) {
      showToast("⚠️ Please enter valid numeric values for all fields.");
      return;
    }
    if (slVal >= buyVal) {
      showToast("⚠️ Stop Loss must be lower than the Buying Value.");
      return;
    }
    if (tpVal <= buyVal) {
      showToast("⚠️ Take Profit must be higher than the Buying Value.");
      return;
    }
    if (!selectedStock) {
      showToast("⚠️ Select a stock first.");
      return;
    }

    try {
      // Backend is the source of truth: a signal only exists once POSTed.
      // Requires an admin account; a 403 is surfaced instead of a fake "broadcast".
      await apiPost("/api/signals", {
        symbol: selectedStock,
        signal_type: "BUY",
        entry: buyVal,
        sl: slVal,
        tp: tpVal,
        timeframe: "Intraday",
      });

      // Reload so the registry shows the real persisted signal (real id/time).
      const data = await apiGet("/api/signals?status=active");
      setSignals(mapSignalRows(data));
      setSignalsError(null);

      showToast(`🚀 Trade Setup for ${selectedStock} broadcast! Watching for ₹${buyVal.toFixed(2)}.`);

      // Reset form fields to current live price defaults
      const livePrice = stocks[selectedStock]?.price ?? buyVal;
      setBuyingValueInput(livePrice.toFixed(2));
      setSlInput((livePrice * 0.98).toFixed(2));
      setTpInput((livePrice * 1.05).toFixed(2));
    } catch (err) {
      showToast(
        err?.status === 403
          ? "⛔ Admin role required to broadcast signals."
          : `⚠️ Couldn't broadcast: ${err?.message || "unknown error"}`
      );
    }
  };

  const handleDeleteSignal = async (id) => {
    setSignals((prev) => prev.filter((sig) => sig.id !== id));
    try {
      await apiClient.delete(`/api/signals/${id}`);
    } catch {
      // optimistic removal stands
    }
  };

  return (
    <div className="flex h-screen w-full bg-background text-foreground transition-colors duration-200 overflow-hidden font-sans">
      <Sidebar
        currentPage="signals"
        activeSidebarTab={activeSidebarTab}
        setActiveSidebarTab={setActiveSidebarTab}
        isCollapsed={isCollapsed}
        setIsCollapsed={setIsCollapsed}
      />

      {/* Main Panel Content */}
      <main className="flex-1 flex flex-col min-w-0 bg-background overflow-y-auto relative">
        <Header
          currentTime={currentTime}
          isCollapsed={isCollapsed}
          setIsCollapsed={setIsCollapsed}
          title="Trade Signal Center"
          subtitle="Automated Live Setup Triggers & Broadcast Registry"
          showTimeframe={false}
          indicatorText="⚡"
          showNotifications={true}
        />

        <div className="flex-1 p-4 xl:p-5 overflow-y-auto">
          {activeSidebarTab === "Tip Chat" ? (
            <TipChat />
          ) : activeSidebarTab === "News" ? (
            <NewsSectionDashboard />
          ) : activeSidebarTab === "Watchlist" || activeSidebarTab === "Settings" ? (
            <div className="bg-card border border-border rounded-2xl p-8 text-center max-w-md mx-auto my-12 shadow-sm">
              <h3 className="text-sm font-bold text-foreground mb-1">{activeSidebarTab} Panel</h3>
              <p className="text-xs text-muted-foreground">
                This panel is currently configured. Select active contents in the sidebar.
              </p>
            </div>
          ) : (
            <>
              {/* Toast Alert Popups */}
              {toast && (
                <div role="status" aria-live="assertive" aria-atomic="true" className="fixed bottom-6 right-6 z-50 max-w-md w-full bg-slate-900 dark:bg-slate-950 text-white rounded-xl shadow-2xl p-4 border border-primary/40 animate-bounce flex items-start gap-3">
                  <div className="h-6 w-6 rounded-full bg-primary/20 flex items-center justify-center text-primary shrink-0">
                    <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                      <path strokeLinecap="round" strokeLinejoin="round" d="M15 17h5l-1.405-1.405A2.032 2.032 0 0118 14.158V11a6.002 6.002 0 00-4-5.659V5a2 2 0 10-4 0v.341C7.67 6.165 6 8.388 6 11v3.159c0 .538-.214 1.055-.595 1.436L4 17h5m6 0v1a3 3 0 11-6 0v-1m6 0H9" />
                    </svg>
                  </div>
                  <div className="flex-1 text-left">
                    <div className="text-xs font-bold text-slate-300 uppercase tracking-wider">System Broadcast Triggered</div>
                    <div className="text-sm font-semibold mt-0.5 text-slate-100">{toast}</div>
                  </div>
                </div>
              )}

              {/* Ticking Live Prices Bar */}
              <div className="grid grid-cols-2 sm:grid-cols-6 gap-3 mb-6">
                {Object.keys(stocks).map((key) => {
                  const stock = stocks[key];
                  const pctChange = stock.change;
                  return (
                    <button
                      key={key}
                      type="button"
                      aria-label={`Load ${stock.name} into trade setup`}
                      className="text-left bg-card/70 border border-border rounded-xl p-3 flex flex-col justify-between backdrop-blur-sm shadow-sm transition-all duration-300 hover:shadow-md hover:border-primary/25 cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50"
                      onClick={() => handleStockChange(key)}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="flex items-center gap-1.5 text-[10px] font-bold text-muted-foreground min-w-0">
                          <StockLogo symbol={key} size="xs" />
                          <span className="truncate">{stock.name}</span>
                        </span>
                        <span className={`inline-flex items-center gap-0.5 text-[9px] font-bold px-1.5 py-0.2 rounded-full ${pctChange >= 0 ? "bg-emerald-500/10 text-emerald-600" : "bg-rose-500/10 text-rose-600"}`}>
                          {pctChange >= 0 ? "▲" : "▼"} {Math.abs(pctChange)}%
                        </span>
                      </div>
                      <div className="mt-2 flex items-baseline justify-between">
                        <span className="text-sm font-black font-mono tracking-tight text-foreground">
                          ₹{stock.price.toLocaleString("en-IN", { minimumFractionDigits: 2 })}
                        </span>
                      </div>
                    </button>
                  );
                })}
              </div>

              <ErrorBanner
                message={[priceError, signalsError].filter(Boolean).join(" ")}
                hint="Nothing is shown rather than stale or placeholder values."
              />

              {/* Setup Form and Broadcast Registry Grid */}
              <div className="grid grid-cols-1 lg:grid-cols-[1.1fr_2fr] gap-6 items-start">
                <SetTradeSetup
                  stocks={stocks}
                  selectedStock={selectedStock}
                  onStockChange={handleStockChange}
                  buyingValueInput={buyingValueInput}
                  onBuyingValueChange={setBuyingValueInput}
                  slInput={slInput}
                  onSlChange={setSlInput}
                  tpInput={tpInput}
                  onTpChange={setTpInput}
                  onApplyPreset={applyPreset}
                  onSubmitSignal={handleSetSignal}
                />

                <SignalsBroadcastRegistry
                  signals={signals}
                  stocks={stocks}
                  onViewModal={setViewedModalSignal}
                  onDeleteSignal={handleDeleteSignal}
                />
              </div>
            </>
          )}
        </div>

        {/* Reader Log Views Modal — native <dialog> gives focus trap, Esc, and focus restore */}
        <dialog
          ref={dialogRef}
          onClose={() => setViewedModalSignal(null)}
          onClick={(e) => { if (e.target === dialogRef.current) setViewedModalSignal(null); }}
          aria-labelledby="reader-log-title"
          className="m-auto w-full max-w-lg rounded-2xl border border-border bg-card p-0 text-foreground shadow-2xl backdrop:bg-black/60"
        >
          {viewedModalSignal && (
            <div className="flex flex-col text-left animate-fade-in">
              <div className="p-5 border-b border-border flex justify-between items-center bg-slate-50/50 dark:bg-slate-800/10">
                <div>
                  <h4 id="reader-log-title" className="font-extrabold text-foreground text-sm flex items-center gap-2">
                    <span aria-hidden="true">👁️</span> Reader logs for {viewedModalSignal.stock}
                  </h4>
                  <p className="text-[10px] text-muted-foreground font-semibold mt-0.5">List of subscribers who viewed this signal</p>
                </div>
                <button type="button" onClick={() => setViewedModalSignal(null)} aria-label="Close reader logs" className="text-muted-foreground hover:text-foreground text-lg cursor-pointer rounded focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50">✕</button>
              </div>

              <div className="p-5 max-h-96 overflow-y-auto space-y-3.5">
                {viewedModalSignal.views.length === 0 ? (
                  <p className="text-xs text-muted-foreground text-center py-6 font-semibold">No views simulated yet for this signal.</p>
                ) : (
                  viewedModalSignal.views.map((v, idx) => (
                    <div key={idx} className="flex items-center gap-3 p-3 rounded-xl border border-border bg-slate-50/30 dark:bg-slate-800/5">
                      <div className={`h-9 w-9 rounded-full text-white text-xs font-black flex items-center justify-center ${v.color}`}>
                        {v.avatar}
                      </div>
                      <div className="flex-1 min-w-0">
                        <div className="flex justify-between items-baseline mb-0.5">
                          <span className="text-xs font-bold text-foreground">{v.name}</span>
                          <span className="text-[9px] text-muted-foreground font-mono font-bold">{v.timestamp}</span>
                        </div>
                        <p className="text-[10px] text-muted-foreground truncate font-semibold">{v.email}</p>
                      </div>
                    </div>
                  ))
                )}
              </div>

              <div className="p-4 border-t border-border flex justify-end">
                <button type="button" onClick={() => setViewedModalSignal(null)} className="px-4 py-2 text-xs font-bold rounded-xl bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-foreground cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50">Close</button>
              </div>
            </div>
          )}
        </dialog>
      </main>
    </div>
  );
}
