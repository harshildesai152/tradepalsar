"use client";

import React, { memo, useState } from "react";
import { Icon, fmtOI, polar } from "./ui";

function CallPutDonut({ t }) {
  const [hov, setHov] = useState(null);
  // Put first (clockwise from the top), then Call — same order as the net split donut.
  const segs = [
    { k: "put", name: "Put OI", pct: Number(t.put_pct) || 0, raw: t.put_oi, color: "var(--put)", a: "var(--putA)", b: "var(--putB)" },
    { k: "call", name: "Call OI", pct: Number(t.call_pct) || 0, raw: t.call_oi, color: "var(--call)", a: "var(--callA)", b: "var(--callB)" },
  ];
  const S = 210, c = S / 2, R = 82, T = 22, gap = 0.04;
  const arc = (a0, a1) => {
    const p = (a) => [c + R * Math.sin(a), c - R * Math.cos(a)];
    const [x0, y0] = p(a0), [x1, y1] = p(a1);
    return `M${x0},${y0}A${R},${R} 0 ${a1 - a0 > Math.PI ? 1 : 0} 1 ${x1},${y1}`;
  };
  let acc = 0;
  const pctTotal = segs[0].pct + segs[1].pct || 100;
  const pcr = Number(t.pcr || 0).toFixed(2);
  return (
    <div style={{ display: "flex", gap: 24, alignItems: "center", flexWrap: "wrap" }}>
      <svg width="200" height="200" viewBox={`0 0 ${S} ${S}`} role="img" style={{ overflow: "visible", flex: "none" }}
        aria-label={`Total OI ${fmtOI(t.total_oi)}: call ${segs[1].pct}%, put ${segs[0].pct}%`}>
        <defs>
          {segs.map((s) => (
            <linearGradient key={s.k} id={`oi-cp-${s.k}`} x1="0" y1="0" x2="1" y2="1">
              <stop offset="0" style={{ stopColor: s.a }} /><stop offset="1" style={{ stopColor: s.b }} />
            </linearGradient>
          ))}
        </defs>
        <circle cx={c} cy={c} r={R} fill="none" stroke="var(--line)" strokeWidth={T} />
        {segs.map((s, i) => {
          const share = (s.pct / pctTotal) * 100;
          const a0 = (acc / 100) * 2 * Math.PI + gap, a1 = ((acc + share) / 100) * 2 * Math.PI - gap;
          acc += share;
          if (share < 0.5) return null;
          const on = hov === i;
          return (
            <path key={s.k} d={arc(a0, a1)} fill="none" stroke={`url(#oi-cp-${s.k})`} strokeWidth={on ? T + 8 : T}
              tabIndex={0} className="dd-seg" opacity={hov !== null && !on ? 0.35 : 1}
              onMouseEnter={() => setHov(i)} onMouseLeave={() => setHov(null)} onFocus={() => setHov(i)} onBlur={() => setHov(null)} />
          );
        })}
        <text x={c} y={c - 14} textAnchor="middle" fontSize="12" fontWeight="600" fill="var(--muted)">
          {hov === null ? "Total OI" : segs[hov].name}
        </text>
        <text x={c} y={c + 13} textAnchor="middle" fontSize="23" fontWeight="800" fill="var(--text)" className="num" letterSpacing="-0.5">
          {hov === null ? fmtOI(t.total_oi) : fmtOI(segs[hov].raw)}
        </text>
        <text x={c} y={c + 33} textAnchor="middle" fontSize="12" fontWeight="700" className="num"
          style={{ fill: hov === null ? "var(--muted)" : segs[hov].color }}>
          {hov === null ? `PCR ${pcr}` : `${segs[hov].pct}% of total`}
        </text>
      </svg>
      <div style={{ flex: 1, minWidth: 220, display: "grid", gap: 10 }}>
        {[segs[1], segs[0]].map((s) => {
          const i = segs.indexOf(s);
          return (
            <div key={s.k} className={`stat cp-stat ${hov === i ? "on" : ""}`} style={{ "--c": s.color }}
              onMouseEnter={() => setHov(i)} onMouseLeave={() => setHov(null)}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <span style={{ fontSize: 12.5, fontWeight: 700 }}><i style={{ display: "inline-block", width: 9, height: 9, borderRadius: 3, background: `linear-gradient(135deg, ${s.a}, ${s.b})`, marginRight: 8 }} />{s.name}</span>
                <span className="num" style={{ color: s.color, fontWeight: 800, fontSize: 13 }}>{s.pct}%</span>
              </div>
              <div className="v num" style={{ fontSize: 20, fontWeight: 800 }}
                title={`${Number(s.raw || 0).toLocaleString("en-IN")} (quantity: lots × lot size)`}>{fmtOI(s.raw)}</div>
              <div style={{ height: 4, borderRadius: 4, background: "var(--line2)", marginTop: 8 }}>
                <div style={{ width: `${s.pct}%`, height: "100%", borderRadius: 4, background: `linear-gradient(90deg, ${s.a}, ${s.b})` }} />
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

// Semi-circular PCR dial (0 – 1.5). The value sits under the pivot so the needle never covers it.
function Gauge({ pcr, id = "g", dim = false }) {
  const cx = 130, cy = 116, R = 96, W = 14, max = 1.5;
  const v = Number.isFinite(pcr) ? pcr : 0;
  const ang = 180 - (Math.min(Math.max(v, 0), max) / max) * 180;
  const [sx, sy] = polar(cx, cy, R, 180), [ex, ey] = polar(cx, cy, R, 0);
  const [vx, vy] = polar(cx, cy, R, ang);
  const [nx, ny] = polar(cx, cy, R - 30, ang);
  const ticks = Array.from({ length: 31 }, (_, i) => 180 - i * 6);
  const scale = [0, 0.5, 1, 1.5];
  return (
    <svg viewBox="0 0 260 176" className="gauge" role="img" aria-label={`PCR ${v.toFixed(2)} on a 0 to 1.5 scale`}>
      <defs>
        <linearGradient id={`oi-gg-${id}`} gradientUnits="userSpaceOnUse" x1={sx - W / 2} y1="0" x2={ex + W / 2} y2="0">
          <stop offset="0" style={{ stopColor: "var(--call)" }} />
          <stop offset=".5" style={{ stopColor: "var(--amber)" }} />
          <stop offset="1" style={{ stopColor: "var(--put)" }} />
        </linearGradient>
      </defs>
      <path d={`M${sx} ${sy} A${R} ${R} 0 0 1 ${ex} ${ey}`} fill="none" stroke="var(--line2)" strokeWidth={W} strokeLinecap="round" />
      <path d={`M${sx} ${sy} A${R} ${R} 0 0 1 ${ex} ${ey}`} fill="none" stroke={`url(#oi-gg-${id})`} strokeWidth={W} strokeLinecap="round" opacity=".22" />
      <path d={`M${sx} ${sy} A${R} ${R} 0 0 1 ${vx} ${vy}`} fill="none" stroke={`url(#oi-gg-${id})`} strokeWidth={W} strokeLinecap="round" opacity={dim ? 0.75 : 1} />
      {ticks.map((a, i) => {
        const [x1, y1] = polar(cx, cy, R - 14, a), [x2, y2] = polar(cx, cy, R - (i % 5 ? 18 : 23), a);
        return <line key={a} x1={x1} y1={y1} x2={x2} y2={y2} stroke="var(--dim)" strokeWidth={i % 5 ? 1 : 1.5} />;
      })}
      {scale.map((s) => {
        const [tx, ty] = polar(cx, cy, R - 34, 180 - (s / max) * 180);
        return <text key={s} x={tx} y={ty + 3.5} textAnchor="middle" fontSize="9.5" fill="var(--muted)" className="num">{s}</text>;
      })}
      <line x1={cx} y1={cy} x2={nx} y2={ny} stroke="var(--text)" strokeWidth="2.6" strokeLinecap="round" className="gauge-needle" />
      <circle cx={cx} cy={cy} r="6.5" fill="var(--solid)" stroke="var(--text)" strokeWidth="2.6" />
      <circle cx={vx} cy={vy} r="5.5" fill="var(--solid)" stroke="var(--text)" strokeWidth="2.2" />
      <text x={cx} y={cy + 40} textAnchor="middle" fontSize="28" fontWeight="800" fill="var(--text)" className="num" letterSpacing="-0.5">{v.toFixed(2)}</text>
      <text x={sx} y={cy + 24} textAnchor="middle" fontSize="11" fontWeight="700" style={{ fill: "var(--call)" }}>Bearish</text>
      <text x={ex} y={cy + 24} textAnchor="middle" fontSize="11" fontWeight="700" style={{ fill: "var(--put)" }}>Bullish</text>
    </svg>
  );
}

function SentimentDials({ pcr, prevPcr, delta }) {
  const hasPrev = Number.isFinite(prevPcr);
  const d = hasPrev && Number.isFinite(delta) ? delta : null;
  return (
    <div className="dials">
      <div className="dial">
        <div className="dial-h">
          <span className="dial-t">Current PCR</span>
          {d !== null && (
            <span className={`dial-chip ${d > 0 ? "up" : d < 0 ? "dn" : ""}`}>
              {d !== 0 && (
                <svg width="9" height="9" viewBox="0 0 10 10" aria-hidden="true">
                  <path d={d > 0 ? "M5 1.5l4 6.5H1z" : "M5 8.5L1 2h8z"} fill="currentColor" />
                </svg>
              )}
              <b className="num">{d > 0 ? "+" : d < 0 ? "−" : ""}{Math.abs(d).toFixed(2)}</b>
              <span>vs prev day</span>
            </span>
          )}
        </div>
        <Gauge pcr={pcr} id="now" />
      </div>
      <div className="dial">
        <div className="dial-h">
          <span className="dial-t">Previous day PCR</span>
        </div>
        {hasPrev ? <Gauge pcr={prevPcr} id="prev" dim /> : <div className="dial-empty">Previous day OI not available</div>}
      </div>
    </div>
  );
}

/** Call vs Put OI donut + Market Sentiment (current and previous-day PCR). */
export const MarketSnapshot = memo(function MarketSnapshot({ totals }) {
  const t = totals || {};
  return (
    <div className="grid2 snap-grid">
      <div className="div-card">
        <div className="snap-h">
          <b>Call vs Put OI</b>
          <span className="muted"><Icon name="info" size={15} /></span>
        </div>
        <CallPutDonut t={t} />
      </div>
      <div className="div-card">
        <div className="snap-h">
          <b>Market Sentiment</b>
          <span className="muted"><Icon name="info" size={15} /></span>
        </div>
        <SentimentDials pcr={Number(t.pcr) || 0} prevPcr={t.prev_pcr == null ? NaN : Number(t.prev_pcr)}
          delta={t.pcr_change == null ? NaN : Number(t.pcr_change)} />
      </div>
    </div>
  );
});
