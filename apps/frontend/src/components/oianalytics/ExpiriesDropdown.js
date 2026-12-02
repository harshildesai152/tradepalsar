"use client";

import React, { useState, useRef, useEffect, useCallback } from "react";
import { cn } from "@/lib/utils";
import { apiGet } from "@/lib/api";

const formatTimeAMPM = (timeStr) => {
  if (!timeStr) return "";
  const [hourStr, minStr] = timeStr.split(":");
  const hour = parseInt(hourStr, 10);
  const ampm = hour >= 12 ? "PM" : "AM";
  const displayHour = hour % 12 === 0 ? 12 : hour % 12;
  return `${displayHour}:${minStr} ${ampm}`;
};

// Fallback: generate 6 weekly expiries from today (used if API fails)
const generateFallbackExpiries = () => {
  const list = [];
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const today = new Date();

  for (let i = 0; i < 6; i++) {
    const d = new Date(today);
    d.setDate(today.getDate() + i * 7);

    const day = d.getDate();
    const padDay = day < 10 ? `0${day}` : `${day}`;
    const month = months[d.getMonth()];

    let label = `${padDay} ${month}`;
    let displayLabel = label;
    if (i === 0) {
      displayLabel += " (Today)";
    } else {
      displayLabel += ` (${i * 7} days)`;
    }

    const isWeekly = i > 0 && i < 5;

    list.push({
      id: `${padDay}_${month}`,
      displayLabel,
      buttonLabel: label,
      isWeekly
    });
  }
  return list;
};

// Convert Angel One expiry format (e.g. "25AUG2026") to our internal format
const parseAngelExpiry = (angelExpiry) => {
  // Angel format: "25AUG2026" -> day=25, month=AUG, year=2026
  const day = angelExpiry.slice(0, 2);
  const month = angelExpiry.slice(2, 5).toUpperCase();
  const year = angelExpiry.slice(5);
  const monthMap = { JAN: "Jan", FEB: "Feb", MAR: "Mar", APR: "Apr", MAY: "May", JUN: "Jun",
                     JUL: "Jul", AUG: "Aug", SEP: "Sep", OCT: "Oct", NOV: "Nov", DEC: "Dec" };
  const monthName = monthMap[month] || month;
  const id = `${day}_${monthName}`;
  const label = `${day} ${monthName}`;
  return { id, label, month: monthName, day };
};

// Normalize backend index names to match frontend naming convention
const ALLOWED_OI_INDICES = new Set(["NIFTY 50", "BANK NIFTY", "FINNIFTY", "SENSEX"]);

const normalizeIndexName = (backendName) => {
  if (!backendName) return backendName;
  const s = String(backendName).toUpperCase().replace(/[-_]/g, " ").trim();
  if (/^NIFTY\s*50$|^NIFTY$|^NSE:?NIFTY/.test(s)) return "NIFTY 50";
  if (/^BANK\s*NIFTY$|^NIFTY\s*BANK$|^BANKNIFTY/.test(s)) return "BANK NIFTY";
  if (/^FIN\s*NIFTY$|^FINNIFTY$|^NIFTY\s*FIN/.test(s)) return "FINNIFTY";
  if (/^SENSEX$|^BSE\s*SENSEX$|^BSE:?SENSEX/.test(s)) return "SENSEX";
  return s;
};

