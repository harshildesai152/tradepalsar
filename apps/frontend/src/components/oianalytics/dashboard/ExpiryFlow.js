"use client";

import React, { memo, useState } from "react";
import { Icon, fmtPct, fmtSignedOI, niceMax, useWidth } from "./ui";

const SIDES = {
  put: {
    name: "Put", color: "var(--put)", a: "var(--putA)", b: "var(--putB)",
    build: { tag: "Long build", note: "New long positions added" },
    unwind: { tag: "Long unwind", note: "Long positions reduced" },
  },
  call: {
    name: "Call", color: "var(--call)", a: "var(--callA)", b: "var(--callB)",
    build: { tag: "Short build", note: "New short positions added" },
    unwind: { tag: "Short covering", note: "Short positions reduced" },
  },
};
const cap = (s) => s[0].toUpperCase() + s.slice(1);
const fmtCrAxis = (v) => {
  const n = +v.toFixed(2);
  return n === 0 ? "0" : `${n} Cr`;
};

// Rounded only at the data end, square on the zero baseline.
const barPath = (x, y0, w, h, up, r = 6) => {
  r = Math.min(r, h, w / 2);
  if (up) {
    const t = y0 - h;
    return `M${x},${y0}V${t + r}Q${x},${t} ${x + r},${t}H${x + w - r}Q${x + w},${t} ${x + w},${t + r}V${y0}Z`;
  }
  const b = y0 + h;
  return `M${x},${y0}V${b - r}Q${x},${b} ${x + r},${b}H${x + w - r}Q${x + w},${b} ${x + w},${b - r}V${y0}Z`;
};

function OIBridge({ side, d, scaleMax, baseLbl }) {
  const m = SIDES[side];
  const max = scaleMax > 0 ? scaleMax : 1;
  const pct = (v) => Math.max(0, (v / max) * 100);
  const prevW = pct(d.prevVal), buildW = pct(d.buildUpVal), unwindW = pct(d.unwindVal);
  const curX = Math.min(100, pct(d.currentVal));
  return (
    <section className="bridge" aria-label={`${m.name} OI bridge: ${baseLbl ? `at ${baseLbl}` : "previous"} ${d.prev}, plus ${d.buildUp} build up, minus ${d.unwind} unwinding, equals ${d.current}`}>
      <div className="bridge-head">
        <span className="bridge-title">OI bridge</span>
        <span className="bridge-now">Now <b className="num">{d.current}</b></span>
      </div>
      <div className="bridge-track">
        <div className="bridge-seg" style={{ left: 0, width: `${prevW}%` }} />
        <div className="bridge-seg build" style={{ left: `calc(${prevW}% + 2px)`, width: `max(0px, calc(${buildW}% - 2px))` }} />
        <div className="bridge-seg unwind" style={{ left: `${Math.max(0, prevW + buildW - unwindW)}%`, width: `max(3px, ${unwindW}%)` }} />
        <div className="bridge-mark" style={{ left: `${prevW}%` }} />
        <div className="bridge-mark now" style={{ left: `${curX}%` }} />
      </div>
      <dl className="bridge-legend">
        <div><dt><i className="sw-prev" />{baseLbl ? `At ${baseLbl}` : "Prev"}</dt><dd className="num">{d.prev}</dd></div>
        <div><dt><i className="sw-build" />Build up</dt><dd className="num build">+{d.buildUp}</dd></div>
        <div><dt><i className="sw-unwind" />Unwinding</dt><dd className="num">−{d.unwind}</dd></div>
      </dl>
    </section>
  );
}

