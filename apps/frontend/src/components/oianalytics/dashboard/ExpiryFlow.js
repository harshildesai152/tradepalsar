"use client";

import React, { memo, useState } from "react";
import { Icon, fmtPct, fmtSignedOI } from "./ui";

const NAMES = { put: "Put", call: "Call" };

// A move of nothing reads "0" and "0%", a value that did not arrive reads "—",
// and a % that rounds to zero carries no sign.
const reading = (v, txt, pct = "") => {
  if (!Number.isFinite(v)) return { txt: "—", pct: "—" };
  return v === 0 ? { txt: "0", pct: "0%" } : { txt, pct: pct.replace(/^[+−](?=0\.0%$)/, "") };
};

const Pct = ({ v, children }) => <span className={`xc-pct num ${v ? "" : "nil"}`}>{children}</span>;

// prev -> build up -> unwinding -> now, as one track on a scale both cards share.
function Bridge({ d, max, baseLbl }) {
  const pc = (v) => (max > 0 ? Math.min(100, Math.max(0, (v / max) * 100)) : 0);
  const peak = d.prevVal + d.buildUpVal;
  return (
    <section className="xb" aria-label={`${baseLbl ? `At ${baseLbl}` : "Previous close"} ${d.prev}, plus ${d.buildUp} build up, minus ${d.unwind} unwinding, now ${d.current}`}>
      <header><h4>OI bridge</h4><span>Now<b className="num">{d.current}</b></span></header>
      <div className="xb-track">
        <i className="prev" style={{ width: `${pc(d.prevVal)}%` }} />
        {d.buildUpVal > 0 && <i className="build" style={{ left: `${pc(d.prevVal)}%`, width: `max(3px, ${pc(peak) - pc(d.prevVal)}%)` }} />}
        {d.unwindVal > 0 && <i className="unwind" style={{ left: `${pc(peak - d.unwindVal)}%`, width: `max(3px, ${pc(peak) - pc(peak - d.unwindVal)}%)` }} />}
        <i className="now" style={{ left: `${pc(d.currentVal)}%` }} />
      </div>
      <dl>
        <div><dt><i className="prev" />{baseLbl ? `At ${baseLbl}` : "Prev close"}</dt><dd className="num">{d.prev}</dd></div>
        <div><dt><i className="build" />Build up</dt><dd className="num">{reading(d.buildUpVal, `+${d.buildUp}`).txt}</dd></div>
        <div><dt><i className="unwind" />Unwinding</dt><dd className="num">{reading(d.unwindVal, `−${d.unwind}`).txt}</dd></div>
      </dl>
    </section>
  );
}

function ChangeCard({ side, d, baseLbl, scale, bridgeMax }) {
  const name = NAMES[side];
  const { top, bottom } = scale;
  const at = (v) => ((top - v) / (top - bottom)) * 100;
  const zero = at(0);
  const head = reading(d.netVal, d.net, d.netPct);
  const cols = [
    { k: "build", lbl: "Build up", v: d.buildUpVal, ...reading(d.buildUpVal, `+${d.buildUp}`, d.buildUpPct) },
    { k: "unwind", lbl: "Unwinding", v: -d.unwindVal, ...reading(d.unwindVal, `−${d.unwind}`, d.unwindPct) },
    { k: "net", lbl: "Net change", v: d.netVal, ...head },
  ];
  // Tiny moves keep a 3px bar, always measured from the zero line.
  const box = (v) => (v > 0
    ? { top: `min(${at(v)}%, ${zero}% - 3px)`, bottom: `${100 - zero}%` }
    : { top: `${zero}%`, bottom: `min(${100 - at(v)}%, ${100 - zero}% - 3px)` });
  return (
    <article className={`xc xc-${side}`}>
      <header className="xc-hero">
        <div>
          <h3><i />{name} OI change</h3>
          <p><b className="num">{head.txt}</b><Pct v={d.netVal}>{head.pct}</Pct></p>
        </div>
        <div className="xc-total"><span>Total {name} OI</span><b className="num">{d.current}</b></div>
      </header>
      <div className="xc-cols" style={{ "--zero": zero / 100 }}>
        {cols.map((c) => (
          <div key={c.k} className={`xc-col ${c.k}`} role="img" aria-label={`${name} ${c.lbl.toLowerCase()} ${c.txt}, ${c.pct}`}>
            <div className="xc-lane">
              {c.v !== 0 && <i className={c.v > 0 ? "up" : "dn"} style={box(c.v)} />}
              <div className="xc-read" style={{ bottom: `${100 - at(Math.max(0, c.v))}%` }}><b className="num">{c.txt}</b><Pct v={c.v}>{c.pct}</Pct></div>
            </div>
            <span className="xc-name">{c.lbl}</span>
          </div>
        ))}
      </div>
      <Bridge d={d} max={bridgeMax} baseLbl={baseLbl} />
    </article>
  );
}

