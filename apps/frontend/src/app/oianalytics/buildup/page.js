"use client";

import { Suspense } from "react";

import React, { useState, useEffect, useMemo, useCallback } from "react";
import {
  ResponsiveContainer, ComposedChart, Line, Area, Bar, XAxis, YAxis,
  Tooltip, CartesianGrid, ReferenceLine, Cell,
} from "recharts";
import { Sidebar } from "@/components/ui/Sidebar";
import { Header } from "@/components/sectorscope/Header";
import { cn } from "@/lib/utils";
import { apiGet } from "@/lib/api";
import { useISTClock } from "@/hooks/useISTClock";

// Index OI Build-Up is a positioning-over-time view: it shows how option
// writers build and unwind through the session, not a static option chain.
// Index options only.
const INDICES = [
  { key: "NIFTY 50", slug: "nifty-50" },
  { key: "BANK NIFTY", slug: "bank-nifty" },
  { key: "SENSEX", slug: "sensex" },
  { key: "FINNIFTY", slug: "fin-nifty" },
];

const CALL_STROKE = "#e11d48"; // rose-600 — call writing = resistance
const PUT_STROKE = "#059669";  // emerald-600 — put writing = support
const DIM = "#94a3b8";

// Below this |ΔOI| a bucket is treated as flat (no regime, no wall status).
const OI_EPS = 1000;

// ---- formatting -------------------------------------------------------------
const fmtSigned = (n) => {
  if (n == null || Number.isNaN(n)) return "—";
  const a = Math.abs(n), s = n < 0 ? "-" : "+";
  if (a >= 1e7) return `${s}${(a / 1e7).toFixed(2)}Cr`;
  if (a >= 1e5) return `${s}${(a / 1e5).toFixed(2)}L`;
  if (a >= 1e3) return `${s}${(a / 1e3).toFixed(1)}K`;
  return `${s}${a.toFixed(0)}`;
};
const fmtAbs = (n) => {
  if (n == null || Number.isNaN(n)) return "—";
  const a = Math.abs(n);
  if (a >= 1e7) return `${(a / 1e7).toFixed(2)}Cr`;
  if (a >= 1e5) return `${(a / 1e5).toFixed(2)}L`;
  if (a >= 1e3) return `${(a / 1e3).toFixed(1)}K`;
  return a.toFixed(0);
};
const fmtStrike = (k) => {
  const n = Number(k);
  return Number.isFinite(n) ? n.toLocaleString("en-IN") : "—";
};
const hhmm = (iso) => (typeof iso === "string" && iso.length >= 16 ? iso.slice(11, 16) : "—");

// ---- OI regime (needs OI change AND price change together) ------------------
// priceChg is the option-premium change bucket-over-bucket when LTP is present;
// otherwise the caller passes the underlying spot change as a labelled proxy.
function regimeOf(oiChg, priceChg) {
  if (oiChg == null || priceChg == null || Math.abs(oiChg) < OI_EPS) return null;
  const oiUp = oiChg > 0, prUp = priceChg > 0;
  if (oiUp && prUp) return { code: "LB", label: "Long buildup", arrow: "▲" };
  if (oiUp && !prUp) return { code: "SB", label: "Short buildup", arrow: "▼" };
  if (!oiUp && prUp) return { code: "SC", label: "Short covering", arrow: "▲" };
  return { code: "LU", label: "Long unwinding", arrow: "▼" };
}

// Cell background: hue by side + build/unwind, opacity by magnitude vs the max.
function cellStyle(v, maxAbs, side) {
  if (v == null) return { background: "transparent", color: "var(--muted-2)" };
  if (Math.abs(v) < OI_EPS) return { background: "transparent", color: "var(--muted-2)" };
  const build = v > 0;
  const hue = build ? (side === "call" ? CALL_STROKE : PUT_STROKE) : DIM;
  const intensity = Math.min(0.6, 0.1 + (Math.abs(v) / (maxAbs || 1)) * 0.5);
  const rgb = hexToRgb(hue);
  return {
    background: `rgba(${rgb},${intensity})`,
    color: intensity > 0.34 ? "#fff" : "var(--ink)",
    fontWeight: intensity > 0.34 ? 700 : 600,
  };
}
function hexToRgb(hex) {
  const r = parseInt(hex.slice(1, 3), 16), g = parseInt(hex.slice(3, 5), 16), b = parseInt(hex.slice(5, 7), 16);
  return `${r},${g},${b}`;
}

