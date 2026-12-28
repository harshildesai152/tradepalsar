"use client";

import React, { memo, useEffect, useId, useMemo, useRef, useState } from 'react';
import { num, fmt, timeOf, clamp, LAST_SLOT } from '../utils/buildupEngine';
import './trends.css';

const TOP = 8; // above the highest line of the scale
const AXIS = 28; // the times below it

const oiTick = (v) => (v === 0 ? '0' : fmt(v).replace('-', '−').replace(/(\.\d*?)0+(?=\D|$)/, '$1').replace(/\.(?=\D|$)/, ''));
const priceTick = (v) => num(v, v % 1 ? 1 : 0);
const SPOT = { id: 'spot', name: 'Spot', of: (D) => D.spot, text: (v) => num(v, 1) };

const CHARTS = [
  {
    id: 'cum',
    title: 'Cumulative build-up vs spot',
    sub: 'Call and put OI added since the open',
    h: 216,
    left: oiTick,
    base: 0,
    series: [
      { id: 'call', name: 'Call ΔOI', of: (D) => D.callChange, text: (v) => fmt(v, true) },
      { id: 'put', name: 'Put ΔOI', of: (D) => D.putChange, text: (v) => fmt(v, true) },
      { ...SPOT, right: true },
    ],
  },
  {
    id: 'pcr',
    title: 'PCR (OI) trend',
    sub: 'PCR on the left axis, spot on the right',
    h: 192,
    left: (v) => String(+v.toFixed(3)),
    series: [
      { id: 'pcr', name: 'PCR (OI)', of: (D) => D.pcr, text: (v) => v.toFixed(2), area: true },
      { ...SPOT, right: true },
    ],
  },
  {
    id: 'pain',
    title: 'Max pain migration',
    sub: 'Where option buyers lose the most at expiry',
    h: 192,
    left: priceTick,
    series: [
      { id: 'pain', name: 'Max pain', of: (D) => D.maxPain, text: (v) => num(v), step: true, area: true },
      SPOT,
    ],
  },
];

/** Lowest and highest stored value of some series, over the whole day: the scale stands still in the past. */
function extent(D, series, base) {
  let lo = base ?? Infinity,
    hi = base ?? -Infinity,
    any = false;
  series.forEach((s) =>
    s.of(D).forEach((v, i) => {
      if (!D.real[i] || !Number.isFinite(v)) return;
      any = true;
      lo = Math.min(lo, v);
      hi = Math.max(hi, v);
    })
  );
  if (!any) return null;
  if (base != null && lo === hi) return [base, base + 1e5]; // 09:15: nothing added yet
  const pad = (hi - lo) * 0.05 || Math.abs(hi) * 0.002 || 1;
  return [lo === base ? lo : lo - pad, hi === base ? hi : hi + pad];
}

/** The scale with `k` round steps (1, 2, 2.5, 5 ...) that wastes the least room around [lo, hi]. */
function scale([lo, hi], k) {
  const first = Math.floor(Math.log10((hi - lo) / k));
  for (let e = first; e <= first + 2; e++)
    for (const m of [1, 2, 2.5, 5]) {
      const step = m * 10 ** e;
      const from = Math.floor(lo / step + 1e-9);
      if ((from + k) * step >= hi - step * 1e-9) return { lo: from * step, hi: (from + k) * step, at: (j) => (from + j) * step };
    }
  return { lo, hi, at: (j) => lo + ((hi - lo) * j) / k };
}

/** Both scales on the same lines: the number of steps that suits the two of them best. */
function scales(left, right) {
  const waste = (e, s) => (e ? 1 - (e[1] - e[0]) / (s.hi - s.lo) : 0);
  let best = null;
  for (const k of [4, 5, 3, 6]) {
    const l = left && scale(left, k),
      r = right && scale(right, k),
      w = waste(left, l) + waste(right, r);
    if (!best || w < best.w - 0.02) best = { k, l, r, w };
  }
  return best;
}

/** Stretches without a reading, as [slot before, slot after]. */
function holes(D, t) {
  const out = [];
  let prev = null;
  for (let i = 0; i <= t; i++) {
    if (!D.real[i]) continue;
    if (prev !== null && i - prev > 1) out.push([prev, i]);
    prev = i;
  }
  return out;
}

/** The runs of neighbouring stored slots of a series, as lists of [slot, value]. */
function runs(D, v, t) {
  const out = [];
  let run = null;
  for (let i = 0; i <= t; i++) {
    if (!D.real[i] || !Number.isFinite(v[i])) {
      run = null;
      continue;
    }
    if (!run) out.push((run = []));
    run.push([i, v[i]]);
  }
  return out;
}