// Put / call share of the OI added and the combined change, all from the API.
function NetSplitCard({ put, call, net }) {
  const [hov, setHov] = useState(null);
  const segs = [
    { k: "put", name: "Put", pct: Number(net?.put_share_pct) || 0, d: put },
    { k: "call", name: "Call", pct: Number(net?.call_share_pct) || 0, d: call },
  ];
  const on = (k) => ({ onMouseEnter: () => setHov(k), onMouseLeave: () => setHov(null) });
  const total = reading(Number(net?.total) || 0, fmtSignedOI(net?.total || 0), fmtPct(net?.total_pct || 0));
  const S = 196, c = S / 2, R = 86, T = 20;
  const len = 2 * Math.PI * R;
  // A side that has it all is a closed ring; two sides get a small gap each.
  const gap = segs.every((s) => s.pct >= 0.5) ? 5 : 0;
  return (
    <article className="xc xc-net">
      <header className="xc-hero">
        <h3>Net OI change split</h3>
        <div className="xc-share">
          {[segs[1], segs[0]].map((s) => (
            <span key={s.k} className={`${s.k} ${s.pct < 0.5 ? "nil" : ""}`} {...on(s.k)}><i />{s.name}<b className="num">{s.pct.toFixed(1)}%</b></span>
          ))}
        </div>
        <div className="xc-sbar" aria-hidden="true">
          {[segs[1], segs[0]].map((s) => (s.pct >= 0.5 ? <i key={s.k} className={s.k} style={{ flexGrow: s.pct }} /> : null))}
        </div>
      </header>
      <div className="xc-ring">
        <svg viewBox={`0 0 ${S} ${S}`} role="img" aria-label={`Share of OI added: put ${segs[0].pct.toFixed(1)}%, call ${segs[1].pct.toFixed(1)}%`}>
          <defs>
            {segs.map((s) => (
              <linearGradient key={s.k} id={`oi-ring-${s.k}`} x1="0" y1="0" x2="1" y2="1">
                <stop offset="0" className={`g-${s.k}-0`} /><stop offset=".45" className={`g-${s.k}-1`} /><stop offset="1" className={`g-${s.k}-2`} />
              </linearGradient>
            ))}
          </defs>
          <circle cx={c} cy={c} r={R} fill="none" strokeWidth={T} className="xc-rail" />
          {segs.map((s, i) => {
            if (s.pct < 0.5) return null; // nothing added on this side
            const start = i === 0 ? 0 : segs[0].pct;
            return (
              <circle key={s.k} cx={c} cy={c} r={R} fill="none" strokeWidth={T} stroke={`url(#oi-ring-${s.k})`} className={`xc-arc ${hov && hov !== s.k ? "off" : ""}`}
                strokeDasharray={`${Math.max(0, (s.pct / 100) * len - gap)} ${len}`} transform={`rotate(${-90 + ((start / 100) + gap / 2 / len) * 360} ${c} ${c})`} {...on(s.k)} />
            );
          })}
        </svg>
        <div className="xc-mid">
          <span>Net change</span>
          <b className="num">{total.txt}</b>
          <Pct v={Number(net?.total) || 0}>{total.pct}</Pct>
        </div>
      </div>
      <div className="xc-tiles">
        {segs.map((s) => {
          const t = reading(s.d.netVal, s.d.net, s.d.netPct);
          return (
            <div key={s.k} className={`${s.k} ${hov === s.k ? "on" : ""}`} {...on(s.k)}>
              <span><i />Net {s.name.toLowerCase()} change</span>
              <p><b className="num">{t.txt}</b><Pct v={s.d.netVal}>{t.pct}</Pct></p>
            </div>
          );
        })}
      </div>
    </article>
  );
}

