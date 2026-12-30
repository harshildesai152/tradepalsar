"use client";

import React, { memo, useState } from "react";
import { Icon, fmtOI, polar } from "./ui";

function CallPutDonut({ t }) {
  const [hov, setHov] = useState(null);
  // Put first (clockwise from the top), then Call — same order as the net split donut.
  const segs = [
    { k: "put", name: "Put OI", pct: Number(t.put_pct) || 0, raw: t.put_oi, cls: "put" },
    { k: "call", name: "Call OI", pct: Number(t.call_pct) || 0, raw: t.call_oi, cls: "call" },
  ];
  const S = 210, c = S / 2, R = 82, T = 24, gap = 0.04;
  const arc = (a0, a1) => {
    const p = (a) => [c + R * Math.sin(a), c - R * Math.cos(a)];
    const [x0, y0] = p(a0), [x1, y1] = p(a1);
    return `M${x0},${y0}A${R},${R} 0 ${a1 - a0 > Math.PI ? 1 : 0} 1 ${x1},${y1}`;
  };
  let acc = 0;
  const pctTotal = segs[0].pct + segs[1].pct || 100;
  const pcr = Number(t.pcr || 0).toFixed(2);
  return (
    <div className="cp">
      <svg viewBox={`0 0 ${S} ${S}`} className="cp-donut" role="img"
        aria-label={`Total OI ${fmtOI(t.total_oi)}: call ${segs[1].pct}%, put ${segs[0].pct}%`}>
        <defs>
          <linearGradient id="oi-cp-put" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" className="g-put-0" /><stop offset="1" className="g-put-2" />
          </linearGradient>
          <linearGradient id="oi-cp-call" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" className="g-call-0" /><stop offset="1" className="g-call-2" />
          </linearGradient>
        </defs>
        <circle cx={c} cy={c} r={R} fill="none" stroke="var(--line)" strokeWidth={T} />
        {segs.map((s, i) => {
          const share = (s.pct / pctTotal) * 100;
          const a0 = (acc / 100) * 2 * Math.PI + gap, a1 = ((acc + share) / 100) * 2 * Math.PI - gap;
          acc += share;
          if (share < 0.5) return null;
          const on = hov === i;
          return (
            <path key={s.k} d={arc(a0, a1)} fill="none" stroke={`url(#oi-cp-${s.k})`} strokeWidth={on ? T + 7 : T}
              tabIndex={0} className="dd-seg" opacity={hov !== null && !on ? 0.3 : 1}
              onMouseEnter={() => setHov(i)} onMouseLeave={() => setHov(null)} onFocus={() => setHov(i)} onBlur={() => setHov(null)} />
          );
        })}
        <text x={c} y={c - 16} textAnchor="middle" className="cp-c-l">{hov === null ? "Total OI" : segs[hov].name}</text>
        <text x={c} y={c + 12} textAnchor="middle" className="cp-c-v num">{hov === null ? fmtOI(t.total_oi) : fmtOI(segs[hov].raw)}</text>
        <text x={c} y={c + 33} textAnchor="middle" className={`cp-c-s num ${hov === null ? "" : segs[hov].cls}`}>
          {hov === null ? `PCR ${pcr}` : `${segs[hov].pct}% of total`}
        </text>
      </svg>
      <div className="cp-rows">
        {[segs[1], segs[0]].map((s) => {
          const i = segs.indexOf(s);
          return (
            <div key={s.k} className={`cp-row ${s.cls} ${hov === i ? "on" : ""}`}
              onMouseEnter={() => setHov(i)} onMouseLeave={() => setHov(null)}>
              <span className="cp-row-l"><i />{s.name}</span>
              <b className="cp-row-v num" title={`${Number(s.raw || 0).toLocaleString("en-IN")} (quantity: lots × lot size)`}>{fmtOI(s.raw)}</b>
              <span className="cp-row-p num">{s.pct}%</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

// How the dial is coloured and labelled. The PCR itself comes from the API.
const MAX = 1.5;
const ZONES = [
  { to: 0.7, cls: "bear", name: "Bearish", range: "< 0.70" },
  { to: 1, cls: "flat", name: "Neutral", range: "0.70 – 1.00" },
  { to: MAX, cls: "bull", name: "Bullish", range: "> 1.00" },
];
// 1.00 is still Neutral, as its range says. No PCR (0) belongs to no zone.
const zoneOf = (v) => (v > 0 ? ZONES[v < 0.7 ? 0 : v <= 1 ? 1 : 2] : null);

// Semi-circular PCR dial: today's value on the needle, the previous day's as a hollow marker.
function PcrDial({ pcr, prev }) {
  const CX = 164, CY = 150, R = 116, W = 20;
  const clamp = (v) => Math.min(Math.max(Number(v) || 0, 0), MAX);
  const deg = (v) => 180 - (clamp(v) / MAX) * 180;
  const band = (r, d0, d1) => {
    const [x0, y0] = polar(CX, CY, r, d0), [x1, y1] = polar(CX, CY, r, d1);
    return `M${x0} ${y0}A${r} ${r} 0 0 1 ${x1} ${y1}`;
  };
  const v = clamp(pcr); // where the needle points; the number below stays the real one
  const shown = (Number(pcr) || 0).toFixed(2);
  const hasPrev = Number.isFinite(prev);
  const [nx, ny] = polar(CX, CY, R - 42, deg(v));
  const [kx, ky] = polar(CX, CY, R, deg(v));
  const [px, py] = hasPrev ? polar(CX, CY, R, deg(prev)) : [0, 0];
  const [plx, ply] = hasPrev ? polar(CX, CY, R + 19, deg(prev)) : [0, 0];
  const zone = zoneOf(pcr);
  const bands = ZONES.map((z, i) => {
    const start = i === 0 ? 0 : ZONES[i - 1].to;
    return {
      cls: z.cls,
      dim: band(R, deg(start), deg(z.to)),
      lit: v > start ? band(R, deg(start), deg(Math.min(z.to, v))) : null,
    };
  });
  return (
    <svg viewBox="0 0 328 232" className="pcr-dial" role="img"
      aria-label={`PCR ${shown}, ${zone?.name || "no data"}${hasPrev ? `, previous day ${Number(prev).toFixed(2)}` : ""}`}>
      {bands.map((b) => <path key={b.cls} d={b.dim} className={`pz pz-${b.cls}`} strokeWidth={W} fill="none" strokeLinecap="butt" />)}
      {bands.map((b) => (b.lit ? <path key={`${b.cls}-on`} d={b.lit} className={`pz-on pz-${b.cls}`} strokeWidth={W} fill="none" strokeLinecap="butt" /> : null))}
      {[0, 0.25, 0.5, 0.75, 1, 1.25, 1.5].map((s) => {
        const major = (s * 2) % 1 === 0;
        const [x1, y1] = polar(CX, CY, R - W / 2 - 2, deg(s));
        const [x2, y2] = polar(CX, CY, R - W / 2 - (major ? 8 : 5), deg(s));
        return <line key={s} x1={x1} y1={y1} x2={x2} y2={y2} className="pz-tick" />;
      })}
      {[0, 0.5, 1, MAX].map((s) => {
        const [tx, ty] = polar(CX, CY, R - W / 2 - 20, deg(s));
        return <text key={s} x={tx} y={ty + 4} textAnchor="middle" className="pz-scale num">{s.toFixed(1)}</text>;
      })}
      {hasPrev && (
        <g className="pz-prev">
          <circle cx={px} cy={py} r="7" />
          <text x={plx} y={ply + 4} textAnchor="middle" className="pz-prev-l num">{Number(prev).toFixed(2)}</text>
        </g>
      )}
      <line x1={CX} y1={CY} x2={nx} y2={ny} className="pz-needle" />
      <circle cx={CX} cy={CY} r="6.5" className="pz-pivot" />
      <circle cx={kx} cy={ky} r="6.5" className={`pz-knob pz-${zone?.cls || "none"}`} />
      <text x={CX} y={CY + 52} textAnchor="middle" className="pz-val num">{shown}</text>
      {zone && <text x={CX} y={CY + 74} textAnchor="middle" className={`pz-zone pz-${zone.cls}`}>{zone.name}</text>}
    </svg>
  );
}

function SentimentDials({ pcr, prevPcr, delta }) {
  const hasPrev = Number.isFinite(prevPcr);
  const d = hasPrev && Number.isFinite(delta) ? delta : null;
  const zone = zoneOf(pcr)?.cls;
  return (
    <div className="pcr">
      <div className="pcr-top">
        <span className="pcr-cap">Current PCR</span>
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
      <PcrDial pcr={pcr} prev={hasPrev ? prevPcr : NaN} />
      <dl className="pcr-zones">
        {ZONES.map((z) => (
          <div key={z.cls} className={`pz-key pz-${z.cls} ${zone === z.cls ? "on" : ""}`}>
            <dt><i />{z.name}</dt>
            <dd className="num">{z.range}</dd>
          </div>
        ))}
      </dl>
      <p className="pcr-foot">
        {hasPrev
          ? <>Hollow marker is the previous day&apos;s close at <b className="num">{Number(prevPcr).toFixed(2)}</b>.</>
          : "Previous day's PCR isn't stored for this expiry yet."}
      </p>
    </div>
  );
}

/** Call vs Put OI donut + Market Sentiment (PCR dial, with the previous day marked). */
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
