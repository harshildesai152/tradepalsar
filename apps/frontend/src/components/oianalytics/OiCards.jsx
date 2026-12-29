"use client";

import { useEffect, useId, useRef, useState } from "react";
import { hhmm } from "./oiSession";

/* Cards and charts used by both halves of the Stock OI page: OI change of one side, PUT / CALL
   distribution and the intraday movement. They only draw; every figure comes from the backend.
   Colours are the tokens of stockOi.css, also inside the SVGs, so both themes work. */

export const SIDES = {
  put: { name: "PUT", bar: "var(--so-put)", line: "var(--so-put-line)", text: "var(--so-put-text)", soft: "var(--so-put-soft)", chip: "var(--so-put-chip)" },
  call: { name: "CALL", bar: "var(--so-call)", line: "var(--so-call-line)", text: "var(--so-call-text)", soft: "var(--so-call-soft)", chip: "var(--so-call-chip)" },
};
const INK = "var(--so-ink)", MUTE = "var(--so-mute)", GRID = "var(--so-grid)", ZERO = "var(--so-zero)", CARD = "var(--so-card)";

// A feed refreshed every ~5 min (every minute for a stock that is open here) can leave short holes;
// only a gap clearly longer than that means it stopped, and the line breaks there.
export const MAX_JOIN_MIN = 35;

/* ---------- formatting ---------------------------------------------------- */

const trim = (n, d) => String(Number(n.toFixed(d)));
// OI is a number of SHARES (as on Sensibull / NSE quantity). Automatic Cr / L / K: 1.23 Cr, 74.88 L, 5.3 K
export function fmtOI(v, { sign = false } = {}) {
  if (typeof v !== "number" || !Number.isFinite(v)) return "n/a";
  const a = Math.abs(v);
  const body = a >= 1e7 || Number((a / 1e5).toFixed(2)) >= 100 ? `${(a / 1e7).toFixed(2)} Cr`
    : a >= 1e5 || Number((a / 1e3).toFixed(1)) >= 100 ? `${(a / 1e5).toFixed(2)} L`
    : a >= 1e3 || Math.round(a) >= 1000 ? `${trim(a / 1e3, 1)} K` : trim(a, 0);
  return `${body === "0" ? "" : v < 0 ? "-" : sign && v > 0 ? "+" : ""}${body}`;
}
// Full value for tooltips: 1,23,45,678 shares
export const fullOI = (v) => (typeof v === "number" && Number.isFinite(v) ? `${v < 0 ? "-" : ""}${Math.abs(Math.round(v)).toLocaleString("en-IN")} shares` : "n/a");
// A change as % of the PREVIOUS DAY TOTAL OI, never of the current total
export const pcOf = (v, base) => (base > 0 ? (v / base) * 100 : null);
export const fmtPct = (v, d = 1) => {
  if (v == null || !Number.isFinite(v)) return "n/a";
  const r = Number(v.toFixed(d));
  return `${r > 0 ? "+" : ""}${(r === 0 ? 0 : r).toFixed(d)}%`;
};
export const arrow = (s) => (s > 0 ? "\u25B2" : s < 0 ? "\u25BC" : "\u2013");

/* ---------- drawing helpers ------------------------------------------------ */

export function niceStep(raw) {
  const p = Math.pow(10, Math.floor(Math.log10(raw)));
  const f = raw / p;
  return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * p;
}

// The box a chart is drawn in, in real pixels, so its text never scales
export function useBox() {
  const ref = useRef(null);
  const [box, setBox] = useState([0, 0]);
  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    const ro = new ResizeObserver(([e]) => setBox([Math.round(e.contentRect.width), Math.round(e.contentRect.height)]));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, box[0], box[1]];
}

// SVG path through real readings only: straight segments, broken where the feed stopped or a value is missing
export function gapPath(pts, x, y) {
  let d = "", prev = null;
  for (const p of pts) {
    const yv = y(p);
    if (yv == null || !Number.isFinite(yv)) { prev = null; continue; }
    d += `${!prev || p.m - prev.m > MAX_JOIN_MIN ? "M" : "L"}${x(p.m).toFixed(1)},${yv.toFixed(1)}`;
    prev = p;
  }
  return d;
}

