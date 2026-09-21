"use client";

import React, { useState, useEffect, useCallback, useMemo } from "react";
import {
  ResponsiveContainer, ComposedChart, Line, Bar, Cell, XAxis, YAxis,
  Tooltip, CartesianGrid, ReferenceLine,
} from "recharts";
import { Sidebar } from "@/components/ui/Sidebar";
import { Header } from "@/components/sectorscope/Header";
import { apiGet } from "@/lib/api";
import { formatOi, formatOiSigned, cn } from "@/lib/utils";
import { StockLogo } from "@/components/ui/StockLogo";
import { useISTClock } from "@/hooks/useISTClock";
import { useFullStateWebSocket } from "@/hooks/useFullStateWebSocket";
import { ErrorBanner } from "@/components/ui/ErrorBanner";
import {
  TableContainer, Table, TableHeader, TableBody, TableRow, TableCell,
} from "@/components/ui/Table";

// Stock OI is an aggregate positioning-over-time view for ONE F&O stock:
// option Call/Put OI vs yesterday's close, confirmed by the FUTURES buildup
// regime. Stock options are captured as ATM±5 aggregates (no per-strike), so
// this page never claims strike-level support/resistance "walls".
const CALL_STROKE = "#e11d48"; // rose-600 — call-side OI (resistance-leaning)
const PUT_STROKE = "#059669";  // emerald-600 — put-side OI (support-leaning)
const DIM = "#94a3b8";

const CALL_TEXT = "text-rose-700 dark:text-rose-400";
const PUT_TEXT = "text-emerald-700 dark:text-emerald-400";

const BUILDUP = {
  LONG_BUILDUP: { label: "Long buildup", tone: "bull", arrow: "▲", hex: PUT_STROKE },
  SHORT_COVERING: { label: "Short covering", tone: "bull", arrow: "▲", hex: "#0ea5e9" },
  SHORT_BUILDUP: { label: "Short buildup", tone: "bear", arrow: "▼", hex: CALL_STROKE },
  LONG_UNWINDING: { label: "Long unwinding", tone: "bear", arrow: "▼", hex: "#f59e0b" },
  NEUTRAL: { label: "Neutral", tone: "flat", arrow: "=", hex: DIM },
};
const BULL_BUILDUPS = new Set(["LONG_BUILDUP", "SHORT_COVERING"]);
const BEAR_BUILDUPS = new Set(["SHORT_BUILDUP", "LONG_UNWINDING"]);

