"use client";

import React, { memo, useState, useEffect, useLayoutEffect, useRef, useMemo } from 'react';
import { num, fmt, timeOf, pctTxt, clamp } from '../utils/buildupEngine';
import { attachScrollFix } from '../utils/scrollFix';

const SIDES = [
  ['call', 'Call'],
  ['put', 'Put'],
  ['split', 'Split'],
  ['net', 'Net', 'Net = Put − Call (green: put build-up leads, red: call build-up leads)'],
  ['total', 'Total', 'Total = Put + Call (overall OI added or cut, no direction)'],
];
// Which figures a cell shows: c = call, p = put, n = put − call, t = put + call.
const SIDE_KEYS = { call: ['c'], put: ['p'], split: ['c', 'p'], net: ['n'], total: ['t'] };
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
  [22, '±22'],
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

/** Longer columns need a bigger jump: the thresholds above are for 15 minutes. */
const scaleOf = (minutes) => clamp(Math.sqrt(minutes / 15), 0.6, 3);

const median = (a) => {
  if (!a.length) return 0;
  const s = [...a].sort((x, y) => x - y);
  const m = s.length >> 1;
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
};
const combine = (sd, c, p) => (sd === 'c' ? c : sd === 'p' ? p : sd === 't' ? p + c : p - c);

/** Change of strike i's call / put OI over column c. */
const callIn = (D, i, c) => D.oiC[c.b][i] - D.oiC[c.from][i];
const putIn = (D, i, c) => D.oiP[c.b][i] - D.oiP[c.from][i];

/**
 * The 09:15 column, then one column per `n` slots up to slot `t`.
 * `hole`: no bucket was stored in it. `gone`: nothing can be shown for it, which
 * is also so while the 09:15 OI it would be measured from is unknown.
 * `gapFrom`: the column also holds the change of the "no data" columns before it.
 */
function buildColumns(D, t, n, cumM) {
  const out = [{ base: true, a: 0, b: 0, from: 0 }];
  for (let a = 1; a <= t; a += n) {
    const b = Math.min(a + n - 1, t);
    let hole = true;
    for (let s = a; s <= b && hole; s++) hole = !D.real[s];
    const from = cumM ? 0 : a - 1;
    out.push({ a, b, from, hole, gone: hole || (!D.openKnown && from === 0), full: b - a + 1 === n && b !== D.liveSlot });
  }
  if (!cumM)
    for (let j = 2; j < out.length; j++) {
      if (out[j].hole || !out[j - 1].hole) continue;
      let k = j - 1;
      while (k > 1 && out[k - 1].hole) k--;
      out[j].gapFrom = out[k].a - 1;
    }
  return out;
}