// Rounded rectangle with a radius per corner (the flat edge sits on the zero line)
const barPath = (x, y, w, h, t, b) =>
  `M${x + t},${y}H${x + w - t}Q${x + w},${y} ${x + w},${y + t}V${y + h - b}Q${x + w},${y + h} ${x + w - b},${y + h}H${x + b}Q${x},${y + h} ${x},${y + h - b}V${y + t}Q${x},${y} ${x + t},${y}Z`;

// Keeps a tooltip on the side of the pointer that has room
const beside = (x, w) => `translateX(${x > w * 0.55 ? "calc(-100% - 14px)" : "14px"})`;

/* ---------- OI CHANGE OF ONE SIDE: build-up, unwinding and net on one zero line ---------- */
/* d = { prev, buildup, unwinding (negative), net, pct }; every % is of the previous-day total. */

function ChangeBars({ side, d, name }) {
  const S = SIDES[side], id = useId(), v = (k) => `var(--so-${side}-${k})`;
  const [ref, w, boxH] = useBox();
  const [tip, setTip] = useState(null);
  const W = w || 380, top = 8, H = Math.max(236, (boxH || 300) - 44), bottom = top + H, padTop = 62, padBottom = 60, right = 8;
  // No change at all (one snapshot so far, or nothing traded): the zero line stands in the middle
  const flat = !d.buildup && !d.unwinding && !d.net;
  const hi = flat ? 1 : Math.max(0, d.buildup, d.net), lo = flat ? -1 : Math.min(0, d.unwinding, d.net), span = hi - lo || 1;
  const y = (n) => top + padTop + ((hi - n) * (H - padTop - padBottom)) / span, y0 = y(0);
  const step = niceStep(span / 4), ticks = [];
  if (!flat) for (let i = Math.ceil(lo / step - 1e-9); i * step <= hi + 1e-9; i++) if (i) ticks.push(i * step);
  const left = Math.max(40, 16 + 6.6 * Math.max(1, ...ticks.map((t) => fmtOI(t).length))); // labels are never cut
  const plotW = W - left - right, col = plotW / 3, bw = Math.min(92, col * 0.54);
  const bars = [
    { key: "buildup", cap: "Build-up", v: d.buildup, tone: S.text, fill: `url(#${id}b)` },
    { key: "unwinding", cap: "Unwinding", v: d.unwinding, tone: S.text, fill: `url(#${id}h)`, edge: v("h1") },
    { key: "net", cap: "Net", v: d.net, tone: S.text, fill: d.net < 0 ? `url(#${id}n)` : `url(#${id}g)`, edge: d.net < 0 ? v("n1") : undefined },
  ].map((b, i) => {
    const h = Math.max(Math.abs(y(b.v) - y0), 7); // a tiny value stays visible
    return { ...b, h, up: b.key === "unwinding" ? false : b.v >= 0, cx: left + col * (i + 0.5), pct: pcOf(b.v, d.prev) };
  });
  const show = (e, b) => { const box = e.currentTarget.ownerSVGElement.getBoundingClientRect(); setTip({ b, x: e.clientX - box.left, y: e.clientY - box.top }); };
  const fv = col < 95 ? 12 : col < 125 ? 13 : 14.5;

  return (
    <div className="tp2-panel">
      <div className="tp2-gw" ref={ref} onMouseLeave={() => setTip(null)}>
        <svg width={W} height={bottom + 34} viewBox={`0 0 ${W} ${bottom + 34}`} role="img"
          aria-label={`${S.name} OI of ${name}: build-up ${fmtOI(d.buildup, { sign: true })}, unwinding ${fmtOI(d.unwinding)}, net ${fmtOI(d.net, { sign: true })}`}>
          <defs>
            <linearGradient id={`${id}b`} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={S.bar} /><stop offset="1" stopColor={v("n1")} /></linearGradient>
            <linearGradient id={`${id}g`} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={v("d1")} /><stop offset="1" stopColor={v("d2")} /></linearGradient>
            {[["h", "h1", 4.5], ["n", "n1", 5]].map(([k, c, sw]) => (
              <pattern key={k} id={`${id}${k}`} width="9" height="9" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
                <rect width="9" height="9" fill={v("h2")} /><rect width={sw} height="9" fill={v(c)} />
              </pattern>
            ))}
          </defs>
          <rect x={left} y={top} width={plotW} height={y0 - top} rx="8" fill={v("tint")} />
          <rect x={left} y={y0} width={plotW} height={bottom - y0} rx="8" fill={INK} fillOpacity="0.035" />
          {ticks.map((t) => (
            <g key={t}>
              <line x1={left} x2={left + plotW} y1={y(t)} y2={y(t)} stroke={GRID} strokeDasharray="2 5" />
              <text x={left - 8} y={y(t) + 4} textAnchor="end" fontSize="11.5" fill={MUTE}>{fmtOI(t)}</text>
            </g>
          ))}
          {!flat && bars.map((b, i) => {
            const r = Math.min(9, b.h / 2);
            return (
              <g key={b.key} className="tp2-bar-g" opacity={tip && tip.b.key !== b.key ? 0.5 : 1} onMouseEnter={(e) => show(e, b)} onMouseMove={(e) => show(e, b)}>
                <path className="tp-grow" style={{ transformOrigin: `50% ${b.up ? "100%" : "0%"}`, animationDelay: `${i * 0.08}s` }}
                  d={b.up ? barPath(b.cx - bw / 2, y0 - b.h, bw, b.h, r, 0) : barPath(b.cx - bw / 2, y0, bw, b.h, 0, r)}
                  fill={b.fill} stroke={b.edge || "none"} strokeWidth="1.5" />
                <rect x={b.cx - col / 2} y={top} width={col} height={H} fill="transparent" />
              </g>
            );
          })}
          <line x1={left} x2={left + plotW} y1={y0} y2={y0} stroke={ZERO} strokeWidth="1.8" />
          <text x={left - 8} y={y0 + 4} textAnchor="end" fontSize="11.5" fontWeight="700" fill={INK}>0</text>
          {!flat && bars.map((b) => {
            const edge = b.up ? y0 - b.h : y0 + b.h, pill = b.up ? edge - 17 : edge + 17, val = b.up ? edge - 33 : edge + 44;
            const txt = fmtPct(b.pct), pw = txt.length * 6.6 + 14;
            return (
              <g key={b.key} pointerEvents="none">
                <text x={b.cx} y={val} textAnchor="middle" fontSize={fv} fontWeight="800" fill={b.tone}>{b.key === "net" && b.v ? `${arrow(b.v)} ` : ""}{fmtOI(b.v, { sign: true })}</text>
                <rect x={b.cx - pw / 2} y={pill - 9.5} width={pw} height="19" rx="9.5" fill={S.soft} />
                <text x={b.cx} y={pill + 4} textAnchor="middle" fontSize="11" fontWeight="700" fill={b.tone}>{txt}</text>
              </g>
            );
          })}
          {bars.map((b) => <text key={b.key} x={b.cx} y={bottom + 22} textAnchor="middle" fontSize="12.5" fontWeight="700" fill={INK}>{b.cap}</text>)}
        </svg>
        {flat && <div className="tp2-empty" style={{ top: y0 - 46 }}><span>No {S.name} OI change in this range yet</span></div>}
        {tip && (
          <div className="oic-tooltip num" style={{ left: tip.x, top: Math.min(tip.y, bottom - 90), transform: beside(tip.x, W) }}>
            <b>{S.name} OI {tip.b.cap.toLowerCase()}</b>
            <strong>{fmtOI(tip.b.v, { sign: true })}</strong>
            <div>{fullOI(tip.b.v)}</div>
            <div>{fmtPct(tip.b.pct, 2)} of previous day total OI</div>
          </div>
        )}
      </div>
    </div>
  );
}

