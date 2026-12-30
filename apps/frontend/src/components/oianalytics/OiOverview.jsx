"use client";

import { useState, useSyncExternalStore } from "react";
import { SIDES, arrow, fmtOI, fmtPct, fullOI, gapPath, useBox } from "./OiCards";
import { OPEN_MIN, hhmm, newestPrice, toMin } from "./oiSession";

/* ==========================================================================
   STOCK OI OVERVIEW: the whole session of one stock on one time axis.
     1. Cards: stock price, futures, the stock's sector, PUT OI and CALL OI against the previous close
     2. Two charts under each other in the full width, the price (with futures and sector) and the OI: plain lines on a
        plain background with the 0% line only, a dot and a dashed line at the newest reading, the names next to the title.
        The pointer moves in both. Their height follows the window, so that both fit one screen
     3. How long the day spent in each phase; the phase of a moment stands in the tooltip of the charts
   Everything is % change from the previous close. The phases are calculated by the backend
   (engine/stock_oi_phase.py), and so is the sector: the average change of its F&O stocks (engine/sector_day.py);
   this file only draws them.
   ========================================================================== */

const LINES = {
  price: { label: "Stock price", color: "var(--so-spot)", chip: "#2563eb", icon: "candles" },
  fut: { label: "Futures", color: "var(--so-fut)", chip: "#7c3aed", icon: "ahead" },
  sec: { label: "Sector", color: "var(--so-sec)", chip: "#b45309", icon: "group" }, // already a change in %
  put: { label: "PUT OI", color: "var(--so-put-trace)", chip: SIDES.put.chip },
  call: { label: "CALL OI", color: "var(--so-call-trace)", chip: SIDES.call.chip },
};
// As on the cards above: PUT is green, CALL is red; build-up is a filled block, unwinding an outlined one.
const PHASES = {
  CALL_BU: { label: "Call build-up", rule: "Price up, OI up", side: "call" },
  CALL_UW: { label: "Call unwinding", rule: "Price down, OI down", side: "call", uw: true },
  PUT_BU: { label: "Put build-up", rule: "Price down, OI up", side: "put" },
  PUT_UW: { label: "Put unwinding", rule: "Price up, OI down", side: "put", uw: true },
  NEUTRAL: { label: "Neutral", rule: "No clear signal", side: "flat" },
};
const phaseOf = (k) => PHASES[k] || PHASES.NEUTRAL;
const clsOf = (p) => `${p.side}${p.uw ? " uw" : ""}`;

const ICONS = {
  up: "M3 14.5 8 9.5l3 3 6-7M12.2 5.5H17v4.8",
  down: "M3 5.5l5 5 3-3 6 7M12.2 14.5H17V9.7",
  flat: "M3.5 10h13",
  candles: "M6 3v2.5M6 13.5V17M14 3v3M14 12v5M4 5.5h4v8H4zM12 6h4v6h-4z",
  ahead: "M4 5l5 5-5 5M11 5l5 5-5 5",
  group: "M3.5 3.5h5v5h-5zM11.5 3.5h5v5h-5zM3.5 11.5h5v5h-5zM11.5 11.5h5v5h-5z",
};
const Icon = ({ d }) => <svg viewBox="0 0 20 20" width="19" height="19" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={ICONS[d]} /></svg>;
const phaseIcon = (p) => (p.side === "flat" ? "flat" : p.uw ? "down" : "up"); // which way the OI of the phase went
const Badge = ({ k }) => { const p = phaseOf(k); return <span className={`s4-badge ${clsOf(p)}`}>{p.label}</span>; };

