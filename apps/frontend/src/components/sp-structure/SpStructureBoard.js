"use client";

/* =====================================================================
   SP STRUCTURE board (/sectorscope/sp-structure)
   Data: GET /api/sp/structure -- every F&O stock's LONG and SHORT SP of the
   candle from 09:15 to each 5M close (09:20 ... 10:15), its fixed bias, the
   cumulative O/H/L/C behind each value and the live value while it forms.
   All SP maths happens in the backend (app/engine/sp_math.py); this file only
   displays it. No mock prices: with no data the board says so.
   ===================================================================== */
import { createContext, memo, useCallback, useContext, useDeferredValue, useEffect, useMemo, useRef, useState } from "react";
import { StockLogo } from "@/components/ui/StockLogo";
import { SectorLogo } from "@/components/ui/SectorLogo";
import { isMarketHoliday } from "@/lib/market";

const TFS = ["5M", "10M", "15M", "30M", "1H"];
// REGULAR mode: 12 columns, 09:20 to 10:15; each is the 5M candle ending at that time
const SLOTS = Array.from({ length: 12 }, (_, i) => {
  const m = 9 * 60 + 20 + i * 5;
  return String(Math.floor(m / 60)).padStart(2, "0") + ":" + String(m % 60).padStart(2, "0");
});
const TPC = 10; // 30-second steps per 5M candle (used to print timeframe finish times)
const AGG = { "5M": 1, "10M": 2, "15M": 3, "30M": 6, "1H": 12 };
const hash = (s) => [...s].reduce((a, ch) => (a * 31 + ch.charCodeAt(0)) >>> 0, 7);

// timeframe -> slot index whose close ends it (5M = 09:20 ... 1H = 10:15)
const TF_SLOT = { "5M": 0, "10M": 1, "15M": 2, "30M": 5, "1H": 11 };

// API body -> board rows. side "L" = bullish bias, "S" = bearish bias (fixed by the stock's 1st 5M candle).
// Every cell keeps sp (in the bias), L (LONG SP), S (SHORT SP), the 09:15-to-close O/H/L/C and its source.
function fromApi(body) {
  const rows = Array.isArray(body?.stocks) ? body.stocks : [];
  const num = (v) => (v == null || Number.isNaN(+v) ? null : Math.round(+v));
  const flat = (c) => !!c && c[1] === c[2]; // High = Low: no range, so SP 0 says nothing about the side
  const stocks = rows.map((r) => {
    const side = r.bias === "bearish" ? "S" : "L";
    const late = Array.isArray(r.stale) ? r.stale : []; // closed slots no price has reached yet
    const at = (i) => ({ side, sp: num(r.slot_sp?.[i]), L: num(r.slot_long?.[i]), S: num(r.slot_short?.[i]), ohlc: r.slot_ohlc?.[i] || null, src: r.slot_src?.[i] || null, flat: flat(r.slot_ohlc?.[i]), stale: late.includes(i) });
    const sp = {};
    TFS.forEach((tf) => (sp[tf] = at(TF_SLOT[tf])));
    SLOTS.forEach((sl, i) => (sp[sl] = at(i)));
    // the candle still forming right now (shown in its column until it closes)
    const lv = r.live && r.live.slot != null && r.live.slot < SLOTS.length
      ? { key: SLOTS[r.live.slot], tf: TFS.find((tf) => TF_SLOT[tf] === r.live.slot) || null, v: { side, sp: num(r.live.sp), L: num(r.live.long), S: num(r.live.short), ohlc: r.live.ohlc || null, src: "live", flat: flat(r.live.ohlc), live: true } }
      : null;
    const done = Array.isArray(r.slot_sp) ? r.slot_sp.length : 0; // finished 5M slots for this stock
    return { done, bias: side, sym: r.symbol, sector: (r.sector || "OTHER").toUpperCase(), nifty: !!r.is_nifty, liquid: !!r.is_liquid, rank: r.rank, sp, live: lv, chg: r.pct_change == null ? null : +r.pct_change };
  });
  const sectors = [...new Set(stocks.map((s) => s.sector))];
  const sectorChg = {}; // average % change per sector, from the backend; null = not known
  sectors.forEach((sc) => (sectorChg[sc] = null));
  (Array.isArray(body?.sectors) ? body.sectors : []).forEach((x) => (sectorChg[(x.sector || "OTHER").toUpperCase()] = x.pct_change ?? null));
  const n = Math.min(SLOTS.length, Math.max(0, ...stocks.map((s) => s.done)));
  return { stocks, sectors, sectorChg, n };
}
// "Bias" = one number per cell: LONG SP for a bullish stock, SHORT SP for a bearish one
// (bias fixed by the stock's own 09:15 candle). "Both" = LONG and SHORT side by side,
// the bias side filled. Ranking, filters and cards ALWAYS use the bias SP.
const ShowCtx = createContext("Bias");
const SRC_TXT = { official: "official exchange candle (final, locked for the day)", broker: "broker 1-min candles (exact)", exchange: "exchange day high/low + LTP", ticks: "live ticks (not yet confirmed)", live: "forming now" };
const ohlcTip = (v) => (v && v.ohlc ? `09:15 → this close\nO ${v.ohlc[0]}  H ${v.ohlc[1]}  L ${v.ohlc[2]}  C ${v.ohlc[3]}\nLONG ${v.L ?? "–"} · SHORT ${v.S ?? "–"}${v.src ? "\nSource: " + (SRC_TXT[v.src] || v.src) : ""}${v.stale ? "\nWaiting: no price has reached this close yet, so this is the last known value" : ""}` : undefined);
const pct = (v) => { if (v == null) return "–"; const x = Math.round(v * 100) / 100 + 0; return (x > 0 ? "+" : "") + x.toFixed(2) + "%"; }; // never shows -0.00%
const OPEN_SEC = 9 * 3600 + 15 * 60; // 09:15 market open, seconds after midnight
const istSeconds = () => (Date.now() / 1000 + 5.5 * 3600) % 86400; // current time of day in India (UTC+05:30), any device time zone
const hms = (s) => [Math.floor(s / 3600), Math.floor((s % 3600) / 60), Math.floor(s % 60)].map((x) => String(x).padStart(2, "0")).join(":");
const clock = (t) => { const sec = 9 * 3600 + 15 * 60 + t * 30; return [Math.floor(sec / 3600), Math.floor((sec % 3600) / 60), sec % 60].map((n) => String(n).padStart(2, "0")).join(":"); };

/* ---------- theme (follows the app's light / dark switch) ---------- */
const THEMES = {
  light: {
    ink: "#1b1f3b", mute: "#7a8099", line: "#eceef5", line2: "#c9cde0", bg: "transparent", card: "var(--card, #ffffff)", edge: "#eceef5",
    soft: "#eef0f8", soft2: "#f6f7fb", hov: "#f4f5ff", acc: "#4f46e5", accSoft: "#e0e7ff", accInk: "#ffffff",
    g: "#0f9d6a", gb: "#b9f3dc", gs: "#e5faf1", gt: "#065f46", r: "#e0244f", rb: "#ffc9d4", rs: "#ffe9ee", rt: "#9f1239",
    gold: "#f5a623", tipBg: "#1b1f3b", tipInk: "#ffffff", shadow: "0 2px 14px #1b1f3b0d", backdrop: "#1b1f3b55",
  },
  dark: {
    ink: "#e7e9f5", mute: "#8b91ad", line: "#2b3350", line2: "#3d4566", bg: "transparent", card: "var(--card, #1d2438)", edge: "#2b3350",
    soft: "#262d45", soft2: "#20273b", hov: "#283055", acc: "#7c74ff", accSoft: "#2e2c66", accInk: "#ffffff",
    g: "#22c48a", gb: "#145440", gs: "#10291f", gt: "#86f0c8", r: "#ff4d73", rb: "#5c1b2d", rs: "#2a121a", rt: "#ffb3c4",
    gold: "#ffc14d", tipBg: "#f0f1fa", tipInk: "#141727", shadow: "0 2px 18px #00000055", backdrop: "#000000aa",
  },
};
const T = createContext(THEMES.light);
const useT = () => useContext(T);
const font = "var(--font-dm-sans, ui-sans-serif), ui-sans-serif, system-ui, sans-serif"; // the app's body font (safe fallback if the variable is missing)
const bullGrad = "linear-gradient(135deg,#0b8a5c,#14c58d)";
const bearGrad = "linear-gradient(135deg,#d11a45,#ff5c7a)";