const r1 = (x) => Math.round(x * 10) / 10;
const line = (run, X, Y, step) =>
  run
    .map(([i, v], k) => (k === 0 ? `M${r1(X(i))} ${r1(Y(v))}` : step ? `H${r1(X(i))}V${r1(Y(v))}` : `L${r1(X(i))} ${r1(Y(v))}`))
    .join('') + (run.length === 1 ? 'h.01' : '');

/** Areas between call and put, split where the lines cross: who has added more since the open. */
function between(D, call, put, t, X, Y) {
  const out = { call: '', put: '' };
  let side = null,
    prev = null,
    a = [],
    b = [];
  const close = () => {
    if (side && a.length > 1) out[side] += `M${a.join('L')}L${b.reverse().join('L')}Z`;
    side = null;
    a = [];
    b = [];
  };
  const add = (x, c, p) => {
    a.push(`${r1(x)} ${r1(Y(c))}`);
    b.push(`${r1(x)} ${r1(Y(p))}`);
  };
  for (let i = 0; i <= t; i++) {
    if (!D.real[i] || !Number.isFinite(call[i]) || !Number.isFinite(put[i])) {
      close();
      prev = null;
      continue;
    }
    const d = call[i] - put[i];
    if (prev !== null && side && d !== 0 && d > 0 !== (side === 'call')) {
      const was = call[prev] - put[prev];
      const f = was / (was - d);
      const at = call[prev] + (call[i] - call[prev]) * f;
      const x = X(prev) + (X(i) - X(prev)) * f;
      add(x, at, at);
      close();
      side = d > 0 ? 'call' : 'put';
      add(x, at, at);
    } else if (!side && d !== 0) {
      side = d > 0 ? 'call' : 'put';
      if (prev !== null) add(X(prev), call[prev], put[prev]);
    }
    if (side) add(X(i), call[i], put[i]);
    prev = i;
  }
  close();
  return out;
}