const fmtPx = (v) => `\u20B9${v.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const lasted = (min) => (min >= 60 ? `${Math.floor(min / 60)}h${min % 60 ? ` ${min % 60}m` : ""}` : `${min}m`);
export const seriesNote = (status) => (status === "na" ? "OI data unavailable for this stock." : status === "retry" ? "Unable to fetch OI data. Retrying..." : "Fetching OI data...");

// Axis from 0 (or below) to just past the data, in at most `n` equal "nice" steps
function niceAxis(lo, hi, n) {
  const span = Math.max(hi - lo, 0.4);
  if (-lo < span * 0.02) lo = 0; // a hair below 0% needs no step of its own
  if (hi < span * 0.02) hi = 0;
  if (lo < 0) lo -= span * 0.04;
  if (hi > 0 || lo === 0) hi += span * 0.04;
  const base = Math.pow(10, Math.floor(Math.log10(span / n)));
  for (const f of [1, 2, 2.5, 5, 10, 20, 25, 50, 100]) {
    const step = f * base, a = Math.floor(lo / step + 1e-9), b = Math.ceil(hi / step - 1e-9);
    if (b - a <= n) return { lo: a * step, hi: b * step, step, n: b - a };
  }
  return { lo, hi, step: (hi - lo) / n, n };
}

/* The charts draw one reading per 3 minutes, which keeps a whole day calm to read; in the first hour every one.
   Each point is a stored reading, nothing is averaged, and the newest one is always there. Now and then a reading
   comes without a price: of the 3 minutes the first one with the fewest missing values is taken. */
const STEP_MIN = 3;
const holes = (r) => (r.price == null) + (r.fut == null) + (r.sec == null);
function chartRows(rows) {
  const last = rows[rows.length - 1], slots = new Map();
  if (last.m - rows[0].m < 60) return rows;
  for (const r of rows) {
    const q = Math.floor((r.m - OPEN_MIN) / STEP_MIN), had = slots.get(q);
    if (!had || holes(r) < holes(had)) slots.set(q, r);
  }
  const out = [...slots.values()];
  return out[out.length - 1] === last ? out : [...out, last];
}

/* Height of each chart, so that both fit one screen: the window less the page header (73) and what stands around the
   charts (197). A tall window has room for the cards above them as well (194). A phone has bars at the top and the bottom. */
const onResize = (f) => { window.addEventListener("resize", f); return () => window.removeEventListener("resize", f); };
const useWindowHeight = () => useSyncExternalStore(onResize, () => document.documentElement.clientHeight, () => 800);
function chartHeight(vh, narrow) {
  const charts = (vh - 73 - 197) / 2;
  if (narrow) return Math.round(Math.min(175, Math.max(130, charts - 60)));
  return Math.round(Math.min(340, Math.max(150, Math.min(charts, 240), charts - 97)));
}

export default function OiOverview({ st }) {
  return st.series?.points.length ? <Session s={st.series} /> : <div className="oic-note">{seriesNote(st.status)}</div>;
}

/* One card: name and change % on top, the figure below, a note on its right if there is one. chg: null = unknown */
function Card({ k, title, icon = LINES[k].icon, chg, value, full, children }) {
  const up = Math.sign(chg ?? 0), tone = k === "put" || k === "call" ? k : toneOf(up);
  return (
    <section className={`s4-card ${k}`} style={{ "--k": LINES[k].color, "--chip": LINES[k].chip }}>
      <div className="s4-ch"><span className="s4-ic"><Icon d={icon} /></span><h4>{title}</h4>{chg != null && <span className={`s4-pct num ${tone}`}>{arrow(up)} {fmtPct(chg, 2)}</span>}</div>
      <div className="s4-fig num"><div className="s4-val" title={full}>{value}</div>{children && <div className="s4-side">{children}</div>}</div>
    </section>
  );
}
/* A change in the tooltip: the arrow says which way, the colour is that of the cards */
const Chg = ({ v, side }) => { const up = v == null ? 0 : Math.sign(Number(v.toFixed(2))); return <em className={up ? side || toneOf(up) : "flat"}>{up ? `${arrow(up)} ` : ""}{fmtPct(v, 2)}</em>; };
const toneOf = (up) => (up < 0 ? "call" : up > 0 ? "put" : "flat");

/* One figure and its change against `was`, the previous close (for OI without one: the first reading of the day) */
const Metric = ({ now, was, note, ...card }) => {
  const chg = was > 0 && now != null ? (now / was - 1) * 100 : null;
  return <Card chg={chg} {...card}>{now == null ? "Price unavailable" : chg == null ? "Change unavailable" : note}</Card>;
};

/* The sector of the stock: its name and how its F&O stocks have moved on average, nothing else */
const SectorCard = ({ s }) => <Card k="sec" title="Sector" chg={s.change} value={s.name} />;

function Session({ s }) {
  const [ref, mw] = useBox(), vh = useWindowHeight();
  const [at, setAt] = useState(null);  // reading under the pointer: { i, x, id of the chart }
  const [off, setOff] = useState({});  // lines the user switched off
  const rows = s.points, prev = s.prevClose, last = rows[rows.length - 1];
  const hasFut = rows.some((r) => r.fut != null);
  const price = (k) => newestPrice(rows, k);
  const sector = s.sector, hasSec = Boolean(sector) && rows.some((r) => r.sec != null);
  // Without a stored previous close the change is measured from the day's first reading, and the OI cards say so.
  const oiNote = (k) => (s.baselineSource === "first_snapshot" || prev[k] == null ? "Since first reading" : null);
  const base = Object.fromEntries(Object.keys(LINES).map((k) => [k, prev[k] ?? rows.find((r) => r[k] != null)?.[k]]));
  const pct = (r, k) => (k === "sec" ? r.sec : r[k] != null && base[k] > 0 ? (r[k] / base[k] - 1) * 100 : null);

  /* ----- geometry: both charts have the same size and time axis ----- */
  const dots = chartRows(rows);
  const known = (k) => dots.filter((r) => pct(r, k) != null), endOf = (k) => known(k).pop(); // a missing price does not cut the line
  const W = mw || 900, narrow = W < 640, h = chartHeight(vh, narrow);
  const left = narrow ? 42 : 52, right = 18, pw = W - left - right, TOP = 10;
  const x0 = OPEN_MIN, x1 = Math.max(last.m, OPEN_MIN + 15), xs = (m) => left + ((m - x0) / (x1 - x0)) * pw;
  const charts = [
    { id: "price", title: "Price through the day", keys: ["price", hasFut && "fut", hasSec && "sec"].filter(Boolean), n: 4 },
    { id: "oi", title: "OI through the day", keys: ["put", "call"], n: 5 },
  ];
  charts.forEach((c) => {
    c.on = c.keys.filter((k) => !off[k]);
    const v = [0, ...rows.flatMap((r) => c.on.map((k) => pct(r, k)).filter((q) => q != null))];
    c.ax = niceAxis(Math.min(...v), Math.max(...v), c.n);
    c.y = (q) => TOP + ((c.ax.hi - q) / (c.ax.hi - c.ax.lo)) * h;
    c.yOf = (r, k) => { const q = pct(r, k); return q == null ? null : c.y(q); };
  });
  // a time every 15 minutes, or as many as fit
  const step = [15, 30, 60, 120].find((q) => (q / (x1 - x0)) * pw >= 38) || 180, times = [];
  for (let m = x0; m <= x1; m += step) times.push(m);

  /* ----- phases ----- */
  const blocks = (s.phases || []).map((b) => ({ ...b, a: toMin(b.from), b: toMin(b.to) }));
  const totals = s.phaseTotals || {}, allMin = Object.values(totals).reduce((x, y) => x + y, 0);
  const share = (k) => (allMin ? ((totals[k] || 0) / allMin) * 100 : 0);
  const rule = s.phaseRule;

  /* ----- pointer ----- */
  const move = (e, id) => {
    const px = e.clientX - e.currentTarget.ownerSVGElement.getBoundingClientRect().left;
    const m = x0 + ((px - left) / pw) * (x1 - x0);
    let i = 0;
    for (let k = 1; k < dots.length; k++) if (Math.abs(dots[k].m - m) < Math.abs(dots[i].m - m)) i = k;
    setAt({ i, x: px, id });
  };
  const hr = at && dots[Math.min(at.i, dots.length - 1)];
  const hb = hr && (blocks.find((b) => hr.m > b.a && hr.m <= b.b) || (hr.m === blocks[0]?.a ? blocks[0] : null));
  // A minute without a trade keeps the last price for 20 minutes, as on the cards; the tooltip then says from when it is
  const seen = (k) => (hr[k] == null && (k === "price" || k === "fut") && rows.findLast((r) => r[k] != null && r.m < hr.m && hr.m - r.m <= 20)) || hr;
  const toggle = (k) => { const c = charts.find((q) => q.keys.includes(k)); setOff((o) => (o[k] ? { ...o, [k]: false } : c.on.length > 1 ? { ...o, [k]: true } : o)); }; // one line of a chart always stays

  const nameOf = (k) => (k === "sec" ? `${sector.name} sector` : LINES[k].label);
  const oiCard = (k) => <Metric k={k} title={LINES[k].label} icon={last[k] < base[k] ? "down" : "up"} value={fmtOI(last[k])} full={fullOI(last[k])} now={last[k]} was={base[k]} note={oiNote(k)} />;
  const pxCard = (k, title) => <Metric k={k} title={title} value={price(k) != null ? fmtPx(price(k)) : "n/a"} now={price(k)} was={prev[k]} />;

  return (
    <div className="s4">
      <div className={`s4-top n${3 + hasFut + hasSec}`}>
        {pxCard("price", "Stock price")}
        {hasFut && pxCard("fut", `Futures${s.futLabel ? ` ${s.futLabel}` : ""}`)}
        {hasSec && <SectorCard s={sector} />}
        {oiCard("put")}
        {oiCard("call")}
      </div>

      <section className="s4-main">
        <div ref={ref} onPointerLeave={() => setAt(null)}>
          {charts.map((c) => (
            <figure className="s4-chart" key={c.id}>
              <figcaption>
                <h4>{c.title}</h4>
                <div role="group" aria-label="Show or hide a line">
                  {c.keys.map((k) => (
                    <button type="button" key={k} aria-pressed={!off[k]} onClick={() => toggle(k)} style={{ "--k": LINES[k].color }} title={off[k] ? "Show this line" : "Hide this line"}><i />{nameOf(k)}</button>
                  ))}
                </div>
              </figcaption>
              <div className="s4-plot">
                <svg width={W} height={TOP + h + 24} role="img" aria-label={`${c.title}, change in % from 09:15 to ${hhmm(last.m)}: ${c.on.map(nameOf).join(", ")}`}>
                  {hb && <rect x={xs(hb.a)} y={TOP} width={xs(hb.b) - xs(hb.a)} height={h} fill="var(--so-ink)" fillOpacity="0.045" />}
                  {times.map((m) => <text key={m} x={xs(m)} y={TOP + h + 20} textAnchor="middle" className="s4-tick">{hhmm(m)}</text>)}
                  {Array.from({ length: c.ax.n + 1 }, (_, i) => c.ax.lo + i * c.ax.step).map((v) => (
                    <text key={v} x={left - 9} y={c.y(v) + 4} textAnchor="end" className="s4-tick">{Math.abs(v) < 1e-9 ? "0%" : `${v > 0 ? "+" : ""}${Number(v.toFixed(2))}%`}</text>
                  ))}
                  <line x1={left} x2={left + pw} y1={c.y(0)} y2={c.y(0)} className="s4-zero" />
                  <line x1={xs(last.m)} x2={xs(last.m)} y1={TOP} y2={TOP + h} className="s4-now" />
                  {[...c.on].reverse().map((k) => (
                    <path key={k} d={gapPath(known(k), xs, (r) => c.yOf(r, k))} fill="none" stroke={LINES[k].color} strokeWidth={k === "fut" || k === "sec" ? 2 : 2.4} strokeLinejoin="round" strokeLinecap="round" />
                  ))}
                  {[...c.on].reverse().map((k) => endOf(k) && <circle key={k} cx={xs(endOf(k).m)} cy={c.yOf(endOf(k), k)} r={narrow ? 3.4 : 4} fill={LINES[k].color} />)}
                  {hr && (
                    <g pointerEvents="none">
                      <line x1={xs(hr.m)} x2={xs(hr.m)} y1={TOP} y2={TOP + h} stroke="var(--so-mute)" strokeOpacity="0.7" />
                      {c.on.map((k) => pct(hr, k) != null && <circle key={k} cx={xs(hr.m)} cy={c.yOf(hr, k)} r="4.5" fill={LINES[k].color} stroke="var(--so-card)" strokeWidth="2" />)}
                    </g>
                  )}
                  <rect x={left} y={0} width={pw + right} height={TOP + h} fill="transparent" style={{ touchAction: "pan-y" }} onPointerMove={(e) => move(e, c.id)} onPointerDown={(e) => move(e, c.id)} />
                </svg>

                {hr && at.id === c.id && (
                  <div className="oic-tooltip s4-tip num" style={narrow // on a phone below the chart, so that it covers neither the lines nor the finger
                    ? { left: 0, right: 0, width: "auto", top: TOP + h + 26 }
                    : { left: at.x, top: 0, transform: `translateX(${at.x > W / 2 ? "calc(-100% - 16px)" : "16px"})` }}>
                    <div className="s4-tt"><b>{hhmm(hr.m)}</b>{hb && <Badge k={hb.phase} />}</div>
                    {charts.flatMap((q) => q.keys).map((k) => {
                      const r = seen(k), oi = k === "put" || k === "call";
                      return (
                        <div className="s4-g" key={k}>
                          <i style={{ background: LINES[k].color }} />
                          <span>{nameOf(k)}</span>
                          <b>{k === "sec" ? "" : r[k] == null ? "n/a" : oi ? fmtOI(r[k]) : fmtPx(r[k])}</b>
                          <Chg v={pct(r, k)} side={oi ? k : null} />
                        </div>
                      );
                    })}
                    {["price", hasFut && "fut"].filter((k) => k && seen(k) !== hr).map((k) => <p key={k}>{nameOf(k)} as of {hhmm(seen(k).m)}</p>)}
                  </div>
                )}
              </div>
            </figure>
          ))}
        </div>
      </section>

      <section className="s4-time">
        <header><h4>Time in each phase</h4>{rule && <span>A phase is read every {rule.minutes} minutes from the {hasFut ? "futures" : "stock"} price and the OI. Moves under {rule.pricePct}% in price or {rule.oiPct}% in OI do not count.</span>}</header>
        <div className="s4-bar" aria-hidden="true">{Object.keys(PHASES).filter((k) => totals[k]).map((k) => <span key={k} className={clsOf(PHASES[k])} style={{ width: `${share(k)}%` }} />)}</div>
        <div className="s4-leg">
          {Object.entries(PHASES).map(([k, p]) => (
            <div key={k} className={totals[k] ? undefined : "none"}>
              <span className={`s4-ic ${clsOf(p)}`}><Icon d={phaseIcon(p)} /></span>
              <span><b>{p.label}</b><em>{p.rule}</em></span>
              <strong className="num">{lasted(totals[k] || 0)}<small>{Math.round(share(k))}%</small></strong>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