// ---- small building blocks --------------------------------------------------
function Sparkline({ nums, color }) {
  const clean = (nums || []).map((n) => (Number.isFinite(n) ? n : 0));
  if (clean.length < 2) return <span className="text-[10px] text-[var(--muted-2)]">—</span>;
  const w = 90, h = 26, pad = 3;
  const min = Math.min(...clean), max = Math.max(...clean), range = max - min || 1;
  const pts = clean.map((n, i) => {
    const x = pad + (i / (clean.length - 1)) * (w - pad * 2);
    const y = h - pad - ((n - min) / range) * (h - pad * 2);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(" ");
  return (
    <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} className="inline-block align-middle">
      <polyline points={pts} fill="none" stroke={color} strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function StatusPill({ status }) {
  const map = {
    Building: { bg: "var(--put-tint)", fg: "var(--put-dark)", arrow: "▲" },
    Unwinding: { bg: "var(--call-tint)", fg: "var(--call-dark)", arrow: "▼" },
    Holding: { bg: "var(--secondary)", fg: "var(--muted)", arrow: "=" },
  };
  const s = map[status] || map.Holding;
  return (
    <span className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-bold"
      style={{ background: s.bg, color: s.fg }}>
      <span aria-hidden="true">{s.arrow}</span>{status}
    </span>
  );
}

function wallStatus(lastChg) {
  if (lastChg == null || Math.abs(lastChg) < OI_EPS) return "Holding";
  return lastChg > 0 ? "Building" : "Unwinding";
}

// ---- page -------------------------------------------------------------------
export default function BuildupPage() {
  const [isCollapsed, setIsCollapsed] = useState(false);
  const currentTime = useISTClock();

  const [idx, setIdx] = useState(INDICES[0]);
  const [data, setData] = useState(null);        // live chain snapshot
  const [history, setHistory] = useState(null);  // {summary:[], strikes:[]}
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [side, setSide] = useState("call");      // call | put | split
  const [window, setWindow] = useState(10);       // ATM ± strikes
  const [interval, setIntervalSel] = useState("last"); // last | 30m | day

  useEffect(() => {
    let cancelled = false;
    const load = async (initial) => {
      if (initial) setLoading(true);
      try {
        const [oi, hist] = await Promise.all([
          apiGet(`/api/oi-analytics/${idx.slug}`),
          apiGet(`/api/oi-analytics/${idx.slug}/history?strikes=true`),
        ]);
        if (cancelled) return;
        setData(oi);
        setHistory(hist);
        setError(null);
      } catch (err) {
        if (!cancelled) setError(err?.message || "Failed to load OI analytics.");
      } finally {
        if (!cancelled && initial) setLoading(false);
      }
    };
    load(true);
    const t = setInterval(() => load(false), 5 * 60 * 1000);
    return () => { cancelled = true; clearInterval(t); };
  }, [idx]);

  // ---- derived: buckets, per-strike time-series map -------------------------
  const summary = useMemo(() => history?.summary || [], [history]);
  const buckets = useMemo(() => summary.map((b) => b.bucket), [summary]);
  const lastBucket = buckets[buckets.length - 1] || null;

  // strike -> bucketIso -> {call_oi_change, put_oi_change, call_ltp, put_ltp}
  const strikeMap = useMemo(() => {
    const m = new Map();
    for (const r of history?.strikes || []) {
      if (!m.has(r.strike)) m.set(r.strike, new Map());
      m.get(r.strike).set(r.bucket, r);
    }
    return m;
  }, [history]);

  const chainStrikes = useMemo(
    () => (Array.isArray(data?.strikes) ? [...data.strikes].sort((a, b) => a.strike - b.strike) : []),
    [data]
  );
  const atm = data?.atm_strike != null ? Number(String(data.atm_strike).replace(/,/g, "")) : null;
  const spot = data?.spot ?? summary[summary.length - 1]?.spot ?? null;

  // ATM-centred window of strikes for the heatmap
  const windowStrikes = useMemo(() => {
    if (!chainStrikes.length) return [];
    let center = atm != null ? chainStrikes.findIndex((s) => Number(s.strike) === atm) : -1;
    if (center < 0) center = Math.floor(chainStrikes.length / 2);
    const start = Math.max(0, Math.min(center - window, chainStrikes.length - (window * 2 + 1)));
    return chainStrikes.slice(start, start + window * 2 + 1);
  }, [chainStrikes, atm, window]);

  // cumulative ΔOI per strike across the session (for wall strength)
  const cumChange = useCallback((strike, leg) => {
    const row = strikeMap.get(strike);
    if (!row) return null;
    let sum = 0, seen = false;
    for (const b of buckets) {
      const r = row.get(b);
      if (!r) continue;
      const v = leg === "call" ? r.call_oi_change : r.put_oi_change;
      if (v != null) { sum += v; seen = true; }
    }
    return seen ? sum : null;
  }, [strikeMap, buckets]);

  const lastChange = useCallback((strike, leg) => {
    const r = lastBucket && strikeMap.get(strike)?.get(lastBucket);
    if (!r) return null;
    return leg === "call" ? r.call_oi_change : r.put_oi_change;
  }, [strikeMap, lastBucket]);

  // ---- walls (from live chain: strongest OI, enriched with intraday change) --
  const walls = useMemo(() => {
    let res = null, sup = null;
    for (const s of chainStrikes) {
      if (!res || (s.call_oi || 0) > (res.call_oi || 0)) res = s;
      if (!sup || (s.put_oi || 0) > (sup.put_oi || 0)) sup = s;
    }
    const build = (s, leg) => s && ({
      strike: s.strike,
      oi: leg === "call" ? s.call_oi : s.put_oi,
      dist: spot != null ? Math.round(s.strike - spot) : null,
      cum: cumChange(s.strike, leg),
      last: lastChange(s.strike, leg),
      spark: buckets.map((b) => strikeMap.get(s.strike)?.get(b)?.[leg === "call" ? "call_oi_change" : "put_oi_change"] ?? 0),
    });
    return { resistance: build(res, "call"), support: build(sup, "put") };
  }, [chainStrikes, spot, cumChange, lastChange, buckets, strikeMap]);

  // ---- time-series for charts ----------------------------------------------
  const pcrSeries = useMemo(
    () => summary.map((b) => ({ t: hhmm(b.bucket), pcr: b.pcr_oi, spot: b.spot })),
    [summary]
  );
  const maxPainSeries = useMemo(
    () => summary.map((b) => ({ t: hhmm(b.bucket), maxpain: b.max_pain, spot: b.spot })),
    [summary]
  );
  const cumSeries = useMemo(() => {
    let cc = 0, cp = 0;
    return summary.map((b) => {
      cc += b.total_call_oi_change || 0;
      cp += b.total_put_oi_change || 0;
      return { t: hhmm(b.bucket), cumCall: cc, cumPut: cp, spot: b.spot };
    });
  }, [summary]);

  // ---- interval diverging bars (call vs put ΔOI per strike) -----------------
  const intervalBars = useMemo(() => {
    if (!windowStrikes.length) return [];
    const sumOver = (strike, leg, isoList) => {
      const row = strikeMap.get(strike);
      if (!row) return null;
      let s = 0, seen = false;
      for (const b of isoList) {
        const r = row.get(b);
        const v = r && (leg === "call" ? r.call_oi_change : r.put_oi_change);
        if (v != null) { s += v; seen = true; }
      }
      return seen ? s : null;
    };
    let isoList = buckets;
    if (interval === "last" && lastBucket) isoList = [lastBucket];
    else if (interval === "30m") isoList = buckets.slice(-6); // 6 × 5-min buckets
    return windowStrikes.map((s) => ({
      strike: s.strike,
      call: sumOver(s.strike, "call", isoList) ?? 0,
      put: sumOver(s.strike, "put", isoList) ?? 0,
      atm: Number(s.strike) === atm,
    }));
  }, [windowStrikes, strikeMap, buckets, interval, lastBucket, atm]);

  // ---- honesty: data freshness ---------------------------------------------
  const updatedAt = data?.updated_at ? new Date(data.updated_at) : null;
  const ageMin = updatedAt && !isNaN(updatedAt) ? Math.round((Date.now() - updatedAt.getTime()) / 60000) : null;
  const stale = ageMin != null && ageMin > 30;
  const updatedLabel = updatedAt && !isNaN(updatedAt)
    ? updatedAt.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: true }) : "—";
  const histDate = history?.trade_date || null;
  const today = new Date().toISOString().slice(0, 10);
  const marketClosed = histDate && histDate !== today;
  const expiry = data?.expiry || null;
  const isExpiryDay = expiry && histDate && String(expiry).slice(0, 10) === histDate;

  // ---- PCR / bias summary ---------------------------------------------------
  const pcr = Number(data?.pcr ?? summary[summary.length - 1]?.pcr_oi ?? 0);
  const pcrFirst = summary[0]?.pcr_oi ?? pcr;
  const pcrTrend = pcr - pcrFirst;
  const maxPain = data?.max_pain ?? summary[summary.length - 1]?.max_pain ?? null;

  const bias = useMemo(() => {
    const r = walls.resistance, s = walls.support;
    if (!r || !s || spot == null) return { label: "Insufficient data", tone: "flat", note: "" };
    const inside = spot > s.strike && spot < r.strike;
    const supBuilding = (s.last ?? 0) > OI_EPS, resBuilding = (r.last ?? 0) > OI_EPS;
    const supUnwind = (s.last ?? 0) < -OI_EPS, resUnwind = (r.last ?? 0) < -OI_EPS;
    let label = "Range lean", tone = "flat";
    if (supBuilding && !resBuilding) { label = "Support building"; tone = "bull"; }
    else if (resBuilding && !supBuilding) { label = "Resistance building"; tone = "bear"; }
    else if (supUnwind && !resUnwind) { label = "Support weakening"; tone = "bear"; }
    else if (resUnwind && !supUnwind) { label = "Resistance weakening"; tone = "bull"; }
    const note = `Put wall ${fmtStrike(s.strike)}, Call wall ${fmtStrike(r.strike)}. Spot ${inside ? "inside" : "outside"} walls.`;
    return { label, tone, note };
  }, [walls, spot]);

  const chartAxis = { fontSize: 10, fill: "var(--muted)" };
  const hasHistory = summary.length > 0;

  return (
    <div className="flex h-screen w-full bg-[var(--page)] text-[var(--ink)] overflow-hidden font-sans">
      <style dangerouslySetInnerHTML={{ __html: `
        :root{--ink:#12151a;--paper:#fff;--page:#eef1f3;--line:#e4e6e9;--line-strong:#d7dade;
          --muted:#767c86;--muted-2:#9ba1aa;--secondary:#f1f3f5;
          --call:#e11d48;--call-dark:#be123c;--call-tint:#fdeeed;
          --put:#059669;--put-dark:#047857;--put-tint:#eafaf1;}
        :root[data-theme="dark"],.dark{--ink:#f1f3f5;--paper:#181d24;--page:#0f1217;--line:#222933;
          --line-strong:#2a3340;--muted:#9ba1aa;--muted-2:#6b7280;--secondary:#1f2630;
          --call-dark:#fb7185;--call-tint:#2a1111;--put-dark:#34d399;--put-tint:#0d2a1a;}
        .card{background:var(--paper);border:1px solid var(--line);border-radius:14px;}
        .lbl{font-size:10px;font-weight:800;letter-spacing:.06em;text-transform:uppercase;color:var(--muted);}
      `}} />

      <Sidebar currentPage="buildup" activeSidebarTab="OI Analytics" setActiveSidebarTab={() => {}}
        isCollapsed={isCollapsed} setIsCollapsed={setIsCollapsed} />

      <main className="flex-1 flex flex-col min-w-0 bg-[var(--page)] overflow-y-auto pb-16 md:pb-0">
        <Header currentTime={currentTime} isCollapsed={isCollapsed} setIsCollapsed={setIsCollapsed}
          title="OI Build-Up (Intraday)" subtitle="How index option writers build and unwind through the day"
          showTimeframe={false} indicatorText="OI" showNotifications={true} />

        <div className="p-4 xl:p-5 space-y-4">

          {/* ---- Data trust strip ---- */}
          <div className="card flex flex-wrap items-center gap-2 p-2.5 text-xs">
            <div className="flex items-center gap-1.5">
              {INDICES.map((i) => (
                <button key={i.slug} onClick={() => setIdx(i)}
                  className={cn("px-2.5 py-1 rounded-lg font-bold border transition-colors",
                    i.slug === idx.slug ? "border-primary bg-primary/10 text-primary" : "border-[var(--line-strong)] text-[var(--muted)] hover:bg-[var(--secondary)]")}>
                  {i.key}
                </button>
              ))}
            </div>
            <div className="ml-auto flex flex-wrap items-center gap-2 font-mono text-[11px]">
              {expiry && <span className="px-2 py-1 rounded-lg bg-[var(--secondary)]">Expiry {String(expiry).slice(0, 10)}</span>}
              {isExpiryDay && <span className="px-2 py-1 rounded-lg font-bold" style={{ background: "var(--call-tint)", color: "var(--call-dark)" }}>EXPIRY DAY</span>}
              <span className={cn("px-2 py-1 rounded-lg", stale ? "font-bold" : "")}
                style={stale ? { background: "var(--call-tint)", color: "var(--call-dark)" } : { background: "var(--secondary)", color: "var(--muted)" }}>
                {marketClosed ? "Market closed" : stale ? `Stale · ${ageMin}m` : "Delayed ~15m"}
              </span>
              <span className="px-2 py-1 rounded-lg bg-[var(--secondary)] text-[var(--muted)]">Updated {updatedLabel}</span>
            </div>
          </div>

          {loading ? (
            <div className="card p-10 text-center text-sm text-[var(--muted)]">Loading OI analytics…</div>
          ) : error && !data ? (
            <div className="card p-10 text-center">
              <p className="text-sm font-semibold text-[var(--call)]">Couldn&apos;t load OI analytics.</p>
              <p className="text-xs text-[var(--muted)] mt-1">{error}</p>
            </div>
          ) : (
            <>
              {/* ---- Bias ribbon ---- */}
              <div className="card p-3.5 flex flex-wrap items-center gap-x-6 gap-y-2">
                <div className="min-w-0">
                  <div className="lbl">Bias · evidence-based</div>
                  <div className="mt-0.5 text-lg font-bold tracking-tight flex items-center gap-2"
                    style={{ color: bias.tone === "bull" ? "var(--put-dark)" : bias.tone === "bear" ? "var(--call-dark)" : "var(--ink)" }}>
                    <span aria-hidden="true">{bias.tone === "bull" ? "▲" : bias.tone === "bear" ? "▼" : "="}</span>
                    {bias.label}
                  </div>
                  <div className="text-xs text-[var(--muted)] mt-0.5">{bias.note}</div>
                </div>
                <div className="flex flex-wrap gap-x-5 gap-y-1 ml-auto font-mono text-sm">
                  <div><div className="lbl">Spot</div><div className="font-bold">{spot != null ? fmtStrike(spot) : "—"}</div></div>
                  <div><div className="lbl">PCR (OI)</div><div className="font-bold flex items-center gap-1">{pcr ? pcr.toFixed(2) : "—"}<span className="text-[10px]" style={{ color: pcrTrend >= 0 ? "var(--put-dark)" : "var(--call-dark)" }}>{pcrTrend >= 0 ? "▲" : "▼"}</span></div></div>
                  <div><div className="lbl">Max pain</div><div className="font-bold">{maxPain != null ? fmtStrike(maxPain) : "—"}</div></div>
                </div>
              </div>

              {/* ---- Wall cards ---- */}
              <div className="grid gap-4 md:grid-cols-2">
                {[["Resistance", walls.resistance, "call"], ["Support", walls.support, "put"]].map(([title, w, leg]) => (
                  <div key={title} className="card p-4">
                    <div className="flex items-center justify-between">
                      <div className="lbl">{title} wall</div>
                      <StatusPill status={wallStatus(w?.last)} />
                    </div>
                    {w ? (
                      <>
                        <div className="mt-1 flex items-baseline gap-2">
                          <span className="text-2xl font-bold font-mono" style={{ color: leg === "call" ? "var(--call-dark)" : "var(--put-dark)" }}>
                            {fmtStrike(w.strike)} {leg === "call" ? "CE" : "PE"}
                          </span>
                          <span className="text-xs text-[var(--muted)] font-mono">{w.dist != null ? `${w.dist >= 0 ? "+" : ""}${w.dist} pts` : ""}</span>
                        </div>
                        <div className="mt-2 grid grid-cols-3 gap-2 font-mono text-xs">
                          <div><div className="lbl">OI</div><div className="font-bold">{fmtAbs(w.oi)}</div></div>
                          <div><div className="lbl">Today ΔOI</div><div className="font-bold">{fmtSigned(w.cum)}</div></div>
                          <div><div className="lbl">Last bucket</div><div className="font-bold">{fmtSigned(w.last)}</div></div>
                        </div>
                        <div className="mt-2"><Sparkline nums={w.spark} color={leg === "call" ? CALL_STROKE : PUT_STROKE} /></div>
                      </>
                    ) : <div className="mt-2 text-sm text-[var(--muted)]">No chain data.</div>}
                  </div>
                ))}
              </div>

              {/* ---- HERO: time × strike heatmap ---- */}
              <div className="card p-4">
                <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
                  <div>
                    <div className="lbl">OI build-up · time × strike</div>
                    <div className="text-[11px] text-[var(--muted)]">Cell = ΔOI that bucket · shade ≈ magnitude · ATM row highlighted</div>
                  </div>
                  <div className="flex items-center gap-2 text-xs">
                    <div className="flex rounded-lg overflow-hidden border border-[var(--line-strong)]">
                      {["call", "put", "split"].map((s) => (
                        <button key={s} onClick={() => setSide(s)}
                          className={cn("px-2.5 py-1 font-bold capitalize", side === s ? "bg-primary/10 text-primary" : "text-[var(--muted)]")}>{s}</button>
                      ))}
                    </div>
                    <div className="flex rounded-lg overflow-hidden border border-[var(--line-strong)]">
                      {[5, 10, 15].map((n) => (
                        <button key={n} onClick={() => setWindow(n)}
                          className={cn("px-2 py-1 font-bold", window === n ? "bg-primary/10 text-primary" : "text-[var(--muted)]")}>±{n}</button>
                      ))}
                    </div>
                  </div>
                </div>
                {!hasHistory ? (
                  <div className="py-8 text-center text-xs text-[var(--muted)]">No intraday OI history for this session yet.</div>
                ) : (
                  <Heatmap side={side} windowStrikes={windowStrikes} buckets={buckets} strikeMap={strikeMap} atm={atm} />
                )}
              </div>

              {/* ---- Interval diverging bars ---- */}
              <div className="card p-4">
                <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                  <div className="lbl">Call vs Put build-up · {interval === "last" ? "last bucket" : interval === "30m" ? "last 30m" : "session"}</div>
                  <div className="flex rounded-lg overflow-hidden border border-[var(--line-strong)] text-xs">
                    {[["last", "Last"], ["30m", "30m"], ["day", "Day"]].map(([v, l]) => (
                      <button key={v} onClick={() => setIntervalSel(v)}
                        className={cn("px-2.5 py-1 font-bold", interval === v ? "bg-primary/10 text-primary" : "text-[var(--muted)]")}>{l}</button>
                    ))}
                  </div>
                </div>
                {intervalBars.length === 0 ? (
                  <div className="py-6 text-center text-xs text-[var(--muted)]">No strike data.</div>
                ) : (
                  <ResponsiveContainer width="100%" height={Math.max(180, intervalBars.length * 22)}>
                    <ComposedChart layout="vertical" data={intervalBars} margin={{ top: 4, right: 12, left: 12, bottom: 4 }}
                      stackOffset="sign">
                      <CartesianGrid strokeDasharray="3 3" stroke="var(--line)" horizontal={false} />
                      <XAxis type="number" tick={chartAxis} tickFormatter={fmtSigned} axisLine={{ stroke: "var(--line)" }} tickLine={false} />
                      <YAxis type="category" dataKey="strike" tick={chartAxis} width={56}
                        tickFormatter={fmtStrike} axisLine={false} tickLine={false} />
                      <Tooltip formatter={(v, n) => [fmtSigned(v), n === "call" ? "Call ΔOI" : "Put ΔOI"]}
                        labelFormatter={(l) => `Strike ${fmtStrike(l)}`}
                        contentStyle={{ background: "var(--paper)", border: "1px solid var(--line)", borderRadius: 10, fontSize: 11 }} />
                      <ReferenceLine x={0} stroke="var(--line-strong)" />
                      <Bar dataKey="put" stackId="s" radius={[0, 4, 4, 0]}>
                        {intervalBars.map((d, i) => <Cell key={i} fill={PUT_STROKE} opacity={d.atm ? 1 : 0.85} />)}
                      </Bar>
                      <Bar dataKey="call" stackId="s" radius={[4, 0, 0, 4]}>
                        {intervalBars.map((d, i) => <Cell key={i} fill={CALL_STROKE} opacity={d.atm ? 1 : 0.85} />)}
                      </Bar>
                    </ComposedChart>
                  </ResponsiveContainer>
                )}
                <div className="mt-1 flex gap-4 text-[10px] text-[var(--muted)]">
                  <span><span style={{ color: CALL_STROKE }}>■</span> Call ΔOI (left)</span>
                  <span><span style={{ color: PUT_STROKE }}>■</span> Put ΔOI (right)</span>
                  <span>Bars right of 0 = build · left = unwind</span>
                </div>
              </div>

              {/* ---- Trend charts ---- */}
              <div className="grid gap-4 lg:grid-cols-2">
                <TrendCard title="PCR (OI) trend" hint="PCR left · spot right">
                  {pcrSeries.length ? (
                    <ResponsiveContainer width="100%" height={200}>
                      <ComposedChart data={pcrSeries} margin={{ top: 6, right: 8, left: 0, bottom: 0 }}>
                        <CartesianGrid strokeDasharray="3 3" stroke="var(--line)" vertical={false} />
                        <XAxis dataKey="t" tick={chartAxis} tickLine={false} axisLine={{ stroke: "var(--line)" }} minTickGap={24} />
                        <YAxis yAxisId="l" tick={chartAxis} tickLine={false} axisLine={false} width={38} domain={["auto", "auto"]} />
                        <YAxis yAxisId="r" orientation="right" tick={chartAxis} tickLine={false} axisLine={false} width={48} domain={["auto", "auto"]} tickFormatter={fmtStrike} />
                        <Tooltip contentStyle={{ background: "var(--paper)", border: "1px solid var(--line)", borderRadius: 10, fontSize: 11 }} />
                        <ReferenceLine yAxisId="l" y={1} stroke="var(--line-strong)" strokeDasharray="4 4" />
                        <Line yAxisId="r" type="monotone" dataKey="spot" stroke={DIM} strokeWidth={1.5} dot={false} name="Spot" isAnimationActive={false} />
                        <Line yAxisId="l" type="monotone" dataKey="pcr" stroke="#6366f1" strokeWidth={2} dot={false} name="PCR" isAnimationActive={false} />
                      </ComposedChart>
                    </ResponsiveContainer>
                  ) : <EmptyChart />}
                </TrendCard>

                <TrendCard title="Max pain migration" hint="Max pain vs spot">
                  {maxPainSeries.length ? (
                    <ResponsiveContainer width="100%" height={200}>
                      <ComposedChart data={maxPainSeries} margin={{ top: 6, right: 8, left: 0, bottom: 0 }}>
                        <CartesianGrid strokeDasharray="3 3" stroke="var(--line)" vertical={false} />
                        <XAxis dataKey="t" tick={chartAxis} tickLine={false} axisLine={{ stroke: "var(--line)" }} minTickGap={24} />
                        <YAxis tick={chartAxis} tickLine={false} axisLine={false} width={52} domain={["auto", "auto"]} tickFormatter={fmtStrike} />
                        <Tooltip formatter={(v) => fmtStrike(v)} contentStyle={{ background: "var(--paper)", border: "1px solid var(--line)", borderRadius: 10, fontSize: 11 }} />
                        <Line type="stepAfter" dataKey="maxpain" stroke="#c07b00" strokeWidth={2} dot={false} name="Max pain" isAnimationActive={false} />
                        <Line type="monotone" dataKey="spot" stroke={DIM} strokeWidth={1.5} dot={false} name="Spot" isAnimationActive={false} />
                      </ComposedChart>
                    </ResponsiveContainer>
                  ) : <EmptyChart />}
                </TrendCard>

                <TrendCard title="Cumulative build-up vs spot" hint="Call & put ΔOI since open">
                  {cumSeries.length ? (
                    <ResponsiveContainer width="100%" height={200}>
                      <ComposedChart data={cumSeries} margin={{ top: 6, right: 8, left: 0, bottom: 0 }}>
                        <CartesianGrid strokeDasharray="3 3" stroke="var(--line)" vertical={false} />
                        <XAxis dataKey="t" tick={chartAxis} tickLine={false} axisLine={{ stroke: "var(--line)" }} minTickGap={24} />
                        <YAxis yAxisId="l" tick={chartAxis} tickLine={false} axisLine={false} width={44} tickFormatter={fmtSigned} />
                        <YAxis yAxisId="r" orientation="right" tick={chartAxis} tickLine={false} axisLine={false} width={48} domain={["auto", "auto"]} tickFormatter={fmtStrike} />
                        <Tooltip formatter={(v, n) => [n === "spot" ? fmtStrike(v) : fmtSigned(v), n === "cumCall" ? "Cum Call ΔOI" : n === "cumPut" ? "Cum Put ΔOI" : "Spot"]}
                          contentStyle={{ background: "var(--paper)", border: "1px solid var(--line)", borderRadius: 10, fontSize: 11 }} />
                        <ReferenceLine yAxisId="l" y={0} stroke="var(--line-strong)" />
                        <Line yAxisId="r" type="monotone" dataKey="spot" stroke={DIM} strokeWidth={1.5} dot={false} name="spot" isAnimationActive={false} />
                        <Line yAxisId="l" type="monotone" dataKey="cumCall" stroke={CALL_STROKE} strokeWidth={2} dot={false} name="cumCall" isAnimationActive={false} />
                        <Line yAxisId="l" type="monotone" dataKey="cumPut" stroke={PUT_STROKE} strokeWidth={2} dot={false} name="cumPut" isAnimationActive={false} />
                      </ComposedChart>
                    </ResponsiveContainer>
                  ) : <EmptyChart />}
                </TrendCard>

                {/* Regime matrix (chain-level, spot-proxy when LTP absent) */}
                <RegimeCard summary={summary} />
              </div>

              <div className="card p-3 flex items-start gap-2 text-[11px] text-[var(--muted)]">
                <span>ℹ</span>
                <span>OI is two-sided and lagging: rising OI can be fresh writing or fresh buying. Regimes combine ΔOI with price and are inference, not confirmed intent. Values in K / L / Cr. Data delayed ~15 min.</span>
              </div>
            </>
          )}
        </div>
      </main>
    </div>
  );
}

// ---- heatmap ----------------------------------------------------------------
function Heatmap({ side, windowStrikes, buckets, strikeMap, atm }) {
  const legs = side === "split" ? ["call", "put"] : [side];
  // max |ΔOI| across the visible window, per leg, for shading
  const maxAbs = useMemo(() => {
    let m = 1;
    for (const s of windowStrikes) {
      const row = strikeMap.get(s.strike);
      if (!row) continue;
      for (const b of buckets) {
        const r = row.get(b);
        if (!r) continue;
        for (const leg of legs) {
          const v = leg === "call" ? r.call_oi_change : r.put_oi_change;
          if (v != null) m = Math.max(m, Math.abs(v));
        }
      }
    }
    return m;
  }, [windowStrikes, buckets, strikeMap, legs]);

  const cell = (strike, b, leg) => {
    const r = strikeMap.get(strike)?.get(b);
    const v = r ? (leg === "call" ? r.call_oi_change : r.put_oi_change) : null;
    const ltp = r ? (leg === "call" ? r.call_ltp : r.put_ltp) : null;
    return { v, ltp };
  };

  return (
    <div className="overflow-x-auto">
      <table className="border-collapse w-full text-xs font-mono" style={{ minWidth: 60 + buckets.length * legs.length * 54 }}>
        <thead>
          <tr>
            <th className="sticky left-0 z-10 bg-[var(--paper)] text-left px-2 py-1.5 lbl">Strike</th>
            {buckets.map((b) => (
              <th key={b} colSpan={legs.length} className="px-2 py-1.5 text-center lbl border-l border-[var(--line)]">{hhmm(b)}</th>
            ))}
          </tr>
          {side === "split" && (
            <tr>
              <th className="sticky left-0 z-10 bg-[var(--paper)]" />
              {buckets.map((b) => (
                <React.Fragment key={b}>
                  <th className="px-1 py-0.5 text-center text-[9px] font-bold border-l border-[var(--line)]" style={{ color: CALL_STROKE }}>C</th>
                  <th className="px-1 py-0.5 text-center text-[9px] font-bold" style={{ color: PUT_STROKE }}>P</th>
                </React.Fragment>
              ))}
            </tr>
          )}
        </thead>
        <tbody>
          {windowStrikes.map((s) => {
            const isAtm = Number(s.strike) === atm;
            return (
              <tr key={s.strike}>
                <td className={cn("sticky left-0 z-[2] px-2 py-1.5 text-left font-semibold border-r border-[var(--line-strong)]",
                  isAtm ? "text-white" : "text-[var(--ink)]")}
                  style={{ background: isAtm ? "#0f172a" : "var(--paper)" }}>
                  {fmtStrike(s.strike)}
                  {isAtm && <span className="ml-1.5 text-[8px] font-bold px-1 py-0.5 rounded-full" style={{ background: "#f2b705", color: "#141414" }}>ATM</span>}
                </td>
                {buckets.map((b) => legs.map((leg) => {
                  const { v, ltp } = cell(s.strike, b, leg);
                  const st = cellStyle(v, maxAbs, leg);
                  return (
                    <td key={b + leg} className="px-1.5 py-1.5 text-center border-l border-[var(--line)] whitespace-nowrap"
                      style={st} title={v != null ? `${fmtStrike(s.strike)} ${leg === "call" ? "CE" : "PE"} ${hhmm(b)}\nΔOI ${fmtSigned(v)}${ltp != null ? `\nLTP ${ltp}` : ""}` : "No data"}>
                      {v == null ? "·" : Math.abs(v) < OI_EPS ? "0" : (
                        <span>{v >= 0 ? "▲" : "▼"} {fmtSigned(v).replace(/^[+-]/, "")}</span>
                      )}
                    </td>
                  );
                }))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

// ---- regime matrix (chain-level; uses spot change as price proxy) -----------
function RegimeCard({ summary }) {
  const cur = useMemo(() => {
    if (summary.length < 2) return null;
    const a = summary[summary.length - 2], b = summary[summary.length - 1];
    const oiChg = (b.total_call_oi_change || 0) + (b.total_put_oi_change || 0);
    const priceChg = (b.spot ?? 0) - (a.spot ?? 0);
    return { reg: regimeOf(Math.abs(oiChg) < OI_EPS ? null : oiChg, priceChg), oiChg, priceChg };
  }, [summary]);

  const quad = [
    { code: "LB", label: "Long buildup", sub: "OI ↑ · Price ↑" },
    { code: "SB", label: "Short buildup", sub: "OI ↑ · Price ↓" },
    { code: "SC", label: "Short covering", sub: "OI ↓ · Price ↑" },
    { code: "LU", label: "Long unwinding", sub: "OI ↓ · Price ↓" },
  ];
  const active = cur?.reg?.code;

  return (
    <TrendCard title="Regime · latest bucket" hint="Total ΔOI × spot (proxy — LTP-level per strike in heatmap)">
      <div className="grid grid-cols-2 gap-2 p-1">
        {quad.map((q) => (
          <div key={q.code} className={cn("rounded-xl border p-3 transition-colors",
            active === q.code ? "border-primary bg-primary/[0.06]" : "border-[var(--line)]")}>
            <div className="text-sm font-bold flex items-center gap-1.5">
              <span className={cn("text-[10px] font-mono px-1.5 py-0.5 rounded", active === q.code ? "bg-primary text-primary-foreground" : "bg-[var(--secondary)] text-[var(--muted)]")}>{q.code}</span>
              {q.label}
            </div>
            <div className="text-[10px] text-[var(--muted)] mt-1 font-mono">{q.sub}</div>
          </div>
        ))}
      </div>
      {cur && (
        <div className="px-2 pb-1 text-[11px] text-[var(--muted)] font-mono">
          ΔOI {fmtSigned(cur.oiChg)} · Δspot {cur.priceChg >= 0 ? "+" : ""}{cur.priceChg.toFixed(1)} → {cur.reg ? cur.reg.label : "flat / no signal"}
        </div>
      )}
    </TrendCard>
  );
}

function TrendCard({ title, hint, children }) {
  return (
    <div className="card p-4">
      <div className="mb-2">
        <div className="lbl">{title}</div>
        {hint && <div className="text-[11px] text-[var(--muted)]">{hint}</div>}
      </div>
      {children}
    </div>
  );
}
function EmptyChart() {
  return <div className="h-[200px] flex items-center justify-center text-xs text-[var(--muted)]">No intraday history yet.</div>;
}
