"use client";

import React, { useState, useEffect, useLayoutEffect, useRef, useMemo } from 'react';
import { num, fmt, timeOf, atmIdx } from '../utils/buildupEngine';
import { attachScrollFix } from '../utils/scrollFix';

const SIDES = [
  ['call', 'Call'],
  ['put', 'Put'],
  ['split', 'Split'],
  ['net', 'Net', 'Net = Put − Call (green: put build-up leads, red: call build-up leads)'],
  ['total', 'Total', 'Total = Put + Call (overall OI added or cut, no direction)'],
];
const BUCKETS = [
  [1, '3M'],
  [5, '15M'],
  [10, '30M'],
  [15, '45M'],
  [20, '1H'],
];
const RANGES = [
  [5, '±5'],
  [10, '±10'],
  [15, '±15'],
  [22, 'All'],
];

/* ---------- Spike highlighting (display only) ----------
 * Every cell keeps the exact value and % it showed before. This layer only
 * decides how loudly a cell is drawn, so unusual OI jumps stand out:
 *   jump    = that cell's OI change as a % of the strike's 09:15 OI
 *             (how far the shown "% since open" moved in this column)
 *   usual   = the strike's typical jump over the day (per bucket), or the
 *             typical jump across strikes in that column (since open)
 *   size    = the change against the column's median change
 * Spike = big jump AND far above usual AND real size. Strikes with tiny
 * opening OI never go past "Active", since their % is noise.
 */
const SENS = {
  low: { P: [8, 12, 20], R: [1.5, 2.5, 4], S: [1, 1.6] },
  med: { P: [6, 9, 14], R: [1.3, 2, 3], S: [1, 1.4] },
  high: { P: [4, 6, 9], R: [1.15, 1.6, 2.2], S: [0.8, 1.1] },
};
const SENS_OPTS = [
  ['low', 'Low'],
  ['med', 'Medium'],
  ['high', 'High'],
];
const TIER_NAME = ['Normal', 'Active', 'Strong', 'Spike'];

const median = (a) => {
  if (!a.length) return 0;
  const s = [...a].sort((x, y) => x - y);
  const m = s.length >> 1;
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
};
const clampN = (x, a, b) => Math.max(a, Math.min(b, x));

function scoreGrid({ D, cols, rows, cumM, minutes, sens, val, missing, afterGap, full }) {
  const cfg = SENS[sens] || SENS.med;
  const cells = { c: {}, p: {}, n: {}, t: {} };
  const meta = [];
  const sides = ['c', 'p', 'n', 't'];
  rows.forEach((i) => sides.forEach((sd) => (cells[sd][i] = [])));
  const o0C = D.oiC?.[0] || [];
  const o0P = D.oiP?.[0] || [];
  let maxC = 0,
    maxP = 0;
  for (let i = 0; i < (D.n || 0); i++) {
    if ((o0C[i] || 0) > maxC) maxC = o0C[i] || 0;
    if ((o0P[i] || 0) > maxP) maxP = o0P[i] || 0;
  }
  const open = D.openKnown;

  for (let j = 1; j < cols.length; j++) {
    const c = cols[j];
    const gone = missing(c);
    const absV = [];
    const absP = { c: [], p: [], n: [], t: [] };
    rows.forEach((i) => {
      const cv = val('c', i, c),
        pv = val('p', i, c);
      const bc = o0C[i] || 0,
        bp = o0P[i] || 0;
      const mk = (v, base, max) => ({ v, base, max, gone, pct: open && base > 0 ? (v / base) * 100 : null });
      const o = {
        c: mk(cv, bc, maxC),
        p: mk(pv, bp, maxP),
        n: mk(pv - cv, bc + bp, maxC + maxP),
        t: mk(pv + cv, bc + bp, maxC + maxP),
      };
      sides.forEach((sd) => {
        cells[sd][i][j] = o[sd];
        if (!gone && o[sd].pct != null) absP[sd].push(Math.abs(o[sd].pct));
      });
      if (!gone) absV.push(Math.abs(cv), Math.abs(pv));
    });
    const mins = cumM ? Math.max(3, 3 * c.b) : minutes;
    meta[j] = {
      gm: Math.max(median(absV), 1),
      mp: { c: median(absP.c), p: median(absP.p), n: median(absP.n), t: median(absP.t) },
      sc: clampN(Math.sqrt(mins / 15), 0.6, 3),
    };
  }

  // The strike's usual jump: median over complete, real, gap-free columns.
  const typ = { c: {}, p: {}, n: {}, t: {} };
  if (!cumM)
    sides.forEach((sd) =>
      rows.forEach((i) => {
        const a = [];
        for (let j = 1; j < cols.length; j++) {
          const o = cells[sd][i][j];
          if (full(cols[j]) && !o.gone && !afterGap(j) && o.pct != null) a.push(Math.abs(o.pct));
        }
        typ[sd][i] = a.length >= 3 ? median(a) : null;
      })
    );

  const [P1, P2, P3] = cfg.P;
  const [R1, R2, R3] = cfg.R.map((x) => (cumM ? x * 1.5 : x));
  const [S2, S3] = cfg.S;
  sides.forEach((sd) =>
    rows.forEach((i) => {
      for (let j = 1; j < cols.length; j++) {
        const o = cells[sd][i][j];
        const m = meta[j];
        if (o.gone || !o.v) {
          o.tier = 0;
          o.r = 0;
          continue;
        }
        const usual = Math.max((cumM ? null : typ[sd][i]) ?? m.mp[sd], 0.25);
        const a = o.pct == null ? 0 : Math.abs(o.pct);
        const s = Math.abs(o.v) / m.gm;
        o.r = a / usual;
        let tier = (a >= P1 * m.sc && o.r >= R1) || s >= 2.5 ? 1 : 0;
        if (a >= P2 * m.sc && o.r >= R2 && s >= S2) tier = 2;
        if (a >= P3 * m.sc && o.r >= R3 && s >= S3) tier = 3;
        if (o.pct == null || o.base < 0.02 * o.max) tier = Math.min(tier, 1);
        o.tier = tier;
      }
    })
  );
  return {
    get: (sd, i, j) => cells[sd]?.[i]?.[j],
    thr: (j) => cfg.P.map((x) => x * (meta[j] ? meta[j].sc : 1)),
    R: [R1, R2, R3],
  };
}

const Bolt = ({ s = 10 }) => (
  <svg viewBox="0 0 12 12" width={s} height={s} aria-hidden="true" className="bolt">
    <path d="M7 .8 2 7h3.2L4.6 11.2 10 4.8H6.6L7 .8z" fill="currentColor" />
  </svg>
);

