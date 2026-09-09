"use client";

import React, { useState, useEffect, useMemo } from "react";
import { cn } from "@/lib/utils";
import { apiGet } from "@/lib/api";
import { pollInterval } from "@/lib/market";
import { StockLogo } from "@/components/ui/StockLogo";
import { spFor, ProgressCircle } from "./SelectedSectorSp";

const TIMEFRAMES = ["5M", "10M", "15M", "30M", "1H"];

const CATEGORY_TABS = [
  { label: "All", value: "ALL" },
  { label: "Nifty", value: "NIFTY" },
  { label: "Non Nifty", value: "NON_NIFTY" },
  { label: "Non Nifty Liquid", value: "NON_NIFTY_LIQUID" },
];

const DIRECTIONS = [
  { label: "All", value: "ALL" },
  { label: "Long", value: "LONG" },
  { label: "Short", value: "SHORT" },
];

// StockSP.model_dump() -> the shape this table renders. `sp` is already the
// {"5M":.., ..} dict spFor() reads; logoBg/initials derived client-side.
const mapSp = (s) => ({
  symbol: s.symbol,
  sector: (s.sector || "OTHER").toUpperCase(),
  category: s.category,
  sp: s.sp || {},
  bias: s.bias,
  chg: s.pct_change ?? 0,
});

// Average of the members' SP at the active timeframe (nulls ignored). Drives
// group ordering when the engine's sector_strength isn't available.
const avgSp = (rows, tf) => {
  const vals = rows.map((r) => spFor(r, tf)).filter((v) => v !== null);
  return vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : null;
};

/**
 * All-sectors SP master table: every stock across all 18 sectors in one
 * filterable/sortable grid, collapsible per-sector groups. Server-computed
 * ranking from GET /api/sp/sectors (single call, no per-sector fan-out).
 */