// width of an element, kept up to date (used to size the SVG charts)
function useWidth(init = 600) {
  const ref = useRef(null);
  const [w, setW] = useState(init);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => setW(el.clientWidth));
    ro.observe(el); setW(el.clientWidth);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

/* ---------- small UI parts ---------- */
// Long 100 and Short 0 closed at the high (super bullish); Short 100 and Long 0 closed at the low (super bearish)
const extreme = (v) => (!v.flat && (v.sp === 100 || v.sp === 0) ? ((v.side === "L") === (v.sp === 100) ? "bull" : "bear") : null);

// "Both" view: LONG and SHORT side by side; the stock's own side is the filled one
function DuoPill({ v, on }) {
  const C = useT();
  const cell = (k) => {
    const mine = v.side === k, L = k === "L", val = v[k];
    return (
      <span style={{ minWidth: 26, padding: "3px 6px", borderRadius: 8, fontSize: mine ? 13.5 : 12, fontWeight: mine ? 800 : 700, lineHeight: 1.2, textAlign: "center", background: mine ? (L ? (on ? C.gb : C.gs) : on ? C.rb : C.rs) : "transparent", color: L ? (mine ? C.gt : C.g) : mine ? C.rt : C.r, opacity: mine ? 1 : 0.85 }}>{val ?? "–"}</span>
    );
  };
  return (
    <span title={ohlcTip(v)} style={{ display: "inline-flex", alignItems: "center", gap: 2, padding: 2, borderRadius: 10, fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap", opacity: v.stale ? 0.6 : 1, border: v.live || v.stale ? `1.5px dashed ${C.line2}` : `1px solid ${C.line}` }}>
      {cell("L")}{cell("S")}
    </span>
  );
}

const Pill = memo(function Pill({ v, on, small }) {
  const C = useT();
  const show = useContext(ShowCtx);
  if (show === "Both" && v && v.sp != null && !v.dash && !small) return <DuoPill v={v} on={on} />;
  const base = { display: "inline-block", minWidth: small ? 40 : 50, padding: small ? "3px 8px" : "5px 12px", borderRadius: 999, fontSize: small ? 12.5 : 14.5, fontWeight: 800, lineHeight: 1.25, textAlign: "center", whiteSpace: "nowrap", fontVariantNumeric: "tabular-nums", boxSizing: "border-box" };
  if (v.dash) return <span title="SP is 0, so the side comes from the next timeframe" style={{ ...base, fontWeight: 700, color: C.mute, border: `1.5px dashed ${C.line2}`, background: C.soft2 }}>–</span>;
  if (v.sp == null) return <span title="Not finished yet" style={{ color: C.line2, fontWeight: 800 }}>·</span>;
  const tip = ohlcTip(v);
  if (v.live || v.stale) base.border = `1.5px dashed ${v.side === "L" ? C.g : C.r}`;
  if (v.stale) base.opacity = 0.6;
  const x = extreme(v);
  if (x) {
    const bull = x === "bull";
    return (
      <span title={tip || (bull ? "Closed at the high: super bullish" : "Closed at the low: super bearish")} style={{ ...base, color: "#fff", background: bull ? bullGrad : bearGrad, boxShadow: bull ? "0 0 0 2px #0f9d6a30, 0 2px 8px #0f9d6a66" : "0 0 0 2px #e0244f30, 0 2px 8px #e0244f66" }}>
        {bull ? "▲" : "▼"} {v.sp}
      </span>
    );
  }
  const long = v.side === "L";
  return <span title={tip} style={{ ...base, background: long ? (on ? C.gb : C.gs) : on ? C.rb : C.rs, color: long ? C.gt : C.rt }}>{v.sp}</span>;
});
// The stock's logo from the app's shared set; coloured initial when it has none.
const Logo = ({ sym, size = 30 }) => {
  const h = hash(sym) % 360;
  const initial = <span style={{ width: size, height: size, borderRadius: "50%", background: `linear-gradient(135deg,hsl(${h} 65% 52%),hsl(${(h + 40) % 360} 60% 40%))`, color: "#fff", fontSize: size * 0.4, fontWeight: 800, display: "inline-flex", alignItems: "center", justifyContent: "center", flex: "none" }}>{sym[0]}</span>;
  return <span aria-hidden="true" style={{ display: "inline-flex", flex: "none" }}><StockLogo symbol={sym} className="w-[30px] h-[30px]" fallback={initial} /></span>;
};
function Chip({ on, children, ...p }) {
  const C = useT();
  return <button {...p} style={{ border: 0, cursor: "pointer", height: 34, padding: "0 14px", borderRadius: 999, fontSize: 12.5, fontWeight: 700, fontFamily: font, background: on ? C.acc : C.soft, color: on ? C.accInk : C.mute }}>{children}</button>;
}
function Bias({ side }) {
  const C = useT(), L = side === "L";
  return <span title={L ? "Long side" : "Short side"} style={{ display: "inline-flex", width: 24, height: 24, borderRadius: 8, alignItems: "center", justifyContent: "center", fontSize: 11, background: L ? C.gs : C.rs, color: L ? C.g : C.r }}>{L ? "▲" : "▼"}</span>;
}
function Seg({ value, set, options, tone, labels, size }) {
  const C = useT(), sm = size === "sm";
  return (
    <div role="group" style={{ display: "inline-flex", alignItems: "center", gap: sm ? 2 : 4, height: sm ? 32 : 40, padding: sm ? "0 3px" : "0 4px", boxSizing: "border-box", borderRadius: sm ? 10 : 14, background: C.soft, maxWidth: "100%", overflowX: "auto", scrollbarWidth: "none" }}>
      {options.map((o) => {
        const on = value === o;
        return (
          <button key={o} onClick={() => set(o)} aria-pressed={on} style={{ border: 0, cursor: "pointer", fontFamily: font, fontSize: sm ? 11.5 : 12.5, fontWeight: 700, height: sm ? 26 : 32, padding: sm ? "0 10px" : "0 14px", borderRadius: sm ? 8 : 11, whiteSpace: "nowrap", background: on ? C.card : "transparent", color: on ? (tone && tone[o]) || C.acc : C.mute, boxShadow: on ? "0 1px 4px #1b1f3b1f" : "none" }}>{labels ? labels[o] : o}</button>
        );
      })}
    </div>
  );
}
const fld = (C) => ({ display: "flex", alignItems: "center", gap: 10, height: 40, padding: "0 16px", background: C.soft2, border: `1px solid ${C.line}`, borderRadius: 14, boxSizing: "border-box" });
const fin = (C) => ({ border: 0, outline: "none", background: "transparent", fontFamily: font, fontSize: 12.5, fontWeight: 600, color: C.ink });
const flab = (C) => ({ fontSize: 10.5, fontWeight: 700, letterSpacing: 0.8, color: C.mute, textTransform: "uppercase" });

function Card({ title, sub, right, children, style }) {
  const C = useT();
  return (
    <section style={{ background: C.card, borderRadius: 20, padding: 20, boxShadow: C.shadow, border: `1px solid ${C.edge}`, minWidth: 0, ...style }}>
      {(title || right) && (
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, flexWrap: "wrap", minHeight: 32, marginBottom: 14 }}>
          <div style={{ minWidth: 0 }}>
            <h2 style={{ margin: 0, fontSize: 15, fontWeight: 800, letterSpacing: 0.1 }}>{title}</h2>
            {sub && <div style={{ fontSize: 12, color: C.mute, marginTop: 3, lineHeight: 1.4 }}>{sub}</div>}
          </div>
          {right}
        </div>
      )}
      {children}
    </section>
  );
}
function Empty({ children, h = 160 }) {
  const C = useT();
  return <div style={{ height: h, display: "flex", alignItems: "center", justifyContent: "center", textAlign: "center", color: C.mute, fontSize: 13, border: `1.5px dashed ${C.line}`, borderRadius: 14, padding: 16 }}>{children}</div>;
}
function Tip({ x, children }) {
  const C = useT();
  return <div style={{ position: "absolute", left: x, top: 0, transform: "translate(-50%,-105%)", background: C.tipBg, color: C.tipInk, padding: "8px 11px", borderRadius: 10, fontSize: 12, fontWeight: 600, lineHeight: 1.5, whiteSpace: "nowrap", pointerEvents: "none", boxShadow: "0 8px 24px #0004", zIndex: 6 }}>{children}</div>;
}