const PCT = (v) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(1)}%`);
const toneColor = (t) => (t === "bull" ? "text-emerald-600 dark:text-emerald-400"
  : t === "bear" ? "text-rose-600 dark:text-rose-400" : "text-muted-foreground");

// Bias verdict: option OI change (vs prev close) + price direction, reconciled
// with the futures buildup regime. Never forces Bull/Bear on ambiguous signals.
function biasVerdict(callChgPct, putChgPct, priceUp, buildup) {
  const putUp = (putChgPct ?? 0) > 0;
  const callUp = (callChgPct ?? 0) > 0;
  const b = BUILDUP[buildup] || BUILDUP.NEUTRAL;
  let base;
  if (priceUp == null) {
    base = { tone: "flat", label: "Positioning only", note: "Futures price unavailable — options change shown without price confirmation" };
  } else if (putUp && priceUp) {
    base = { tone: "bull", label: "Bullish", note: "Put OI rising with price — support building" };
  } else if (callUp && !priceUp) {
    base = { tone: "bear", label: "Bearish", note: "Call OI rising with price weakness — resistance building" };
  } else if (putUp && !priceUp) {
    base = { tone: "mixed", label: "Mixed", note: "Put OI rising into a falling price — support building or trapped writers; unconfirmed" };
  } else if (callUp && priceUp) {
    base = { tone: "mixed", label: "Mixed", note: "Call OI rising into a rising price — unconfirmed" };
  } else {
    base = { tone: "flat", label: "Neutral", note: "No fresh option positioning vs previous close" };
  }
  // Futures buildup is the tie-breaker for the printed color when Mixed.
  const futBull = BULL_BUILDUPS.has(buildup), futBear = BEAR_BUILDUPS.has(buildup);
  let tone = base.tone;
  if (base.tone === "mixed") tone = futBull ? "bull" : futBear ? "bear" : "flat";
  return { ...base, tone, futures: b, mixed: base.tone === "mixed" };
}

function BuildupBadge({ buildup, priceChgPct, oiChange, compact }) {
  const b = BUILDUP[buildup] || BUILDUP.NEUTRAL;
  return (
    <span className={cn("inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs font-bold border",
      b.tone === "bull" ? "border-emerald-500/30 bg-emerald-500/[0.08]"
        : b.tone === "bear" ? "border-rose-500/30 bg-rose-500/[0.08]"
          : "border-border bg-secondary/60")}
      style={{ color: b.hex }}>
      <span aria-hidden="true">{b.arrow}</span>{b.label}
      {!compact && (
        <span className="text-muted-foreground font-mono font-medium ml-1">
          {priceChgPct != null ? `price ${PCT(priceChgPct)}` : ""}{oiChange != null ? ` · OI ${formatOiSigned(oiChange)}` : ""}
        </span>
      )}
    </span>
  );
}

function EmptyState({ symbols, onPick }) {
  return (
    <div className="rounded-2xl border border-dashed border-border bg-card/40 px-6 py-16 text-center">
      <h2 className="text-base font-bold text-foreground">Pick an F&amp;O stock to read its OI</h2>
      <p className="mx-auto mt-2 max-w-[54ch] text-sm text-muted-foreground">
        Aggregate Call/Put open interest through the day vs yesterday&rsquo;s close, confirmed
        by the stock&rsquo;s futures buildup regime.
      </p>
      {symbols.length > 0 && (
        <div className="mt-6 flex flex-wrap justify-center gap-2">
          {symbols.slice(0, 8).map((s) => (
            <button key={s} onClick={() => onPick(s)}
              className="flex items-center gap-1.5 rounded-full border border-border bg-secondary px-3 py-1.5 font-mono text-xs font-bold text-foreground transition-colors hover:border-primary/30 hover:bg-primary/10 hover:text-primary focus:outline-none focus:ring-2 focus:ring-primary">
              <StockLogo symbol={s} size="xs" />{s}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function NoDataState({ symbol }) {
  return (
    <div className="rounded-2xl border border-dashed border-border bg-card/40 px-6 py-16 text-center">
      <h2 className="text-base font-bold text-foreground">No OI recorded for {symbol}</h2>
      <p className="mx-auto mt-2 max-w-[52ch] text-sm text-muted-foreground">
        Snapshots are captured through live market hours. If the session hasn&rsquo;t started,
        or this stock isn&rsquo;t in the F&amp;O universe, there is nothing to show yet.
      </p>
    </div>
  );
}

export function StockOiDashboard() {
  const [isCollapsed, setIsCollapsed] = useState(false);
  const currentTime = useISTClock();
  const [symbols, setSymbols] = useState([]);
  const [query, setQuery] = useState("");
  const [symbol, setSymbol] = useState("");
  const [timed, setTimed] = useState(null);
  const [minute, setMinute] = useState(null);
  const [futures, setFutures] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  // Symbol universe for the datalist (live WS push, REST fallback).
  const live = useFullStateWebSocket();
  const liveSymbols = useMemo(() => {
    if (!live.connected || !Array.isArray(live.oi)) return null;
    const syms = live.oi.map((r) => r?.symbol).filter(Boolean);
    return syms.length ? [...new Set(syms)].sort() : null;
  }, [live.connected, live.oi]);

  useEffect(() => {
    apiGet("/api/oi/buildup")
      .then((res) => {
        const arr = Array.isArray(res) ? res : res?.stocks || [];
        const syms = arr.map((r) => r?.symbol).filter(Boolean);
        if (syms.length) setSymbols([...new Set(syms)].sort());
      })
      .catch(() => {});
  }, []);
  const effectiveSymbols = liveSymbols || symbols;

  const load = useCallback(async (sym) => {
    const s = (sym || "").trim().toUpperCase();
    if (!s) return;
    setLoading(true); setError(""); setSymbol(s); setQuery(s);
    try {
      const [t, m, f] = await Promise.all([
        apiGet(`/api/oi/stock/${encodeURIComponent(s)}`),
        apiGet(`/api/oi/stock/${encodeURIComponent(s)}/minute`).catch(() => null),
        apiGet(`/api/oi/stock/${encodeURIComponent(s)}/futures-history`).catch(() => null),
      ]);
      setTimed(t); setMinute(m); setFutures(f);
    } catch {
      setTimed(null); setMinute(null); setFutures(null);
      setError(`Couldn't load OI for ${s}. Check the symbol and try again.`);
    } finally {
      setLoading(false);
    }
  }, []);

  const prevDay = minute?.prev_day || timed?.prev_day || null;
  const hasData = Boolean(timed?.has_data);

  // Minute Call/Put OI series (the option-OI story).
  const optSnaps = useMemo(
    () => (minute?.snapshots?.length ? minute.snapshots : (timed?.snapshots || []).filter((s) => s.has_data)),
    [minute, timed]
  );
  const futSeries = useMemo(() => futures?.futures || [], [futures]);
  const latestBuildup = futures?.latest_buildup || "NEUTRAL";
  const latestFut = futSeries[futSeries.length - 1] || null;

  // Merge option OI + futures LTP onto one time axis for the hero chart.
  const curve = useMemo(() => {
    const futMap = new Map(futSeries.map((f) => [f.time, f]));
    const optMap = new Map();
    for (const s of optSnaps) optMap.set(s.time, s);
    const times = [...new Set([...optSnaps.map((s) => s.time), ...futSeries.map((f) => f.time)])].sort();
    return times.map((t) => {
      const o = optMap.get(t), f = futMap.get(t);
      return {
        t,
        call: o ? (o.call_oi ?? null) : null,
        put: o ? (o.put_oi ?? null) : null,
        ltp: f ? (f.ltp ?? null) : null,
      };
    });
  }, [optSnaps, futSeries]);

  // PCR over the session.
  const pcrSeries = useMemo(
    () => optSnaps.filter((s) => s.call_oi > 0).map((s) => ({ t: s.time, pcr: s.put_oi / s.call_oi })),
    [optSnaps]
  );
  const pcr = pcrSeries.length ? pcrSeries[pcrSeries.length - 1].pcr : null;
  const pcrPrev = prevDay?.call_oi ? (prevDay.put_oi / prevDay.call_oi) : null;

  // Latest option OI + change vs previous close.
  const lastOpt = optSnaps[optSnaps.length - 1] || null;
  const callChg = lastOpt && prevDay?.call_oi != null ? lastOpt.call_oi - prevDay.call_oi : null;
  const putChg = lastOpt && prevDay?.put_oi != null ? lastOpt.put_oi - prevDay.put_oi : null;
  const callChgPct = callChg != null && prevDay?.call_oi ? (callChg / prevDay.call_oi) * 100 : null;
  const putChgPct = putChg != null && prevDay?.put_oi ? (putChg / prevDay.put_oi) * 100 : null;

  const priceUp = latestFut?.price_change_pct != null ? latestFut.price_change_pct > 0 : null;
  const verdict = useMemo(
    () => biasVerdict(callChgPct, putChgPct, priceUp, latestBuildup),
    [callChgPct, putChgPct, priceUp, latestBuildup]
  );

  // Liquidity: only aggregate contract totals exist (no volume/lot-size). Coarse
  // tier from total OI; thresholds are provisional until calibrated on live data.
  const totalOi = (lastOpt?.call_oi || 0) + (lastOpt?.put_oi || 0);
  const liquidity = totalOi <= 0 ? { label: "No OI", tone: "flat" }
    : totalOi < 100000 ? { label: "Thin", tone: "bear" }
      : totalOi < 1000000 ? { label: "Moderate", tone: "flat" }
        : { label: "Deep", tone: "bull" };

  // Event markers (breakout / CZ) from the timed snapshots.
  const events = useMemo(
    () => (timed?.snapshots || []).filter((s) => s.key === "breakout" || s.key === "cz_breakout" || s.label?.toLowerCase?.().includes("breakout")),
    [timed]
  );

  const chgAnchor = [
    { label: "Put OI", chg: putChg, pct: putChgPct, hex: PUT_STROKE },
    { label: "Call OI", chg: callChg, pct: callChgPct, hex: CALL_STROKE },
  ];
  const chgMax = Math.max(1, ...chgAnchor.map((c) => Math.abs(c.chg ?? 0)));

  const axis = { fontSize: 10, fill: "var(--muted-foreground)" };
  const onSubmit = (e) => { e.preventDefault(); load(query); };

  return (
    <div className="flex h-screen w-full overflow-hidden bg-background text-foreground">
      <Sidebar currentPage="stock-oi" activeSidebarTab="OI Analytics" setActiveSidebarTab={() => {}}
        isCollapsed={isCollapsed} setIsCollapsed={setIsCollapsed} />
      <main className="flex min-w-0 flex-1 flex-col overflow-y-auto pb-16 md:pb-0">
        <Header currentTime={currentTime} isCollapsed={isCollapsed} setIsCollapsed={setIsCollapsed}
          title="Stock OI" subtitle="Aggregate Call/Put OI vs previous close, confirmed by futures buildup"
          showTimeframe={false} indicatorText="OI" showNotifications={true}
          onRefresh={symbol ? () => load(symbol) : null} isRefreshing={loading} />

        <div className="space-y-5 p-4 sm:p-5">
          {/* Picker + data-trust strip */}
          <form onSubmit={onSubmit} className="flex flex-wrap items-end gap-3 rounded-xl border border-border bg-card p-3 shadow-sm">
            <label className="flex flex-col gap-1">
              <span className="text-[10px] font-extrabold uppercase tracking-[0.08em] text-muted-foreground">Stock</span>
              <input list="stock-symbols" value={query} onChange={(e) => setQuery(e.target.value.toUpperCase())}
                placeholder="RELIANCE" autoComplete="off" aria-label="F&O stock symbol"
                className="h-9 w-40 rounded-lg border border-border bg-secondary px-3 font-mono text-xs font-bold uppercase text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-primary" />
              <datalist id="stock-symbols">{effectiveSymbols.map((s) => <option key={s} value={s} />)}</datalist>
            </label>
            <button type="submit" disabled={loading || !query.trim()}
              className="h-9 rounded-full bg-primary px-5 text-xs font-extrabold uppercase tracking-wide text-primary-foreground transition-opacity hover:opacity-90 focus:outline-none focus:ring-2 focus:ring-primary disabled:opacity-50">
              {loading ? "Loading…" : "Analyse"}
            </button>
            {symbol && (
              <div className="ml-auto flex flex-wrap items-center gap-2 self-center font-mono text-[11px]">
                {timed?.trade_date && <span className="rounded-lg bg-secondary px-2 py-1 text-muted-foreground">Session {timed.trade_date}</span>}
                <span className={cn("rounded-lg px-2 py-1", liquidity.tone === "bear" ? "bg-rose-500/10 text-rose-600 dark:text-rose-400" : liquidity.tone === "bull" ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400" : "bg-secondary text-muted-foreground")}>
                  Liquidity: {liquidity.label}{totalOi > 0 ? ` (${formatOi(totalOi)})` : ""}
                </span>
                <span className="rounded-lg bg-secondary px-2 py-1 text-muted-foreground">Delayed ~15m</span>
              </div>
            )}
          </form>

          {error && <ErrorBanner message={error} />}
          {!symbol && !loading && <EmptyState symbols={effectiveSymbols} onPick={load} />}
          {symbol && !loading && !error && !hasData && <NoDataState symbol={symbol} />}

          {symbol && hasData && (
            <>
              {/* Bias verdict + futures buildup */}
              <div className="rounded-2xl border border-border bg-card p-4 shadow-sm">
                <div className="flex flex-wrap items-start justify-between gap-4">
                  <div className="min-w-0">
                    <div className="text-[10px] font-extrabold uppercase tracking-[0.08em] text-muted-foreground">Bias · options + futures</div>
                    <div className={cn("mt-1 flex items-center gap-2 text-2xl font-bold tracking-tight", toneColor(verdict.tone))}>
                      <span aria-hidden="true">{verdict.tone === "bull" ? "▲" : verdict.tone === "bear" ? "▼" : "="}</span>
                      {verdict.label}{verdict.mixed && <span className="text-sm font-semibold text-muted-foreground">(lean {verdict.tone === "bull" ? "bullish" : verdict.tone === "bear" ? "bearish" : "flat"})</span>}
                    </div>
                    <p className="mt-1 max-w-[64ch] text-xs text-muted-foreground">{verdict.note}. Futures: {verdict.futures.label}.</p>
                  </div>
                  <dl className="flex flex-wrap gap-x-6 gap-y-2 font-mono text-sm">
                    <div>
                      <dt className="text-[10px] font-extrabold uppercase tracking-[0.08em] text-muted-foreground">Put OI</dt>
                      <dd className={cn("font-bold", PUT_TEXT)}>{lastOpt ? formatOi(lastOpt.put_oi) : "—"}</dd>
                      <dd className="text-xs text-muted-foreground">{PCT(putChgPct)} vs close</dd>
                    </div>
                    <div>
                      <dt className="text-[10px] font-extrabold uppercase tracking-[0.08em] text-muted-foreground">Call OI</dt>
                      <dd className={cn("font-bold", CALL_TEXT)}>{lastOpt ? formatOi(lastOpt.call_oi) : "—"}</dd>
                      <dd className="text-xs text-muted-foreground">{PCT(callChgPct)} vs close</dd>
                    </div>
                    <div>
                      <dt className="text-[10px] font-extrabold uppercase tracking-[0.08em] text-muted-foreground">PCR</dt>
                      <dd className="font-bold text-foreground">{pcr != null ? pcr.toFixed(2) : "—"}</dd>
                      <dd className="text-xs text-muted-foreground">{pcrPrev != null ? `${pcr > pcrPrev ? "▲" : "▼"} from ${pcrPrev.toFixed(2)}` : ""}</dd>
                    </div>
                  </dl>
                </div>
                <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-border/60 pt-3">
                  <span className="text-[10px] font-extrabold uppercase tracking-[0.08em] text-muted-foreground">Futures regime (latest 5m)</span>
                  <BuildupBadge buildup={latestBuildup} priceChgPct={latestFut?.price_change_pct} oiChange={latestFut?.oi_change} />
                </div>
              </div>

              {/* HERO: Call/Put OI over the day + prev-close baselines + futures price */}
              <div className="rounded-2xl border border-border bg-card p-4 shadow-sm">
                <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="text-[10px] font-extrabold uppercase tracking-[0.08em] text-muted-foreground">OI through the day · vs previous close</div>
                    <div className="text-[11px] text-muted-foreground">Put OI (support) &amp; Call OI (resistance), aggregate ATM±5. Futures price stepped (5m).</div>
                  </div>
                  <div className="flex items-center gap-4 text-[10px] font-bold">
                    <span className={cn("flex items-center gap-1.5", PUT_TEXT)}><span className="h-0.5 w-4 rounded-full" style={{ background: PUT_STROKE }} />Put OI</span>
                    <span className={cn("flex items-center gap-1.5", CALL_TEXT)}><span className="h-0.5 w-4 rounded-full" style={{ background: CALL_STROKE }} />Call OI</span>
                    <span className="flex items-center gap-1.5 text-muted-foreground"><span className="h-0 w-4 border-t border-dashed border-current" />Prev close</span>
                    <span className="flex items-center gap-1.5 text-muted-foreground"><span className="h-0.5 w-4 rounded-full" style={{ background: DIM }} />Fut price</span>
                  </div>
                </div>
                <ResponsiveContainer width="100%" height={280}>
                  <ComposedChart data={curve} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
                    <XAxis dataKey="t" tick={axis} tickLine={false} axisLine={{ stroke: "var(--border)" }} minTickGap={24} />
                    <YAxis yAxisId="oi" tick={axis} tickLine={false} axisLine={false} width={52} tickFormatter={formatOi} />
                    <YAxis yAxisId="px" orientation="right" tick={axis} tickLine={false} axisLine={false} width={52} domain={["auto", "auto"]} />
                    <Tooltip contentStyle={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 10, fontSize: 11 }}
                      formatter={(v, n) => [n === "ltp" ? v : formatOi(v), n === "call" ? "Call OI" : n === "put" ? "Put OI" : "Fut price"]} />
                    {prevDay?.call_oi ? <ReferenceLine yAxisId="oi" y={prevDay.call_oi} stroke={CALL_STROKE} strokeDasharray="4 4" strokeOpacity={0.5} /> : null}
                    {prevDay?.put_oi ? <ReferenceLine yAxisId="oi" y={prevDay.put_oi} stroke={PUT_STROKE} strokeDasharray="4 4" strokeOpacity={0.5} /> : null}
                    {events.map((e) => <ReferenceLine key={e.key || e.time} yAxisId="oi" x={e.time} stroke="var(--primary)" strokeDasharray="2 3" label={{ value: e.label || "event", fontSize: 9, fill: "var(--primary)", position: "insideTop" }} />)}
                    <Line yAxisId="px" type="stepAfter" dataKey="ltp" stroke={DIM} strokeWidth={1.5} dot={false} connectNulls isAnimationActive={false} name="ltp" />
                    <Line yAxisId="oi" type="monotone" dataKey="put" stroke={PUT_STROKE} strokeWidth={2} dot={false} connectNulls isAnimationActive={false} name="put" />
                    <Line yAxisId="oi" type="monotone" dataKey="call" stroke={CALL_STROKE} strokeWidth={2} dot={false} connectNulls isAnimationActive={false} name="call" />
                  </ComposedChart>
                </ResponsiveContainer>
                {/* Futures buildup-over-time strip */}
                {futSeries.length > 1 && (
                  <div className="mt-3">
                    <div className="mb-1 text-[10px] font-extrabold uppercase tracking-[0.08em] text-muted-foreground">Futures buildup through the day</div>
                    <div className="flex h-4 w-full overflow-hidden rounded-md">
                      {futSeries.map((f) => {
                        const b = BUILDUP[f.buildup] || BUILDUP.NEUTRAL;
                        return <div key={f.bucket} className="flex-1" style={{ background: b.hex, opacity: 0.85 }} title={`${f.time} · ${b.label} · price ${PCT(f.price_change_pct)}`} />;
                      })}
                    </div>
                    <div className="mt-1 flex justify-between font-mono text-[9px] text-muted-foreground">
                      <span>{futSeries[0].time}</span><span>{futSeries[futSeries.length - 1].time}</span>
                    </div>
                  </div>
                )}
              </div>

              {/* Change vs prev close + PCR trend */}
              <div className="grid gap-4 lg:grid-cols-2">
                <div className="rounded-2xl border border-border bg-card p-4 shadow-sm">
                  <div className="text-[10px] font-extrabold uppercase tracking-[0.08em] text-muted-foreground">OI change vs previous close</div>
                  <div className="mt-3 space-y-3">
                    {chgAnchor.map((c) => (
                      <div key={c.label}>
                        <div className="flex items-center justify-between text-xs">
                          <span className="font-bold" style={{ color: c.hex }}>{c.label}</span>
                          <span className="font-mono font-bold" style={{ color: c.hex }}>
                            <span aria-hidden="true">{(c.chg ?? 0) >= 0 ? "▲" : "▼"}</span> {formatOiSigned(c.chg)} <span className="text-muted-foreground font-medium">({PCT(c.pct)})</span>
                          </span>
                        </div>
                        <div className="mt-1 h-2 w-full rounded-full bg-secondary">
                          <div className="h-2 rounded-full" style={{ width: `${Math.min(100, (Math.abs(c.chg ?? 0) / chgMax) * 100)}%`, background: c.hex, opacity: (c.chg ?? 0) >= 0 ? 1 : 0.5 }} />
                        </div>
                      </div>
                    ))}
                  </div>
                  <p className="mt-3 text-[10px] text-muted-foreground">Aggregate ATM±5 OI, not strike-level walls. Rising put-side OI leans support; rising call-side OI leans resistance — confirm with price/futures above.</p>
                </div>

                <div className="rounded-2xl border border-border bg-card p-4 shadow-sm">
                  <div className="text-[10px] font-extrabold uppercase tracking-[0.08em] text-muted-foreground">PCR (Put/Call OI) trend</div>
                  {liquidity.label === "Thin" ? (
                    <div className="flex h-[200px] items-center justify-center text-xs text-muted-foreground">PCR suppressed — thin OI base is unreliable.</div>
                  ) : pcrSeries.length ? (
                    <ResponsiveContainer width="100%" height={200}>
                      <ComposedChart data={pcrSeries} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                        <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
                        <XAxis dataKey="t" tick={axis} tickLine={false} axisLine={{ stroke: "var(--border)" }} minTickGap={24} />
                        <YAxis tick={axis} tickLine={false} axisLine={false} width={36} domain={["auto", "auto"]} />
                        <Tooltip formatter={(v) => v.toFixed(2)} contentStyle={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 10, fontSize: 11 }} />
                        {pcrPrev != null && <ReferenceLine y={pcrPrev} stroke="var(--border)" strokeDasharray="4 4" label={{ value: "prev close", fontSize: 9, fill: "var(--muted-foreground)", position: "insideTopRight" }} />}
                        <ReferenceLine y={1} stroke="var(--border)" />
                        <Line type="monotone" dataKey="pcr" stroke="#6366f1" strokeWidth={2} dot={false} isAnimationActive={false} />
                      </ComposedChart>
                    </ResponsiveContainer>
                  ) : <div className="flex h-[200px] items-center justify-center text-xs text-muted-foreground">No intraday PCR yet.</div>}
                </div>
              </div>

              {/* Timed snapshots */}
              <div className="space-y-2">
                <h3 className="text-[10px] font-extrabold uppercase tracking-[0.08em] text-muted-foreground">Timed snapshots · change vs previous close</h3>
                <TableContainer>
                  <Table>
                    <TableHeader>
                      <tr>
                        <TableCell isHeader className="w-32">Time</TableCell>
                        <TableCell isHeader align="right">Call OI</TableCell>
                        <TableCell isHeader align="right">Call chg</TableCell>
                        <TableCell isHeader align="right">Put OI</TableCell>
                        <TableCell isHeader align="right">Put chg</TableCell>
                      </tr>
                    </TableHeader>
                    <TableBody>
                      {(timed?.snapshots || []).filter((s) => s.has_data).length === 0 ? (
                        <TableRow><TableCell colSpan={5} align="center" className="py-8 text-muted-foreground">No fixed snapshot captured yet.</TableCell></TableRow>
                      ) : (timed.snapshots.filter((s) => s.has_data).map((s) => {
                        const isEvent = s.key === "breakout" || s.key === "cz_breakout";
                        return (
                          <TableRow key={s.key} isHighlighted={isEvent}>
                            <TableCell className="font-mono font-bold tabular-nums">
                              <span className="text-foreground">{s.time ?? "—"}</span>
                              {isEvent && <span className="ml-2 rounded-full bg-primary/10 px-2 py-0.5 text-[9px] font-extrabold uppercase tracking-wide text-primary">{s.label}</span>}
                            </TableCell>
                            <TableCell align="right" className={cn("font-mono tabular-nums", CALL_TEXT)}>{formatOi(s.call_oi)}</TableCell>
                            <TableCell align="right"><span className={cn("font-mono font-bold tabular-nums", CALL_TEXT)}><span aria-hidden="true">{(s.call_chg?.abs ?? 0) >= 0 ? "▲" : "▼"}</span> {formatOiSigned(s.call_chg?.abs)} <span className="text-muted-foreground font-medium">({PCT(s.call_chg?.pct)})</span></span></TableCell>
                            <TableCell align="right" className={cn("font-mono tabular-nums", PUT_TEXT)}>{formatOi(s.put_oi)}</TableCell>
                            <TableCell align="right"><span className={cn("font-mono font-bold tabular-nums", PUT_TEXT)}><span aria-hidden="true">{(s.put_chg?.abs ?? 0) >= 0 ? "▲" : "▼"}</span> {formatOiSigned(s.put_chg?.abs)} <span className="text-muted-foreground font-medium">({PCT(s.put_chg?.pct)})</span></span></TableCell>
                          </TableRow>
                        );
                      }))}
                    </TableBody>
                  </Table>
                </TableContainer>
              </div>

              <div className="flex items-start gap-2 rounded-2xl border border-border bg-card p-3 text-[11px] text-muted-foreground">
                <span>ℹ</span>
                <span>Options OI is aggregate (ATM±5, nearest monthly), no strike or volume detail — this page reads positioning direction, not exact levels. Futures buildup combines OI + price and is the directional tie-breaker. Values in K/L/Cr of contracts. Data delayed ~15 min.</span>
              </div>
            </>
          )}
        </div>
      </main>
    </div>
  );
}