function ChangeBarCard({ side, d, bridgeMax, baseLbl }) {
  const m = SIDES[side];
  const [ref, w] = useWidth();
  const [hov, setHov] = useState(null);
  // b leaves room under the deepest unwinding bar for its value chip, so the
  // chip never runs into the "Put unwinding" label below it.
  const H = 222, pad = { l: 46, r: 6, t: 22, b: 82 };
  const iw = Math.max(160, w - pad.l - pad.r), ih = H - pad.t - pad.b;

  const step = niceMax((d.buildUpVal + d.unwindVal) / 5);
  const top = Math.max(step, Math.ceil(d.buildUpVal / step) * step);
  const bottom = -Math.max(1, Math.ceil(d.unwindVal / step)) * step;
  const y = (v) => pad.t + ((top - v) / (top - bottom)) * ih;
  const ticks = [];
  for (let v = bottom; v <= top + 1e-9; v += step) ticks.push(+v.toFixed(4));

  const band = iw / 2, bw = Math.min(64, band * 0.4);
  const bars = [
    { key: "build", lbl: `${m.name} build up`, v: d.buildUpVal, txt: `+${d.buildUp}`, pct: d.buildUpPct, ...m.build },
    { key: "unwind", lbl: `${m.name} unwinding`, v: -d.unwindVal, txt: `−${d.unwind}`, pct: d.unwindPct, ...m.unwind },
  ];
  const y0 = y(0);
  const gid = `oi-g-${side}`, hid = `oi-h-${side}`;

  return (
    <article className={`cc cc-${side}`} style={{ "--c": m.color, "--ca": m.a, "--cb": m.b }}>
      <header className="cc-hero cc-hero-split">
        <div className="cc-lead">
          <div className="cc-top">
            <span className="cc-dot" />
            <span className="cc-name">{m.name} OI change</span>
          </div>
          <div className="cc-big">
            <span className="cc-num num">{d.net}</span>
            <span className="cc-chip num">{d.netPct}</span>
          </div>
        </div>
        <div className="cc-total">
          <span>Total {m.name} OI</span>
          <b className="num">{d.current}</b>
        </div>
      </header>

      <div ref={ref} className="measure cc-chart" style={{ position: "relative", overflow: "visible" }}>
        <svg width="100%" height={H} viewBox={`0 0 ${w} ${H}`} style={{ display: "block" }} role="img"
          aria-label={`${m.name} build up ${d.buildUp}, unwinding ${d.unwind}`}>
          <defs>
            <linearGradient id={gid} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" style={{ stopColor: m.a }} />
              <stop offset="1" style={{ stopColor: m.b }} />
            </linearGradient>
            <linearGradient id={hid} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" style={{ stopColor: m.a, stopOpacity: 0.55 }} />
              <stop offset="1" style={{ stopColor: m.b, stopOpacity: 0.22 }} />
            </linearGradient>
            <pattern id={`${hid}-s`} width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(135)">
              <line x1="0" y1="0" x2="0" y2="7" stroke="#fff" strokeOpacity=".28" strokeWidth="2.2" />
            </pattern>
          </defs>
          {ticks.map((t) => (
            <g key={t}>
              {t !== 0 && <line x1={pad.l - 5} x2={pad.l} y1={y(t)} y2={y(t)} stroke="var(--muted)" strokeOpacity=".45" />}
              <text x={pad.l - 10} y={y(t) + 4} textAnchor="end" fontSize="11" fill="var(--muted)" className="num">{t === 0 ? "0" : fmtCrAxis(t)}</text>
            </g>
          ))}
          {bars.map((b, i) => {
            const cx = pad.l + band * i + band / 2;
            const up = b.v >= 0;
            const h = Math.max(up ? 3 : 6, Math.abs(y(b.v) - y0));
            const labelY = up ? y0 - h - 8 : y0 + h + 18;
            const chipW = b.txt.length * 7.6 + 30;
            return (
              <g key={b.key} tabIndex={0} className="cc-hit" onMouseEnter={() => setHov(i)} onMouseLeave={() => setHov(null)}
                onFocus={() => setHov(i)} onBlur={() => setHov(null)} aria-label={`${b.lbl} ${b.txt}, ${b.pct}`}>
                <rect x={pad.l + band * i + 6} y={pad.t - 10} width={band - 12} height={ih + 20} rx="12"
                  className="cc-band" opacity={hov === i ? 1 : 0} />
                {up ? (
                  <>
                    <path d={barPath(cx - bw / 2, y0, bw, h, true)} fill={`url(#${gid})`} className="cc-rise" />
                    <text x={cx} y={labelY} textAnchor="middle" fontSize="13" fontWeight="800" className="num" fill="var(--text)">{b.txt}</text>
                  </>
                ) : (
                  <g className="cc-drop">
                    <path d={barPath(cx - bw / 2, y0, bw, h, false, 5)} fill={`url(#${hid})`} />
                    <path d={barPath(cx - bw / 2, y0, bw, h, false, 5)} fill={`url(#${hid}-s)`} />
                    <path d={barPath(cx - bw / 2 + 0.75, y0, bw - 1.5, h - 0.75, false, 4.5)} fill="none" style={{ stroke: m.color }} strokeWidth="1.5" strokeOpacity=".9" />
                    <g transform={`translate(${cx - chipW / 2}, ${y0 + h + 5})`}>
                      <rect width={chipW} height="22" rx="11" className="cc-chip-bg" style={{ stroke: m.color }} />
                      <path d="M12 8.5l4 5 4-5z" style={{ fill: m.color }} />
                      <text x={chipW / 2 + 7} y="15.5" textAnchor="middle" fontSize="12" fontWeight="800" className="num" fill="var(--text)">{b.txt}</text>
                    </g>
                  </g>
                )}
                <text x={cx} y={H - 28} textAnchor="middle" fontSize="12.5" fontWeight="700" fill="var(--text)" className="cc-xl">{cap(b.lbl)}</text>
                <text x={cx} y={H - 10} textAnchor="middle" fontSize="12" fontWeight="700" className="num" style={{ fill: up ? m.color : "var(--muted)" }}>({b.pct})</text>
              </g>
            );
          })}
          <line x1={pad.l} x2={pad.l} y1={y(top)} y2={y(bottom)} stroke="var(--muted)" strokeOpacity=".35" />
          <line x1={pad.l} x2={pad.l + iw} y1={y0} y2={y0} stroke="var(--text)" strokeOpacity=".5" strokeWidth="1.5" />
        </svg>

        {hov !== null && (() => {
          const b = bars[hov];
          const cx = pad.l + band * hov + band / 2;
          return (
            <div className="cc-tip" style={hov === 0
              ? { left: cx + bw / 2 + 12, top: pad.t }
              : { left: Math.max(8, Math.min(cx - 105, w - 222)), top: pad.t }}>
              <div className="cc-tip-h"><span style={{ background: hov === 0 ? `linear-gradient(${m.a}, ${m.b})` : `repeating-linear-gradient(135deg, rgba(255,255,255,.3) 0 1.5px, transparent 1.5px 4px), linear-gradient(color-mix(in srgb, ${m.color} 55%, transparent), color-mix(in srgb, ${m.color} 22%, transparent))`, boxShadow: `inset 0 0 0 1.5px ${m.color}` }} />{cap(b.lbl)}</div>
              <div className="cc-tip-v num">{b.txt}</div>
              <div className="cc-tip-r"><span>{baseLbl ? `Change vs ${baseLbl} total` : "Change vs prev total"}</span><b className="num">{b.pct}</b></div>
              <div className="cc-tip-n">{b.tag}: {b.note.toLowerCase()}</div>
            </div>
          );
        })()}
      </div>

      <OIBridge side={side} d={d} scaleMax={bridgeMax} baseLbl={baseLbl} />
    </article>
  );
}