function scoreGrid({ D, cols, rows, sides, cumM, minutes, sens }) {
  const cfg = SENS[sens] || SENS.med;
  const cells = Object.fromEntries(sides.map((sd) => [sd, {}]));
  sides.forEach((sd) => rows.forEach((i) => (cells[sd][i] = [])));
  const o0C = D.oiC[0];
  const o0P = D.oiP[0];
  const max = { c: Math.max(0, ...o0C), p: Math.max(0, ...o0P) };
  const meta = [];

  for (let j = 1; j < cols.length; j++) {
    const c = cols[j];
    const absV = [];
    const absP = Object.fromEntries(sides.map((sd) => [sd, []]));
    rows.forEach((i) => {
      const cv = callIn(D, i, c),
        pv = putIn(D, i, c);
      sides.forEach((sd) => {
        const base = sd === 'c' ? o0C[i] : sd === 'p' ? o0P[i] : o0C[i] + o0P[i];
        const v = combine(sd, cv, pv);
        const pct = D.openKnown && base > 0 ? (v / base) * 100 : null;
        cells[sd][i][j] = { v, base, max: sd === 'c' ? max.c : sd === 'p' ? max.p : max.c + max.p, pct };
        if (!c.gone && pct != null) absP[sd].push(Math.abs(pct));
      });
      if (!c.gone) absV.push(Math.abs(cv), Math.abs(pv));
    });
    // After a "no data" stretch the column holds the change of all that time, which is
    // no jump of one bucket: it is measured against as many usual moves.
    const times = cumM || c.gapFrom === undefined ? 1 : Math.max(1, (3 * (c.b - c.gapFrom)) / minutes);
    meta[j] = {
      times,
      gm: Math.max(median(absV), 1),
      mp: Object.fromEntries(sides.map((sd) => [sd, median(absP[sd])])),
      sc: scaleOf(cumM ? Math.max(3, 3 * c.b) : minutes * times),
    };
  }

  // The strike's usual jump: median over complete, real, gap-free columns.
  const usualOf = (sd, i) => {
    if (cumM) return null;
    const a = [];
    for (let j = 1; j < cols.length; j++) {
      const o = cells[sd][i][j];
      if (cols[j].full && !cols[j].gone && cols[j].gapFrom === undefined && o.pct != null) a.push(Math.abs(o.pct));
    }
    return a.length >= 3 ? median(a) : null;
  };

  const [P1, P2, P3] = cfg.P;
  const [R1, R2, R3] = cfg.R.map((x) => (cumM ? x * 1.5 : x));
  const [S2, S3] = cfg.S;
  sides.forEach((sd) =>
    rows.forEach((i) => {
      const own = usualOf(sd, i);
      for (let j = 1; j < cols.length; j++) {
        const o = cells[sd][i][j];
        const m = meta[j];
        o.tier = 0;
        o.r = 0;
        if (cols[j].gone || !o.v) continue;
        const usual = Math.max(own == null ? m.mp[sd] : own * m.times, 0.25);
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
    thr: (j) => cfg.P.map((x) => x * (meta[j]?.sc ?? scaleOf(minutes))),
    R: [R1, R2, R3],
  };
}

const Bolt = ({ s = 10 }) => (
  <svg viewBox="0 0 12 12" width={s} height={s} aria-hidden="true" className="bolt">
    <path d="M7 .8 2 7h3.2L4.6 11.2 10 4.8H6.6L7 .8z" fill="currentColor" />
  </svg>
);

/* One value: {cls, icon: '▲' | '▼' | 'bolt', text, pct, meter (0-100), alpha} */
const Tile = ({ x }) => (
  <span className={x.cls} style={x.alpha ? { '--a': x.alpha } : undefined}>
    <span className="pv">
      {x.icon === 'bolt' ? <Bolt s={9} /> : x.icon ? <span className="ar" aria-hidden="true">{x.icon}</span> : null}
      {x.text}
    </span>
    {x.pct ? <span className="pp">{x.pct}</span> : null}
    {x.meter ? (
      <span className="mt" aria-hidden="true">
        <i style={{ width: `${x.meter}%` }} />
      </span>
    ) : null}
  </span>
);

/* A poll changes the newest column only: the other cells (up to 5,000) are skipped. */
const TILE_FIELDS = ['cls', 'icon', 'text', 'pct', 'meter', 'alpha'];
const Cell = memo(
  function Cell({ r, c, cls, tiles }) {
    const shown = tiles.map((x, q) => <Tile key={q} x={x} />);
    return (
      <td className={cls || undefined} data-r={r} data-c={c}>
        {tiles.length > 1 ? <div className="two">{shown}</div> : shown}
      </td>
    );
  },
  (a, b) =>
    a.r === b.r &&
    a.c === b.c &&
    a.cls === b.cls &&
    a.tiles.length === b.tiles.length &&
    a.tiles.every((x, q) => TILE_FIELDS.every((f) => x[f] === b.tiles[q][f]))
);

const CSS = `
.hmx .hm{overflow:auto;max-height:min(680px,76vh);border:1px solid var(--line2);border-radius:12px;background:var(--surface);overscroll-behavior-x:contain;overscroll-behavior-y:auto;scrollbar-gutter:stable;-webkit-overflow-scrolling:touch;touch-action:pan-x pan-y;outline:none}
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
.hmx .hc .bolt{display:inline-block;margin-right:3px;vertical-align:-1px}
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
.hmx .radar-list{display:flex;gap:10px;overflow-x:auto;padding:9px 2px 6px;align-items:center;overscroll-behavior-x:contain;-webkit-overflow-scrolling:touch}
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

const tone = (v, sd) =>
  v === 0 ? 'z' : sd === 't' ? (v > 0 ? 'ca' : 'cu') : sd === 'c' ? (v > 0 ? 'cr' : 'cg') : v > 0 ? 'cg' : 'cr';
const sdName = (sd) => (sd === 'c' ? 'CE' : sd === 'p' ? 'PE' : sd === 't' ? 'Total' : 'Net');
const arrow = (v) => (v > 0 ? '▲' : v < 0 ? '▼' : null);
const line = (label, value, extra = '') => `<div class="r"><span>${label}</span><span class="m">${value}</span>${extra}</div>`;

export const HeatmapSection = memo(function HeatmapSection({
  D,
  t,
  side,
  metric,
  bn: n,
  range,
  legs,
  setS,
  showTip,
  hideTip,
  onToggleLeg,
}) {
  const containerRef = useRef(null);
  const radarRef = useRef(null);
  const pinned = useRef(true);
  const flashTimer = useRef(null);
  const hover = useRef({}); // {r, c}: the highlighted row and column
  const [view, setView] = useState('spikes');
  const [sens, setSens] = useState('med');
  const [flash, setFlash] = useState(null);

  const cumM = metric === 'cum';
  const wide = side === 'split';
  const sds = SIDE_KEYS[side] || SIDE_KEYS.call;
  const at = (s) => timeOf(s, D.timestamps);

  /* ---------- the grid as data ---------- */
  const cols = useMemo(() => buildColumns(D, t, n, cumM), [D, t, n, cumM]);
  const lastJ = cols.length - 1;
  const ai = D.atm[t];
  const lo = Math.max(0, ai - range);
  const hi = Math.min(D.n - 1, ai + range);
  const rows = useMemo(() => Array.from({ length: hi - lo + 1 }, (_, x) => hi - x), [hi, lo]);
  const grid = useMemo(
    () => scoreGrid({ D, cols, rows, sides: sds, cumM, minutes: n * 3, sens }),
    [D, cols, rows, sds, cumM, n, sens]
  );

  // Spikes in view: newest first, then by size of the jump.
  const spk = useMemo(() => {
    const list = [];
    const colN = {};
    const rowN = {};
    let strong = 0;
    rows.forEach((i) => {
      for (let j = 1; j < cols.length; j++)
        sds.forEach((sd) => {
          const o = grid.get(sd, i, j);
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
  }, [grid, rows, cols, sds]);
  const shown = spk.list.slice(0, 14);
  const hasRadar = shown.length > 0;

  /* ---------- scrolling ---------- */
  // Keep the newest column in view, but only while the user hasn't scrolled away from it.
  const onScroll = () => {
    const el = containerRef.current;
    if (el) pinned.current = el.scrollLeft + el.clientWidth >= el.scrollWidth - 32;
  };
  useLayoutEffect(() => {
    const el = containerRef.current;
    if (el && pinned.current) el.scrollLeft = el.scrollWidth;
  }, [D, t, n, range, side, metric, view]);
  // Drag-panning sideways, and no hover tooltip floating while a box moves.
  useEffect(() => {
    const quiet = { onActive: hideTip };
    const offGrid = attachScrollFix(containerRef.current, quiet);
    const offRadar = attachScrollFix(radarRef.current, quiet);
    return () => {
      offGrid();
      offRadar();
    };
  }, [hasRadar, hideTip]);

  useEffect(() => () => clearTimeout(flashTimer.current), []);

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

  /* ---------- column totals (sum of the strikes shown) ---------- */
  const totalsOf = (c, list) => {
    let C = 0,
      P = 0;
    list.forEach((i) => {
      C += c.base ? D.oiC[0][i] : callIn(D, i, c);
      P += c.base ? D.oiP[0][i] : putIn(D, i, c);
    });
    return { C, P };
  };
  // Same meaning as the % under each cell: change of the summed OI since 09:15.
  const totalPct = (c, sd) => {
    if (!D.openKnown || (sd !== 'c' && sd !== 'p')) return null;
    const oi = sd === 'c' ? D.oiC : D.oiP;
    let base = 0,
      cur = 0;
    rows.forEach((i) => {
      base += oi[0][i];
      cur += oi[c.b][i];
    });
    return base ? ((cur - base) / base) * 100 : null;
  };
  /** % change since 09:15 of one strike's call or put OI. */
  const sinceOpen = (oi, b, i) => (D.openKnown && oi[0][i] ? ((oi[b][i] - oi[0][i]) / oi[0][i]) * 100 : null);

  /* ---------- hover: one listener for the whole grid, no re-render ---------- */
  const spanOf = (c) => (c.base ? `OI at ${at(0)}` : `${at(c.gapFrom ?? c.from)} to ${at(c.b)}`);
  const signed = (v) => (v === 0 ? '0' : fmt(v, true));

  const cellTip = (i, j) => {
    const c = cols[j];
    if (c.base)
      return `<b>${num(D.K[i])}</b> at ${at(0)}${line('Call OI', D.openKnown ? fmt(D.oiC[0][i]) : '—')}${line('Put OI', D.openKnown ? fmt(D.oiP[0][i]) : '—')}`;
    const pct = (oi) => {
      const p = sinceOpen(oi, c.b, i);
      return p == null ? '' : `<span class="pct">${pctTxt(p)}</span>`;
    };
    const flags = sds
      .map((sd) => [sd, grid.get(sd, i, j)])
      .filter(([, o]) => o && o.tier >= 2)
      .map(
        ([sd, o]) =>
          `<div style="margin-top:4px;font-weight:600">${TIER_NAME[o.tier]}: ${sdName(sd)} jumped ${pctTxt(o.pct)} of its 09:15 OI, ${o.r.toFixed(
            1
          )}× ${cumM ? 'the typical strike' : 'its usual move'}</div>`
      )
      .join('');
    return `<b>${num(D.K[i])}</b> · ${spanOf(c)}${c.gapFrom !== undefined ? ' (includes a no-data gap)' : ''}${
      c.hole ? '<div>No bucket stored for this time</div>' : c.gone ? '<div>09:15 OI unavailable</div>' : ''
    }${
      c.gone ? '' : line('Call change', signed(callIn(D, i, c)), pct(D.oiC)) + line('Put change', signed(putIn(D, i, c)), pct(D.oiP))
    }${line('Call OI', fmt(D.oiC[c.b][i]))}${line('Put OI', fmt(D.oiP[c.b][i]))}${flags}`;
  };
  const headTip = (j) => {
    const c = cols[j];
    const nSpk = spk.colN[j] || 0;
    return `<b>Time: ${c.base ? `at ${at(0)}` : spanOf(c)}</b>${line('Spot price', c.hole || D.spot[c.b] == null ? '—' : num(D.spot[c.b], 1))}${
      nSpk ? line('Spikes', nSpk) : ''
    }`;
  };
  const strikeTip = (i) => {
    const diff = D.spot[t] == null ? null : D.K[i] - D.spot[t];
    const nSpk = spk.rowN[i] || 0;
    return `<b>Strike ${num(D.K[i])}</b>${line('Distance to spot', diff == null ? '—' : `${diff >= 0 ? '+' : ''}${num(diff, 1)}`)}${
      nSpk ? line('Spikes today', nSpk) : ''
    }`;
  };
  const totalTip = (j) => {
    const c = cols[j];
    if (c.gone) return `<b>Total</b> · ${spanOf(c)}<div>${c.hole ? 'No bucket stored for this time' : '09:15 OI unavailable'}</div>`;
    const f = (x) => (c.base ? fmt(x) : signed(x));
    const v = totalsOf(c, rows);
    const all = totalsOf(c, D.K.map((_, i) => i));
    return `<b>Total of ${rows.length} strikes shown</b> · ${spanOf(c)}${line('Call', f(v.C))}${line('Put', f(v.P))}${line(
      'Net (Put − Call)',
      f(v.P - v.C)
    )}${
      rows.length < D.n
        ? `<div style="margin-top:4px;opacity:.75">All ${D.n} strikes</div>${line('Call', f(all.C))}${line('Put', f(all.P))}`
        : ''
    }`;
  };

  const highlight = (r, c) => {
    const h = hover.current;
    if (h.r === r && h.c === c) return;
    hover.current = { r, c };
    const box = containerRef.current;
    if (!box) return;
    box.querySelectorAll('th.hl').forEach((el) => el.classList.remove('hl'));
    if (c !== undefined) box.querySelectorAll(`thead th[data-c="${c}"]`).forEach((el) => el.classList.add('hl'));
    if (r !== undefined) box.querySelector(`tbody th[data-i="${r}"]`)?.classList.add('hl');
  };
  const onMouseMove = (e) => {
    const cell = e.target.closest('td,th');
    if (!cell) return;
    const { r, c, i, tc } = cell.dataset;
    highlight(r ?? i, c ?? tc);
    if (r !== undefined) showTip(cellTip(+r, +c), e);
    else if (i !== undefined) showTip(strikeTip(+i), e);
    else if (tc !== undefined) showTip(totalTip(+tc), e);
    else if (c !== undefined) showTip(headTip(+c), e);
    else hideTip();
  };
  const onMouseLeave = () => {
    highlight(undefined, undefined);
    hideTip();
  };

  /* ---------- cells ---------- */
  const sLo = cumM ? 1e5 : 1e4;
  const sHi = cumM ? 1e7 : 1e6;
  const al = (v) => {
    const a = Math.abs(v);
    return a < sLo ? 0.06 : 0.12 + 0.78 * Math.min(1, Math.log(a / sLo) / Math.log(sHi / sLo));
  };
  const baseTile = (i, sd) => {
    const v = combine(sd, D.oiC[0][i], D.oiP[0][i]);
    return { cls: `hc b0 ${tone(v, sd)}`, text: !D.openKnown ? '—' : v === 0 ? '·' : fmt(v, sd === 'n') };
  };
  const tile = (i, c, j, sd) => {
    if (c.gone) return { cls: 'hc miss', text: '—' };
    const fl = flash === `${i}-${j}` ? ' flash' : '';
    const o = grid.get(sd, i, j);
    const v = o.v;
    const spike = view === 'spikes' && o.tier === 3;
    const x = { text: v === 0 ? '·' : fmt(Math.abs(v)), icon: spike ? 'bolt' : arrow(v) };
    if (v !== 0 && (sd === 'c' || sd === 'p')) x.pct = pctTxt(sinceOpen(sd === 'c' ? D.oiC : D.oiP, c.b, i));
    if (view === 'classic') {
      const a = al(v);
      x.cls = `hc classic ${tone(v, sd)}${v !== 0 && a > 0.62 ? ' hi' : ''}${fl}`;
      x.alpha = a.toFixed(2);
    } else {
      x.cls = `hc ${tone(v, sd)} t${o.tier}${spike && j >= lastJ - 1 ? ' fresh' : ''}${fl}`;
      if ((o.tier === 1 || o.tier === 2) && o.pct != null)
        x.meter = Math.max(1, Math.round(Math.min(100, (Math.abs(o.pct) / grid.thr(j)[2]) * 100)));
    }
    return x;
  };
  const totalTile = (c, sd) => {
    if (c.gone) return { cls: 'tt z', text: '—' };
    const { C, P } = totalsOf(c, rows);
    const v = combine(sd, C, P);
    if (c.base) return { cls: `tt ${tone(v, sd)} b`, text: D.openKnown ? fmt(v, sd === 'n') : '—' };
    return {
      cls: `tt ${tone(v, sd)}`,
      icon: arrow(v),
      text: v === 0 ? '·' : fmt(v, true),
      pct: v === 0 ? '' : pctTxt(totalPct(c, sd)),
    };
  };

  const red = 'linear-gradient(90deg,rgba(var(--call-rgb),.12),rgba(var(--call-rgb),.9))';
  const grn = 'linear-gradient(90deg,rgba(var(--put-rgb),.12),rgba(var(--put-rgb),.9))';
  const thr = grid.thr(cumM ? lastJ : undefined).map((x) => Math.round(x));
  const bucketLbl = (BUCKETS.find((b) => b[0] === n) || [0, `${n * 3}M`])[1];
  const cpLabel = { call: 'Call', put: 'Put', total: 'Put + Call' }[side] || 'Put − Call';
  const cwK = D.callWall.strike[t];
  const pwK = D.putWall.strike[t];
  const thCls = (c, j, extra = '') =>
    [c.base ? 'base' : '', j === lastJ && !c.base ? 'last' : '', extra].filter(Boolean).join(' ') || undefined;
  const pickOf = (field, options, label, id) => (
    <div className="seg" id={id} role="group" aria-label={label}>
      {options.map(([v, l, tip]) => (
        <button
          key={v}
          data-v={v}
          title={tip}
          aria-pressed={{ side, metric, bn: n, range }[field] === v}
          onClick={() => setS((prev) => ({ ...prev, [field]: v }))}
        >
          {l}
        </button>
      ))}
    </div>
  );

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
          {pickOf('side', SIDES, 'Side', 'sSide')}
          {pickOf('metric', [['bucket', 'Per bucket'], ['cum', 'Since open']], 'Measure', 'sMetric')}
          {pickOf('bn', BUCKETS, 'Bucket size', 'sBucket')}
          {pickOf('range', RANGES, 'Strikes each side of ATM', 'sRange')}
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
                      spk.list.length ? ` · latest ${at(cols[spk.list[0].j].b)}` : ''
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
        {hasRadar ? (
          <div className="radar-list" ref={radarRef}>
            {shown.map((s) => (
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
                  {cumM ? `since ${at(0)}` : at(cols[s.j].b)} · {fmt(s.o.v, true)} · {s.o.r.toFixed(1)}× usual
                </span>
              </button>
            ))}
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
        onMouseMove={onMouseMove}
        onMouseLeave={onMouseLeave}
        tabIndex={0}
        role="group"
        aria-label="Build-up by time and strike grid, scrollable"
      >
        <table className={`hmt ${wide ? 'wide' : ''}`}>
          <thead>
            <tr>
              <th className="k">Strike</th>
              {cols.map((c, j) => (
                <th key={j} data-c={j} className={thCls(c, j)}>
                  {at(c.b)}
                  {c.base && <span className="bh">OI</span>}
                  {!c.base && c.b === D.liveSlot && <span className="bh">live</span>}
                  {c.hole && (
                    <span className="bh" title="No bucket stored for this time (collector gap)">
                      no data
                    </span>
                  )}
                  {c.gapFrom !== undefined && (
                    <span
                      className="bh"
                      title={`Includes the change from ${at(c.gapFrom)}, because the previous column has no data`}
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
                <th key={j} data-c={j} className={thCls(c, j)}>
                  {c.hole || D.spot[c.b] == null ? '—' : Math.round(D.spot[c.b])}
                </th>
              ))}
            </tr>
            <tr className="cp">
              <th className="k">{wide ? 'Call · Put' : ''}</th>
              {cols.map((c, j) => (
                <th
                  key={j}
                  data-c={j}
                  className={thCls(c, j, wide ? 'sp2' : side === 'call' ? 'lc' : side === 'put' ? 'lp' : '')}
                >
                  {wide ? (
                    <div>
                      <span className="lc">Call</span>
                      <span className="lp">Put</span>
                    </div>
                  ) : (
                    cpLabel
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((i) => (
              <tr key={i} className={i === ai ? 'atmrow' : ''}>
                <th
                  className={`k${legs.some((l) => l.k === D.K[i]) ? ' sel' : ''}`}
                  data-i={i}
                  title={`Add or remove ${num(D.K[i])} in the comparison`}
                  onClick={() => onToggleLeg(D.K[i])}
                >
                  <div className="kc">
                    {num(D.K[i])}
                    {i === ai && <span className="wt atm">ATM</span>}
                    {D.K[i] === cwK && (
                      <span className="wt cw">
                        <span className="l">Call wall</span>
                        <span className="s">CW</span>
                      </span>
                    )}
                    {D.K[i] === pwK && (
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
                {cols.map((c, j) => (
                  <Cell
                    key={j}
                    r={i}
                    c={j}
                    cls={`${c.base ? 'base ' : ''}${D.atm[c.b] === i ? 'atc' : ''}`}
                    tiles={sds.map((sd) => (c.base ? baseTile(i, sd) : tile(i, c, j, sd)))}
                  />
                ))}
              </tr>
            ))}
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
                const tiles = sds.map((sd) => <Tile key={sd} x={totalTile(c, sd)} />);
                return (
                  <td key={j} className={c.base ? 'base' : undefined} data-tc={j}>
                    {tiles.length > 1 ? <div className="two">{tiles}</div> : tiles}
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
        {side === 'total' ? (
          <>
            <span>
              <i style={{ background: 'linear-gradient(90deg,rgba(var(--acc-rgb),.12),rgba(var(--acc-rgb),.9))' }}></i>OI added (put + call)
            </span>
            <span>
              <i style={{ background: 'linear-gradient(90deg,rgba(var(--unw-rgb),.12),rgba(var(--unw-rgb),.9))' }}></i>OI cut (put + call)
            </span>
          </>
        ) : side === 'net' ? (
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
});