export function ExpiriesDropdown({ selectedExpiries, setSelectedExpiries, className, selectedIndex, onExpiriesMap }) {
  const [isOpen, setIsOpen] = useState(false);
  const containerRef = useRef(null);
  const [allExpiries, setAllExpiries] = useState([]);
  const [loading, setLoading] = useState(true);

  // Fetch real expiries from backend (Angel One instrument master)
  const fetchExpiries = useCallback(async () => {
    try {
      setLoading(true);
      const data = await apiGet("/api/oi/index/expiries");
      if (data?.expiries && Object.keys(data.expiries).length > 0) {
        const list = Object.entries(data.expiries)
          .filter(([backendIndexName]) => ALLOWED_OI_INDICES.has(normalizeIndexName(backendIndexName)))
          .flatMap(([backendIndexName, angelExpiries]) => {
            // Normalize backend index name to match frontend naming convention
            const indexName = normalizeIndexName(backendIndexName);
            // angelExpiries is now an array: ["25AUG2026", "29SEP2026"]
            const expiriesArray = Array.isArray(angelExpiries) ? angelExpiries : [angelExpiries];
            return expiriesArray.map(angelExpiry => {
              const parsed = parseAngelExpiry(angelExpiry);
              return {
                id: parsed.id,
                displayLabel: parsed.label,
                buttonLabel: parsed.label,
                isWeekly: true,
                indexName,
                angelExpiry
              };
            });
          });
        setAllExpiries(list);
        // Report the per-index expiry map (frontend index name -> { id: angelExpiry })
        // so MarketDashboard can build per-index history requests.
        if (onExpiriesMap) {
          const map = {};
          list.forEach((e) => {
            if (!map[e.indexName]) map[e.indexName] = {};
            map[e.indexName][e.id] = e.angelExpiry;
          });
          onExpiriesMap(map);
        }
      } else {
        // Fallback to local generation (single generic list)
        setAllExpiries(generateFallbackExpiries());
      }
    } catch (err) {
      console.warn("Failed to fetch expiries from API, using fallback:", err);
      setAllExpiries(generateFallbackExpiries());
    } finally {
      setLoading(false);
    }
  }, [onExpiriesMap]);

  // Load on mount
  useEffect(() => {
    fetchExpiries();
  }, [fetchExpiries]);

  // Filter expiries by selected index
  const expiries = React.useMemo(() => {
    if (!selectedIndex) return allExpiries;
    // If we have index-specific expiries (from API), filter by selectedIndex
    const hasIndexData = allExpiries.some(e => e.indexName);
    if (hasIndexData) {
      return allExpiries.filter(e => e.indexName === selectedIndex);
    }
    // Fallback: no index data available, show all
    return allExpiries;
  }, [allExpiries, selectedIndex]);

  // Click outside to close
  useEffect(() => {
    function handleClickOutside(event) {
      if (containerRef.current && !containerRef.current.contains(event.target)) {
        setIsOpen(false);
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  const handleToggle = (id) => {
    if (selectedExpiries.includes(id)) {
      // Keep at least one selected
      if (selectedExpiries.length > 1) {
        setSelectedExpiries(selectedExpiries.filter(item => item !== id));
      }
    } else {
      setSelectedExpiries([...selectedExpiries, id]);
    }
  };

  const getButtonText = () => {
    const selectedList = expiries.filter(e => selectedExpiries.includes(e.id));
    if (selectedList.length === 0) return "Select Expiries";
    // Name the expiry when only one is in use; "All" only for a real multi-expiry sum.
    if (selectedList.length > 1 && selectedList.length === expiries.length) return "All Expiries (sum)";
    return `${selectedList[0].buttonLabel}${selectedList.length > 1 ? ` (+${selectedList.length - 1})` : ""}`;
  };

  return (
    <div ref={containerRef} className={cn("relative inline-block text-left", className)}>
      <button
        onClick={() => setIsOpen(!isOpen)}
        className="inline-flex items-center gap-2 rounded-lg border border-border bg-card px-3 py-1.5 text-xs font-semibold text-foreground hover:bg-secondary cursor-pointer shadow-sm transition-all focus:outline-none focus:ring-1 focus:ring-primary min-w-[130px] justify-between"
      >
        <span className="truncate font-semibold">{getButtonText()}</span>
        <svg
          xmlns="http://www.w3.org/2000/svg"
          fill="none"
          viewBox="0 0 24 24"
          strokeWidth={1.8}
          stroke="currentColor"
          className={cn("w-4 h-4 text-muted-foreground transition-transform duration-200", isOpen && "rotate-180")}
        >
          <path strokeLinecap="round" strokeLinejoin="round" d="M19.5 8.25l-7.5 7.5-7.5-7.5" />
        </svg>
      </button>

      {isOpen && (
        <div className="absolute right-0 z-50 mt-1 w-64 origin-top-right rounded-xl border border-border bg-card p-3 shadow-lg focus:outline-none flex flex-col gap-1 select-none">
          <span className="text-[10px] font-bold text-muted-foreground uppercase tracking-wider block px-2 py-1 mb-1">
            Expiries Included
          </span>
          {loading && (
            <div className="flex items-center justify-center py-4">
              <div className="w-4 h-4 border-2 border-primary border-t-transparent rounded-full animate-spin" />
              <span className="ml-2 text-xs text-muted-foreground">Loading expiries...</span>
            </div>
          )}
          <div className="flex flex-col gap-0.5 max-h-[280px] overflow-y-auto no-scrollbar">
            {!loading && expiries.length === 0 && (
              <div className="text-center py-4 text-xs text-muted-foreground">No expiries available</div>
            )}
            {expiries.map((expiry) => {
              const isChecked = selectedExpiries.includes(expiry.id);
              return (
                <label
                  key={expiry.id}
                  onClick={() => handleToggle(expiry.id)}
                  className="flex items-center justify-between py-1.5 px-2 rounded-lg hover:bg-secondary/60 cursor-pointer transition-colors"
                >
                  <div className="flex items-center gap-2.5">
                    {/* Custom Checkbox */}
                    <div className={cn(
                      "w-4 h-4 rounded border flex items-center justify-center transition-all shrink-0",
                      isChecked
                        ? "bg-blue-600 border-blue-600 text-white"
                        : "border-slate-300 dark:border-slate-700 bg-transparent"
                    )}>
                      {isChecked && (
                        <svg className="w-2.5 h-2.5 stroke-2" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                          <path strokeLinecap="round" strokeLinejoin="round" d="M5 13l4 4L19 7" />
                        </svg>
                      )}
                    </div>
                    {/* Label */}
                    <span className="text-xs font-semibold text-slate-800 dark:text-slate-200">
                      {expiry.displayLabel}
                    </span>
                  </div>

                  {/* Weekly Indicator Badge */}
                  {expiry.isWeekly && (
                    <span className="w-4 h-4 rounded-full bg-blue-50 dark:bg-blue-900/30 text-blue-600 dark:text-blue-400 flex items-center justify-center text-[9px] font-bold tracking-tight shadow-sm border border-blue-100/50 dark:border-blue-800/40 shrink-0 select-none">
                      w
                    </span>
                  )}
                </label>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
