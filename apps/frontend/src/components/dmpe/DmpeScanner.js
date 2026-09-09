"use client";

import React, { useState, useEffect, useCallback } from "react";
import { apiGet, apiPost } from "@/lib/api";
import { cn } from "@/lib/utils";
import { StockLogo } from "@/components/ui/StockLogo";
import { StarButton } from "@/components/ui/StarButton";

const DIR = {
  BUY: {
    cls: "bg-emerald-500/10 text-emerald-600 border-emerald-500/20 dark:text-emerald-400",
  },
  SELL: {
    cls: "bg-rose-500/10 text-rose-600 border-rose-500/20 dark:text-rose-400",
  },
  NEUTRAL: { cls: "bg-secondary text-muted-foreground border-border" },
};

const OI_COLOR = {
  LONG_BUILDUP: "text-emerald-600 dark:text-emerald-400",
  SHORT_COVERING: "text-emerald-600 dark:text-emerald-400",
  SHORT_BUILDUP: "text-rose-600 dark:text-rose-400",
  LONG_UNWINDING: "text-rose-600 dark:text-rose-400",
};

const REGIME_CLS = {
  STRONG:
    "text-emerald-600 dark:text-emerald-400 border-emerald-500/20 bg-emerald-500/10",
  MODERATE:
    "text-blue-600 dark:text-blue-400 border-blue-500/20 bg-blue-500/10",
  WEAK: "text-amber-600 dark:text-amber-400 border-amber-500/20 bg-amber-500/10",
  AVOID: "text-rose-600 dark:text-rose-400 border-rose-500/20 bg-rose-500/10",
};

function ScoreBar({ score }) {
  const s = score ?? 0;
  const color =
    s >= 70 ? "bg-emerald-500" : s >= 50 ? "bg-amber-500" : "bg-rose-500";
  return (
    <div className="flex items-center gap-2">
      <div className="w-16 h-1.5 bg-secondary rounded-full overflow-hidden border border-border/5">
        <div
          className={cn(
            "h-full rounded-full transition-all duration-500",
            color,
          )}
          style={{ width: `${Math.min(100, s)}%` }}
        />
      </div>
      <span className="text-[11px] font-black font-mono text-foreground tabular-nums">
        {s.toFixed(1)}
      </span>
    </div>
  );
}

function DirBadge({ dir }) {
  const cfg = DIR[dir] || DIR.NEUTRAL;
  return (
    <span
      className={cn(
        "inline-flex px-1.5 py-0.5 rounded text-[9px] font-black border uppercase",
        cfg.cls,
      )}
    >
      {dir || "—"}
    </span>
  );
}

function Skeleton({ rows = 6 }) {
  return (
    <div className="space-y-2 py-2">
      {Array.from({ length: rows }).map((_, i) => (
        <div
          key={i}
          className="h-9 bg-secondary/50 rounded-xl animate-pulse"
          style={{ opacity: 1 - i * 0.1 }}
        />
      ))}
    </div>
  );
}