/* ---------- KPI tiles ---------- */
const ICONS = {
  breadth: "M8 20V4M4 8l4-4 4 4M16 4v16M12 16l4 4 4-4",
  avg: "M4 17a8 8 0 0 1 16 0M12 17l4-5",
  extreme: "M12 4a8 8 0 1 0 0 16a8 8 0 1 0 0-16M12 9a3 3 0 1 0 0 6a3 3 0 1 0 0-6",
  adv: "M6 20V11M12 20V5M18 20v-7",
};
const Icon = ({ d }) => <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={d} /></svg>;

// Every tile has the same grid: label row and a fixed-height value block.
// Number tiles put their numbers at the top and a bar at the bottom of the value block;
// list tiles put two equal rows in it. So numbers, bars, rows and notes line up across tiles.
const VAL_H = 52;
function Kpi({ label, icon, accent, children }) {
  const C = useT();
  return (
    <div style={{ background: C.card, border: `1px solid ${C.edge}`, borderRadius: 18, padding: "16px 18px", boxShadow: C.shadow, minWidth: 0, display: "grid", gridTemplateRows: `26px ${VAL_H}px`, rowGap: 14 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 0 }}>
        <span style={{ width: 26, height: 26, borderRadius: 8, flex: "none", display: "flex", alignItems: "center", justifyContent: "center", background: accent + "1f", color: accent }}><Icon d={ICONS[icon]} /></span>
        <span style={{ fontSize: 11, fontWeight: 700, letterSpacing: 0.9, lineHeight: "26px", color: C.mute, textTransform: "uppercase", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{label}</span>
      </div>
      <div style={{ minWidth: 0, display: "flex", flexDirection: "column", justifyContent: "space-between" }}>{children}</div>
    </div>
  );
}
function SplitBar({ a, b }) {
  const C = useT(), t = a + b;
  return (
    <div style={{ display: "flex", gap: t && a && b ? 3 : 0, height: 6, borderRadius: 3, overflow: "hidden", background: C.soft, flex: "none" }}>
      {t > 0 && <><div style={{ width: `${(a / t) * 100}%`, background: C.g, borderRadius: 3, transition: "width .4s" }} /><div style={{ width: `${(b / t) * 100}%`, background: C.r, borderRadius: 3, transition: "width .4s" }} /></>}
    </div>
  );
}
// two separate 0–100 meters, one per side (used for average SP)
function DualMeter({ a, b }) {
  const C = useT();
  const bar = (v, c) => (
    <div style={{ flex: 1, height: 6, borderRadius: 3, background: C.soft, overflow: "hidden" }}>
      <div style={{ width: `${typeof v === "number" ? v : 0}%`, height: "100%", borderRadius: 3, background: c, transition: "width .4s" }} />
    </div>
  );
  return <div style={{ display: "flex", gap: 10, flex: "none" }}>{bar(a, C.g)}{bar(b, C.r)}</div>;
}
function Duo({ a, b, la, lb }) {
  const C = useT();
  const num = (v, c, l) => (
    <span style={{ display: "inline-flex", alignItems: "baseline", gap: 6, minWidth: 0 }}>
      <span style={{ fontSize: 30, fontWeight: 800, lineHeight: "32px", letterSpacing: -0.5, color: c, fontVariantNumeric: "tabular-nums" }}>{v}</span>
      <span style={{ fontSize: 12, fontWeight: 600, color: C.mute }}>{l}</span>
    </span>
  );
  return <div style={{ display: "flex", alignItems: "baseline", gap: 22, height: 32 }}>{num(a, C.g, la)}{num(b, C.r, lb)}</div>;
}
const KpiStrip = memo(function KpiStrip({ stocks, k, moving }) {
  const C = useT();
  const known = stocks.filter((s) => s.sp[k].sp != null);
  const L = known.filter((s) => s.sp[k].side === "L"), S = known.filter((s) => s.sp[k].side === "S");
  const avg = (a) => (a.length ? Math.round(a.reduce((x, s) => x + s.sp[k].sp, 0) / a.length) : "–");
  const bull = known.filter((s) => extreme(s.sp[k]) === "bull").length;
  const bear = known.filter((s) => extreme(s.sp[k]) === "bear").length;
  const adv = stocks.filter((s) => Math.round(s.chg * 100) > 0).length, dec = stocks.filter((s) => Math.round(s.chg * 100) < 0).length;
  const [ref, w] = useWidth(1200);
  const cols = w < 560 ? 1 : w < 960 ? 2 : 4; // one row of four on desktop, 2 × 2 on tablets, stacked on phones
  return (
    <div ref={ref} style={{ display: "grid", gridTemplateColumns: `repeat(${cols},minmax(0,1fr))`, gap: 12, marginBottom: 16 }}>
      <Kpi label={`Breadth · ${k}`} icon="breadth" accent={C.acc}>
        <Duo a={L.length} b={S.length} la="long" lb="short" /><SplitBar a={L.length} b={S.length} />
      </Kpi>
      <Kpi label={`Average SP · ${k}`} icon="avg" accent={C.acc}>
        <Duo a={avg(L)} b={avg(S)} la="long" lb="short" /><DualMeter a={avg(L)} b={avg(S)} />
      </Kpi>
      <Kpi label={`Extreme closes · ${k}`} icon="extreme" accent={C.gold}>
        <Duo a={bull} b={bear} la="▲ bullish" lb="▼ bearish" /><SplitBar a={bull} b={bear} />
      </Kpi>
      <Kpi label={"Advance / decline" + (moving ? " · live" : "")} icon="adv" accent={C.acc}>
        <Duo a={adv} b={dec} la="up" lb="down" /><SplitBar a={adv} b={dec} />
      </Kpi>
    </div>
  );
});

/* ---------- charts ---------- */
function Legend({ items }) {
  const C = useT();
  return (
    <div style={{ display: "flex", gap: 12, alignItems: "center", fontSize: 11.5, fontWeight: 700, color: C.mute }}>
      {items.map(([c, t]) => <span key={t} style={{ display: "inline-flex", alignItems: "center", gap: 6 }}><span style={{ width: 9, height: 9, borderRadius: 3, background: c }} />{t}</span>)}
    </div>
  );
}
const niceMax = (v, step) => Math.max(step, Math.ceil(v / step) * step);
const CH = 240; // both charts use the same height so the two cards line up

// For every finished 5M candle: how many stocks closed strong on the long side (up) and on the short side (down)
const MomentumChart = memo(function MomentumChart({ stocks, n }) {
  const C = useT();
  const [ref, w] = useWidth();
  const [hi, setHi] = useState(null);
  const [thr, setThr] = useState("70");
  const th = +thr;
  const data = useMemo(() => SLOTS.map((sl, i) => {
    if (i >= n) return null;
    let L = 0, S = 0;
    stocks.forEach((s) => { const v = s.sp[sl]; if (v.sp != null && v.sp >= th) (v.side === "L" ? L++ : S++); });
    return { sl, L, S };
  }), [stocks, n, th]);
  const pl = 30, pr = 6, pt = 6, pb = 24;
  const top = Math.max(0, ...data.filter(Boolean).flatMap((d) => [d.L, d.S]));
  const max = niceMax(top, top > 10 ? 5 : 2);
  const iw = Math.max(10, w - pl - pr), ih = CH - pt - pb, mid = pt + ih / 2, half = ih / 2 - 16; // 16px left for value labels
  const bw = iw / SLOTS.length, bwi = Math.min(28, bw * 0.56), y = (v) => (v / max) * half;
  const done = pl + n * bw, d = hi != null ? data[hi] : null;
  return (
    <Card title="Momentum timeline"
      right={<div style={{ display: "flex", alignItems: "center", gap: 14, flexWrap: "wrap" }}><Legend items={[[C.g, "Long"], [C.r, "Short"]]} /><Seg size="sm" value={thr} set={setThr} options={["50", "70", "90"]} labels={{ 50: "≥ 50", 70: "≥ 70", 90: "≥ 90" }} /></div>}>
      <div ref={ref} style={{ position: "relative" }} onMouseLeave={() => setHi(null)}>
        {n === 0 ? <Empty h={CH}>Waiting for the first 5-minute candle (09:20)</Empty> : (
          <svg width={w} height={CH} style={{ display: "block", overflow: "visible" }}>
            {[max, max / 2, -max / 2, -max].map((t) => (
              <g key={t}>
                <line x1={pl} x2={w - pr} y1={mid - y(t)} y2={mid - y(t)} stroke={C.line} />
                <text x={pl - 8} y={mid - y(t) + 3.5} fontSize="10" fill={C.mute} textAnchor="end">{Math.abs(t)}</text>
              </g>
            ))}
            <text x={pl - 8} y={mid + 3.5} fontSize="10" fill={C.mute} textAnchor="end">0</text>
            {n < SLOTS.length && (
              <g>
                <rect x={done + 2} y={pt} width={w - pr - done - 2} height={ih} rx={10} fill={C.soft2} />
                {w - pr - done > 90 && <text x={(done + w - pr) / 2} y={mid + 4} fontSize="11" fontWeight="700" fill={C.mute} textAnchor="middle">Upcoming candles</text>}
              </g>
            )}
            {hi != null && <rect x={pl + hi * bw + 2} y={pt} width={bw - 4} height={ih} rx={8} fill={C.hov} />}
            {data.map((p, i) => {
              if (!p) return null;
              const x = pl + i * bw + (bw - bwi) / 2, cx = x + bwi / 2;
              return (
                <g key={i}>
                  <rect x={x} y={mid - 1 - y(p.L)} width={bwi} height={y(p.L)} rx={4} fill={C.g} style={{ transition: "all .35s" }} />
                  <rect x={x} y={mid + 1} width={bwi} height={y(p.S)} rx={4} fill={C.r} style={{ transition: "all .35s" }} />
                  {bw >= 30 && p.L > 0 && <text x={cx} y={mid - y(p.L) - 6} fontSize="10.5" fontWeight="800" fill={C.g} textAnchor="middle">{p.L}</text>}
                  {bw >= 30 && p.S > 0 && <text x={cx} y={mid + y(p.S) + 14} fontSize="10.5" fontWeight="800" fill={C.r} textAnchor="middle">{p.S}</text>}
                </g>
              );
            })}
            <line x1={pl} x2={done} y1={mid} y2={mid} stroke={C.line2} />
            {SLOTS.map((sl, i) => (bw >= 40 || i % 2 === 0) && (
              <text key={sl} x={pl + (i + 0.5) * bw} y={CH - 6} fontSize="10" textAnchor="middle" fontWeight={i === n - 1 ? 800 : 500} fill={i === n - 1 ? C.acc : i < n ? C.mute : C.line2}>{sl}</text>
            ))}
            {data.map((p, i) => p && <rect key={"h" + i} x={pl + i * bw} y={pt} width={bw} height={ih} fill="transparent" onMouseEnter={() => setHi(i)} />)}
          </svg>
        )}
        {d && (
          <Tip x={pl + (hi + 0.5) * bw}>
            <div style={{ opacity: 0.7 }}>Candle ending {d.sl}</div>
            <div>▲ {d.L} strong long · ▼ {d.S} strong short</div>
            <div>Net {d.L - d.S > 0 ? "+" : ""}{d.L - d.S}</div>
          </Tip>
        )}
      </div>
    </Card>
  );
});

// How the SP values of the selected timeframe are spread, split by side
const Distribution = memo(function Distribution({ stocks, k }) {
  const C = useT();
  const [ref, w] = useWidth(400);
  const [hi, setHi] = useState(null);
  const B = Array.from({ length: 10 }, () => ({ L: 0, S: 0 }));
  let any = 0;
  stocks.forEach((s) => { const v = s.sp[k]; if (v.sp == null) return; any++; const b = Math.min(9, Math.floor(v.sp / 10)); v.side === "L" ? B[b].L++ : B[b].S++; });
  const pl = 30, pr = 6, pt = 18, pb = 24, iw = Math.max(10, w - pl - pr), ih = CH - pt - pb;
  const top = Math.max(0, ...B.map((b) => b.L + b.S)), max = niceMax(top, top > 10 ? 5 : 2);
  const bw = iw / 10, bwi = Math.min(40, bw * 0.62), y = (v) => (v / max) * ih;
  const label = (i) => (i === 9 ? "90–100" : `${i * 10}–${i * 10 + 9}`);
  return (
    <Card title={`SP distribution · ${k}`} right={<Legend items={[[C.g, "Long"], [C.r, "Short"]]} />}>
      <div ref={ref} style={{ position: "relative" }} onMouseLeave={() => setHi(null)}>
        {!any ? <Empty h={CH}>No SP values at {k} yet</Empty> : (
          <svg width={w} height={CH} style={{ display: "block", overflow: "visible" }}>
            {[0, max / 2, max].map((t) => (
              <g key={t}>
                <line x1={pl} x2={w - pr} y1={pt + ih - y(t)} y2={pt + ih - y(t)} stroke={t ? C.line : C.line2} />
                <text x={pl - 8} y={pt + ih - y(t) + 3.5} fontSize="10" fill={C.mute} textAnchor="end">{t}</text>
              </g>
            ))}
            {hi != null && <rect x={pl + hi * bw + 2} y={pt - 16} width={bw - 4} height={ih + 16} rx={8} fill={C.hov} />}
            {B.map((b, i) => {
              const x = pl + i * bw + (bw - bwi) / 2, hl = y(b.L), hs = y(b.S), tot = b.L + b.S;
              return (
                <g key={i}>
                  {b.L > 0 && <rect x={x} y={pt + ih - hl} width={bwi} height={hl} fill={C.g} rx={4} style={{ transition: "all .35s" }} />}
                  {b.S > 0 && <rect x={x} y={pt + ih - hl - hs - (b.L > 0 ? 2 : 0)} width={bwi} height={hs} fill={C.r} rx={4} style={{ transition: "all .35s" }} />}
                  {tot > 0 && <text x={x + bwi / 2} y={pt + ih - hl - hs - 7} fontSize="10.5" fontWeight="800" fill={C.ink} textAnchor="middle">{tot}</text>}
                  {(bw >= 34 || i % 3 === 0 || i === 9) && <text x={x + bwi / 2} y={CH - 6} fontSize="10" fill={C.mute} textAnchor="middle">{bw >= 46 ? label(i) : i * 10}</text>}
                </g>
              );
            })}
            {B.map((b, i) => <rect key={"h" + i} x={pl + i * bw} y={pt} width={bw} height={ih} fill="transparent" onMouseEnter={() => setHi(i)} />)}
          </svg>
        )}
        {hi != null && any > 0 && (
          <Tip x={pl + (hi + 0.5) * bw}>
            <div style={{ opacity: 0.7 }}>SP {label(hi)}</div>
            <div>▲ {B[hi].L} long · ▼ {B[hi].S} short</div>
          </Tip>
        )}
      </div>
    </Card>
  );
});

/* ---------- tables ---------- */
// One table row. memo: a row only re-draws when its own stock, rank or the ranked column changes.
// Hover highlight is done in CSS (.sp-row:hover), so moving the mouse never re-renders React.
const MEDALS = [["#fff1cf", "#a8710a"], ["#eceef5", "#555b73"], ["#fde3d0", "#a4501c"]];
const Row = memo(function Row({ s, i, tf, tcols, cols, regular, showSector }) {
  const C = useT();
  const v = s.sp[tf];
  const own = s.bias || v.side; // the stock's real bias, also in the Long / Short views
  const stripe = v.sp == null ? "transparent" : own === "L" ? C.g : C.r; // side of the stock at a glance
  const medal = MEDALS[i];
  const ch = Math.round((s.chg ?? 0) * 100);
  const stick = (left) => (regular ? { position: "sticky", left, zIndex: 2, alignSelf: "stretch", margin: "-7px 0", padding: "7px 0", boxSizing: "content-box" } : {});
  const sc = regular ? "sp-stick" : undefined;
  return (
    <div className="sp-row"
      style={{ display: "grid", gridTemplateColumns: cols, alignItems: "center", padding: "7px 12px", borderBottom: `1px solid ${C.line}`, fontSize: 13, boxShadow: `inset 3px 0 0 ${stripe}` }}>
      <span className={sc} style={{ display: "flex", alignItems: "center", ...stick(0), ...(regular ? { marginLeft: -12, paddingLeft: 12, boxShadow: `inset 3px 0 0 ${stripe}` } : {}) }}>
        <span style={{ width: 26, height: 26, borderRadius: "50%", display: "inline-flex", alignItems: "center", justifyContent: "center", fontSize: 12, fontWeight: 800, fontVariantNumeric: "tabular-nums", background: medal ? medal[0] : "transparent", color: medal ? medal[1] : C.mute }}>{i + 1}</span>
      </span>
      <span className={sc} style={{ display: "flex", alignItems: "center", gap: 10, fontSize: 13.5, fontWeight: 800, letterSpacing: 0.2, minWidth: 0, ...stick(46) }}>
        <Logo sym={s.sym} />
        <span style={{ display: "flex", flexDirection: "column", minWidth: 0, lineHeight: 1.2 }}>
          <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>{s.sym}</span>
          {s.nifty && <span style={{ fontSize: 9.5, fontWeight: 800, color: C.acc, letterSpacing: 0.6 }}>NIFTY</span>}
        </span>
      </span>
      {showSector && <span style={{ justifySelf: "start", fontSize: 11, fontWeight: 800, letterSpacing: 0.7, color: C.mute, background: C.soft, display: "inline-flex", alignItems: "center", gap: 5, padding: "2px 10px 2px 4px", borderRadius: 999, whiteSpace: "nowrap" }}><SectorLogo name={s.sector} className="h-[18px] w-[18px] shrink-0" />{s.sector}</span>}
      {tcols.map((t) => {
        const cell = s.sp[t];
        const lv = s.live && cell.sp == null && (s.live.key === t || s.live.tf === t) ? s.live.v : null;
        return <span key={t} style={{ textAlign: "center" }}><Pill v={lv || cell} on={t === tf} /></span>;
      })}
      <span style={{ textAlign: "right", fontWeight: 800, fontVariantNumeric: "tabular-nums", color: ch === 0 ? C.mute : ch > 0 ? C.g : C.r }}>{pct(s.chg)}</span>
      <span style={{ textAlign: "center" }}>{v.sp != null && <Bias side={own} />}</span>
    </div>
  );
});

const Table = memo(function Table({ rows, tf, setTf, tcols, regular, follow, liveSlot, showSector }) {
  const C = useT();
  const box = useRef(null);
  const both = useContext(ShowCtx) === "Both"; // two numbers per cell need wider columns
  const CW = both ? 96 : 74;
  useEffect(() => { if (regular && follow && box.current) box.current.scrollLeft = Math.max(0, SLOTS.indexOf(liveSlot) * CW - 280); }, [regular, follow, liveSlot]);
  // Regular: the sector column takes the spare width; without it (one sector picked) the stock and time columns share it
  const cols = `46px ${regular && showSector ? "170px" : "minmax(170px,1.3fr)"} ${showSector ? "minmax(126px,1fr) " : ""}repeat(${tcols.length},${regular ? (showSector ? CW + "px" : `minmax(${CW}px,1fr)`) : both ? "minmax(96px,1fr)" : "minmax(78px,1fr)"}) 84px 56px`;
  const stick = (left) => (regular ? { position: "sticky", left, background: C.soft2, zIndex: 2 } : {});
  const minW = regular ? 46 + 170 + (showSector ? 126 : 0) + tcols.length * CW + 84 + 56 + 24 : 900;
  return (
    <div ref={box} style={{ overflowX: "auto" }}>
      <div style={{ minWidth: minW }}>
        <div style={{ display: "grid", gridTemplateColumns: cols, alignItems: "center", background: C.soft2, borderRadius: 14, padding: "6px 12px", fontSize: 11, color: C.mute, fontWeight: 700, letterSpacing: 0.3 }}>
          <span style={stick(0)}>#</span><span style={stick(46)}>STOCK</span>{showSector && <span>SECTOR</span>}
          {tcols.map((t) => (
            <button key={t} onClick={() => setTf(t)} title={`Rank by ${t}`} style={{ border: 0, cursor: "pointer", padding: "8px 0", borderRadius: 10, fontFamily: font, fontSize: 11.5, fontWeight: 800, background: t === tf ? C.card : "transparent", color: t === tf ? C.acc : C.mute, boxShadow: t === tf ? "0 1px 4px #0002" : "none" }}>
              {t}{t === liveSlot ? <span style={{ color: C.g }}> ●</span> : ""}
            </button>
          ))}
          <span style={{ textAlign: "right" }}>CHG</span><span style={{ textAlign: "center" }}>BIAS</span>
        </div>
        {rows.length === 0 && <div style={{ padding: 36, textAlign: "center", color: C.mute, fontSize: 13 }}>No stocks match these filters.</div>}
        {rows.map((s, i) => <Row key={s.sym} s={s} i={i} tf={tf} tcols={tcols} cols={cols} regular={regular} showSector={showSector} />)}
      </div>
    </div>
  );
});

const sortRows = (a, tf) => [...a].sort((x, y) => (y.sp[tf].sp ?? -1) - (x.sp[tf].sp ?? -1) || x.sym.localeCompare(y.sym));
// a stock counts when its SP reached the level (100 or 0) in ANY timeframe column of the current mode
const hitOf = (s, cols, side, v) => s.sp[cols[0]].side === side && cols.some((t) => s.sp[t].sp === v && !s.sp[t].flat);

// One card per side; each holds its SP 100 and SP 0 counts side by side (tap one to show those stocks)
function LevelCards({ list, tcols, pick, setPick }) {
  const C = useT();
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(320px,1fr))", gap: 10, marginBottom: 14 }}>
      {[["L", "LONG"], ["S", "SHORT"]].map(([sd, name]) => (
        <div key={sd} style={{ border: `1.5px solid ${sd === "L" ? C.gb : C.rb}`, borderRadius: 16, padding: "8px 10px 10px", background: C.card }}>
          <div style={{ margin: "0 0 7px" }}><span style={{ display: "inline-block", padding: "3px 14px", borderRadius: 999, fontSize: 12, fontWeight: 800, letterSpacing: 1.4, lineHeight: 1.3, color: "#fff", background: sd === "L" ? bullGrad : bearGrad }}>{name}</span></div>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
            {[100, 0].map((v) => {
              const bull = (sd === "L") === (v === 100), on = !!pick && pick[0] === sd && pick[1] === v;
              const n = list.filter((x) => hitOf(x, tcols, sd, v)).length;
              return (
                <button key={v} onClick={() => setPick(on ? null : [sd, v])} aria-pressed={on} aria-label={`${name} SP ${v}: ${n} stocks`} title={on ? "Show all stocks again" : `Show only ${name} stocks that hit SP ${v}`}
                  style={{ font: "inherit", fontFamily: font, color: C.ink, cursor: "pointer", textAlign: "left", background: bull ? C.gs : C.rs, border: `${on ? 2 : 1.5}px solid ${bull ? (on ? C.g : C.gb) : on ? C.r : C.rb}`, boxShadow: on ? `0 0 0 3px ${bull ? "#0f9d6a33" : "#e0244f33"}` : "none", borderRadius: 14, padding: "7px 10px", display: "flex", alignItems: "center", gap: 10, boxSizing: "border-box", minWidth: 0 }}>
                  <span style={{ width: 34, height: 34, flex: "none", borderRadius: 10, display: "flex", alignItems: "center", justifyContent: "center", background: bull ? C.gb : C.rb, color: bull ? C.g : C.r }}>
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                      {bull ? <><polyline points="3 17 9 11 13 15 21 7" /><polyline points="15 7 21 7 21 13" /></> : <><polyline points="3 7 9 13 13 9 21 17" /><polyline points="15 17 21 17 21 11" /></>}
                    </svg>
                  </span>
                  <span style={{ display: "flex", flexDirection: "column", flex: 1, minWidth: 0, gap: 2 }}>
                    <span style={{ alignSelf: "flex-start", padding: "1px 10px", borderRadius: 999, fontSize: 12, fontWeight: 800, background: bull ? C.gb : C.rb, color: bull ? C.gt : C.rt }}>SP {v}</span>
                    <span style={{ fontSize: 10.5, color: C.mute, fontWeight: 600 }}>{bull ? "closed at high" : "closed at low"}</span>
                  </span>
                  <span style={{ display: "flex", flexDirection: "column", alignItems: "flex-end", lineHeight: 1 }}>
                    <span style={{ fontSize: 24, fontWeight: 800, fontVariantNumeric: "tabular-nums" }}>{n}</span>
                    <span style={{ fontSize: 9.5, fontWeight: 700, letterSpacing: 1, color: C.mute, marginTop: 3 }}>STOCKS</span>
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      ))}
    </div>
  );
}

/* ---------- views ---------- */
const Master = memo(function Master({ mode, stocks, liveSlot, latestTf, exclude }) {
  const C = useT();
  const regular = mode === "regular", tcols = regular ? SLOTS : TFS;
  const [tf0, setTf] = useState("LIVE");
  const tf = tf0 === "LIVE" ? (regular ? liveSlot : latestTf) : tf0;
  // the ranking moves on by itself when the next timeframe (Standard) or next 5-minute candle (Regular) completes, even if a header was clicked before
  const followKey = regular ? liveSlot : latestTf;
  useEffect(() => { setTf("LIVE"); }, [followKey]);
  const [uni, setUni] = useState("All");
  const [side, setSide] = useState("All");
  const [min, setMin] = useState(0);
  const [q, setQ] = useState("");
  const [pick, setPick] = useState(null);
  const [limit, setLimit] = useState("50");
  const pool = useMemo(() => stocks.filter((s) => !exclude.includes(s.sector) && (uni === "All" || (uni === "Nifty" ? s.nifty : uni === "Non Nifty" ? !s.nifty : !s.nifty && s.liquid)) && (s.sym + " " + s.sector).toLowerCase().includes(q.toLowerCase())), [stocks, uni, q, exclude]);
  const base = useMemo(() => pool.filter((s) => min <= 0 || (s.sp[tf].sp ?? -1) >= min), [pool, min, tf]);
  const view = useMemo(() => (pick ? base.filter((s) => hitOf(s, tcols, pick[0], pick[1])) : base), [base, pick, tcols]);
  // header counts: stocks with an SP at the selected time (changes with time, and follows the Min SP box)
  const known = base.filter((s) => s.sp[tf].sp != null);
  const L = known.filter((s) => s.sp[tf].side === "L").length, S = known.length - L;
  const ranked = useMemo(() => sortRows(view.filter((s) => side === "All" || (s.sp[tf].sp != null && s.sp[tf].side === (side === "Long" ? "L" : "S"))), tf), [view, side, tf]);
  const rows = limit === "All" ? ranked : ranked.slice(0, +limit);
  return (
    <Card title="All other stocks" right={
      <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
        <span style={{ fontSize: 12, fontWeight: 600, color: C.mute, whiteSpace: "nowrap" }}>Showing <b style={{ color: C.ink }}>{rows.length}</b> of {ranked.length}</span>
        <Seg size="sm" value={limit} set={setLimit} options={["50", "100", "All"]} labels={{ 50: "Top 50", 100: "Top 100", All: "All" }} />
      </div>}>
      <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "center", marginBottom: 16 }}>
        <Seg value={uni} set={setUni} options={["All", "Nifty", "Non Nifty", "Non Nifty Liquid"]} />
        <Seg value={side} set={setSide} options={["All", "Long", "Short"]} tone={{ Long: C.g, Short: C.r }} />
        <label style={fld(C)}><span style={flab(C)}>Min SP</span>
          <input type="number" min={0} max={100} value={min} onChange={(e) => setMin(Math.max(0, Math.min(100, +e.target.value || 0)))} style={{ ...fin(C), width: 48 }} />
        </label>
        <label style={{ ...fld(C), flex: 1, minWidth: 220 }}>
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke={C.mute} strokeWidth="2.4" strokeLinecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7" /><line x1="16.5" y1="16.5" x2="21" y2="21" /></svg>
          <input placeholder="Search symbol or sector" value={q} onChange={(e) => setQ(e.target.value)} style={{ ...fin(C), flex: 1, minWidth: 0 }} />
          {q && <button onClick={() => setQ("")} aria-label="Clear search" style={{ border: 0, background: "none", cursor: "pointer", color: C.mute, fontSize: 13 }}>✕</button>}
        </label>
        <span style={{ ...fld(C), gap: 16, background: C.card, fontSize: 12.5, fontWeight: 800, whiteSpace: "nowrap" }}><span style={{ color: C.g }}>▲ {L} long</span><span style={{ color: C.r }}>▼ {S} short</span></span>
      </div>
      <LevelCards list={pool} tcols={tcols} pick={pick} setPick={setPick} />
      <Table rows={rows} tf={tf} setTf={setTf} tcols={tcols} regular={regular} follow={tf0 === "LIVE"} liveSlot={regular ? liveSlot : latestTf} showSector />
    </Card>
  );
});

const SectorView = memo(function SectorView({ mode, stocks, sectorChg, sectors, liveSlot, latestTf, sel, toggleSector }) {
  const C = useT();
  const regular = mode === "regular", tcols = regular ? SLOTS : TFS;
  const [tf0, setTf] = useState("LIVE");
  const tf = tf0 === "LIVE" ? (regular ? liveSlot : latestTf) : tf0;
  const followKey = regular ? liveSlot : latestTf;
  useEffect(() => { setTf("LIVE"); }, [followKey]);
  const [pick, setPick] = useState(null); // tapped card, e.g. ["L", 100]
  const list = stocks.filter((s) => sel.includes(s.sector));
  const shown = pick ? list.filter((s) => hitOf(s, tcols, pick[0], pick[1])) : list;
  // Long stocks first (strongest to weakest), then short stocks (strongest to weakest)
  const sorted = sortRows(shown, tf);
  const rows = [...sorted.filter((s) => s.sp[tf].side === "L"), ...sorted.filter((s) => s.sp[tf].side === "S")];
  const bySector = [...sectors].sort((a, b) => (sectorChg[b] ?? -Infinity) - (sectorChg[a] ?? -Infinity) || a.localeCompare(b));
  return (
    <Card title={`Selected sectors · ${sel.join(", ")}`}>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill,minmax(120px,1fr))", gap: 8, marginBottom: 16 }}>
        {bySector.map((s) => {
          const on = sel.includes(s), ch = sectorChg[s];
          return (
            <button key={s} onClick={() => toggleSector(s)} aria-pressed={on} title={s} style={{ border: 0, cursor: "pointer", fontFamily: font, display: "flex", alignItems: "center", justifyContent: "center", gap: 6, minWidth: 0, padding: "8px 6px", borderRadius: 14, background: on ? C.acc : C.soft, boxShadow: on ? "0 3px 10px #4f46e544" : "none", transition: "background .15s" }}>
              <SectorLogo name={s} className="w-[26px] h-[26px] shrink-0" />
              <span style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 3, minWidth: 0 }}>
                <span style={{ maxWidth: "100%", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", fontSize: 11, fontWeight: 700, letterSpacing: 0.4, color: on ? "#e3e1ff" : C.mute }}>{s}</span>
                <span style={{ fontSize: 14, fontWeight: 800, fontVariantNumeric: "tabular-nums", color: on ? "#fff" : ch == null ? C.mute : Math.round(ch * 100) >= 0 ? C.g : C.r }}>{pct(ch)}</span>
              </span>
            </button>
          );
        })}
      </div>
      <LevelCards list={list} tcols={tcols} pick={pick} setPick={setPick} />
      <Table rows={rows} tf={tf} setTf={setTf} tcols={tcols} regular={regular} follow={tf0 === "LIVE"} liveSlot={regular ? liveSlot : latestTf} showSector={sel.length > 1} />
    </Card>
  );
});

function HowTo({ onClose }) {
  const C = useT();
  // four equal panels of three rows; every row is a marker in a fixed 76px slot, a bold title and one short line
  const panel = (title, rows) => (
    <section style={{ minWidth: 0, borderRadius: 16, background: C.soft2, border: `1px solid ${C.line}`, padding: "12px 16px 6px" }}>
      <h3 style={{ margin: 0, padding: "0 0 10px", fontSize: 12.5, fontWeight: 800, lineHeight: "18px", color: C.acc }}>{title}</h3>
      {rows.map((r, i) => <div key={i} style={{ display: "flex", alignItems: "center", gap: 14, height: 58, borderTop: `1px solid ${C.line}` }}>{r}</div>)}
    </section>
  );
  const row = (el, title, text) => (
    <>
      <span style={{ flex: "none", width: 76, display: "flex", justifyContent: "center" }}>{el}</span>
      <span style={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0 }}>
        <span style={{ fontSize: 13, fontWeight: 700, lineHeight: "18px", color: C.ink }}>{title}</span>
        <span style={{ fontSize: 12, fontWeight: 500, lineHeight: "16px", color: C.mute }}>{text}</span>
      </span>
    </>
  );
  const scale = (title, soft, full) => (
    <span style={{ flex: 1, minWidth: 0 }}>
      <span style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", fontSize: 12, fontWeight: 600, lineHeight: "18px", color: C.mute, marginBottom: 5 }}>
        <span>0 weak</span><b style={{ fontSize: 13, fontWeight: 700, color: C.ink }}>{title}</b><span>100 strong</span>
      </span>
      <span style={{ display: "block", height: 8, borderRadius: 4, background: `linear-gradient(90deg,${soft},${full})` }} />
    </span>
  );
  const lock = (
    <span style={{ width: 32, height: 32, borderRadius: 10, display: "inline-flex", alignItems: "center", justifyContent: "center", background: C.card, color: C.acc }}>
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="5" y="11" width="14" height="9" rx="2.5" /><path d="M8 11V8a4 4 0 0 1 8 0v3" /></svg>
    </span>
  );
  const time = <span style={{ display: "inline-flex", alignItems: "center", gap: 5, height: 28, padding: "0 10px", borderRadius: 999, fontSize: 12.5, fontWeight: 800, color: C.acc, background: C.card, whiteSpace: "nowrap" }}>10:05 <span style={{ color: C.g }}>●</span></span>;
  const dot = <span style={{ width: 5, height: 5, borderRadius: "50%", background: C.mute }} />;
  return (
    <Card title="How to read this page" right={<Chip onClick={onClose} aria-label="Close guide">✕ Close</Chip>} style={{ marginBottom: 16 }}>
      <div style={{ fontSize: 13, lineHeight: "20px", color: C.mute, margin: "-4px 0 14px" }}>
        <b style={{ color: C.ink, fontWeight: 700 }}>SP</b> shows how strong a stock is on its own side. Each column is a time in the first hour, 09:15 to 10:15.
      </div>
      <div className="sp-guide"><div className="sp-guide-grid">
        {panel("SP score", [
          scale("Long", C.gb, C.g),
          scale("Short", C.rb, C.r),
          row(lock, "Locked when final", "% change stays live."),
        ])}
        {panel("Colours", [
          row(<Pill v={{ side: "L", sp: 78 }} on />, "Long stock", "Green values."),
          row(<Pill v={{ side: "S", sp: 64 }} on />, "Short stock", "Red values."),
          row(<DuoPill v={{ side: "L", sp: 62, L: 62, S: 38 }} on />, "Long + Short view", "The stock's own side is filled."),
        ])}
        {panel("Signals and ranking", [
          row(<Pill v={{ side: "L", sp: 100 }} />, "Super bullish", "The strongest Long signal."),
          row(<Pill v={{ side: "S", sp: 100 }} />, "Super bearish", "The strongest Short signal."),
          row(time, "Live column", "Stocks are ranked by this time."),
        ])}
        {panel("Value status", [
          row(<Pill v={{ side: "L", sp: 41, live: true }} />, "Forming now", "Dashed: still updating live."),
          row(<Pill v={{ side: "L", sp: 41, stale: true }} />, "Waiting for price", "Faded: last known value."),
          row(dot, "Not finished yet", "Dot: no value for this time yet."),
        ])}
      </div></div>
    </Card>
  );
}

