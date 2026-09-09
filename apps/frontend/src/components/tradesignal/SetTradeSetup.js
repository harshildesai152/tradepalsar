"use client";

import React, { useState, useRef, useEffect } from "react";
import { cn } from "@/lib/utils";

export function SetTradeSetup({
  stocks,
  selectedStock,
  onStockChange,
  buyingValueInput,
  onBuyingValueChange,
  slInput,
  onSlChange,
  tpInput,
  onTpChange,
  onApplyPreset,
  onSubmitSignal
}) {
  const [isOpen, setIsOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const [prevSelectedStock, setPrevSelectedStock] = useState(selectedStock);
  const [search, setSearch] = useState(stocks[selectedStock]?.name || "");
  const dropdownRef = useRef(null);

  // Sync search text when selectedStock changes using render-phase logic
  if (selectedStock !== prevSelectedStock) {
    setPrevSelectedStock(selectedStock);
    setSearch(stocks[selectedStock]?.name || "");
  }

  // Handle outside click to close dropdown
  useEffect(() => {
    const handleClickOutside = (event) => {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target)) {
        setIsOpen(false);
        setActiveIndex(-1);
        // Reset search to active stock name if closed without selecting
        if (selectedStock && stocks[selectedStock]) {
          setSearch(stocks[selectedStock].name);
        }
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, [selectedStock, stocks]);

  // Filter stocks based on search query
  const filteredStockKeys = Object.keys(stocks).filter((key) => {
    const s = stocks[key];
    const term = search.toLowerCase();
    return (
      key.toLowerCase().includes(term) ||
      (s.name || "").toLowerCase().includes(term)
    );
  });

  // Keyboard: arrow to move highlight, Enter to select, Escape to close
  const handleKeyDown = (e) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setIsOpen(true);
      setActiveIndex((i) => Math.min(i + 1, filteredStockKeys.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActiveIndex((i) => Math.max(i - 1, 0));
    } else if (e.key === "Enter") {
      if (isOpen && filteredStockKeys.length > 0) {
        e.preventDefault();
        const key = filteredStockKeys[activeIndex >= 0 ? activeIndex : 0];
        onStockChange(key);
        setSearch(stocks[key]?.name || key);
        setIsOpen(false);
        setActiveIndex(-1);
      }
    } else if (e.key === "Escape") {
      setIsOpen(false);
      setActiveIndex(-1);
      if (selectedStock && stocks[selectedStock]) {
        setSearch(stocks[selectedStock].name);
      }
    }
  };

  return (
    <div className="bg-card/90 backdrop-blur-md rounded-2xl border border-border p-6 shadow-xl relative text-left">
      {/* Card Header Background Glow — clipped to the card so the dropdown can still overflow */}
      <div className="absolute inset-0 overflow-hidden rounded-2xl pointer-events-none">
        <div className="absolute top-0 right-0 w-24 h-24 bg-primary/5 rounded-full blur-2xl" />
      </div>

      <h3 className="text-lg font-bold text-foreground flex items-center gap-2 mb-4">
        <svg className="h-5 w-5 text-primary" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
          <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
        </svg>
        Set Trade Setup
      </h3>

      <form onSubmit={onSubmitSignal} className="space-y-4">
        {/* Searchable Stock Selector Dropdown */}
        <div className="relative" ref={dropdownRef}>
          <label htmlFor="trade-stock" className="block text-[11px] font-bold text-muted-foreground uppercase tracking-wider mb-1.5">Asset / Stock</label>
          <div className="relative">
            <input
              id="trade-stock"
              type="text"
              role="combobox"
              aria-expanded={isOpen}
              aria-controls="trade-stock-listbox"
              aria-autocomplete="list"
              aria-activedescendant={isOpen && activeIndex >= 0 ? `trade-stock-opt-${filteredStockKeys[activeIndex]}` : undefined}
              value={search}
              onFocus={() => setIsOpen(true)}
              onChange={(e) => {
                setSearch(e.target.value);
                setIsOpen(true);
                setActiveIndex(-1);
              }}
              onKeyDown={handleKeyDown}
              placeholder="Search stock (e.g. TCS, INFY)..."
              className="w-full bg-slate-100/80 dark:bg-slate-800/80 border border-border rounded-xl pl-3 pr-10 py-2.5 text-sm font-semibold outline-none focus-visible:border-primary/60 focus-visible:ring-2 focus-visible:ring-primary/40 text-foreground transition-all"
            />
            {/* Arrow/Search Icon indicator */}
            <div className="absolute inset-y-0 right-0 pr-3.5 flex items-center pointer-events-none text-muted-foreground">
              <svg className={cn("w-4 h-4 transition-transform duration-200", isOpen ? "transform rotate-180" : "")} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                <path strokeLinecap="round" strokeLinejoin="round" d="M19 9l-7 7-7-7" />
              </svg>
            </div>
          </div>

          {/* Floating Dropdown List */}
          {isOpen && (
            <div id="trade-stock-listbox" role="listbox" className="absolute left-0 right-0 z-50 mt-1 max-h-56 overflow-y-auto bg-card border border-border rounded-xl shadow-xl divide-y divide-border/40 animate-in slide-in-from-top-1 duration-150">
              {filteredStockKeys.length === 0 ? (
                <div className="px-4 py-3 text-xs font-semibold text-muted-foreground text-center">
                  No matching assets found
                </div>
              ) : (
                filteredStockKeys.map((key, idx) => {
                  const s = stocks[key];
                  const isActive = key === selectedStock;
                  const isHighlighted = idx === activeIndex;
                  return (
                    <button
                      key={key}
                      id={`trade-stock-opt-${key}`}
                      role="option"
                      aria-selected={isActive}
                      type="button"
                      onMouseEnter={() => setActiveIndex(idx)}
                      onClick={() => {
                        onStockChange(key);
                        setSearch(s.name);
                        setIsOpen(false);
                        setActiveIndex(-1);
                      }}
                      className={cn(
                        "w-full flex items-center justify-between px-4 py-2.5 text-left transition-colors cursor-pointer text-xs font-semibold focus-visible:outline-none",
                        isHighlighted && "bg-secondary/60",
                        isActive ? "bg-primary/5 text-primary" : "text-foreground"
                      )}
                    >
                      <div className="flex flex-col">
                        <span className="font-extrabold text-[12px]">{key}</span>
                        <span className="text-[10px] text-muted-foreground/80 font-medium">{s.name}</span>
                      </div>
                      <span className="font-mono font-bold text-foreground">
                        ₹{(s.price ?? 0).toLocaleString("en-IN", { minimumFractionDigits: 2 })}
                      </span>
                    </button>
                  );
                })
              )}
            </div>
          )}
        </div>

        {/* Current Live Info Display */}
        <div className="bg-slate-50 dark:bg-slate-800/30 rounded-xl p-3 border border-border/60 flex items-center justify-between">
          <span className="text-xs text-muted-foreground font-semibold">Ticking Live Price</span>
          <span className="text-sm font-black font-mono text-primary flex items-center gap-1.5">
            ₹{(stocks[selectedStock]?.price ?? 0).toLocaleString("en-IN", { minimumFractionDigits: 2 })}
            <span className="h-2 w-2 rounded-full bg-emerald-500 animate-ping shrink-0" />
          </span>
        </div>

        {/* Target Price / Buying Value */}
        <div>
          <label htmlFor="trade-buy" className="block text-[11px] font-bold text-muted-foreground uppercase tracking-wider mb-1.5">Buying Value (Trigger Price)</label>
          <div className="relative rounded-xl shadow-sm">
            <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none">
              <span className="text-muted-foreground text-sm font-bold">₹</span>
            </div>
            <input
              id="trade-buy"
              type="number"
              step="0.05"
              value={buyingValueInput}
              onChange={(e) => onBuyingValueChange(e.target.value)}
              className="block w-full pl-7 pr-3 py-2.5 text-sm bg-slate-100/50 dark:bg-slate-800/50 border border-border rounded-xl text-foreground font-semibold font-mono outline-none focus:bg-card focus-visible:border-primary/60 focus-visible:ring-2 focus-visible:ring-primary/40 transition-all"
              placeholder="Enter Target"
            />
          </div>
        </div>

        {/* Stop Loss (SL) & Take Profit (TP) */}
        <div className="grid grid-cols-2 gap-4">
          <div>
            <label htmlFor="trade-sl" className="block text-[11px] font-bold text-rose-500 uppercase tracking-wider mb-1.5">Stop Loss (SL)</label>
            <div className="relative rounded-xl shadow-sm">
              <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none">
                <span className="text-rose-400 text-sm font-semibold">₹</span>
              </div>
              <input
                id="trade-sl"
                type="number"
                step="0.05"
                value={slInput}
                onChange={(e) => onSlChange(e.target.value)}
                className="block w-full pl-7 pr-2 py-2 text-sm bg-slate-100/50 dark:bg-slate-800/50 border border-border rounded-xl text-foreground font-semibold font-mono outline-none focus:bg-card focus-visible:border-rose-400/60 focus-visible:ring-2 focus-visible:ring-rose-400/40 transition-all"
                placeholder="SL Level"
              />
            </div>
          </div>

          <div>
            <label htmlFor="trade-tp" className="block text-[11px] font-bold text-emerald-500 uppercase tracking-wider mb-1.5">Take Profit (TP)</label>
            <div className="relative rounded-xl shadow-sm">
              <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none">
                <span className="text-emerald-400 text-sm font-semibold">₹</span>
              </div>
              <input
                id="trade-tp"
                type="number"
                step="0.05"
                value={tpInput}
                onChange={(e) => onTpChange(e.target.value)}
                className="block w-full pl-7 pr-2 py-2 text-sm bg-slate-100/50 dark:bg-slate-800/50 border border-border rounded-xl text-foreground font-semibold font-mono outline-none focus:bg-card focus-visible:border-emerald-400/60 focus-visible:ring-2 focus-visible:ring-emerald-400/40 transition-all"
                placeholder="TP Level"
              />
            </div>
          </div>
        </div>

        {/* Presets Row */}
        <div>
          <span className="block text-[10px] font-bold text-muted-foreground uppercase tracking-wider mb-2">Setup Levels Presets:</span>
          <div className="grid grid-cols-3 gap-1.5">
            <button
              type="button"
              onClick={() => onApplyPreset(1, 3)}
              className="px-2 py-1.5 text-[10px] font-extrabold rounded-lg bg-slate-100 dark:bg-slate-800 hover:bg-primary/10 hover:text-primary transition-all text-slate-600 dark:text-slate-300 border border-border/80 cursor-pointer"
            >
              SL -1% | TP +3%
            </button>
            <button
              type="button"
              onClick={() => onApplyPreset(2, 5)}
              className="px-2 py-1.5 text-[10px] font-extrabold rounded-lg bg-slate-100 dark:bg-slate-800 hover:bg-primary/10 hover:text-primary transition-all text-slate-600 dark:text-slate-300 border border-border/80 cursor-pointer"
            >
              SL -2% | TP +5%
            </button>
            <button
              type="button"
              onClick={() => onApplyPreset(5, 10)}
              className="px-2 py-1.5 text-[10px] font-extrabold rounded-lg bg-slate-100 dark:bg-slate-800 hover:bg-primary/10 hover:text-primary transition-all text-slate-600 dark:text-slate-300 border border-border/80 cursor-pointer"
            >
              SL -5% | TP +10%
            </button>
          </div>
        </div>

        {/* Submit Action */}
        <button
          type="submit"
          className="w-full bg-primary text-primary-foreground hover:bg-primary/90 font-bold text-sm py-3 px-4 rounded-xl transition-all duration-200 shadow-md shadow-primary/20 flex items-center justify-center gap-2 cursor-pointer mt-2"
        >
          <svg className="h-4.5 w-4.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
            <path strokeLinecap="round" strokeLinejoin="round" d="M15.59 14.37a6 6 0 01-5.84 7.38v-4.8m5.84-2.58a14.98 14.98 0 006.16-12.12A14.98 14.98 0 009.61 1.89a14.98 14.98 0 00-6.16 12.12c0 2.5 1.02 4.77 2.68 6.42l4.8-4.8" />
          </svg>
          Broadcast Trade Setup
        </button>
      </form>
    </div>
  );
}