export function OiChangeCard({ side, d, name, focus, showGross }) {
  const S = SIDES[side], h1 = `var(--so-${side}-h1)`, h2 = `var(--so-${side}-h2)`;
  const gross = d.buildup + Math.abs(d.unwinding), build = gross > 0 ? (d.buildup / gross) * 100 : 0;
  const ghost = { "--mka": h1, "--mkb": h2 };
  const change = `${d.pct ? `${arrow(d.pct)} ` : ""}${fmtPct(d.pct)}`;
  const cell = (label, value, dot, cls = "", style) => (
    <div className={`oic-cell${cls}`} title={typeof value === "number" ? fullOI(value) : undefined}>
      <div className="oic-cell-l">{dot}{label}</div>
      <div className="oic-cell-v" style={style}>{typeof value === "number" ? fmtOI(value, { sign: true }) : value}</div>
    </div>
  );
  return (
    <section className="tp2-card" style={{ "--accent": S.bar, "--txt": S.text, ...(focus ? { boxShadow: `0 0 0 1px ${S.bar}` } : null) }} aria-label={`${S.name} OI change`}>
      <div className="tp2-h">
        <h3 className="tp2-t"><i />{S.name} OI change</h3>
        <div className="tp2-p num">{change}</div>
      </div>
      <ChangeBars side={side} d={d} name={name} />
      {gross > 0 && (
        <>
          <div className="tp2-mix num">
            <span><i className="oic-dot" style={{ "--mk": S.bar }} />Build-up <b>{build.toFixed(1)}%</b></span>
            {showGross && <span title="Gross OI activity: build-up plus unwinding">Gross <b>{fmtOI(gross)}</b></span>}
            <span>Unwinding <b>{(100 - build).toFixed(1)}%</b><i className="oic-dot ghost" style={ghost} /></span>
          </div>
          <div className="tp-comp-bar" style={{ marginTop: 7 }} aria-hidden="true">
            <span style={{ width: `${build}%`, background: `linear-gradient(90deg, var(--so-${side}-n1), ${S.bar})` }} />
            <span style={{ width: `${100 - build}%`, background: `repeating-linear-gradient(135deg, ${h1} 0 5px, ${h2} 5px 10px)` }} />
          </div>
        </>
      )}
      <div className="oic-strip num">
        {cell("Build-up", d.buildup, <i className="oic-dot" style={{ "--mk": S.bar }} />)}
        {cell("Unwinding", d.unwinding, <i className="oic-dot ghost" style={ghost} />)}
        {cell("Net", d.net, null, " net")}
        {cell("Change", change, null, "", { color: S.text })}
      </div>
    </section>
  );
}