/* ---------- board ---------- */
const fmtDate = (iso) => {
  if (!iso) return "";
  const d = new Date(iso + "T00:00:00");
  return d.toLocaleDateString("en-IN", { weekday: "short", day: "2-digit", month: "short" });
};

// data: the /api/sp/structure body (or null while loading); theme: "light" | "dark" from the app
export function SpStructureBoard({ data, error, loading, updatedAt, theme = "light" }) {
  const C = THEMES[theme === "dark" ? "dark" : "light"];
  const [help, setHelp] = useState(false);
  const [mode, setMode] = useState("standard");
  const [show, setShow] = useState("Bias"); // Bias | Both
  const [sel, setSel] = useState(["PHARMA"]); // sectors picked at the top; the All stocks table shows the others, so no stock appears twice
  const toggleSector = useCallback((x) => setSel((p) => (p.includes(x) ? (p.length > 1 ? p.filter((y) => y !== x) : p) : [...p, x])), []);

  // the clock runs in India time whatever the viewer's time zone is
  const [sec, setSec] = useState(istSeconds);
  useEffect(() => { const id = setInterval(() => setSec(istSeconds()), 1000); return () => clearInterval(id); }, []);
  const weekend = [0, 6].includes(new Date(Date.now() + 5.5 * 3600 * 1000).getUTCDay()) || isMarketHoliday();

  // heavy derivation only when a new API body arrives (deferred so the clock never waits on the tables)
  const shownData = useDeferredValue(data);
  const parsed = useMemo(() => fromApi(shownData), [shownData]);
  const { sectorChg, sectors, n } = parsed;
  const stocks = parsed.stocks;
  const isToday = !!shownData?.is_today;
  const selOk = useMemo(() => { const v = sel.filter((x) => sectors.includes(x)); return v.length ? v : sectors.slice(0, 1); }, [sel, sectors]);
  const liveSlot = SLOTS[Math.max(0, n - 1)];
  // the latest timeframe the engine has published an SP for
  const latestTf = useMemo(() => [...TFS].reverse().find((tf) => stocks.some((s) => s.sp[tf].sp != null)) ?? "5M", [stocks]);
  const k = mode === "regular" ? liveSlot : latestTf;

  const inFirstHour = !weekend && sec >= OPEN_SEC && sec < OPEN_SEC + 3600;
  const live = isToday && inFirstHour && n < SLOTS.length; // the clock only runs while today's first hour is filling in
  const progress = live ? Math.max(0, Math.min(1, (sec - OPEN_SEC) / 3600)) : n / SLOTS.length;
  const tick = Math.round(progress * SLOTS.length * TPC);
  const MAX = SLOTS.length * TPC;
  const shownClock = live ? hms(sec) : n ? SLOTS[n - 1] + ":00" : "--:--:--";
  // A stock whose 09:15-10:15 candles never reached the backend (a restart
  // inside the first hour) has no SP to show at all. The backend reports how
  // many rows it could fill so the trader is told the board is still being
  // recovered, instead of reading the empty rows as "no setup here".
  const covered = shownData?.covered;
  const total = shownData?.count ?? stocks.length;
  const gapNote = isToday && typeof covered === "number" && total > 0 && covered < total
    ? ` · SP ready for ${covered}/${total} stocks, recovering the rest`
    : "";
  // Stocks whose every finished value is the official one: those are locked for the day. The
  // others still show the live feed's value, for a minute or so after each close.
  const waiting = isToday && n > 0 && typeof shownData?.confirmed === "number" && shownData.confirmed < total;
  const confirming = waiting && n === SLOTS.length;
  const subLine = !shownData ? "" : !isToday ? `Last session · ${fmtDate(shownData.trade_date)}` : (live ? `${n} of ${SLOTS.length} candles done${waiting ? ` · confirming ${shownData.confirmed}/${total}` : ""}` : confirming ? `Today · confirming ${shownData.confirmed}/${total}` : n === SLOTS.length ? "Today · final" : `${n} of ${SLOTS.length} candles`) + gapNote;

  const inSession = !weekend && sec >= 9 * 3600 && sec < 15.5 * 3600;
  const status = !inSession ? ["MARKET CLOSED", C.mute, false, "NSE is open Mon–Fri, 09:15–15:30 IST · showing the last session"]
    : sec < OPEN_SEC ? ["PRE-OPEN", C.gold, false, "Showing the last session until 09:15 IST"]
    : shownData && !isToday ? ["NO DATA TODAY", C.gold, false, "No candles for today yet (holiday or feed delay) · showing the last session"]
    : live && shownData?.feed_delay_s > 30 ? [`FEED ${shownData.feed_delay_s}s BEHIND`, C.gold, true, "Prices are reaching the server late; faded values fill in as they arrive"]
    : sec < OPEN_SEC + 3600 ? ["LIVE", C.g, true, "Updates as each 5-minute candle closes, until 10:15 IST"]
    : isToday && typeof covered === "number" && covered < total ? ["RECOVERING", C.gold, true, "09:15–10:15 is over; the server is still fetching candles it missed"]
    : confirming ? ["CONFIRMING", C.gold, true, "09:15–10:15 is over; the values are being checked against the exchange's official candles, then they are locked"]
    : ["FIRST HOUR DONE", C.acc, false, "All 12 candles of 09:15–10:15 are final"];

  const trackRef = useRef(null);
  const [trackW, setTrackW] = useState(1000); // on a narrow timeline the 5M and 10M labels would overlap, so they are hidden (their dots stay)
  useEffect(() => {
    const el = trackRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => setTrackW(el.clientWidth));
    ro.observe(el); setTrackW(el.clientWidth);
    return () => ro.disconnect();
  }, []);
  const hasData = stocks.length > 0;

  return (
    <T.Provider value={C}>
    <ShowCtx.Provider value={show}>
      <style>{`
        @keyframes spPulse { 0%,100% { opacity: 1 } 50% { opacity: .35 } }
        .sp-root button:focus-visible, .sp-root [role=button]:focus-visible { outline: 2px solid ${C.acc}; outline-offset: 2px; }
        .sp-root ::-webkit-scrollbar { height: 8px; width: 8px }
        .sp-root ::-webkit-scrollbar-thumb { background: ${C.line2}; border-radius: 4px }
        .sp-root input::placeholder { color: ${C.mute} }
        .sp-row, .sp-row .sp-stick { background: ${C.card}; transition: background .12s }
        .sp-guide { container-type: inline-size }
        .sp-guide-grid { display: grid; gap: 12px; grid-template-columns: minmax(0,1fr) }
        @container (min-width: 620px) { .sp-guide-grid { grid-template-columns: repeat(2,minmax(0,1fr)) } }
        @container (min-width: 1200px) { .sp-guide-grid { grid-template-columns: repeat(4,minmax(0,1fr)) } }
        .sp-row { content-visibility: auto; contain-intrinsic-size: auto 49px }
        .sp-row:hover, .sp-row:hover .sp-stick { background: ${C.hov} }
      `}</style>
      <div className="sp-root" style={{ fontFamily: font, color: C.ink }}>
        {/* time bar */}
        <div style={{ background: C.card, border: `1px solid ${C.edge}`, borderRadius: 18, boxShadow: C.shadow, padding: "10px 18px", marginBottom: 16, display: "flex", alignItems: "center", gap: "8px 20px", flexWrap: "wrap" }}>
          <div style={{ display: "flex", flexDirection: "column", minWidth: 128 }}>
            <span style={{ fontSize: 24, lineHeight: 1, fontWeight: 800, fontVariantNumeric: "tabular-nums", letterSpacing: 0.5 }}>{shownClock}</span>
            <span style={{ fontSize: 10.5, color: C.mute, fontWeight: 700, marginTop: 3 }}>{subLine}</span>
          </div>
          <div style={{ flex: "1 1 320px", minWidth: 0, margin: "0 8px" }}>
            <div style={{ position: "relative", height: 20 }}>
              {TFS.map((tf) => {
                const at = AGG[tf] * TPC, hit = n >= AGG[tf];
                if (trackW < 520 && (tf === "5M" || tf === "10M")) return null;
                return (
                  <span key={tf} title={(hit ? "Finished at " : "Finishes at ") + clock(at).slice(0, 5)} style={{ position: "absolute", left: `${(at / MAX) * 100}%`, transform: "translateX(-50%)", fontSize: 10.5, fontWeight: 700, lineHeight: 1.2, whiteSpace: "nowrap", padding: "2px 9px", borderRadius: 999, background: hit ? C.gb : C.soft, color: hit ? C.gt : C.mute }}>{tf}</span>
                );
              })}
            </div>
            <div ref={trackRef} role="progressbar" aria-label="First-hour progress" aria-valuemin={0} aria-valuemax={MAX} aria-valuenow={tick} aria-valuetext={shownClock} style={{ position: "relative", height: 18 }}>
              <div style={{ position: "absolute", left: 0, right: 0, top: 6, height: 6, borderRadius: 3, background: C.soft }} />
              <div style={{ position: "absolute", left: 0, top: 6, height: 6, borderRadius: 3, background: `linear-gradient(90deg,${C.acc},#a855f7)`, width: `${progress * 100}%`, transition: "width 1s linear" }} />
              {TFS.map((tf) => {
                const at = AGG[tf] * TPC, hit = n >= AGG[tf];
                return <span key={tf} style={{ position: "absolute", left: `${(at / MAX) * 100}%`, top: 4, width: 10, height: 10, marginLeft: -5, boxSizing: "border-box", borderRadius: "50%", background: hit ? C.g : C.card, border: `2px solid ${hit ? C.g : C.line2}`, pointerEvents: "none" }} />;
              })}
              <div style={{ position: "absolute", left: `${progress * 100}%`, transition: "left 1s linear", top: 1, width: 16, height: 16, marginLeft: -8, boxSizing: "border-box", borderRadius: "50%", background: C.acc, border: "3px solid #fff", boxShadow: "0 1px 5px #1b1f3b55", pointerEvents: "none" }} />
            </div>
            <div style={{ position: "relative", height: 14 }}>
              {["09:15", "09:30", "09:45", "10:00", "10:15"].map((x, i) => (
                <span key={x} style={{ position: "absolute", left: `${i * 25}%`, transform: "translateX(-50%)", fontSize: 10.5, lineHeight: "14px", color: C.mute, fontVariantNumeric: "tabular-nums" }}>{x}</span>
              ))}
            </div>
          </div>
        </div>

        {/* status + controls */}
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 12, marginBottom: 16 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <span title={status[3]} style={{ display: "inline-flex", alignItems: "center", gap: 7, height: 28, padding: "0 12px", borderRadius: 999, boxSizing: "border-box", background: status[1] + "14", border: `1px solid ${status[1]}33`, fontSize: 11, fontWeight: 700, letterSpacing: 0.6, lineHeight: 1, color: status[1], whiteSpace: "nowrap" }}>
              <span style={{ width: 7, height: 7, borderRadius: "50%", background: status[1], animation: status[2] ? "spPulse 1.2s infinite" : "none" }} />{status[0]}
            </span>
            {updatedAt && <span title="When this page last received data from the server (IST)" style={{ fontSize: 11, fontWeight: 600, color: error ? C.gold : C.mute, fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" }}>Updated {hms((updatedAt / 1000 + 5.5 * 3600) % 86400)}</span>}
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <Seg value={show} set={setShow} options={["Bias", "Both"]} labels={{ Bias: "Bias SP", Both: "Long + Short" }} />
            <Seg value={mode === "standard" ? "Standard" : "Regular"} set={(o) => setMode(o.toLowerCase())} options={["Standard", "Regular"]} />
            <button onClick={() => setHelp((h) => !h)} aria-pressed={help} title="How to read this page" style={{ border: 0, height: 40, padding: "0 14px", display: "inline-flex", alignItems: "center", gap: 7, borderRadius: 14, cursor: "pointer", fontFamily: font, fontSize: 12.5, fontWeight: 700, background: help ? C.acc : C.soft, color: help ? C.accInk : C.mute }}>
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="M9.6 9.3a2.5 2.5 0 0 1 4.8.9c0 1.7-2.4 2.2-2.4 3.6" /><line x1="12" y1="17" x2="12" y2="17.01" /></svg>
              Guide
            </button>
          </div>
        </div>

        {help && <HowTo onClose={() => setHelp(false)} />}

        {!hasData ? (
          loading ? (
            <div style={{ display: "grid", gap: 12 }}>
              {[96, 280, 420].map((h, i) => <div key={i} className="animate-pulse" style={{ height: h, borderRadius: 20, background: C.card, border: `1px solid ${C.edge}` }} />)}
            </div>
          ) : (
            <Card><Empty h={220}>{error || "No SP data from the server yet. It appears once the engine has candles for a session."}</Empty></Card>
          )
        ) : (
          <>
            <KpiStrip stocks={stocks} k={k} moving={isToday && inSession} />
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(min(100%,420px),1fr))", gap: 16, marginBottom: 16 }}>
              <MomentumChart stocks={stocks} n={n} />
              <Distribution stocks={stocks} k={k} />
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
              <SectorView key={"sector-" + mode} mode={mode} stocks={stocks} sectorChg={sectorChg} sectors={sectors} liveSlot={liveSlot} latestTf={latestTf} sel={selOk} toggleSector={toggleSector} />
              <Master key={"all-" + mode} mode={mode} stocks={stocks} liveSlot={liveSlot} latestTf={latestTf} exclude={selOk} />
            </div>
          </>
        )}
      </div>
    </ShowCtx.Provider>
    </T.Provider>
  );
}