const CSS = `
.hmx .hm{overflow:auto;max-height:min(680px,76vh);border:1px solid var(--line2);border-radius:12px;background:var(--surface);overscroll-behavior-x:contain;overscroll-behavior-y:auto;scrollbar-gutter:stable;-webkit-overflow-scrolling:touch;touch-action:pan-x pan-y;will-change:scroll-position;contain:paint;outline:none}
.hmx .hm:focus-visible{box-shadow:0 0 0 2px color-mix(in srgb,var(--accent) 55%,transparent)}
.hmx .hm.panning{cursor:grabbing;user-select:none}
/* keep the frame rate steady while the grid is moving */
.hmx .hm.scrolling tbody{pointer-events:none}
.hmx .hm.scrolling .hc,.hmx .hm.scrolling .tt{transition:none!important}
.hmx .hm.scrolling .hc::before,.hmx .hm.scrolling .hc.fresh{animation:none!important}
.hmx table.hmt{border-collapse:separate;border-spacing:0;font:500 11.5px/1 var(--mono);font-variant-numeric:tabular-nums;--cw:94px;--kw:168px;isolation:isolate}
.hmx table.hmt.wide{--cw:184px}
.hmx .hmt th,.hmx .hmt td{height:52px;min-width:var(--cw);padding:0 6px;text-align:center;white-space:nowrap;border-bottom:1px solid var(--line2);border-right:0;background:var(--surface)}
.hmx .hmt thead th{position:sticky;top:0;z-index:6;height:32px;color:var(--muted);font-weight:500;border-right:1px solid var(--line2)}
.hmx .hmt thead tr.sp th{top:32px;font-size:10.5px;color:var(--faint)}
.hmx .hmt thead tr.cp th{top:64px;font-size:10.5px;font-weight:600}
.hmx .hmt th.sp2{padding:0}
.hmx .hmt th.sp2 div{display:grid;grid-template-columns:1fr 1fr;gap:8px;height:auto;padding:0 8px}
.hmx .hmt th.sp2 span{display:block;padding:0;text-align:center}
.hmx .hmt th.k{position:sticky;left:0;z-index:4;width:var(--kw);min-width:var(--kw);max-width:var(--kw);padding:0;text-align:left;border-right:1px solid var(--line);cursor:pointer}
.hmx .hmt thead th.k{z-index:8;padding:0 12px;cursor:default}
.hmx .hmt th.base,.hmx .hmt td.base{position:sticky;left:var(--kw);z-index:4;box-shadow:inset -2px 0 0 var(--faint),8px 0 10px -8px rgba(0,0,0,.35);border-right:0}
.hmx .hmt thead th.base{z-index:8}
.hmx .kc{display:flex;align-items:center;gap:6px;width:var(--kw);height:51px;padding:0 12px;overflow:hidden;font:600 12.5px var(--mono);color:var(--ink)}
.hmx .hmt th.k.hl,.hmx .hmt tbody tr:hover th.k{background:color-mix(in srgb,var(--accent) 10%,var(--surface))}
.hmx .hmt th.k.sel{background:color-mix(in srgb,var(--accent) 16%,var(--surface))}
.hmx .hmt th.hl{background:color-mix(in srgb,var(--accent) 12%,var(--surface))}
.hmx .kc .wt{font:600 9.5px var(--sans);padding:2px 5px;border-radius:4px;margin:0;flex:none}
.hmx .kc .wt .s{display:none}
.hmx .kc .sr{margin-left:auto;display:inline-flex;align-items:center;gap:1px;color:var(--amber);font:700 10px var(--sans);flex:none}
.hmx .bh{margin-left:5px}
.hmx .spk-n{display:inline-flex;align-items:center;gap:2px;margin-left:5px;padding:1px 5px;border-radius:99px;background:color-mix(in srgb,var(--amber) 18%,transparent);color:var(--amber);font:700 9.5px var(--sans);vertical-align:1px}
.hmx .bolt{flex:none}
.hmx .hmt td{padding:5px;position:static}
.hmx .two{display:grid;grid-template-columns:1fr 1fr;gap:7px}
.hmx .hc{--rgb:var(--ink-rgb);--tc:var(--muted);position:relative;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2px;width:100%;min-height:40px;padding:4px 8px 6px;border-radius:10px;line-height:1.2;transition:transform .15s,box-shadow .15s,background .15s}
.hmx .hc .pv{font:600 12.5px var(--mono);letter-spacing:-.01em;color:var(--ink);white-space:nowrap}
.hmx .hc .pp{font:600 10.5px var(--mono);letter-spacing:-.01em;color:var(--muted);white-space:nowrap}
.hmx .hc .ar{font-size:8px;margin-right:4px;opacity:.9;vertical-align:1px}
.hmx .hc .bolt{margin-right:3px;vertical-align:-1px}
.hmx .hc.cr{--rgb:var(--call-rgb);--tc:var(--call)}
.hmx .hc.cg{--rgb:var(--put-rgb);--tc:var(--put)}
.hmx .hc.ca{--rgb:var(--acc-rgb);--tc:var(--accent)}
.hmx .hc.cu{--rgb:var(--unw-rgb);--tc:var(--unwind)}
.hmx .hc.z,.hmx .hc.miss{background:transparent!important;box-shadow:none!important}
.hmx .hc.z .pv,.hmx .hc.miss .pv{color:var(--faint)}
.hmx .hc.b0{min-height:34px;background:rgba(var(--rgb),.09)}
.hmx .hc.b0 .pv{color:var(--tc)}
.hmx .hc.classic{background:rgba(var(--rgb),var(--a))}
.hmx .hc.classic .pp{color:color-mix(in srgb,var(--ink) 72%,transparent)}
.hmx .hc.classic.hi .pv{color:var(--on-solid)}
.hmx .hc.classic.hi .pp{color:color-mix(in srgb,var(--on-solid) 85%,transparent)}
.hmx .hc.t0{background:rgba(var(--ink-rgb),.035)}
.hmx .hc.t0 .pv{color:var(--muted);font-weight:500}
.hmx .hc.t0 .ar{color:var(--tc);opacity:.75}
.hmx .hc.t0 .pp{font-weight:500}
.hmx .hc.t1{background:rgba(var(--rgb),.11)}
.hmx .hc.t1 .pv{color:var(--tc)}
.hmx .hc.t1 .pp{color:color-mix(in srgb,var(--tc) 85%,var(--ink))}
.hmx .hc.t2{background:rgba(var(--rgb),.2);box-shadow:inset 0 0 0 1.5px rgba(var(--rgb),.75)}
.hmx .hc.t2 .pv{color:var(--tc);font-weight:700}
.hmx .hc.t2 .pp{color:var(--tc);font-weight:650}
.hmx .hc.t3{z-index:1;overflow:hidden;background:linear-gradient(140deg,rgba(var(--rgb),1),rgba(var(--rgb),.78));box-shadow:0 0 0 1.5px rgba(var(--rgb),1),0 6px 18px -4px rgba(var(--rgb),.8);transform:scale(1.06)}
.hmx .hc.t3 .pv{color:var(--on-solid);font-weight:700}
.hmx .hc.t3 .pp{color:var(--on-solid);font-weight:700;opacity:.92}
.hmx .hc.t3::before{content:"";position:absolute;inset:0;border-radius:inherit;background:linear-gradient(115deg,transparent 35%,rgba(255,255,255,.38) 50%,transparent 65%);background-size:260% 100%;animation:hmx-sheen 3.2s ease-in-out infinite;pointer-events:none}
.hmx .hc.fresh{overflow:visible;animation:hmx-pulse 1.7s ease-out infinite}
.hmx .hc.fresh::before{display:none}
.hmx .hc .mt{position:absolute;left:10px;right:10px;bottom:3px;height:2px;border-radius:2px;background:rgba(var(--rgb),.16);overflow:hidden}
.hmx .hc .mt i{display:block;height:100%;background:var(--tc);border-radius:2px}
.hmx .hc.flash{animation:hmx-flash 1.5s ease-out}
.hmx .hmt td:hover .hc:not(.t3):not(.miss){box-shadow:inset 0 0 0 1.5px rgba(var(--rgb),.5)}
.hmx .hmt td.atc .hc{outline:1.5px dashed rgba(var(--ink-rgb),.55);outline-offset:1px}
@keyframes hmx-pulse{0%{box-shadow:0 0 0 1.5px rgba(var(--rgb),1),0 0 0 0 rgba(var(--rgb),.65)}100%{box-shadow:0 0 0 1.5px rgba(var(--rgb),1),0 0 0 11px rgba(var(--rgb),0)}}
@keyframes hmx-sheen{0%{background-position:150% 0}55%,100%{background-position:-60% 0}}
@keyframes hmx-flash{0%,35%{outline:3px solid var(--accent);outline-offset:3px}100%{outline:3px solid transparent;outline-offset:10px}}
.hmx .radar{border:1px solid color-mix(in srgb,var(--amber) 28%,var(--line2));border-radius:12px;padding:12px 14px;margin-bottom:12px;background:linear-gradient(180deg,color-mix(in srgb,var(--amber) 7%,var(--surface)),var(--surface) 80%)}
.hmx .radar-h{display:flex;align-items:center;justify-content:space-between;gap:8px 16px;flex-wrap:wrap;margin-bottom:8px}
.hmx .radar-t{display:flex;align-items:center;gap:10px;font-weight:650;font-size:13.5px}
.hmx .radar-t small{display:block;font-weight:400;color:var(--muted);font-size:12px}
.hmx .radar-ic{width:30px;height:30px;border-radius:9px;display:grid;place-items:center;flex:none;color:var(--on-solid);background:linear-gradient(140deg,var(--amber),color-mix(in srgb,var(--amber) 70%,var(--call)));box-shadow:0 4px 12px -4px var(--amber)}
.hmx .radar-list{display:flex;gap:10px;overflow-x:auto;padding:9px 2px 6px;align-items:center;overscroll-behavior-x:contain;scroll-snap-type:x proximity;-webkit-overflow-scrolling:touch}
.hmx .radar-list>*{scroll-snap-align:start}
.hmx .radar-list.panning{cursor:grabbing;user-select:none}
.hmx .spk{--rgb:var(--ink-rgb);--tc:var(--ink);flex:none;position:relative;display:grid;grid-template-columns:1fr auto;gap:1px 14px;align-items:center;text-align:left;border:1px solid rgba(var(--rgb),.45);background:linear-gradient(140deg,rgba(var(--rgb),.17),rgba(var(--rgb),.04));border-radius:11px;padding:8px 12px;min-width:170px;cursor:pointer;transition:transform .12s,box-shadow .12s,border-color .12s}
.hmx .spk:hover{transform:translateY(-1px);border-color:rgba(var(--rgb),.95);box-shadow:0 6px 16px -8px rgba(var(--rgb),.8)}
.hmx .spk.cr{--rgb:var(--call-rgb);--tc:var(--call)}
.hmx .spk.cg{--rgb:var(--put-rgb);--tc:var(--put)}
.hmx .spk.ca{--rgb:var(--acc-rgb);--tc:var(--accent)}
.hmx .spk.cu{--rgb:var(--unw-rgb);--tc:var(--unwind)}
.hmx .spk .k{font:600 12.5px var(--mono);white-space:nowrap;color:var(--ink)}
.hmx .spk .sd{font:700 10px var(--sans);color:var(--tc);margin-left:6px}
.hmx .spk .pc{grid-row:span 2;font:700 17px var(--mono);color:var(--tc);letter-spacing:-.02em;white-space:nowrap}
.hmx .spk .pc small{display:block;font:600 9px var(--sans);color:var(--muted);text-align:right;letter-spacing:0}
.hmx .spk .tm{font:11px var(--mono);color:var(--muted);white-space:nowrap}
.hmx .spk .nw{position:absolute;top:-8px;right:10px;font:700 9px var(--sans);letter-spacing:.03em;background:var(--tc);color:var(--on-solid);padding:1px 6px;border-radius:99px;box-shadow:0 0 0 2px var(--surface)}
.hmx .radar-more{flex:none;font-size:12px;color:var(--muted);padding:0 6px}
.hmx .radar-empty{color:var(--muted);font-size:12px;padding:2px}
.hmx .legend .lg{display:inline-flex;align-items:center;gap:6px}
.hmx .legend .hc{width:auto;min-height:20px;padding:1px 8px;transform:none;animation:none;display:inline-flex}
.hmx .legend .hc::before{display:none}
/* column totals (sticky footer, styled like the segment tabs) */
.hmx .hmt tfoot td,.hmx .hmt tfoot th{position:sticky;bottom:0;z-index:6;height:60px;padding:6px 5px;background:var(--surface2);border-top:2px solid var(--line);border-bottom:0}
.hmx .hmt tfoot th.k{z-index:9;padding:0;cursor:default}
.hmx .hmt tfoot td.base{z-index:9;background:var(--surface2)}
.hmx .kc.tk{flex-direction:column;align-items:flex-start;justify-content:center;gap:2px;height:59px}
.hmx .kc.tk .tl{font:700 12.5px var(--sans);letter-spacing:.01em;color:var(--ink)}
.hmx .kc.tk .ts{font:500 10.5px var(--sans);color:var(--muted)}
.hmx .tt{--rgb:var(--ink-rgb);--tc:var(--ink);display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2px;width:100%;min-height:44px;padding:4px 8px;border-radius:9px;background:var(--surface);box-shadow:0 0 0 1px var(--line),0 1px 2px rgba(0,0,0,.07);line-height:1.2}
.hmx .tt.cr{--rgb:var(--call-rgb);--tc:var(--call)}
.hmx .tt.cg{--rgb:var(--put-rgb);--tc:var(--put)}
.hmx .tt.ca{--rgb:var(--acc-rgb);--tc:var(--accent)}
.hmx .tt.cu{--rgb:var(--unw-rgb);--tc:var(--unwind)}
.hmx .tt .pv{font:700 12.5px var(--mono);letter-spacing:-.01em;color:var(--tc);white-space:nowrap}
.hmx .tt .pp{font:600 10.5px var(--mono);letter-spacing:-.01em;color:var(--muted);white-space:nowrap}
.hmx .tt .ar{font-size:8px;margin-right:4px;vertical-align:1px}
.hmx .tt.z .pv{color:var(--faint)}
.hmx .tt.b{background:rgba(var(--rgb),.08)}
.hmx .hmt tfoot td:hover .tt{box-shadow:0 0 0 1.5px rgba(var(--rgb),.6),0 1px 2px rgba(0,0,0,.07)}
@media(max-width:700px){
  .hmx .hm{max-height:min(560px,70vh)}
  .hmx table.hmt{--kw:112px;--cw:88px}
  .hmx table.hmt.wide{--cw:170px}
  .hmx .hmt th.base,.hmx .hmt td.base{position:static;box-shadow:none}
  .hmx .kc{padding:0 8px;gap:4px}
  .hmx .kc .wt .l{display:none}
  .hmx .kc .wt .s{display:inline}
  .hmx .kc .sr{display:none}
}
@media (prefers-reduced-motion: reduce){.hmx .hc,.hmx .spk{animation:none!important;transition:none!important}.hmx .hc::before{animation:none!important}}
`;