// Put / call share of net OI added and the combined net change — all from the API.
function NetSplitDonut({ put, call, net, baseLbl }) {
  const segs = [
    { k: "put", ...SIDES.put, pct: Number(net?.put_share_pct) || 0, d: put },
    { k: "call", ...SIDES.call, pct: Number(net?.call_share_pct) || 0, d: call },
  ];
  const [hov, setHov] = useState(null);
  const S = 220, c = S / 2, R = 86, T = 22, gap = 0.04;
  const arc = (a0, a1) => {
    const p = (a) => [c + R * Math.sin(a), c - R * Math.cos(a)];
    const [x0, y0] = p(a0), [x1, y1] = p(a1);
    return `M${x0},${y0}A${R},${R} 0 ${a1 - a0 > Math.PI ? 1 : 0} 1 ${x1},${y1}`;
  };
  let acc = 0;
  return (
    <article className="cc cc-split" style={{ "--c": "var(--accent)" }}>
      <header className="cc-hero">
        <div className="cc-top">
          <span className="cc-name">Net OI change split</span>
        </div>
        <div className="split-stats">
          {[segs[1], segs[0]].map((s) => {
            const i = segs.indexOf(s);
            return (
              <div key={s.k} className={`split-stat ${hov === i ? "on" : ""}`} style={{ "--ca": s.a, "--cb": s.b }}
                onMouseEnter={() => setHov(i)} onMouseLeave={() => setHov(null)}>
                <span className="split-lbl"><i />{s.name}</span>
                <span className="split-pct num">{s.pct.toFixed(2)}<small>%</small></span>
              </div>
            );
          })}
        </div>
        <div className="split-bar" aria-hidden="true">
          {[segs[1], segs[0]].map((s) => <div key={s.k} style={{ width: `${s.pct}%`, background: `linear-gradient(90deg, ${s.a}, ${s.b})` }} />)}
        </div>
      </header>

      <div className="split-body">
        <svg viewBox={`0 0 ${S} ${S}`} className="split-donut" role="img"
          aria-label={`Share of net OI added: put ${segs[0].pct.toFixed(2)}%, call ${segs[1].pct.toFixed(2)}%`}>
          <defs>
            {segs.map((s) => (
              <linearGradient key={s.k} id={`oi-dg-${s.k}`} x1="0" y1="0" x2="1" y2="1">
                <stop offset="0" style={{ stopColor: s.a }} /><stop offset="1" style={{ stopColor: s.b }} />
              </linearGradient>
            ))}
          </defs>
          <circle cx={c} cy={c} r={R} fill="none" stroke="var(--line)" strokeWidth={T} />
          {segs.map((s, i) => {
            const a0 = (acc / 100) * 2 * Math.PI + gap, a1 = ((acc + s.pct) / 100) * 2 * Math.PI - gap;
            acc += s.pct;
            if (s.pct < 0.5) return null; // nothing added on this side
            const on = hov === i;
            return (
              <path key={s.k} d={arc(a0, a1)} fill="none" stroke={`url(#oi-dg-${s.k})`} strokeWidth={on ? T + 8 : T}
                tabIndex={0} className="dd-seg" opacity={hov !== null && !on ? 0.35 : 1}
                onMouseEnter={() => setHov(i)} onMouseLeave={() => setHov(null)} onFocus={() => setHov(i)} onBlur={() => setHov(null)} />
            );
          })}
          <text x={c} y={c - 16} textAnchor="middle" fontSize="12" fontWeight="600" fill="var(--muted)">Net change</text>
          <text x={c} y={c + 12} textAnchor="middle" fontSize="23" fontWeight="800" fill="var(--text)" className="num" letterSpacing="-0.5">{fmtSignedOI(net?.total || 0)}</text>
          <text x={c} y={c + 32} textAnchor="middle" fontSize="12" fontWeight="700" fill="var(--muted)" className="num">{fmtPct(net?.total_pct || 0)} {baseLbl ? `vs ${baseLbl}` : "vs prev"}</text>
        </svg>
      </div>

      <div className="dd-tot">
        {segs.map((s, i) => (
          <button key={s.k} type="button" className={`dd-tile ${hov === i ? "on" : ""}`} onMouseEnter={() => setHov(i)} onMouseLeave={() => setHov(null)}
            onFocus={() => setHov(i)} onBlur={() => setHov(null)} style={{ "--c": s.color, "--ca": s.a, "--cb": s.b }}>
            <span className="dd-tile-l"><i />Net {s.name.toLowerCase()} change</span>
            <span className="dd-tile-v"><b className="num">{s.d.net}</b><small className="num">{s.d.netPct}</small></span>
          </button>
        ))}
      </div>
    </article>
  );
}