/** One card. `at` = the slot under the pointer, the same in all three. */
function TrendCard({ c, D, t, at, setAt, wide }) {
  const host = useRef(null);
  const [W, setW] = useState(0);
  const uid = useId();

  useEffect(() => {
    const el = host.current;
    const ro = new ResizeObserver(() => setW(Math.round(el.clientWidth)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const twoAxes = c.series.some((s) => s.right);
  const ml = c.id === 'pcr' ? 42 : 54;
  const iw = Math.max(1, W - ml - (twoAxes ? 54 : 14));
  const floor = TOP + c.h;

  const pic = useMemo(() => {
    const X = (i) => ml + (iw * i) / LAST_SLOT;
    const s = scales(
      extent(D, c.series.filter((q) => !q.right), c.base),
      twoAxes ? extent(D, c.series.filter((q) => q.right)) : null
    );
    const Y = (z) => (v) => TOP + ((z.hi - v) / (z.hi - z.lo)) * c.h;
    const lines = c.series.map((q) => {
      const z = q.right ? s.r : s.l;
      const v = q.of(D);
      const y = z && Y(z);
      const rs = z ? runs(D, v, t) : [];
      const end = rs.at(-1)?.at(-1);
      return {
        ...q,
        v,
        y,
        d: rs.map((r) => line(r, X, y, q.step)).join(''),
        under: q.area ? rs.filter((r) => r.length > 1).map((r) => `${line(r, X, y, q.step)}V${floor}H${r1(X(r[0][0]))}Z`).join('') : '',
        end: end && { i: end[0], x: X(end[0]), y: y(end[1]) },
      };
    });
    return {
      X,
      lines,
      holes: holes(D, t),
      fill: c.id === 'cum' && s.l ? between(D, lines[0].v, lines[1].v, t, X, lines[0].y) : null,
      marks: Array.from({ length: s.k + 1 }, (_, j) => ({
        y: r1(TOP + c.h - (c.h * j) / s.k),
        l: s.l && c.left(s.l.at(j)),
        r: s.r && priceTick(s.r.at(j)),
        base: !!s.l && c.base != null && s.l.at(j) === c.base,
      })),
    };
  }, [D, t, c, iw, ml, floor, twoAxes]);

  const { X } = pic;
  const every = [5, 10, 20, 40].find((n) => X(n) - ml >= 56) || 40;
  const times = [];
  for (let b = 0; b <= LAST_SLOT; b += every) times.push(b);
  const i = at == null ? null : Math.min(at, t);
  const stored = i != null && D.real[i];
  const live = D.liveSlot >= 0 && t === D.liveSlot;
  // The newest value stands in the legend, spot only for the time under the pointer: it is in all three charts.
  const value = (s) => {
    const v = i == null ? (s.id === 'spot' || !D.real[t] ? null : s.v[t]) : stored ? s.v[i] : NaN;
    return v == null ? (i == null ? null : '—') : Number.isFinite(v) ? s.text(v) : '—';
  };
  const point = (e) => {
    const r = e.currentTarget.getBoundingClientRect();
    setAt(clamp(Math.round(((e.clientX - r.left) / iw) * LAST_SLOT), 0, LAST_SLOT));
  };

  return (
    <section className={`panel tr ${wide ? 'c12' : 'c6'}`} data-c={c.id}>
      <div className="tr-head">
        <div>
          <h3>{c.title}</h3>
          <p>{c.sub}</p>
        </div>
        <div className="tr-key">
          {pic.lines.map((s) => {
            const v = value(s);
            return (
              <span key={s.id} className={`tr-${s.id}`}>
                <i />
                {s.name}
                {v != null && <b>{v}</b>}
              </span>
            );
          })}
        </div>
      </div>
      <div className="tr-host" ref={host} style={{ height: floor + AXIS }}>
        {W > 0 && (
          <>
            <svg width={W} height={floor + AXIS} role="img" aria-label={`${c.title}, 09:15 to 15:40`}>
              <defs>
                <pattern id={`${uid}h`} width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
                  <path d="M0 0V7" className="tr-hatch" />
                </pattern>
                <linearGradient id={`${uid}g`} x1="0" x2="0" y1="0" y2="1" className={`tr-${c.series[0].id}`}>
                  <stop offset="0" stopOpacity=".22" />
                  <stop offset="1" stopOpacity="0" />
                </linearGradient>
              </defs>
              {times.map((b) => <path key={b} className="tr-v" d={`M${r1(X(b))} ${TOP}V${floor}`} />)}
              {pic.marks.map((m) => (
                <g key={m.y}>
                  <path className={m.base ? 'tr-base' : 'tr-h'} d={`M${ml} ${m.y}H${ml + iw}`} />
                  {m.l && <text x={ml - 10} y={m.y + 4} textAnchor="end">{m.l}</text>}
                  {m.r && <text x={ml + iw + 10} y={m.y + 4}>{m.r}</text>}
                </g>
              ))}
              {pic.holes.map(([a, b]) => (
                <rect key={a} x={X(a)} y={TOP} width={X(b) - X(a)} height={c.h} fill={`url(#${uid}h)`} />
              ))}
              {pic.fill?.call && <path className="tr-fill tr-call" d={pic.fill.call} />}
              {pic.fill?.put && <path className="tr-fill tr-put" d={pic.fill.put} />}
              {pic.lines.map((s) => s.under && <path key={s.id} d={s.under} fill={`url(#${uid}g)`} />)}
              <path className="tr-now" d={`M${r1(X(t))} ${TOP}V${floor}`} />
              {[...pic.lines].reverse().map((s) => <path key={s.id} className={`tr-line tr-${s.id}`} d={s.d} />)}
              {times
                .filter((b) => i == null || Math.abs(X(b) - X(i)) > 52)
                .map((b) => (
                  <text key={b} x={X(b)} y={floor + 21} textAnchor="middle">
                    {timeOf(b, D.timestamps)}
                  </text>
                ))}
              {pic.lines.map(
                (s) =>
                  s.end && (
                    <g key={s.id} className={`tr-${s.id}`}>
                      {live && s.end.i === t && <circle className="tr-pulse" cx={s.end.x} cy={s.end.y} r="9" />}
                      <circle className="tr-dot" cx={s.end.x} cy={s.end.y} r="4" />
                    </g>
                  )
              )}
              {i != null && <path className="tr-cross" d={`M${r1(X(i))} ${TOP}V${floor}`} />}
              {stored &&
                pic.lines.map(
                  (s) => s.y && Number.isFinite(s.v[i]) && <circle key={s.id} className={`tr-dot tr-${s.id}`} cx={X(i)} cy={s.y(s.v[i])} r="4.5" />
                )}
            </svg>
            {pic.holes.map(
              ([a, b]) =>
                X(b) - X(a) > 74 && (
                  <span key={a} className="tr-none" style={{ left: X((a + b) / 2), top: TOP + c.h / 2 }}>
                    No data
                  </span>
                )
            )}
            {i != null && (
              <span className="tr-time" style={{ left: X(i), top: floor + 6 }}>
                {timeOf(i, D.timestamps)}
              </span>
            )}
            {/* mouse events cover touch too: a tap shows the values until the next tap elsewhere */}
            <div className="tr-over" style={{ left: ml, width: iw + 8, height: floor }} onMouseMove={point} onMouseLeave={() => setAt(null)} />
          </>
        )}
      </div>
    </section>
  );
}

export const TrendsGrid = memo(function TrendsGrid({ D, t }) {
  const [at, setAt] = useState(null);
  return CHARTS.map((c, k) => <TrendCard key={c.id} c={c} D={D} t={t} at={at} setAt={setAt} wide={k === 0} />);
});