// One drawn set, so every sign has the same weight and size.
const SIGNS = {
  start: <><circle cx="12" cy="12" r="8.5" /><path d="M12 7.5V12l3 2" /></>,
  plus: <path d="M12 5.5v13M5.5 12h13" />,
  minus: <path d="M5.5 12h13" />,
  equal: <path d="M6 9h12M6 15h12" />,
  delta: <path d="M12 5.5l7.2 13H4.8z" />,
};
const Sign = ({ of }) => <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">{SIGNS[of]}</svg>;

// The same numbers face to face: put on the left, call on the right, the metric
// between them. Every bar is on one scale, so any two of them can be compared.
function FlowTable({ ex }) {
  const { put, call } = ex;
  const from = ex.baseLbl;
  const total = (v, txt) => ({ v, txt: reading(v, txt).txt });
  const move = (v, txt, pct) => ({ v, ...reading(v, txt, pct) });
  const rows = [
    { k: "prev", op: "start", label: from ? "Start total" : "Prev total", sub: from ? `OI at ${from}` : "Previous day close", of: (d) => total(d.prevVal, d.prev) },
    { k: "build", op: "plus", label: "Build up", sub: "Positions added", of: (d) => move(d.buildUpVal, `+${d.buildUp}`, d.buildUpPct) },
    { k: "unwind", op: "minus", label: "Unwinding", sub: "Positions removed", of: (d) => move(d.unwindVal, `−${d.unwind}`, d.unwindPct) },
    { k: "now", op: "equal", label: "Total OI", sub: from ? "Start + net change" : "Prev + net change", of: (d) => total(d.currentVal, d.current) },
    { k: "net", op: "delta", label: "Net change", sub: "Build up + unwinding", of: (d) => move(d.netVal, d.net, d.netPct) },
  ];
  const size = (v) => (Number.isFinite(v) ? Math.abs(v) : 0);
  const max = Math.max(...rows.flatMap((r) => [size(r.of(put).v), size(r.of(call).v)]));
  const cell = (r, d, side) => {
    const c = r.of(d);
    return (
      <div className={`xt-cell ${side}`} role="cell">
        <b className="num">{c.txt}</b>
        {c.pct && <Pct v={c.v}>{c.pct}</Pct>}
        <div className="xt-bar">{size(c.v) > 0 && <i style={{ width: `max(3px, ${(size(c.v) / max) * 100}%)` }} />}</div>
      </div>
    );
  };
  return (
    <div className="xt">
      <div className="xt-in" role="table" aria-label={`${ex.label} OI change table`}>
        <div className="xt-row head" role="row">
          <div className="xt-cell put" role="columnheader"><span><i />Put OI</span></div>
          <div className="xt-mid" role="columnheader">Metric</div>
          <div className="xt-cell call" role="columnheader"><span><i />Call OI</span></div>
        </div>
        {rows.map((r) => (
          <div key={r.k} className={`xt-row ${r.k}`} role="row">
            {cell(r, put, "put")}
            <div className="xt-mid" role="rowheader">
              <span className="xt-op" aria-hidden="true"><Sign of={r.op} /></span>
              <div><b>{r.label}</b><small>{r.sub}</small></div>
            </div>
            {cell(r, call, "call")}
          </div>
        ))}
      </div>
    </div>
  );
}

export const ExpiryFlow = memo(function ExpiryFlow({ ex }) {
  const [view, setView] = useState("chart");
  // Both cards share one scale, so a taller bar is always the bigger move.
  const sides = [ex.put, ex.call];
  const maxUp = Math.max(0, ...sides.flatMap((d) => [d.buildUpVal, d.netVal]));
  const maxDn = Math.max(0, ...sides.flatMap((d) => [d.unwindVal, -d.netVal]));
  const span = maxUp + maxDn;
  const scale = span > 0 ? { top: Math.max(maxUp, span * 0.08), bottom: -Math.max(maxDn, span * 0.08) } : { top: 1, bottom: -0.3 };
  const bridgeMax = Math.max(...sides.flatMap((d) => [d.prevVal + d.buildUpVal, d.currentVal]));
  return (
    <div className="xflow">
      <div className="xflow-h">
        <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
          <b className="xflow-t">{ex.label}</b>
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
          <ChangeCard side="put" d={ex.put} baseLbl={ex.baseLbl} scale={scale} bridgeMax={bridgeMax} />
          <ChangeCard side="call" d={ex.call} baseLbl={ex.baseLbl} scale={scale} bridgeMax={bridgeMax} />
          <NetSplitCard put={ex.put} call={ex.call} net={ex.net} />
        </div>
      ) : <FlowTable ex={ex} />}
    </div>
  );
});