function FlowTable({ ex }) {
  const { put, call } = ex;
  const rows = [
    { key: "prev", op: "", label: ex.baseLbl ? "Start total" : "Prev total", sub: ex.baseLbl ? `OI at ${ex.baseLbl}` : "Previous day close", v: (d) => d.prev, n: (d) => d.prevVal },
    { key: "build", op: "+", label: "Build up", sub: "Positions added", v: (d) => `+${d.buildUp}`, p: (d) => d.buildUpPct, n: (d) => d.buildUpVal },
    { key: "unwind", op: "−", label: "Unwinding", sub: "Positions removed", v: (d) => `−${d.unwind}`, p: (d) => d.unwindPct, n: (d) => d.unwindVal },
    { key: "current", op: "=", label: "Current total", sub: ex.baseLbl ? "Start + net change" : "Prev + net change", v: (d) => d.current, n: (d) => d.currentVal },
    { key: "net", op: "Δ", label: "Net change", sub: "Build up − unwinding", v: (d) => d.net, p: (d) => d.netPct, n: (d) => Math.abs(d.netVal) },
  ];
  const cell = (r, d, side) => {
    const max = Math.max(r.n(put), r.n(call)) || 1;
    const w = Math.max(r.key === "unwind" ? 3 : 1, (r.n(d) / max) * 100);
    return (
      <div className={`ft-cell ${side}`} role="cell">
        <div className="ft-val">
          <b className="num">{r.v(d)}</b>
          {r.p && <span className={`ft-pct num ${r.key === "unwind" ? "mute" : ""}`}>{r.p(d)}</span>}
        </div>
        <div className="ft-bar"><span className={r.key} style={{ width: `${w}%` }} /></div>
      </div>
    );
  };
  return (
    <div className="ft-wrap" role="table" aria-label={`${ex.label} OI change table`}>
      <div className="ft-row ft-head" role="row">
        <div role="columnheader">Metric</div>
        <div role="columnheader" className="ft-h put"><i />Put OI</div>
        <div role="columnheader" className="ft-h call"><i />Call OI</div>
      </div>
      {rows.map((r) => (
        <div key={r.key} className={`ft-row ft-${r.key}`} role="row">
          <div className="ft-metric" role="rowheader">
            <span className="ft-op num">{r.op}</span>
            <div><b>{r.label}</b><small>{r.sub}</small></div>
          </div>
          {cell(r, put, "put")}
          {cell(r, call, "call")}
        </div>
      ))}
    </div>
  );
}