export function AllSectorsSp({ activeTimeframe }) {
  const [sectorsRaw, setSectorsRaw] = useState({}); // { SECTOR: [StockSP...] }
  const [strengthMap, setStrengthMap] = useState({}); // { SECTOR: number }
  const [loaded, setLoaded] = useState(false);

  // Filters
  const [category, setCategory] = useState("ALL");
  const [direction, setDirection] = useState("ALL");
  const [minSp, setMinSp] = useState(0);
  const [sectorFilter, setSectorFilter] = useState("ALL");
  const [search, setSearch] = useState("");
  const [groupBySector, setGroupBySector] = useState(true);
  const [collapsed, setCollapsed] = useState(() => new Set());

  const [sortTf, setSortTf] = useState(activeTimeframe || "5M");
  const [prevTf, setPrevTf] = useState(activeTimeframe);
  if (activeTimeframe !== prevTf) {
    setPrevTf(activeTimeframe);
    setSortTf(activeTimeframe || "5M");
  }

  // Fetch every sector's ranking in one call, then poll on the market-aware
  // cadence (re-reads pollInterval() each cycle so it flips at open/close). A
  // failed poll keeps the last data rather than blanking a live board.
  useEffect(() => {
    let alive = true;
    let timer = null;
    const tick = () => {
      apiGet("/api/sp/sectors")
        .then((res) => {
          if (!alive) return;
          setSectorsRaw(res?.sectors || {});
          const sm = {};
          (res?.sector_strength || []).forEach((s) => {
            sm[(s.sector || "").toUpperCase()] = s.strength;
          });
          setStrengthMap(sm);
          setLoaded(true);
        })
        .catch(() => {})
        .finally(() => {
          if (alive) timer = setTimeout(tick, pollInterval());
        });
    };
    tick();
    return () => {
      alive = false;
      if (timer) clearTimeout(timer);
    };
  }, []);

  const sectorNames = useMemo(
    () => Object.keys(sectorsRaw).sort(),
    [sectorsRaw]
  );

  // Flatten + apply all filters. Kept in one memo so every filter narrows the
  // same global pool consistently.
  const filtered = useMemo(() => {
    const q = search.trim().toUpperCase();
    const rows = [];
    Object.entries(sectorsRaw).forEach(([sector, list]) => {
      const secUp = sector.toUpperCase();
      if (sectorFilter !== "ALL" && secUp !== sectorFilter) return;
      list.forEach((raw) => {
        const s = mapSp(raw);
        if (category !== "ALL" && s.category !== category) return;
        if (direction === "LONG" && s.chg < 0) return;
        if (direction === "SHORT" && s.chg >= 0) return;
        const v = spFor(s, sortTf);
        if (minSp > 0 && (v === null || v < minSp)) return;
        if (q && !s.symbol.includes(q) && !s.sector.includes(q)) return;
        rows.push(s);
      });
    });
    return rows;
  }, [sectorsRaw, sectorFilter, category, direction, minSp, sortTf, search]);

  const longCount = filtered.filter((s) => s.chg >= 0).length;
  const shortCount = filtered.length - longCount;

  // Group the filtered rows by sector, sectors ordered by engine strength (fall
  // back to average SP), each group's stocks ranked by the active timeframe.
  const groups = useMemo(() => {
    const bySector = {};
    filtered.forEach((s) => {
      (bySector[s.sector] = bySector[s.sector] || []).push(s);
    });
    return Object.entries(bySector)
      .map(([sector, rows]) => ({
        sector,
        rows: [...rows].sort(
          (a, b) => (spFor(b, sortTf) ?? -1) - (spFor(a, sortTf) ?? -1)
        ),
        strength: strengthMap[sector],
        avg: avgSp(rows, sortTf),
        long: rows.filter((r) => r.chg >= 0).length,
        short: rows.filter((r) => r.chg < 0).length,
      }))
      .sort((a, b) => {
        const sa = a.strength ?? a.avg ?? -Infinity;
        const sb = b.strength ?? b.avg ?? -Infinity;
        return sb - sa;
      });
  }, [filtered, sortTf, strengthMap]);

  // Flat (ungrouped) ranking across every sector.
  const flat = useMemo(
    () =>
      [...filtered].sort(
        (a, b) => (spFor(b, sortTf) ?? -1) - (spFor(a, sortTf) ?? -1)
      ),
    [filtered, sortTf]
  );

  const toggleSector = (sector) =>
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has(sector)) next.delete(sector);
      else next.add(sector);
      return next;
    });

  const colHead = (
    <thead>
      <tr className="bg-[#f1f5f9] dark:bg-slate-800 text-muted-foreground/65 font-black uppercase text-[10px] tracking-wider select-none h-10">
        <th className="py-2.5 px-3 text-left font-mono rounded-l-md w-[6%]">#</th>
        <th className="py-2.5 px-3 text-left w-[20%]">Stock</th>
        <th className="py-2.5 px-3 text-left w-[14%]">Sector</th>
        {TIMEFRAMES.map((tf) => {
          const isActive = sortTf === tf;
          return (
            <th
              key={tf}
              onClick={() => setSortTf(tf)}
              className="p-1 text-right font-mono cursor-pointer select-none w-[11%]"
            >
              <div
                className={cn(
                  "py-1.5 pr-2.5 pl-1.5 rounded-md text-right transition-all",
                  isActive
                    ? "bg-white dark:bg-slate-900 text-indigo-600 dark:text-indigo-400 font-black shadow-[0_2px_8px_rgba(0,0,0,0.06)] dark:shadow-[0_2px_8px_rgba(0,0,0,0.3)] border border-indigo-500/10 scale-[1.04]"
                    : "text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200"
                )}
              >
                {tf}
              </div>
            </th>
          );
        })}
        <th className="py-2.5 px-3 text-center w-[7%] rounded-r-md">Bias</th>
      </tr>
    </thead>
  );

  const renderRow = (stock, rank) => (
    <tr key={stock.sector + stock.symbol} className="hover:bg-secondary/10 transition-colors">
      <td className="py-2 pr-2 pl-3 font-semibold font-mono text-muted-foreground/80">{rank}</td>
      <td className="py-2 px-3 font-bold text-foreground">
        <div className="flex items-center gap-2">
          <StockLogo symbol={stock.symbol} size="sm" />
          <span className="truncate tracking-tight">{stock.symbol}</span>
        </div>
      </td>
      <td className="py-2 px-3 text-[10px] font-bold text-muted-foreground uppercase tracking-wide truncate">
        {stock.sector}
      </td>
      {TIMEFRAMES.map((tf) => {
        const val = spFor(stock, tf);
        const isActive = sortTf === tf;
        return (
          <td key={tf} className={cn("py-2 px-3 text-right", isActive ? "bg-secondary/5" : "")}>
            <div className="flex justify-end">
              {val === null ? (
                <span className="inline-flex w-14 items-center justify-center text-[10px] font-bold text-muted-foreground/50">—</span>
              ) : (
                <ProgressCircle value={val} isActive={isActive} tf={tf} isPositive={stock.chg >= 0} />
              )}
            </div>
          </td>
        );
      })}
      <td className="py-2 px-3 text-center">
        {stock.chg >= 0 ? (
          <span className="text-emerald-600 dark:text-emerald-400 font-black" title="Long / bullish">▲</span>
        ) : (
          <span className="text-rose-600 dark:text-rose-400 font-black" title="Short / bearish">▼</span>
        )}
      </td>
    </tr>
  );

  const btn = (active) =>
    cn(
      "px-3 py-1 text-[10px] font-bold rounded-lg border transition-all duration-200 cursor-pointer",
      active
        ? "bg-primary text-primary-foreground border-primary shadow-sm"
        : "bg-secondary text-muted-foreground border-border hover:bg-secondary/80 hover:text-foreground"
    );

  return (
    <div className="bg-card rounded-xl border border-border p-4 shadow-sm">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between pb-3.5 border-b border-border/40 gap-3">
        <div className="flex items-center gap-2.5">
          <div className="h-6 w-6 rounded-md bg-indigo-600 dark:bg-indigo-500 text-white font-extrabold flex items-center justify-center text-xs shrink-0 shadow-sm">
            6
          </div>
          <h2 className="text-[12px] font-black tracking-wider uppercase text-foreground font-display">
            All Sectors SP — Master Table
          </h2>
        </div>
        <div className="flex items-center gap-3 text-[10px] font-black uppercase tracking-wider">
          <span className="text-emerald-600 dark:text-emerald-400">▲ {longCount} Long</span>
          <span className="text-rose-600 dark:text-rose-400">▼ {shortCount} Short</span>
          <span className="text-indigo-600 dark:text-indigo-400">Sorted by {sortTf}</span>
        </div>
      </div>

      {/* Filter bar */}
      <div className="flex flex-wrap items-center gap-2 my-3">
        {/* Category */}
        <div className="flex flex-wrap gap-1.5">
          {CATEGORY_TABS.map((c) => (
            <button key={c.value} type="button" onClick={() => setCategory(c.value)} className={btn(category === c.value)}>
              {c.label}
            </button>
          ))}
        </div>
        <span className="mx-1 h-4 w-px bg-border" />
        {/* Direction */}
        <div className="flex gap-1.5">
          {DIRECTIONS.map((d) => (
            <button key={d.value} type="button" onClick={() => setDirection(d.value)} className={btn(direction === d.value)}>
              {d.label}
            </button>
          ))}
        </div>
        <span className="mx-1 h-4 w-px bg-border" />
        {/* Sector */}
        <select
          value={sectorFilter}
          onChange={(e) => setSectorFilter(e.target.value)}
          className="px-2.5 py-1 text-[10px] font-bold rounded-lg border border-border bg-secondary text-foreground cursor-pointer"
        >
          <option value="ALL">All Sectors</option>
          {sectorNames.map((s) => (
            <option key={s} value={s}>{s}</option>
          ))}
        </select>
        {/* Min SP */}
        <label className="flex items-center gap-1.5 text-[10px] font-bold text-muted-foreground uppercase">
          Min SP
          <input
            type="number"
            min={0}
            max={100}
            step={5}
            value={minSp}
            onChange={(e) => setMinSp(Math.max(0, Math.min(100, Number(e.target.value) || 0)))}
            className="w-14 px-2 py-1 text-[10px] font-bold rounded-lg border border-border bg-secondary text-foreground"
          />
        </label>
        {/* Search */}
        <input
          type="text"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search symbol / sector"
          className="flex-1 min-w-[140px] px-3 py-1 text-[11px] font-medium rounded-lg border border-border bg-secondary text-foreground placeholder:text-muted-foreground/60"
        />
        {/* Group toggle */}
        <button type="button" onClick={() => setGroupBySector((g) => !g)} className={btn(groupBySector)}>
          {groupBySector ? "Grouped" : "Flat"}
        </button>
      </div>

      {/* Table */}
      <div className="overflow-x-auto no-scrollbar">
        <table className="w-full text-left text-[11px] font-sans border-collapse table-fixed">
          {colHead}
          <tbody className="divide-y divide-border/10">
            {!loaded ? (
              <tr>
                <td colSpan={9} className="text-center py-10 text-muted-foreground font-semibold">Loading SP…</td>
              </tr>
            ) : filtered.length === 0 ? (
              <tr>
                <td colSpan={9} className="text-center py-10 text-muted-foreground font-semibold">No stock matches current filters.</td>
              </tr>
            ) : groupBySector ? (
              groups.map((g) => {
                const isCollapsed = collapsed.has(g.sector);
                return (
                  <React.Fragment key={g.sector}>
                    <tr
                      onClick={() => toggleSector(g.sector)}
                      className="bg-secondary/40 hover:bg-secondary/60 cursor-pointer select-none"
                    >
                      <td colSpan={9} className="py-2 px-3">
                        <div className="flex items-center gap-2 text-[11px] font-black uppercase tracking-wider text-foreground">
                          <span className="text-muted-foreground">{isCollapsed ? "▸" : "▾"}</span>
                          <span>{g.sector}</span>
                          <span className="text-muted-foreground/70 font-bold normal-case tracking-normal">
                            {g.rows.length} stocks · ▲{g.long} ▼{g.short}
                            {g.strength !== undefined
                              ? ` · strength ${g.strength >= 0 ? "+" : ""}${g.strength}`
                              : g.avg !== null
                                ? ` · avg ${Math.round(g.avg)}`
                                : ""}
                          </span>
                        </div>
                      </td>
                    </tr>
                    {!isCollapsed && g.rows.map((stock, i) => renderRow(stock, i + 1))}
                  </React.Fragment>
                );
              })
            ) : (
              flat.map((stock, i) => renderRow(stock, i + 1))
            )}
          </tbody>
        </table>
      </div>

      {/* Footer */}
      <div className="border-t border-border/40 pt-3.5 mt-3 flex items-center justify-between text-[10px] font-bold text-muted-foreground uppercase">
        <span>{filtered.length} stocks across {groups.length} sectors</span>
        <span className="flex items-center gap-1.5">
          Live SP — refreshes every few seconds
          <svg className="w-3.5 h-3.5 animate-pulse text-indigo-500" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
            <path strokeLinecap="round" strokeLinejoin="round" d="M4 4v5h.582m15.356 2A8.001 8.001 0 1121.21 7.89M21 8h-5V3" />
          </svg>
        </span>
      </div>
    </div>
  );
}