// ─── Main Component ────────────────────────────────────────────────────────────
export function DmpeScanner() {
  const [activeTab, setActiveTab] = useState("overview");
  const [niftyInput, setNiftyInput] = useState("");
  const [niftyMove, setNiftyMove] = useState(0);
  const [summary, setSummary] = useState(null);
  const [topBuy, setTopBuy] = useState([]);
  const [topSell, setTopSell] = useState([]);
  const [soe, setSoe] = useState(null);
  const [dmpeList, setDmpeList] = useState([]);
  const [loading, setLoading] = useState(true);
  const [tableLoading, setTableLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [filters, setFilters] = useState({
    direction: "",
    sector: "",
    minDmpe: 0,
    oiType: "",
    structure: "",
    aboveVwap: null,
    category: "",
    sort: "dmpe_score",
    limit: 50,
  });

  const fetchBase = useCallback(async () => {
    setLoading(true);
    try {
      const [sumR, buyR, sellR, soeR, nmR] = await Promise.allSettled([
        apiGet("/api/dmpe/summary"),
        apiGet("/api/dmpe/top-buy?limit=10"),
        apiGet("/api/dmpe/top-sell?limit=10"),
        apiGet("/api/soe?limit=20"),
        apiGet("/api/dmpe/nifty-input"),
      ]);
      if (sumR.status === "fulfilled") setSummary(sumR.value);
      if (buyR.status === "fulfilled")
        setTopBuy(
          Array.isArray(buyR.value)
            ? buyR.value
            : (buyR.value?.results ?? buyR.value?.stocks ?? []),
        );
      if (sellR.status === "fulfilled")
        setTopSell(
          Array.isArray(sellR.value)
            ? sellR.value
            : (sellR.value?.results ?? sellR.value?.stocks ?? []),
        );
      if (soeR.status === "fulfilled") setSoe(soeR.value);
      if (nmR.status === "fulfilled") {
        const val =
          nmR.value?.nifty_expected_move ??
          (typeof nmR.value === "number" ? nmR.value : 0);
        setNiftyMove(val);
        setNiftyInput(String(val));
      }
    } finally {
      setLoading(false);
    }
  }, []);

  const fetchTable = useCallback(async () => {
    setTableLoading(true);
    try {
      const p = new URLSearchParams();
      if (filters.direction) p.set("direction", filters.direction);
      if (filters.sector) p.set("sector", filters.sector);
      if (filters.minDmpe > 0) p.set("min_dmpe", filters.minDmpe);
      if (filters.oiType) p.set("oi_type", filters.oiType);
      if (filters.structure) p.set("structure", filters.structure);
      if (filters.aboveVwap !== null) p.set("above_vwap", filters.aboveVwap);
      if (filters.category) p.set("category", filters.category);
      p.set("sort", filters.sort);
      p.set("limit", filters.limit);
      const data = await apiGet(`/api/dmpe?${p}`);
      setDmpeList(
        Array.isArray(data) ? data : (data?.results ?? data?.stocks ?? []),
      );
    } catch {
      setDmpeList([]);
    } finally {
      setTableLoading(false);
    }
  }, [filters]);

  useEffect(() => {
    fetchBase();
  }, [fetchBase]);
  useEffect(() => {
    if (activeTab === "scanner") fetchTable();
  }, [activeTab, fetchTable]);

  const handleSetNifty = async () => {
    const val = parseFloat(niftyInput);
    if (isNaN(val)) return;
    setSubmitting(true);
    try {
      await apiPost("/api/dmpe/nifty-input", { nifty_expected_move: val });
      setNiftyMove(val);
      await fetchBase();
      if (activeTab === "scanner") await fetchTable();
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-5">
      {/* ── 1. Header banner + NIFTY EM input ─────────────────────────────── */}
      <div className="bg-card border border-border rounded-2xl p-5 shadow-sm">
        <div className="flex flex-col sm:flex-row sm:items-center gap-4">
          <div className="flex items-center gap-3">
            <div className="h-9 w-9 rounded-xl bg-blue-600 dark:bg-blue-500 text-white flex items-center justify-center shadow-sm shrink-0">
              <svg
                className="w-5 h-5"
                fill="none"
                viewBox="0 0 24 24"
                stroke="currentColor"
                strokeWidth="2.5"
              >
                <polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2" />
              </svg>
            </div>
            <div>
              <h2 className="text-sm font-black uppercase tracking-wider text-foreground">
                DMPE Scanner
              </h2>
              <p className="text-[11px] font-bold text-muted-foreground uppercase tracking-widest mt-0.5">
                Directional Movement Potential Engine
              </p>
            </div>
          </div>

          <div className="sm:ml-auto flex items-center gap-2.5 flex-wrap">
            <span className="text-[10px] font-black uppercase tracking-widest text-muted-foreground shrink-0">
              Nifty Expected Move
            </span>
            <div className="flex items-center gap-2">
              <div className="relative">
                <input
                  type="number"
                  step="0.1"
                  value={niftyInput}
                  onChange={(e) => setNiftyInput(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && handleSetNifty()}
                  placeholder="0.0"
                  className="w-24 bg-secondary border border-border rounded-lg px-3 py-1.5 text-[12px] font-black font-mono text-foreground outline-none focus:ring-1 focus:ring-primary pr-6"
                />
                <span className="absolute right-2.5 top-1/2 -translate-y-1/2 text-[10px] text-muted-foreground font-bold pointer-events-none">
                  %
                </span>
              </div>
              <button
                onClick={handleSetNifty}
                disabled={submitting}
                className="bg-blue-600 hover:bg-blue-700 text-white text-[11px] font-black uppercase tracking-wider px-4 py-1.5 rounded-lg transition-colors cursor-pointer disabled:opacity-60 shadow-sm"
              >
                {submitting ? "Setting…" : "Set"}
              </button>
            </div>
            {niftyMove > 0 && (
              <span className="text-[11px] font-black font-mono text-blue-600 dark:text-blue-400 bg-blue-500/10 px-2.5 py-0.5 rounded-lg border border-blue-500/20">
                Active ±{niftyMove.toFixed(2)}%
              </span>
            )}
          </div>
        </div>
      </div>

      {/* ── 2. Summary cards ─────────────────────────────────────────────── */}
      {loading ? (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          {[...Array(4)].map((_, i) => (
            <div
              key={i}
              className="bg-card border border-border rounded-xl p-4 h-20 animate-pulse"
            />
          ))}
        </div>
      ) : (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          <SummaryCard
            label="Buy Setups"
            value={summary?.buy_count ?? "—"}
            sub={`avg ${summary?.avg_buy_score?.toFixed(1) ?? "—"} score`}
            color="emerald"
            icon={
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M5 15l7-7 7 7"
              />
            }
          />
          <SummaryCard
            label="Sell Setups"
            value={summary?.sell_count ?? "—"}
            sub={`avg ${summary?.avg_sell_score?.toFixed(1) ?? "—"} score`}
            color="rose"
            icon={
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M19 9l-7 7-7-7"
              />
            }
          />
          <SummaryCard
            label="Neutral"
            value={summary?.neutral_count ?? "—"}
            sub="no clear direction"
            color="slate"
            icon={
              <path strokeLinecap="round" strokeLinejoin="round" d="M5 12h14" />
            }
          />
          <SummaryCard
            label="Avg DMPE"
            value={summary?.avg_dmpe_score?.toFixed(1) ?? "—"}
            sub="across all stocks"
            color="blue"
            icon={
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 002 2h2a2 2 0 002-2z"
              />
            }
          />
        </div>
      )}

      {/* ── 3. Tab bar ───────────────────────────────────────────────────── */}
      <div className="flex items-center gap-1 bg-secondary/60 border border-border rounded-xl p-1 w-fit">
        {[
          { id: "overview", label: "Overview" },
          { id: "soe", label: "SOE List" },
          { id: "scanner", label: "Full Scanner" },
        ].map((t) => (
          <button
            key={t.id}
            onClick={() => setActiveTab(t.id)}
            className={cn(
              "px-4 py-1.5 rounded-lg text-[11px] font-black uppercase tracking-wider transition-all duration-200 cursor-pointer",
              activeTab === t.id
                ? "bg-card text-blue-600 dark:text-blue-400 shadow-xs"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            {t.label}
          </button>
        ))}
      </div>

      {/* ── 4. Tab content ───────────────────────────────────────────────── */}
      {activeTab === "overview" && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
          <TopList
            title="Top Buy"
            items={topBuy}
            direction="BUY"
            loading={loading}
          />
          <TopList
            title="Top Sell"
            items={topSell}
            direction="SELL"
            loading={loading}
          />
        </div>
      )}

      {activeTab === "soe" && <SoePanel soe={soe} loading={loading} />}

      {activeTab === "scanner" && (
        <ScannerTable
          filters={filters}
          setFilters={setFilters}
          data={dmpeList}
          loading={tableLoading}
          onRefresh={fetchTable}
        />
      )}
    </div>
  );
}

// ─── Summary Card ──────────────────────────────────────────────────────────────
function SummaryCard({ label, value, sub, color, icon }) {
  const colors = {
    emerald: {
      ring: "border-emerald-500/20",
      bg: "bg-emerald-500/10",
      text: "text-emerald-600 dark:text-emerald-400",
      val: "text-emerald-600 dark:text-emerald-400",
    },
    rose: {
      ring: "border-rose-500/20",
      bg: "bg-rose-500/10",
      text: "text-rose-600 dark:text-rose-400",
      val: "text-rose-600 dark:text-rose-400",
    },
    blue: {
      ring: "border-border",
      bg: "bg-blue-500/10",
      text: "text-blue-600 dark:text-blue-400",
      val: "text-foreground",
    },
    slate: {
      ring: "border-border",
      bg: "bg-secondary",
      text: "text-muted-foreground",
      val: "text-muted-foreground",
    },
  };
  const c = colors[color] || colors.slate;
  return (
    <div
      className={cn(
        "bg-card border rounded-xl p-4 shadow-3xs hover:shadow-2xs transition-all duration-300 flex items-center justify-between",
        c.ring,
      )}
    >
      <div className="space-y-0.5">
        <span className="text-[9px] font-black uppercase tracking-widest text-muted-foreground block">
          {label}
        </span>
        <span
          className={cn("text-2xl font-black tracking-tight font-mono", c.val)}
        >
          {value}
        </span>
        <span className="text-[9px] font-bold text-muted-foreground block">
          {sub}
        </span>
      </div>
      <div
        className={cn(
          "h-10 w-10 rounded-full flex items-center justify-center shrink-0",
          c.bg,
        )}
      >
        <svg
          className={cn("w-5 h-5", c.text)}
          fill="none"
          viewBox="0 0 24 24"
          stroke="currentColor"
          strokeWidth="2.5"
        >
          {icon}
        </svg>
      </div>
    </div>
  );
}

// ─── Top Buy / Sell Panel ──────────────────────────────────────────────────────
function TopList({ title, items, direction, loading }) {
  const isLong = direction === "BUY";
  const accent = isLong
    ? {
        dot: "bg-emerald-500",
        badge:
          "bg-emerald-500/10 text-emerald-600 border-emerald-500/20 dark:text-emerald-400",
        icon: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400",
      }
    : {
        dot: "bg-rose-500",
        badge:
          "bg-rose-500/10 text-rose-600 border-rose-500/20 dark:text-rose-400",
        icon: "bg-rose-500/10 text-rose-600 dark:text-rose-400",
      };

  return (
    <div className="bg-card border border-border rounded-2xl p-5 shadow-sm">
      <div className="flex items-center justify-between mb-4 pb-3 border-b border-border/40">
        <div className="flex items-center gap-2">
          <span className={cn("h-2 w-2 rounded-full shrink-0", accent.dot)} />
          <h3 className="text-[11px] font-black uppercase tracking-wider text-foreground">
            {title}
          </h3>
        </div>
        <span
          className={cn(
            "text-[10px] font-black px-2 py-0.5 rounded-lg border",
            accent.badge,
          )}
        >
          {items.length} stocks
        </span>
      </div>

      {loading ? (
        <Skeleton rows={5} />
      ) : items.length === 0 ? (
        <div className="flex items-center justify-center h-32 text-[10px] text-muted-foreground font-bold uppercase tracking-wider text-center leading-relaxed px-4">
          No candidates — set NIFTY
          <br />
          expected move to seed the engine
        </div>
      ) : (
        <div className="space-y-1">
          {items.map((s, i) => (
            <div
              key={s.symbol || i}
              className="flex items-center gap-3 py-2 px-3 rounded-xl hover:bg-secondary/30 transition-colors duration-150 group"
            >
              <span className="text-[10px] font-black font-mono text-muted-foreground/50 w-4 shrink-0 tabular-nums">
                {i + 1}
              </span>
              <StockLogo symbol={s.symbol} size="md" />
              <div className="flex-1 min-w-0">
                <span className="text-[11px] font-black text-foreground uppercase tracking-tight block truncate">
                  {s.symbol}
                </span>
                <span className="text-[9px] font-bold text-muted-foreground uppercase truncate block">
                  {s.sector}
                </span>
              </div>
              <StarButton symbol={s.symbol} size="sm" />
              <div className="flex flex-col items-end gap-0.5 shrink-0">
                <span
                  className={cn(
                    "text-[12px] font-black font-mono tabular-nums",
                    (s.dmpe_score ?? 0) >= 70
                      ? "text-emerald-600 dark:text-emerald-400"
                      : (s.dmpe_score ?? 0) >= 50
                        ? "text-amber-600 dark:text-amber-400"
                        : "text-rose-600 dark:text-rose-400",
                  )}
                >
                  {s.dmpe_score?.toFixed(1) ?? "—"}
                </span>
                <span
                  className={cn(
                    "text-[9px] font-bold font-mono tabular-nums",
                    (s.current_pct ?? 0) >= 0
                      ? "text-emerald-600 dark:text-emerald-400"
                      : "text-rose-600 dark:text-rose-400",
                  )}
                >
                  {(s.current_pct ?? 0) >= 0 ? "+" : ""}
                  {(s.current_pct ?? 0).toFixed(2)}%
                </span>
              </div>
              {s.structure && (
                <span className="text-[8px] font-black uppercase tracking-wider bg-secondary px-1.5 py-0.5 rounded border border-border text-muted-foreground shrink-0 hidden sm:block">
                  {s.structure.replace(/_/g, " ")}
                </span>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// ─── SOE Panel ────────────────────────────────────────────────────────────────
function SoePanel({ soe, loading }) {
  if (loading)
    return (
      <div className="bg-card border border-border rounded-2xl p-8 animate-pulse h-64" />
    );

  if (!soe)
    return (
      <div className="bg-card border border-border rounded-2xl p-12 flex items-center justify-center">
        <div className="text-center space-y-2">
          <div className="h-10 w-10 rounded-xl bg-secondary flex items-center justify-center mx-auto">
            <svg
              className="w-5 h-5 text-muted-foreground"
              fill="none"
              viewBox="0 0 24 24"
              stroke="currentColor"
              strokeWidth="2"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z"
              />
            </svg>
          </div>
          <p className="text-[11px] font-bold uppercase tracking-wider text-muted-foreground">
            SOE unavailable — MPI not yet computed
          </p>
        </div>
      </div>
    );

  const stocks = Array.isArray(soe) ? soe : (soe.results ?? soe.stocks ?? []);
  const regime = String(soe.regime ?? "—");
  const maxPos = soe.max_positions ?? "—";
  const sizeMul = soe.size_multiplier ?? 1;
  const stopMul = soe.stop_atr_multiplier ?? "—";
  const riskPct = soe.risk_pct ?? "—";
  const minDmpe = soe.min_dmpe_threshold ?? "—";
  const regCls =
    REGIME_CLS[regime?.toUpperCase()] ??
    "text-muted-foreground border-border bg-secondary";

  return (
    <div className="bg-card border border-border rounded-2xl p-5 shadow-sm space-y-5">
      {/* SOE header */}
      <div className="flex flex-col sm:flex-row sm:items-start gap-3 pb-4 border-b border-border/40">
        <div className="flex items-center gap-2.5">
          <div className="h-8 w-8 rounded-lg bg-indigo-600 dark:bg-indigo-500 text-white flex items-center justify-center shadow-sm shrink-0">
            <svg
              className="w-4 h-4"
              fill="none"
              viewBox="0 0 24 24"
              stroke="currentColor"
              strokeWidth="2.5"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M3 4h13M3 8h9m-9 4h6m4 0l4-4m0 0l4 4m-4-4v12"
              />
            </svg>
          </div>
          <div>
            <h3 className="text-[11px] font-black uppercase tracking-wider text-foreground">
              System Orchestration Engine
            </h3>
            <p className="text-[10px] font-bold text-muted-foreground uppercase tracking-widest">
              MPI-throttled trade candidates
            </p>
          </div>
        </div>
        <div className="sm:ml-auto flex items-center gap-2 flex-wrap">
          <span
            className={cn(
              "text-[11px] font-black px-3 py-1 rounded-full border uppercase tracking-wider",
              regCls,
            )}
          >
            {regime} Regime
          </span>
          {[
            { label: `Max ${maxPos} pos` },
            { label: `×${sizeMul} size` },
            { label: `Stop ×${stopMul} ATR` },
            { label: `${riskPct}% risk/trade` },
            { label: `Min DMPE ${minDmpe}` },
          ].map(({ label }) => (
            <span
              key={label}
              className="text-[10px] font-bold text-muted-foreground bg-secondary px-2 py-1 rounded-lg border border-border"
            >
              {label}
            </span>
          ))}
        </div>
      </div>

      {stocks.length === 0 ? (
        <div className="flex items-center justify-center py-10 text-[11px] font-bold uppercase tracking-wider text-muted-foreground">
          No stocks pass the current regime gate (min DMPE: {minDmpe})
        </div>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-border">
          <table className="w-full border-collapse text-left text-xs min-w-[680px]">
            <thead>
              <tr className="bg-secondary/60 text-muted-foreground uppercase text-[9px] font-black tracking-widest border-b border-border/40 select-none">
                <th className="py-3 px-4 w-8">#</th>
                <th className="py-3 px-3">Symbol</th>
                <th className="py-3 px-3">Direction</th>
                <th className="py-3 px-3 w-36">DMPE</th>
                <th className="py-3 px-3">Prob</th>
                <th className="py-3 px-3">Structure</th>
                <th className="py-3 px-3">OI Type</th>
                <th className="py-3 px-3 text-right">Change</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/20">
              {stocks.map((s, i) => {
                const pct = s.current_pct ?? 0;
                return (
                  <tr
                    key={s.symbol || i}
                    className="hover:bg-secondary/15 transition-colors duration-100"
                  >
                    <td className="py-2.5 px-4 text-[10px] font-bold text-muted-foreground/60 font-mono tabular-nums">
                      {i + 1}
                    </td>
                    <td className="py-2.5 px-3">
                      <div className="flex items-center gap-1.5">
                        <StockLogo symbol={s.symbol} size="sm" />
                        <div>
                          <div className="font-black text-[11px] uppercase text-foreground">
                            {s.symbol}
                          </div>
                          <div className="text-[9px] text-muted-foreground uppercase font-bold">
                            {s.sector}
                          </div>
                        </div>
                        <StarButton symbol={s.symbol} size="sm" />
                      </div>
                    </td>
                    <td className="py-2.5 px-3">
                      <DirBadge dir={s.direction} />
                    </td>
                    <td className="py-2.5 px-3">
                      <ScoreBar score={s.dmpe_score} />
                    </td>
                    <td className="py-2.5 px-3 font-mono text-[10px] font-bold text-muted-foreground tabular-nums">
                      {s.probability != null
                        ? `${s.probability.toFixed(0)}%`
                        : "—"}
                    </td>
                    <td className="py-2.5 px-3 text-[9px] font-bold text-muted-foreground uppercase">
                      {s.structure?.replace(/_/g, " ") || "—"}
                    </td>
                    <td
                      className={cn(
                        "py-2.5 px-3 text-[9px] font-bold uppercase",
                        OI_COLOR[s.oi_type] ?? "text-muted-foreground",
                      )}
                    >
                      {s.oi_type?.replace(/_/g, " ") || "—"}
                    </td>
                    <td className="py-2.5 px-4 text-right">
                      <span
                        className={cn(
                          "text-[11px] font-black font-mono tabular-nums",
                          pct >= 0
                            ? "text-emerald-600 dark:text-emerald-400"
                            : "text-rose-600 dark:text-rose-400",
                        )}
                      >
                        {pct >= 0 ? "+" : ""}
                        {pct.toFixed(2)}%
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

// ─── Full Scanner Table ────────────────────────────────────────────────────────
function ScannerTable({ filters, setFilters, data, loading, onRefresh }) {
  const set = (key, val) => setFilters((f) => ({ ...f, [key]: val }));

  return (
    <div className="bg-card border border-border rounded-2xl p-5 shadow-sm space-y-4">
      {/* Filter bar */}
      <div className="flex flex-wrap gap-2 items-center border-b border-border/40 pb-4">
        {[
          {
            key: "direction",
            label: "All Directions",
            opts: [
              ["BUY", "BUY"],
              ["SELL", "SELL"],
              ["NEUTRAL", "NEUTRAL"],
            ],
          },
          {
            key: "category",
            label: "All Categories",
            opts: [
              ["NIFTY", "NIFTY 50"],
              ["NON_NIFTY_LIQUID", "Liquid"],
              ["NON_NIFTY", "Others"],
            ],
          },
          {
            key: "oiType",
            label: "All OI Types",
            opts: [
              ["LONG_BUILDUP", "Long Buildup"],
              ["SHORT_COVERING", "Short Covering"],
              ["SHORT_BUILDUP", "Short Buildup"],
              ["LONG_UNWINDING", "Long Unwinding"],
              ["NEUTRAL", "Neutral"],
            ],
          },
          {
            key: "structure",
            label: "All Structures",
            opts: [
              ["ORB_BREAKOUT", "ORB Breakout"],
              ["BREAKOUT", "Breakout"],
              ["BOS_BULLISH", "BOS Bullish"],
              ["BOS_BEARISH", "BOS Bearish"],
              ["INSIDE_BAR", "Inside Bar"],
              ["CHOCH", "CHoCH"],
            ],
          },
        ].map(({ key, label, opts }) => (
          <select
            key={key}
            value={filters[key]}
            onChange={(e) => set(key, e.target.value)}
            className="bg-secondary text-[10px] font-black uppercase tracking-wider px-2.5 py-1.5 rounded-lg border border-border outline-none focus:ring-1 focus:ring-primary cursor-pointer"
          >
            <option value="">{label}</option>
            {opts.map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
        ))}

        {/* Min DMPE */}
        <div className="flex items-center gap-1.5">
          <span className="text-[10px] font-black text-muted-foreground uppercase tracking-wider shrink-0">
            Min DMPE
          </span>
          <input
            type="number"
            min="0"
            max="100"
            value={filters.minDmpe}
            onChange={(e) => set("minDmpe", Number(e.target.value))}
            className="w-14 bg-secondary border border-border rounded-lg px-2 py-1.5 text-[11px] font-black font-mono text-foreground outline-none focus:ring-1 focus:ring-primary"
          />
        </div>

        {/* Above VWAP toggle */}
        <button
          onClick={() =>
            set("aboveVwap", filters.aboveVwap === true ? null : true)
          }
          className={cn(
            "text-[10px] font-black uppercase tracking-wider px-2.5 py-1.5 rounded-lg border transition-colors cursor-pointer",
            filters.aboveVwap === true
              ? "bg-emerald-500/10 text-emerald-600 border-emerald-500/20 dark:text-emerald-400"
              : "bg-secondary text-muted-foreground border-border hover:text-foreground",
          )}
        >
          {filters.aboveVwap === true ? "Above VWAP ✓" : "VWAP Filter"}
        </button>

        {/* Sort */}
        <select
          value={filters.sort}
          onChange={(e) => set("sort", e.target.value)}
          className="bg-secondary text-[10px] font-black uppercase tracking-wider px-2.5 py-1.5 rounded-lg border border-border outline-none focus:ring-1 focus:ring-primary cursor-pointer ml-auto"
        >
          {[
            ["dmpe_score", "Sort: DMPE Score"],
            ["probability", "Sort: Probability"],
            ["remaining_potential_pct", "Sort: Remaining Pot."],
            ["rank", "Sort: Rank"],
          ].map(([v, l]) => (
            <option key={v} value={v}>
              {l}
            </option>
          ))}
        </select>

        <button
          onClick={onRefresh}
          className="p-1.5 rounded-lg border border-border hover:bg-secondary transition-colors cursor-pointer text-muted-foreground hover:text-foreground"
          title="Refresh"
        >
          <svg
            className="w-3.5 h-3.5"
            fill="none"
            viewBox="0 0 24 24"
            stroke="currentColor"
            strokeWidth="2.5"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              d="M4 4v5h.582m15.356 2A8.001 8.001 0 1121.21 8H18"
            />
          </svg>
        </button>
      </div>

      {/* Table */}
      {loading ? (
        <Skeleton rows={10} />
      ) : data.length === 0 ? (
        <div className="flex flex-col items-center justify-center py-14 gap-3">
          <div className="h-10 w-10 rounded-xl bg-secondary flex items-center justify-center">
            <svg
              className="w-5 h-5 text-muted-foreground"
              fill="none"
              viewBox="0 0 24 24"
              stroke="currentColor"
              strokeWidth="2"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z"
              />
            </svg>
          </div>
          <span className="text-[11px] font-bold uppercase tracking-wider text-muted-foreground">
            No stocks match — adjust filters and refresh
          </span>
        </div>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-border">
          <table className="w-full border-collapse text-left text-xs min-w-[900px]">
            <thead>
              <tr className="bg-secondary/60 text-muted-foreground uppercase text-[9px] font-black tracking-widest border-b border-border/40 select-none">
                <th className="py-3 px-4 w-8">#</th>
                <th className="py-3 px-3">Symbol</th>
                <th className="py-3 px-3 w-20">Dir</th>
                <th className="py-3 px-3 w-36">DMPE Score</th>
                <th className="py-3 px-3 w-14">Prob</th>
                <th className="py-3 px-3 w-12">RS</th>
                <th className="py-3 px-3 w-12">Vol</th>
                <th className="py-3 px-3">Structure</th>
                <th className="py-3 px-3">OI Type</th>
                <th className="py-3 px-3 w-12 text-center">VWAP</th>
                <th className="py-3 px-4 text-right">Chg%</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/20">
              {data.map((s, i) => {
                const pct = s.current_pct ?? 0;
                return (
                  <tr
                    key={s.symbol || i}
                    className="hover:bg-secondary/15 transition-colors duration-100 cursor-default"
                  >
                    <td className="py-2.5 px-4 text-[10px] font-bold text-muted-foreground/50 font-mono tabular-nums">
                      {s.rank || i + 1}
                    </td>
                    <td className="py-2.5 px-3">
                      <div className="flex items-center gap-1.5">
                        <StockLogo symbol={s.symbol} size="sm" />
                        <div>
                          <div className="font-black text-[11px] uppercase text-foreground tracking-tight">
                            {s.symbol}
                          </div>
                          <div className="text-[9px] text-muted-foreground uppercase font-bold truncate max-w-[110px]">
                            {s.sector}
                          </div>
                        </div>
                        <StarButton symbol={s.symbol} size="sm" />
                      </div>
                    </td>
                    <td className="py-2.5 px-3">
                      <DirBadge dir={s.direction} />
                    </td>
                    <td className="py-2.5 px-3">
                      <ScoreBar score={s.dmpe_score} />
                    </td>
                    <td className="py-2.5 px-3 font-mono text-[10px] font-bold text-muted-foreground tabular-nums">
                      {s.probability != null
                        ? `${s.probability.toFixed(0)}%`
                        : "—"}
                    </td>
                    <td className="py-2.5 px-3 font-mono text-[10px] font-bold text-muted-foreground tabular-nums">
                      {s.rs_score?.toFixed(0) ?? "—"}
                    </td>
                    <td className="py-2.5 px-3 font-mono text-[10px] font-bold text-muted-foreground tabular-nums">
                      {s.volume_ratio != null
                        ? `${s.volume_ratio.toFixed(1)}×`
                        : "—"}
                    </td>
                    <td className="py-2.5 px-3 text-[9px] font-bold text-muted-foreground uppercase">
                      {s.structure?.replace(/_/g, " ") || "—"}
                    </td>
                    <td
                      className={cn(
                        "py-2.5 px-3 text-[9px] font-bold uppercase",
                        OI_COLOR[s.oi_type] ?? "text-muted-foreground",
                      )}
                    >
                      {s.oi_type?.replace(/_/g, " ") || "—"}
                    </td>
                    <td className="py-2.5 px-3 text-center">
                      {s.above_vwap != null ? (
                        <span
                          className={cn(
                            "text-[10px] font-black",
                            s.above_vwap ? "text-emerald-500" : "text-rose-500",
                          )}
                        >
                          {s.above_vwap ? "▲" : "▼"}
                        </span>
                      ) : (
                        <span className="text-muted-foreground text-[9px]">
                          —
                        </span>
                      )}
                    </td>
                    <td className="py-2.5 px-4 text-right">
                      <span
                        className={cn(
                          "text-[11px] font-black font-mono tabular-nums",
                          pct >= 0
                            ? "text-emerald-600 dark:text-emerald-400"
                            : "text-rose-600 dark:text-rose-400",
                        )}
                      >
                        {pct >= 0 ? "+" : ""}
                        {pct.toFixed(2)}%
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {/* Footer: count + limit picker */}
      <div className="flex items-center justify-between pt-1 text-[10px] font-bold text-muted-foreground uppercase tracking-wider">
        <span>{data.length} stocks shown</span>
        <div className="flex items-center gap-1.5">
          <span className="mr-1">Limit:</span>
          {[25, 50, 100, 200].map((n) => (
            <button
              key={n}
              onClick={() => set("limit", n)}
              className={cn(
                "px-2 py-0.5 rounded border text-[9px] font-black transition-colors cursor-pointer",
                filters.limit === n
                  ? "bg-primary text-primary-foreground border-primary"
                  : "bg-secondary border-border hover:text-foreground",
              )}
            >
              {n}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