/** OI change vs previous day: put / call cards with OI bridge, net split, table view. */
export const ExpiryFlow = memo(function ExpiryFlow({ ex }) {
  const [view, setView] = useState("chart");
  const bridgeMax = Math.max(ex.put.prevVal + ex.put.buildUpVal, ex.call.prevVal + ex.call.buildUpVal);
  return (
    <div className="xflow">
      <div className="xflow-h">
        <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
          <b style={{ fontSize: 18, fontWeight: 800, letterSpacing: "-.02em" }}>{ex.label}</b>
          <span className="tag">{ex.tag || "EXPIRY"}</span>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
          <span className="muted" style={{ fontSize: 12.5, display: "flex", alignItems: "center", gap: 6 }}>{ex.windowLbl ? `OI change ${ex.windowLbl}` : "OI change vs previous day"} <Icon name="info" size={14} /></span>
          <div className="seg" role="tablist" aria-label="View">
            <button type="button" role="tab" aria-selected={view === "chart"} className={view === "chart" ? "on" : ""} onClick={() => setView("chart")}>Chart</button>
            <button type="button" role="tab" aria-selected={view === "table"} className={view === "table" ? "on" : ""} onClick={() => setView("table")}>Table</button>
          </div>
        </div>
      </div>
      {!ex.baselineKnown && (
        <div className="exp-note">
          <Icon name="info" size={15} />
          <span>Previous day&apos;s closing OI isn&apos;t stored for this expiry yet, so changes vs the previous day show as 0.</span>
        </div>
      )}
      {view === "chart" ? (
        <div className="xgrid">
          <ChangeBarCard side="put" d={ex.put} bridgeMax={bridgeMax} baseLbl={ex.baseLbl} />
          <ChangeBarCard side="call" d={ex.call} bridgeMax={bridgeMax} baseLbl={ex.baseLbl} />
          <NetSplitDonut put={ex.put} call={ex.call} net={ex.net} baseLbl={ex.baseLbl} />
        </div>
      ) : <FlowTable ex={ex} />}
    </div>
  );
});