export function HeatmapSection({ D, S, setS, showTip, hideTip, onToggleLeg }) {
  const containerRef = useRef(null);
  const radarRef = useRef(null);
  const pinned = useRef(true);
  const flashTimer = useRef(null);
  const [activeCol, setActiveCol] = useState(null);
  const [activeRow, setActiveRow] = useState(null);
  const [view, setView] = useState('spikes');
  const [sens, setSens] = useState('med');
  const [flash, setFlash] = useState(null);

  const ok = !!(D && D.NB);
  const t = ok ? Math.max(0, Math.min(S.t ?? 0, D.NB - 1)) : 0;
  const n = S.bn || 5;
  const cumM = S.metric === 'cum';
  const range = S.range || 10;

  const cols = useMemo(() => {
    const out = [{ base: true, a: 0, b: 0 }];
    if (!ok) return out;
    for (let s = 1; s <= t; s += n) out.push({ a: s, b: Math.min(s + n - 1, t) });
    return out;
  }, [ok, t, n]);

  const ai = ok ? atmIdx(D, t) : 0;
  const lo = Math.max(0, ai - range);
  const hi = ok ? Math.min((D.n || 1) - 1, ai + range) : -1;
  const rows = useMemo(() => {
    const r = [];
    for (let i = hi; i >= lo; i--) r.push(i);
    return r;
  }, [hi, lo]);

  // A column with no stored bucket is "no data", not "no change".
  const missing = (c) => !c.base && !!D?.real && !D.real.slice(c.a, c.b + 1).some(Boolean);
  // A per-bucket column right after a "no data" column also holds the change
  // that happened during that gap (it is measured from the last stored value).
  const afterGap = (j) => S.metric !== 'cum' && j > 1 && !missing(cols[j]) && missing(cols[j - 1]);
  const gapStart = (j) => {
    let k = j - 1;
    while (k > 1 && missing(cols[k - 1])) k--;
    return cols[k];
  };
  const full = (c) => c.b - c.a + 1 === n && c.b !== D?.liveSlot;

  const val = (side, i, c) => {
    if (!D || !c) return 0;
    const cc = side === 'c' ? D.cC : D.cP;
    if (!cc || !cc.length) return 0;
    const safeB = Math.max(0, Math.min(c.b ?? 0, (D.NB || 1) - 1));
    const safeA = Math.max(0, Math.min(Math.max(0, (c.a ?? 1) - 1), (D.NB || 1) - 1));
    const safeI = Math.max(0, Math.min(i ?? 0, (D.n || 1) - 1));
    const valB = cc[safeB]?.[safeI] ?? 0;
    const valA = c.a > 0 && cc[safeA] ? cc[safeA][safeI] ?? 0 : 0;
    return S.metric === 'cum' ? valB : valB - valA;
  };

  const grid = useMemo(
    () => (ok ? scoreGrid({ D, cols, rows, cumM, minutes: n * 3, sens, val, missing, afterGap, full }) : null),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [D, cols, rows, cumM, n, sens, ok]
  );

  const wide = S.side === 'split';
  const sdList = wide
    ? ['c', 'p']
    : S.side === 'call'
    ? ['c']
    : S.side === 'put'
    ? ['p']
    : S.side === 'total'
    ? ['t']
    : ['n'];
  const lastJ = cols.length - 1;

  // Spikes in view: newest first, then by size of the jump.
  const spk = useMemo(() => {
    const list = [];
    const colN = {};
    const rowN = {};
    let strong = 0;
    if (grid)
      rows.forEach((i) => {
        for (let j = 1; j < cols.length; j++)
          sdList.forEach((sd) => {
            const o = grid.get(sd, i, j);
            if (!o) return;
            if (o.tier === 2) strong++;
            if (o.tier === 3) {
              list.push({ i, j, sd, o });
              colN[j] = (colN[j] || 0) + 1;
              rowN[i] = (rowN[i] || 0) + 1;
            }
          });
      });
    list.sort((a, b) => b.j - a.j || Math.abs(b.o.pct) - Math.abs(a.o.pct));
    return { list, strong, colN, rowN };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [grid, rows, cols, S.side]);

  // Keep the newest column in view, but only while the user hasn't scrolled away from it.
  const onScroll = () => {
    const el = containerRef.current;
    if (el) pinned.current = el.scrollLeft + el.clientWidth >= el.scrollWidth - 32;
  };
  useLayoutEffect(() => {
    const el = containerRef.current;
    if (el && pinned.current) el.scrollLeft = el.scrollWidth;
  }, [D, t, S.bn, S.range, S.side, S.metric, view]);
  // Smooth scrolling for the grid and the spike rail: hand the wheel back to
  // the page when the box is at its limit, allow drag-panning sideways, and
  // keep hover tooltips from floating while the box moves.
  useEffect(() => {
    const quiet = { onActive: () => hideTip && hideTip() };
    const offGrid = attachScrollFix(containerRef.current, quiet);
    const offRadar = attachScrollFix(radarRef.current, quiet);
    return () => {
      offGrid();
      offRadar();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ok, view]);

  useEffect(() => () => clearTimeout(flashTimer.current), []);

  if (!ok) return null;

  const focusCell = (i, j) => {
    const box = containerRef.current;
    const el = box && box.querySelector(`td[data-r="${i}"][data-c="${j}"]`);
    if (!el) return;
    pinned.current = false;
    box.scrollTo({
      left: Math.max(0, el.offsetLeft - box.clientWidth / 2 + el.offsetWidth / 2),
      top: Math.max(0, el.offsetTop - box.clientHeight / 2 + el.offsetHeight / 2),
      behavior: 'smooth',
    });
    const r = box.getBoundingClientRect();
    if (r.top < 70 || r.bottom > window.innerHeight) box.scrollIntoView({ behavior: 'smooth', block: 'center' });
    setFlash(`${i}-${j}`);
    clearTimeout(flashTimer.current);
    flashTimer.current = setTimeout(() => setFlash(null), 1600);
  };

  const cell = (i, c) => {
    if (c.base) {
      const C = D.oiC?.[0]?.[i] ?? 0;
      const P = D.oiP?.[0]?.[i] ?? 0;
      return S.side === 'call'
        ? [C]
        : S.side === 'put'
        ? [P]
        : S.side === 'split'
        ? [C, P]
        : S.side === 'total'
        ? [P + C]
        : [P - C];
    }
    if (S.side === 'call') return [val('c', i, c)];
    if (S.side === 'put') return [val('p', i, c)];
    if (S.side === 'split') return [val('c', i, c), val('p', i, c)];
    if (S.side === 'total') return [val('p', i, c) + val('c', i, c)];
    return [val('p', i, c) - val('c', i, c)];
  };

  // Percentage change vs 9:15 open for a given OI series at bucket b, strike i
  const pctChange = (oiArr, b, i) => {
    if (!oiArr || !oiArr[0] || !D.openKnown) return null;
    const safeI = Math.max(0, Math.min(i ?? 0, (D.n || 1) - 1));
    const safeB = Math.max(0, Math.min(b ?? 0, (D.NB || 1) - 1));
    const base = oiArr[0]?.[safeI];
    const cur = oiArr[safeB]?.[safeI];
    if (!base || base === 0 || cur === undefined) return null;
    return ((cur - base) / base) * 100;
  };
  // Whole-number % everywhere on this page (no decimals): +163.5% -> +164%.
  const pctTxt = (p) => {
    if (p == null || isNaN(p)) return '';
    const r = Math.round(p);
    return r === 0 ? '0%' : `${r > 0 ? '+' : '−'}${Math.abs(r)}%`;
  };

  /* ---------- column totals (sum of the strikes shown) ---------- */
  const sumRows = (list, f) => list.reduce((acc, i) => acc + (f(i) || 0), 0);
  const allRows = Array.from({ length: D.n || 0 }, (_, i) => i);
  const sideTotals = (c, list = rows) => {
    if (c.base) {
      return { C: sumRows(list, (i) => D.oiC?.[0]?.[i]), P: sumRows(list, (i) => D.oiP?.[0]?.[i]) };
    }
    return { C: sumRows(list, (i) => val('c', i, c)), P: sumRows(list, (i) => val('p', i, c)) };
  };
  const pick = ({ C, P }, sd) => (sd === 'c' ? C : sd === 'p' ? P : sd === 't' ? P + C : P - C);
  // Same meaning as the % under each cell: change of the summed OI since 09:15.
  const totalPct = (c, sd) => {
    if (!D.openKnown || (sd !== 'c' && sd !== 'p')) return null;
    const arr = sd === 'c' ? D.oiC : D.oiP;
    const b = Math.max(0, Math.min(c.b ?? 0, (D.NB || 1) - 1));
    const base = sumRows(rows, (i) => arr?.[0]?.[i]);
    const cur = sumRows(rows, (i) => arr?.[b]?.[i]);
    return base ? ((cur - base) / base) * 100 : null;
  };
  const handleTotalMouseMove = (c, e) => {
    const span = c.base
      ? `OI at ${timeOf(0, D.timestamps)}`
      : S.metric === 'cum'
      ? `${timeOf(0, D.timestamps)} to ${timeOf(c.b, D.timestamps)}`
      : `${timeOf(Math.max(0, (c.a ?? 1) - 1), D.timestamps)} to ${timeOf(c.b, D.timestamps)}`;
    if (!c.base && missing(c)) {
      showTip(`<b>Total</b> · ${span}<div>No bucket stored for this time</div>`, e);
      return;
    }
    const v = sideTotals(c);
    const a = sideTotals(c, allRows);
    const f = (x) => (c.base ? fmt(x) : x === 0 ? '0' : fmt(x, true));
    const r = (lbl, x) => `<div class="r"><span>${lbl}</span><span class="m">${f(x)}</span></div>`;
    showTip(
      `<b>Total of ${rows.length} strikes shown</b> · ${span}${r('Call', v.C)}${r('Put', v.P)}${r('Net (Put − Call)', v.P - v.C)}${
        rows.length < allRows.length
          ? `<div style="margin-top:4px;opacity:.75">All ${allRows.length} strikes</div>${r('Call', a.C)}${r('Put', a.P)}`
          : ''
      }`,
      e
    );
  };

  const sLo = cumM ? 1e5 : 1e4;
  const sHi = cumM ? 1e7 : 1e6;
  const al = (v) => {
    const a = Math.abs(v);
    return a < sLo ? 0.06 : 0.12 + 0.78 * Math.min(1, Math.log(a / sLo) / Math.log(sHi / sLo));
  };
  const tone = (v, sd) =>
    v === 0 ? 'z' : sd === 't' ? (v > 0 ? 'ca' : 'cu') : sd === 'c' ? (v > 0 ? 'cr' : 'cg') : v > 0 ? 'cg' : 'cr';
  const sdName = (sd) => (sd === 'c' ? 'CE' : sd === 'p' ? 'PE' : sd === 't' ? 'Total' : 'Net');
  const cpLabel =
    S.side === 'call' ? 'Call' : S.side === 'put' ? 'Put' : S.side === 'total' ? 'Put + Call' : 'Put − Call';

  /* ---------- tooltips ---------- */
  const handleCellMouseMove = (rIdx, c, e, j) => {
    const strikePrice = D.K?.[rIdx];
    if (strikePrice === undefined) return;
    const safeB = Math.max(0, Math.min(c.b ?? 0, (D.NB || 1) - 1));
    const safeAPrev = Math.max(0, Math.min(Math.max(0, (c.a ?? 1) - 1), (D.NB || 1) - 1));
    const safeI = Math.max(0, Math.min(rIdx, (D.n || 1) - 1));
    const pctSpan = (p) => (p != null ? `<span class="pct">${pctTxt(p)}</span>` : '');

    if (c.base) {
      showTip(
        `<b>${num(strikePrice)}</b> at ${timeOf(0, D.timestamps)}<div class="r"><span>Call OI</span><span class="m">${fmt(
          D.oiC?.[0]?.[safeI] ?? 0
        )}</span></div><div class="r"><span>Put OI</span><span class="m">${fmt(D.oiP?.[0]?.[safeI] ?? 0)}</span></div>`,
        e
      );
      return;
    }

    const cv = val('c', safeI, c);
    const pv = val('p', safeI, c);
    const callOI = D.oiC?.[safeB]?.[safeI] ?? 0;
    const putOI = D.oiP?.[safeB]?.[safeI] ?? 0;
    const sp = (v) => `<span class="m">${v === 0 ? '0' : fmt(v, true)}</span>`;
    const fromB = j !== undefined && afterGap(j) ? Math.max(0, gapStart(j).a - 1) : safeAPrev;
    const span =
      S.metric === 'cum'
        ? `${timeOf(0, D.timestamps)} to ${timeOf(safeB, D.timestamps)}`
        : `${timeOf(fromB, D.timestamps)} to ${timeOf(safeB, D.timestamps)}${
            fromB !== safeAPrev ? ' (includes a no-data gap)' : ''
          }`;
    const flags = sdList
      .map((sd) => [sd, grid.get(sd, safeI, j)])
      .filter(([, o]) => o && o.tier >= 2)
      .map(
        ([sd, o]) =>
          `<div style="margin-top:4px;font-weight:600">${TIER_NAME[o.tier]}: ${sdName(sd)} jumped ${pctTxt(o.pct)} of its 09:15 OI, ${o.r.toFixed(
            1
          )}× ${cumM ? 'the typical strike' : 'its usual move'}</div>`
      )
      .join('');

    showTip(
      `<b>${num(strikePrice)}</b> · ${span}${missing(c) ? '<div>No bucket stored for this time</div>' : ''}<div class="r"><span>Call change</span>${sp(
        cv
      )}${pctSpan(pctChange(D.oiC, safeB, safeI))}</div><div class="r"><span>Put change</span>${sp(pv)}${pctSpan(
        pctChange(D.oiP, safeB, safeI)
      )}</div><div class="r"><span>Call OI</span><span class="m">${fmt(callOI)}</span></div><div class="r"><span>Put OI</span><span class="m">${fmt(
        putOI
      )}</span></div>${flags}`,
      e
    );
  };

  const handleHeaderMouseMove = (c, e, j) => {
    const timeStr = c.base
      ? `at ${timeOf(0, D.timestamps)}`
      : S.metric === 'cum'
      ? `${timeOf(0, D.timestamps)} to ${timeOf(c.b, D.timestamps)}`
      : `${timeOf(Math.max(0, (c.a ?? 1) - 1), D.timestamps)} to ${timeOf(c.b, D.timestamps)}`;
    const nSpk = spk.colN[j] || 0;
    showTip(
      `<b>Time: ${timeStr}</b><div class="r"><span>Spot Price</span><span class="m">${num(D.spot?.[c.b] ?? 0, 1)}</span></div>${
        nSpk ? `<div class="r"><span>Spikes</span><span class="m">${nSpk}</span></div>` : ''
      }`,
      e
    );
  };

  const handleStrikeMouseMove = (strikePrice, e, i) => {
    const diff = strikePrice - (D.spot?.[t] ?? 0);
    const nSpk = spk.rowN[i] || 0;
    showTip(
      `<b>Strike ${num(strikePrice)}</b><div class="r"><span>Distance to Spot</span><span class="m">${
        diff >= 0 ? `+${num(diff, 1)}` : num(diff, 1)
      }</span></div>${nSpk ? `<div class="r"><span>Spikes today</span><span class="m">${nSpk}</span></div>` : ''}`,
      e
    );
  };

  const handleTableMouseLeave = () => {
    setActiveCol(null);
    setActiveRow(null);
    hideTip();
  };

  /* ---------- cells ---------- */
  const renderTile = (i, c, j, v, sd, q) => {
    const fl = flash === `${i}-${j}` ? ' flash' : '';
    if (missing(c))
      return (
        <span key={q} className="hc miss">
          <span className="pv">—</span>
        </span>
      );
    const pct = sd === 'c' ? pctChange(D.oiC, c.b, i) : sd === 'p' ? pctChange(D.oiP, c.b, i) : null;
    const o = grid.get(sd, i, j) || { tier: 0 };
    const tn = tone(v, sd);
    const spike = view === 'spikes' && o.tier === 3 && v !== 0;
    const body = (
      <>
        <span className="pv">
          {v === 0 ? (
            '·'
          ) : (
            <>
              {spike ? <Bolt s={9} /> : <span className="ar" aria-hidden="true">{v > 0 ? '▲' : '▼'}</span>}
              {fmt(Math.abs(v))}
            </>
          )}
        </span>
        {pct != null && v !== 0 && <span className="pp">{pctTxt(pct)}</span>}
      </>
    );
    if (view === 'classic') {
      const a = al(v);
      return (
        <span key={q} className={`hc classic ${tn}${v !== 0 && a > 0.62 ? ' hi' : ''}${fl}`} style={{ '--a': a.toFixed(2) }}>
          {body}
        </span>
      );
    }
    const fresh = spike && j >= lastJ - 1 ? ' fresh' : '';
    const meter = (o.tier === 1 || o.tier === 2) && o.pct != null;
    const p3 = grid.thr(j)[2];
    return (
      <span key={q} className={`hc ${tn} t${v === 0 ? 0 : o.tier}${fresh}${fl}`}>
        {body}
        {meter && (
          <span className="mt" aria-hidden="true">
            <i style={{ width: `${Math.min(100, (Math.abs(o.pct) / p3) * 100)}%` }} />
          </span>
        )}
      </span>
    );
  };
  const renderBase = (v, sd, q) => (
    <span key={q} className={`hc b0 ${tone(v, sd)}`}>
      <span className="pv">{!D.openKnown ? '—' : v === 0 ? '·' : fmt(v, sd === 'n')}</span>
    </span>
  );

  const red = 'linear-gradient(90deg,rgba(var(--call-rgb),.12),rgba(var(--call-rgb),.9))';
  const grn = 'linear-gradient(90deg,rgba(var(--put-rgb),.12),rgba(var(--put-rgb),.9))';
  const thr = grid.thr(lastJ).map((x) => Math.round(x));
  const shown = spk.list.slice(0, 14);
  const bucketLbl = (BUCKETS.find((b) => b[0] === n) || [0, `${n * 3}M`])[1];
  const cwI = D.callWall?.[t] ?? -1;
  const pwI = D.putWall?.[t] ?? -1;
  const thCls = (c, j, extra = '') =>
    [c.base ? 'base' : '', j === lastJ && !c.base ? 'last' : '', activeCol === j ? 'hl' : '', extra].filter(Boolean).join(' ');

  return (
    <section className="panel c12 hmx">
      <style>{CSS}</style>
      <div className="ph">
        <div>
          <h3>Build-up by time and strike</h3>
          <p>
            The 09:15 column is the total open interest at the open. Every column after it is the change in that
            period. Higher strikes are at the top. Unusual jumps light up, routine changes stay quiet.
          </p>
        </div>
        <div className="ctl">
          <div className="seg" id="sSide" role="group" aria-label="Side">
            {SIDES.map(([v, l, tip]) => (
              <button key={v} data-v={v} title={tip} aria-pressed={S.side === v} onClick={() => setS((prev) => ({ ...prev, side: v }))}>
                {l}
              </button>
            ))}
          </div>
          <div className="seg" id="sMetric" role="group" aria-label="Measure">
            {[
              ['bucket', 'Per bucket'],
              ['cum', 'Since open'],
            ].map(([v, l]) => (
              <button key={v} data-v={v} aria-pressed={S.metric === v} onClick={() => setS((prev) => ({ ...prev, metric: v }))}>
                {l}
              </button>
            ))}
          </div>
          <div className="seg" id="sBucket" role="group" aria-label="Bucket size">
            {BUCKETS.map(([v, l]) => (
              <button key={v} data-v={v} aria-pressed={S.bn === v} onClick={() => setS((prev) => ({ ...prev, bn: v }))}>
                {l}
              </button>
            ))}
          </div>
          <div className="seg" id="sRange" role="group" aria-label="Strike range">
            {RANGES.map(([v, l]) => (
              <button key={v} data-v={v} aria-pressed={S.range === v} onClick={() => setS((prev) => ({ ...prev, range: v }))}>
                {l}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="radar">
        <div className="radar-h">
          <div className="radar-t">
            <span className="radar-ic">
              <Bolt s={13} />
            </span>
            <div>
              Unusual OI spikes
              <small>
                {!D.openKnown
                  ? '09:15 baseline unavailable, spikes need it'
                  : `${spk.list.length} spike${spk.list.length === 1 ? '' : 's'} · ${spk.strong} strong in view${
                      spk.list.length ? ` · latest ${timeOf(cols[spk.list[0].j].b, D.timestamps)}` : ''
                    }`}
              </small>
            </div>
          </div>
          <div className="ctl">
            <div className="seg" role="group" aria-label="Highlight">
              {[
                ['spikes', 'Spikes'],
                ['classic', 'Heatmap'],
              ].map(([v, l]) => (
                <button key={v} aria-pressed={view === v} onClick={() => setView(v)}>
                  {l}
                </button>
              ))}
            </div>
            <div className="seg" role="group" aria-label="Sensitivity">
              {SENS_OPTS.map(([v, l]) => (
                <button key={v} aria-pressed={sens === v} onClick={() => setSens(v)}>
                  {l}
                </button>
              ))}
            </div>
          </div>
        </div>
        {shown.length ? (
          <div className="radar-list" ref={radarRef}>
            {shown.map((s) => {
              const c = cols[s.j];
              return (
                <button
                  key={`${s.sd}${s.i}-${s.j}`}
                  type="button"
                  className={`spk ${tone(s.o.v, s.sd)}`}
                  onClick={() => focusCell(s.i, s.j)}
                  title="Show this cell in the grid"
                >
                  {s.j >= lastJ - 1 && <span className="nw">NEW</span>}
                  <span className="k">
                    {num(D.K[s.i])}
                    <span className="sd">{sdName(s.sd)}</span>
                  </span>
                  <span className="pc">
                    {pctTxt(s.o.pct)}
                    <small>jump</small>
                  </span>
                  <span className="tm">
                    {cumM ? `since ${timeOf(0, D.timestamps)}` : timeOf(c.b, D.timestamps)} · {fmt(s.o.v, true)} ·{' '}
                    {s.o.r.toFixed(1)}× usual
                  </span>
                </button>
              );
            })}
            {spk.list.length > shown.length && <span className="radar-more">+{spk.list.length - shown.length} more in the grid</span>}
          </div>
        ) : (
          <div className="radar-empty">
            {D.openKnown
              ? `No unusual spikes in view at ${SENS_OPTS.find((x) => x[0] === sens)[1].toLowerCase()} sensitivity.${
                  sens !== 'high' ? ' Try High to catch smaller jumps.' : ''
                }`
              : 'Spikes are measured against the 09:15 OI, which is not available for this session yet.'}
          </div>
        )}
      </div>

      <div
        className="hm"
        id="hm"
        ref={containerRef}
        onScroll={onScroll}
        onMouseLeave={handleTableMouseLeave}
        tabIndex={0}
        role="group"
        aria-label="Build-up by time and strike grid, scrollable"
      >
        <table className={`hmt ${wide ? 'wide' : ''}`}>
          <thead>
            <tr>
              <th className="k">Strike</th>
              {cols.map((c, j) => (
                <th
                  key={j}
                  data-c={j}
                  className={thCls(c, j)}
                  onMouseEnter={() => setActiveCol(j)}
                  onMouseMove={(e) => handleHeaderMouseMove(c, e, j)}
                >
                  {timeOf(c.b, D.timestamps)}
                  {c.base && <span className="bh">OI</span>}
                  {!c.base && c.b === D.liveSlot && <span className="bh">live</span>}
                  {missing(c) && (
                    <span className="bh" title="No bucket stored for this time (collector gap)">
                      no data
                    </span>
                  )}
                  {afterGap(j) && (
                    <span
                      className="bh"
                      title={`Includes the change from ${timeOf(Math.max(0, gapStart(j).a - 1), D.timestamps)}, because the previous column has no data`}
                    >
                      +gap
                    </span>
                  )}
                  {spk.colN[j] > 0 && (
                    <span className="spk-n">
                      <Bolt s={8} />
                      {spk.colN[j]}
                    </span>
                  )}
                </th>
              ))}
            </tr>
            <tr className="sp">
              <th className="k">Spot</th>
              {cols.map((c, j) => (
                <th
                  key={j}
                  data-c={j}
                  className={thCls(c, j)}
                  onMouseEnter={() => setActiveCol(j)}
                  onMouseMove={(e) => handleHeaderMouseMove(c, e, j)}
                >
                  {Math.round(D.spot?.[c.b] ?? 0)}
                </th>
              ))}
            </tr>
            <tr className="cp">
              <th className="k">{wide ? 'Call · Put' : ''}</th>
              {cols.map((c, j) =>
                wide ? (
                  <th
                    key={j}
                    data-c={j}
                    className={thCls(c, j, 'sp2')}
                    onMouseEnter={() => setActiveCol(j)}
                    onMouseMove={(e) => handleHeaderMouseMove(c, e, j)}
                  >
                    <div>
                      <span className="lc">Call</span>
                      <span className="lp">Put</span>
                    </div>
                  </th>
                ) : (
                  <th
                    key={j}
                    data-c={j}
                    className={thCls(c, j, S.side === 'call' ? 'lc' : S.side === 'put' ? 'lp' : '')}
                    onMouseEnter={() => setActiveCol(j)}
                    onMouseMove={(e) => handleHeaderMouseMove(c, e, j)}
                  >
                    {cpLabel}
                  </th>
                )
              )}
            </tr>
          </thead>
          <tbody>
            {rows.map((i) => {
              const isAtm = i === ai;
              const isSel = S.legs?.some((l) => l.k === D.K[i]);
              return (
                <tr key={i} className={isAtm ? 'atmrow' : ''}>
                  <th
                    className={`k${isSel ? ' sel' : ''}${activeRow === i ? ' hl' : ''}`}
                    data-k={D.K[i]}
                    title={`Add or remove ${num(D.K[i])} in the comparison`}
                    onClick={() => onToggleLeg && onToggleLeg(D.K[i])}
                    onMouseEnter={() => setActiveRow(i)}
                    onMouseMove={(e) => handleStrikeMouseMove(D.K[i], e, i)}
                  >
                    <div className="kc">
                      {num(D.K[i])}
                      {isAtm && <span className="wt atm">ATM</span>}
                      {i === cwI && (
                        <span className="wt cw">
                          <span className="l">Call wall</span>
                          <span className="s">CW</span>
                        </span>
                      )}
                      {i === pwI && (
                        <span className="wt pw">
                          <span className="l">Put wall</span>
                          <span className="s">PW</span>
                        </span>
                      )}
                      {spk.rowN[i] > 0 && (
                        <span className="sr">
                          <Bolt s={8} />
                          {spk.rowN[i]}
                        </span>
                      )}
                    </div>
                  </th>
                  {cols.map((c, j) => {
                    const vs = cell(i, c);
                    const cls = [c.base ? 'base' : '', atmIdx(D, c.b) === i ? 'atc' : ''].filter(Boolean).join(' ');
                    const tiles = c.base
                      ? vs.map((v, q) => renderBase(v, sdList[q], q))
                      : vs.map((v, q) => renderTile(i, c, j, v, sdList[q], q));
                    return (
                      <td
                        key={j}
                        className={cls || undefined}
                        data-r={i}
                        data-c={j}
                        onMouseEnter={() => {
                          setActiveCol(j);
                          setActiveRow(i);
                        }}
                        onMouseMove={(e) => handleCellMouseMove(i, c, e, j)}
                      >
                        {tiles.length > 1 ? <div className="two">{tiles}</div> : tiles[0]}
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
          <tfoot>
            <tr className="tot">
              <th className="k" title="Sum of the strikes shown in each column">
                <div className="kc tk">
                  <span className="tl">Total</span>
                  <span className="ts">{rows.length} strikes shown</span>
                </div>
              </th>
              {cols.map((c, j) => {
                const tot = sideTotals(c);
                const tiles = sdList.map((sd, q) => {
                  if (!c.base && missing(c))
                    return (
                      <span key={q} className="tt z">
                        <span className="pv">—</span>
                      </span>
                    );
                  const v = pick(tot, sd);
                  const p = c.base ? null : totalPct(c, sd);
                  return (
                    <span key={q} className={`tt ${tone(v, sd)}${c.base ? ' b' : ''}`}>
                      <span className="pv">
                        {c.base ? (
                          !D.openKnown ? '—' : fmt(v, sd === 'n')
                        ) : v === 0 ? (
                          '·'
                        ) : (
                          <>
                            <span className="ar" aria-hidden="true">{v > 0 ? '▲' : '▼'}</span>
                            {v < 0 ? '−' : '+'}
                            {fmt(Math.abs(v))}
                          </>
                        )}
                      </span>
                      {p != null && v !== 0 && <span className="pp">{pctTxt(p)}</span>}
                    </span>
                  );
                });
                return (
                  <td
                    key={j}
                    className={c.base ? 'base' : undefined}
                    data-tc={j}
                    onMouseEnter={() => setActiveCol(j)}
                    onMouseMove={(e) => handleTotalMouseMove(c, e)}
                  >
                    {tiles.length > 1 ? <div className="two">{tiles}</div> : tiles[0]}
                  </td>
                );
              })}
            </tr>
          </tfoot>
        </table>
      </div>

      <div className="legend" id="hmLegend">
        {view === 'spikes' ? (
          <>
            <span className="lg">
              <span className="hc cr t0">
                <span className="pv">1.2L</span>
              </span>
              Normal
            </span>
            <span className="lg">
              <span className="hc cr t1">
                <span className="pv">2.4L</span>
              </span>
              Active: jump ≥{thr[0]}%
            </span>
            <span className="lg">
              <span className="hc cr t2">
                <span className="pv">5.1L</span>
              </span>
              Strong: ≥{thr[1]}% and {+grid.R[1].toFixed(1)}× usual
            </span>
            <span className="lg">
              <span className="hc cr t3">
                <span className="pv">
                  <Bolt s={8} />
                  9.8L
                </span>
              </span>
              Spike: ≥{thr[2]}% and {+grid.R[2].toFixed(1)}× usual
            </span>
            <span>
              Jump = change as % of the strike&apos;s 09:15 OI ·{' '}
              {cumM ? 'thresholds grow with time since the open' : `thresholds for ${bucketLbl} buckets`} · pulsing = latest
              buckets
            </span>
          </>
        ) : null}
        {S.side === 'total' ? (
          <>
            <span>
              <i style={{ background: 'linear-gradient(90deg,rgba(var(--acc-rgb),.12),rgba(var(--acc-rgb),.9))' }}></i>OI added (put + call)
            </span>
            <span>
              <i style={{ background: 'linear-gradient(90deg,rgba(var(--unw-rgb),.12),rgba(var(--unw-rgb),.9))' }}></i>OI cut (put + call)
            </span>
          </>
        ) : S.side === 'net' ? (
          <>
            <span>
              <i style={{ background: grn }}></i>Put build-up leads
            </span>
            <span>
              <i style={{ background: red }}></i>Call build-up leads
            </span>
          </>
        ) : (
          <>
            <span>
              <i style={{ background: red }}></i>Red: call build-up ▲ or put unwinding ▼
            </span>
            <span>
              <i style={{ background: grn }}></i>Green: put build-up ▲ or call unwinding ▼
            </span>
          </>
        )}
        {view === 'classic' && <span>Darker means more OI: {cumM ? '1L, 10L, 1Cr' : '10K, 1L, 10L'}</span>}
        <span>% under a value is the change since 09:15</span>
        <span>
          <i style={{ outline: '1.5px dashed var(--ink)', outlineOffset: -2, background: 'transparent' }}></i>
          Strike nearest spot at that time
        </span>
      </div>
    </section>
  );
}