/* ---------- DISTRIBUTION: total Bulls (PUT) vs Bears (CALL) OI ------------ */
/* put / call = { total, pct } ; pct = change since the previous close */

export function OiDistribution({ name, put, call, pcr }) {
  const [hot, setHot] = useState(null);
  const total = put.total + call.total, share = total > 0 ? put.total / total : 0;
  const W = 340, H = 220, cx = 170, cy = 110, R = 68, SW = 32, len = 2 * Math.PI * R;
  const gap = put.total > 0 && call.total > 0 ? 3 : 0;
  const segs = [
    { ...SIDES.put, key: "put", title: "Bulls Total OI", val: put.total, share, start: 0 },
    { ...SIDES.call, key: "call", title: "Bears Total OI", val: call.total, share: total > 0 ? 1 - share : 0, start: share },
  ];
  const on = segs.find((s) => s.key === hot);
  const mid = fmtOI(on ? on.val : total);
  // PUT OI up is bullish (green), CALL OI up is bearish (red)
  const good = { put: put.pct >= 0, call: call.pct < 0 };
  return (
    <>
      <div className="oic-dist-panel">
        <div className="tp-legend">{segs.map((s) => <span key={s.key}><i style={{ "--c": s.line }} />{s.title}</span>)}</div>
        <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${name}: PUT OI ${fmtOI(put.total)} versus CALL OI ${fmtOI(call.total)}`} onMouseLeave={() => setHot(null)}>
          <circle cx={cx} cy={cy} r={R} fill="none" stroke="var(--so-line)" strokeWidth={SW} />
          {segs.map((s) => s.share > 0 && (
            <circle key={s.key} className="oic-arc" cx={cx} cy={cy} r={R} fill="none" stroke={s.line} strokeWidth={hot === s.key ? SW + 6 : SW}
              strokeDasharray={`${Math.max(0, len * s.share - gap)} ${len}`} strokeDashoffset={-(s.start * len + gap / 2)}
              transform={`translate(${2 * cx} 0) scale(-1 1) rotate(-90 ${cx} ${cy})`} opacity={hot && hot !== s.key ? 0.5 : 1} onMouseEnter={() => setHot(s.key)} />
          ))}
          {segs.map((s) => {
            if (!(s.share > 0)) return null;
            const th = (s.start + s.share / 2) * 2 * Math.PI, sx = -Math.sin(th), sy = -Math.cos(th), dir = sx >= 0 ? 1 : -1; // mirrored: PUT is on the left
            const r1 = R + SW / 2 + 3, r2 = r1 + 12, px = cx + r2 * sx, py = cy + r2 * sy;
            return (
              <g key={s.key} pointerEvents="none">
                <polyline fill="none" stroke={s.line} strokeOpacity="0.7" points={`${cx + r1 * sx},${cy + r1 * sy} ${px},${py} ${px + dir * 12},${py}`} />
                <text x={px + dir * 17} y={py + 4} fontSize="12" fontWeight="600" fill={INK} textAnchor={dir > 0 ? "start" : "end"}>{(s.share * 100).toFixed(2)}%</text>
              </g>
            );
          })}
          <text x={cx} y={cy - 6} textAnchor="middle" fontSize="11.5" fill={MUTE}>{on ? on.title : "Total OI"}</text>
          <text x={cx} y={cy + 16} textAnchor="middle" fontSize={mid.length > 9 ? 14 : 17} fontWeight="800" fill={on ? on.text : INK}><title>{fullOI(on ? on.val : total)}</title>{mid}</text>
        </svg>
        {pcr != null && <div className="oic-lbl num">PCR {pcr.toFixed(2)}</div>}
      </div>
      <div className="oic-tots num">
        {[["put", "Total Bulls OI", put], ["call", "Total Bears OI", call]].map(([k, title, s]) => (
          <div key={k}>
            <h3 style={{ color: SIDES[k].text }}>{title}</h3>
            <small>{SIDES[k].name} OI</small>
            <span className={`oic-pill ${k}`} title={fullOI(s.total)}>{fmtOI(s.total)}</span>
            {s.pct != null && <span className="oic-chg" style={{ background: good[k] ? SIDES.put.chip : SIDES.call.chip }}>{arrow(s.pct)} {fmtPct(s.pct, 2)}</span>}
          </div>
        ))}
      </div>
    </>
  );
}

/* ---------- INTRADAY MOVEMENT: PUT and CALL OI change through a range ----- */
/* rows = [{ m, put, call }]: net change in shares since the range start, one per real reading.
   prev = { put, call }: previous-day OI, the base of every %. */

function DayRange({ side, vals, times, fmt }) {
  const S = SIDES[side], n = vals.length, last = vals[n - 1];
  let hi = 0, lo = 0;
  for (let i = 1; i < n; i++) { if (vals[i] > vals[hi]) hi = i; if (vals[i] < vals[lo]) lo = i; }
  const pos = (v) => (vals[hi] === vals[lo] ? 50 : ((v - vals[lo]) / (vals[hi] - vals[lo])) * 100);
  const at = pos(last);
  return (
    <div className="s5-rb num">
      <div className="s5-rbh"><span><i style={{ background: S.line }} />{S.name} OI change</span><b style={{ color: S.text }}>{fmt(last)}</b></div>
      <div className="s5-rbt">
        <div className="s5-rbf" style={{ width: `${at}%`, background: S.line }} />
        {vals[lo] < 0 && vals[hi] > 0 && <div className="s5-rb0" style={{ left: `${pos(0)}%` }} title="0" />}
        <div className="s5-rbm" style={{ left: `${at}%`, borderColor: S.line, "--tx": at > 85 ? "calc(-100% + 8px)" : at < 15 ? "-8px" : "-50%" }}><em>at {hhmm(times[n - 1])}</em></div>
      </div>
      <div className="s5-rbl">
        <span>Low <b>{fmt(vals[lo])}</b> at {hhmm(times[lo])}</span>
        <span>Peak <b>{fmt(vals[hi])}</b> at {hhmm(times[hi])}</span>
      </div>
    </div>
  );
}

export function OiMovement({ rows, prev, range, name }) {
  const [ref, w] = useBox();
  const hasPrev = prev.put > 0 && prev.call > 0;
  const [unit, setUnit] = useState("pct");
  const mode = hasPrev ? unit : "oi"; // a % needs the previous-day OI
  const [hov, setHov] = useState(null);

  const conv = (v, k) => (mode === "pct" ? (v / prev[k]) * 100 : v);
  const vals = { put: rows.map((r) => conv(r.put, "put")), call: rows.map((r) => conv(r.call, "call")) };
  const fmt = (v) => (mode === "pct" ? fmtPct(v) : fmtOI(v, { sign: true }));
  const axis = (v) => (v === 0 ? (mode === "pct" ? "0%" : "0") : mode === "pct" ? `${v > 0 ? "+" : ""}${Number(v.toFixed(2))}%` : fmtOI(v, { sign: true }));

  const W = w || 900, H = W < 560 ? 280 : 340, right = W < 560 ? 74 : 88, top = 14, bottom = 32;
  const all = [0, ...vals.put, ...vals.call];
  const pad = (Math.max(...all) - Math.min(...all) || (mode === "pct" ? 1 : 1000)) * 0.08;
  const hi = Math.max(...all) + pad, lo = Math.min(...all) - pad;
  const left = Math.max(50, 16 + 6.8 * Math.max(axis(hi).length, axis(lo).length));
  const plotW = W - left - right, plotH = H - top - bottom, y = (v) => top + ((hi - v) / (hi - lo)) * plotH;
  const t0 = range.from, t1 = Math.max(range.to, t0 + 1), x = (m) => left + ((m - t0) / (t1 - t0)) * plotW;
  const step = niceStep((hi - lo) / 4), yTicks = [];
  for (let k = Math.ceil(lo / step - 1e-9); k * step <= hi + 1e-9; k++) yTicks.push(k * step || 0);
  const mins = t1 - t0, every = mins >= 180 ? 60 : mins >= 90 ? 30 : mins >= 40 ? 15 : mins >= 15 ? 5 : mins >= 6 ? 2 : 1, xTicks = [];
  const keep = Math.max(1, Math.ceil((mins / every + 1) / Math.max(2, Math.floor(plotW / 58)))); // labels never touch
  for (let m = t0; m <= t1; m += every * keep) xTicks.push(m);
  const n = rows.length;
  const pts = (k) => rows.map((r, i) => ({ m: r.m, v: vals[k][i] }));
  const line = (k) => gapPath(pts(k), x, (p) => y(p.v));
  const area = (k) => { // shaded run by run, so a feed gap stays empty
    let d = "", run = [];
    const close = () => { if (run.length) d += `M${x(run[0].m).toFixed(1)},${y(0).toFixed(1)}${run.map((p) => `L${x(p.m).toFixed(1)},${y(p.v).toFixed(1)}`).join("")}L${x(run[run.length - 1].m).toFixed(1)},${y(0).toFixed(1)}Z`; run = []; };
    for (const p of pts(k)) { if (run.length && p.m - run[run.length - 1].m > MAX_JOIN_MIN) close(); run.push(p); }
    close();
    return d;
  };
  const chips = ["put", "call"].map((k) => ({ k, v: vals[k][n - 1], y: y(vals[k][n - 1]) })).sort((a, b) => a.y - b.y);
  if (chips[1].y - chips[0].y < 24) { const mid = (chips[0].y + chips[1].y) / 2; chips[0].y = mid - 12; chips[1].y = mid + 12; }

  const onMove = (e) => {
    const box = e.currentTarget.ownerSVGElement.getBoundingClientRect(), px = e.clientX - box.left, m = t0 + ((px - left) / plotW) * (t1 - t0);
    let i = 0;
    for (let k = 1; k < n; k++) if (Math.abs(rows[k].m - m) < Math.abs(rows[i].m - m)) i = k;
    setHov({ i, x: px, y: e.clientY - box.top });
  };
  const hr = hov && rows[hov.i];
  const times = rows.map((r) => r.m);

  return (
    <div ref={ref}>
      <div className="tp-seg" style={{ marginBottom: 10 }} role="group" aria-label="Value shown">
        <button type="button" aria-pressed={mode === "pct"} disabled={!hasPrev} onClick={() => setUnit("pct")} title={hasPrev ? "OI change as % of the previous-day total" : "Previous-day OI not available"}>Change %</button>
        <button type="button" aria-pressed={mode === "oi"} onClick={() => setUnit("oi")} title="Net OI change in shares">OI change (shares)</button>
      </div>
      <div className="s3-gw" onMouseLeave={() => setHov(null)}>
        <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${name}: PUT OI change ${fmt(vals.put[n - 1])} and CALL OI change ${fmt(vals.call[n - 1])} from ${hhmm(t0)} to ${hhmm(rows[n - 1].m)}`}>
          {yTicks.map((v) => (
            <g key={v}>
              <line x1={left} x2={left + plotW} y1={y(v)} y2={y(v)} stroke={v === 0 ? ZERO : GRID} strokeWidth={v === 0 ? 1.4 : 1} />
              <text x={left - 10} y={y(v) + 4} textAnchor="end" fontSize="11.5" fontWeight={v === 0 ? 700 : 500} fill={v === 0 ? INK : MUTE}>{axis(v)}</text>
            </g>
          ))}
          {xTicks.map((m) => <text key={m} x={x(m)} y={H - 10} textAnchor={m === t0 ? "start" : "middle"} fontSize="11.5" fill={MUTE}>{hhmm(m)}</text>)}
          {["call", "put"].map((k) => <path key={k} d={area(k)} fill={SIDES[k].line} fillOpacity="0.1" />)}
          {["call", "put"].map((k) => <path key={k} d={line(k)} fill="none" stroke={SIDES[k].line} strokeWidth="2.2" strokeLinejoin="round" strokeLinecap="round" />)}
          {["call", "put"].map((k) => <circle key={k} cx={x(rows[n - 1].m)} cy={y(vals[k][n - 1])} r="4" fill={SIDES[k].line} />)}
          {chips.map((c) => (
            <g key={c.k} pointerEvents="none">
              <rect x={left + plotW + 10} y={c.y - 10} width={right - 14} height="20" rx="10" fill={SIDES[c.k].chip} />
              <text x={left + plotW + 10 + (right - 14) / 2} y={c.y + 4} textAnchor="middle" fontSize="11" fontWeight="700" fill="#fff">{fmt(c.v)}</text>
            </g>
          ))}
          {hr && (
            <g pointerEvents="none">
              <line x1={x(hr.m)} x2={x(hr.m)} y1={top} y2={top + plotH} stroke={INK} strokeOpacity="0.45" strokeDasharray="3 3" />
              {["put", "call"].map((k) => <circle key={k} cx={x(hr.m)} cy={y(vals[k][hov.i])} r="4.5" fill={CARD} stroke={SIDES[k].line} strokeWidth="2.4" />)}
            </g>
          )}
          <rect x={left} y={top} width={plotW} height={plotH} fill="transparent" onMouseMove={onMove} onMouseEnter={onMove} />
        </svg>
        {hr && (
          <div className="oic-tooltip num" style={{ left: hov.x, top: Math.max(8, Math.min(hov.y, H - 110)), transform: beside(hov.x, W) }}>
            <b>{hhmm(hr.m)}</b>
            {["put", "call"].map((k) => (
              <div key={k} style={{ color: SIDES[k].text, fontWeight: 700 }} title={fullOI(hr[k])}>{SIDES[k].name} {fmtOI(hr[k], { sign: true })}{prev[k] > 0 ? ` (${fmtPct(pcOf(hr[k], prev[k]))})` : ""}</div>
            ))}
          </div>
        )}
      </div>
      <div className="s5-rbs">
        {["put", "call"].map((k) => <DayRange key={k} side={k} vals={vals[k]} times={times} fmt={fmt} />)}
      </div>
    </div>
  );
}
