"use client";

import { useState, useRef, useEffect, useCallback } from "react";
import { useWatchlistStore } from "@/store/useWatchlistStore";
import { apiPost } from "@/lib/api";

export function StarButton({ symbol, size = "md" }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const ref = useRef(null);
  const { watchlists, isInAny, applyToggle, load } = useWatchlistStore();

  const filled = isInAny(symbol);
  const sz = size === "sm" ? "w-3.5 h-3.5" : "w-4 h-4";

  useEffect(() => {
    if (!open) return;
    const handler = (e) => {
      if (ref.current && !ref.current.contains(e.target)) setOpen(false);
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [open]);

  const toggleDefault = useCallback(async (e) => {
    e.stopPropagation();
    if (busy || !watchlists.length) return;
    const defWl = watchlists.find(w => w.is_default) || watchlists[0];
    const currently = defWl.symbols?.some(s => s.symbol === symbol);
    applyToggle(symbol, defWl.id, !currently);
    setBusy(true);
    try {
      await apiPost(`/api/watchlists/star/${symbol}`);
      await load();
    } catch (_) {
      await load();
    } finally {
      setBusy(false);
    }
  }, [busy, watchlists, symbol, applyToggle, load]);

  const toggleList = useCallback(async (wl) => {
    const inList = wl.symbols?.some(s => s.symbol === symbol);
    applyToggle(symbol, wl.id, !inList);
    try {
      await apiPost(`/api/watchlists/star/${symbol}?watchlist_id=${wl.id}`);
      await load();
    } catch (_) {
      await load();
    }
  }, [symbol, applyToggle, load]);

  return (
    <div ref={ref} className="relative flex items-center gap-0">
      <button
        onClick={toggleDefault}
        disabled={busy}
        title={filled ? "Remove from default watchlist" : "Add to default watchlist"}
        className={`p-1 transition-colors cursor-pointer focus:outline-none ${filled ? "text-amber-400 hover:text-amber-500" : "text-muted-foreground hover:text-amber-400"}`}
      >
        {filled ? (
          <svg className={`${sz} fill-amber-400`} viewBox="0 0 24 24">
            <path d="M12 2l3.09 6.26L22 9.27l-5 4.87 1.18 6.88L12 17.77l-6.18 3.25L7 14.14 2 9.27l6.91-1.01L12 2z"/>
          </svg>
        ) : (
          <svg className={sz} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.8">
            <path strokeLinecap="round" strokeLinejoin="round" d="M12 2l3.09 6.26L22 9.27l-5 4.87 1.18 6.88L12 17.77l-6.18 3.25L7 14.14 2 9.27l6.91-1.01L12 2z"/>
          </svg>
        )}
      </button>

      <button
        onClick={(e) => { e.stopPropagation(); setOpen(v => !v); }}
        className="p-0.5 text-muted-foreground hover:text-foreground transition-colors cursor-pointer focus:outline-none"
        title="Choose watchlist"
      >
        <svg className="w-2.5 h-2.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="3">
          <path strokeLinecap="round" strokeLinejoin="round" d="M19 9l-7 7-7-7" />
        </svg>
      </button>

      {open && (
        <div className="absolute top-full left-0 z-[200] mt-1 min-w-[190px] bg-card border border-border rounded-xl shadow-xl overflow-hidden">
          <div className="px-3 py-2 border-b border-border">
            <p className="text-[9px] font-black uppercase tracking-wider text-muted-foreground">{symbol} — Watchlists</p>
          </div>
          {watchlists.map(wl => {
            const inList = wl.symbols?.some(s => s.symbol === symbol);
            return (
              <button
                key={wl.id}
                onClick={() => toggleList(wl)}
                className="w-full flex items-center gap-2.5 px-3 py-2 hover:bg-secondary/50 text-left cursor-pointer transition-colors"
              >
                <span className={`w-3.5 h-3.5 rounded border flex-shrink-0 flex items-center justify-center ${inList ? "bg-primary border-primary" : "border-border"}`}>
                  {inList && (
                    <svg className="w-2.5 h-2.5 text-primary-foreground" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="3">
                      <path strokeLinecap="round" strokeLinejoin="round" d="M5 13l4 4L19 7"/>
                    </svg>
                  )}
                </span>
                <span className="flex-1 text-xs font-semibold text-foreground truncate">{wl.name}</span>
                {wl.is_default && (
                  <svg className="w-3 h-3 fill-amber-400 flex-shrink-0" viewBox="0 0 24 24">
                    <path d="M12 2l3.09 6.26L22 9.27l-5 4.87 1.18 6.88L12 17.77l-6.18 3.25L7 14.14 2 9.27l6.91-1.01L12 2z"/>
                  </svg>
                )}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
