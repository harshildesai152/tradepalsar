"use client";

import React, { memo, useMemo, useRef } from 'react';
import { num, fmt, sg, timeOf, LAST_SLOT } from '../utils/buildupEngine';
import './top.css';

/* Price runs up the card, as on a trader's chart: resistance overhead, support underneath.
 * The day's path, the strike axis and the OI bars share that one scale. All figures come from
 * the API; this file only places them. */
const H = 264; // height of the plot in px (--bw-h in top.css)
const TAG = 23; // room one price tag needs on the axis
const STEPS = [50, 100, 200, 250, 500, 1000, 2000, 2500, 5000, 10000];
const TIMES = [0, 20, 40, 60, 80, 100, LAST_SLOT];

const pts = (d) => `${num(Math.abs(d))} ${Math.round(Math.abs(d)) === 1 ? 'pt' : 'pts'}`;
const fromSpot = (level, spot) => {
  if (spot == null) return '';
  const d = Math.round(level - spot);
  return d === 0 ? 'at spot' : `${pts(d)} ${d > 0 ? 'above' : 'below'} spot`;
};

/** SVG paths of a per-slot series up to slot t: {solid, dotted}; dotted spans slots nothing was stored for. */
function paths(v, D, t, Y, step) {
  let solid = '',
    dotted = '',
    prev = null;
  for (let b = 0; b <= t; b++) {
    if (!D.real[b] || !Number.isFinite(v[b])) continue;
    const y = Y(v[b]).toFixed(1);
    if (prev === null) solid += `M${b} ${y}h0`;
    else if (b - prev > 1) {
      dotted += `M${prev} ${Y(v[prev]).toFixed(1)}L${b} ${y}`;
      solid += `M${b} ${y}h0`;
    } else solid += step ? `H${b}V${y}` : `L${b} ${y}`;
    prev = b;
  }
  return { solid, dotted };
}

/** The room between the price and a wall over the day, as closed shapes (one per run of stored slots). */
function room(spot, wall, D, t, Y) {
  let d = '',
    run = [];
  const close = () => {
    if (run.length > 1) {
      d += run.map((b, i) => (i ? 'L' : 'M') + `${b} ${Y(spot[b]).toFixed(1)}`).join('');
      for (let i = run.length - 1; i >= 0; i--) {
        d += `V${Y(wall[run[i]]).toFixed(1)}`;
        if (i) d += `H${run[i - 1]}`;
      }
      d += 'Z';
    }
    run = [];
  };
  for (let b = 0; b <= t; b++) {
    if (D.real[b] && Number.isFinite(spot[b])) run.push(b);
    else close();
  }
  close();
  return d;
}

/** Title of the card; `tools` (the expiry) stand on the right. */
export const WallsHead = ({ tools }) => (
  <div className="ph">
    <h3>Where price sits between the walls</h3>
    <div className="bw-tools">{tools}</div>
  </div>
);

export const BetweenWalls = memo(function BetweenWalls({ D, t, tools, showTip, hideTip }) {
  const cross = useRef(null);
  const call = D.callWall.strike[t],
    put = D.putWall.strike[t],
    pain = D.maxPain[t],
    spot = D.spot[t],
    at = spot ?? D.K[D.atm[t]]; // where the price stands when it was not recorded

  const g = useMemo(() => {
    /* ---------- one price scale: the walls, the day's path and max pain ---------- */
    let lo = Math.min(put, at, pain),
      hi = Math.max(call, at, pain);
    for (let b = 0; b <= t; b++) {
      if (!D.real[b] || !Number.isFinite(D.spot[b])) continue;
      lo = Math.min(lo, D.spot[b]);
      hi = Math.max(hi, D.spot[b]);
    }
    const pad = (hi - lo) * 0.085 || 1;
    lo -= pad;
    hi += pad;
    const Y = (v) => ((hi - v) / (hi - lo)) * H;

    /* ---------- tags on the axis: the spot stays put, a wall next to it gives way ---------- */
    const ys = Y(at);
    const tags = { call: Math.min(Y(call), ys - TAG), spot: ys, put: Math.max(Y(put), ys + TAG) };
    const step = STEPS.find((s) => (s / (hi - lo)) * H >= 27) || STEPS[STEPS.length - 1];
    const ticks = [];
    for (let k = Math.ceil(lo / step) * step; k <= hi; k += step) {
      const y = Y(k);
      if (y > 6 && y < H - 6 && Object.values(tags).every((q) => Math.abs(q - y) > 21)) ticks.push([k, y]);
    }

    /* ---------- OI by strike: calls from the spot up, puts from the spot down ---------- */
    const top = Math.max(D.callWall.oi[t], D.putWall.oi[t]) || 1;
    const bars = [];
    let pitch = Infinity;
    D.K.forEach((k, i) => {
      if (k < lo || k > hi) return;
      if (i) pitch = Math.min(pitch, D.K[i] - D.K[i - 1]);
      if (k >= at) bars.push({ i, k, y: Y(k), side: 'call', oi: D.oiC[t][i], wall: k === call });
      if (k <= at) bars.push({ i, k, y: Y(k), side: 'put', oi: D.oiP[t][i], wall: k === put });
    });
    const thick = Math.max(2, Math.min(12, (pitch / (hi - lo)) * H * 0.64));
    // Spot exactly on a strike: that strike has both bars, calls above puts.
    const pair = bars.filter((q) => q.k === at);
    if (pair.length > 1) {
      const off = Math.max(thick / 2 + 0.5, pair.every((q) => q.wall) ? 7 : 0);
      pair.forEach((q) => (q.y += q.side === 'call' ? -off : off));
    }

    return {
      Y,
      tags,
      ticks,
      bars,
      top,
      thick,
      path: paths(D.spot, D, t, Y),
      callPath: paths(D.callWall.strike, D, t, Y, true),
      putPath: paths(D.putWall.strike, D, t, Y, true),
      above: room(D.spot, D.callWall.strike, D, t, Y),
      below: room(D.spot, D.putWall.strike, D, t, Y),
    };
  }, [D, t, call, put, pain, at]);
  const { Y, tags } = g;

  /* ---------- the same levels as a list, highest price first ---------- */
  const change = D.spotChange[t];
  const levels = [
    { id: 'call', name: 'Call wall', v: call, note: fromSpot(call, spot) },
    { id: 'pain', name: 'Max pain', v: pain, note: fromSpot(pain, spot) },
    {
      id: 'spot',
      name: 'Spot',
      v: at,
      note:
        spot == null ? (
          'Not recorded for this time'
        ) : (
          <span className={change == null ? undefined : change >= 0 ? 'up' : 'dn'}>{sg(change)} pts today</span>
        ),
    },
    { id: 'put', name: 'Put wall', v: put, note: fromSpot(put, spot) },
  ].sort((a, b) => b.v - a.v);

  /* ---------- reading values off the chart ---------- */
  const readDay = (e) => {
    const r = cross.current.parentElement.getBoundingClientRect();
    const b = Math.max(0, Math.min(t, Math.round(((e.clientX - r.left) / r.width) * LAST_SLOT)));
    cross.current.style.left = `${(b / LAST_SLOT) * 100}%`;
    cross.current.style.opacity = '1';
    const row = (name, v) => `<div class="r"><span>${name}</span><span class="m">${v}</span></div>`;
    showTip(
      `<b>${timeOf(b, D.timestamps)}</b>` +
        (D.real[b]
          ? row('Call wall', num(D.callWall.strike[b])) +
            row('Spot', D.spot[b] == null ? '—' : num(D.spot[b], 1)) +
            row('Max pain', num(D.maxPain[b])) +
            row('Put wall', num(D.putWall.strike[b]))
          : '<div>No data was stored for this time</div>'),
      e
    );
  };
  const readStrike = (e) => {
    const r = e.currentTarget.getBoundingClientRect();
    const y = e.clientY - r.top;
    let best = null;
    for (const q of g.bars) if (!best || Math.abs(q.y - y) < Math.abs(best.y - y)) best = q;
    if (!best) return;
    const row = (name, now, open) =>
      `<div class="r"><span>${name}</span><span class="m">${fmt(now)}${
        D.openKnown ? `<span class="pct">${fmt(now - open, true)}</span>` : ''
      }</span></div>`;
    showTip(
      `<b>${num(best.k)}</b>` +
        row('Call OI', D.oiC[t][best.i], D.oiC[0][best.i]) +
        row('Put OI', D.oiP[t][best.i], D.oiP[0][best.i]) +
        (D.openKnown ? '<div>Small figures: change since 09:15</div>' : ''),
      e
    );
  };
  const leave = () => {
    if (cross.current) cross.current.style.opacity = '0';
    hideTip();
  };

  const now = timeOf(t, D.timestamps);
  const x = (b) => `${(b / LAST_SLOT) * 100}%`;

  return (
    <section className="panel c12 bw" id="hero" aria-label="Where price sits between the walls">
      <WallsHead tools={tools} />
      <div className="bw-grid">
        <dl className="bw-levels">
          {levels.map((l) => (
            <div key={l.id} className={`bw-level ${l.id}`}>
              <dt>
                <i aria-hidden="true" />
                {l.name}
              </dt>
              <dd className="v">{l.id === 'spot' ? (spot == null ? '—' : num(spot, 1)) : num(l.v)}</dd>
              <dd className="n">{l.note}</dd>
            </div>
          ))}
        </dl>

        <div
          className="bw-plot"
          role="img"
          aria-label={`Spot ${spot == null ? 'not recorded' : num(spot, 1)}, put wall ${num(put)}, call wall ${num(call)}, at ${now}`}
        >
          {/* the day; right of its last reading the levels of now run on to the axis */}
          <div className="bw-day" onMouseMove={readDay} onMouseLeave={leave}>
            {g.ticks.map(([k, y]) => (
              <span key={k} className="bw-line" style={{ top: y }} />
            ))}
            {[
              ['call', Y(call)],
              ['put', Y(put)],
              ['spot', spot == null ? null : Y(at)],
            ].map(
              ([id, y]) =>
                y != null && (
                  <span
                    key={id}
                    className={`bw-to ${id}`}
                    style={{ top: y, left: `calc((100% - var(--gut)) * ${t / LAST_SLOT})` }}
                  />
                )
            )}
            <div className="bw-track">
              <svg viewBox={`0 0 ${LAST_SLOT} ${H}`} preserveAspectRatio="none">
                <defs>
                  <linearGradient id="bw-above" gradientUnits="userSpaceOnUse" x1="0" x2="0" y1={Y(call)} y2={Y(at)}>
                    <stop stopColor="var(--call)" stopOpacity=".17" />
                    <stop offset="1" stopColor="var(--call)" stopOpacity=".02" />
                  </linearGradient>
                  <linearGradient id="bw-below" gradientUnits="userSpaceOnUse" x1="0" x2="0" y1={Y(put)} y2={Y(at)}>
                    <stop stopColor="var(--put)" stopOpacity=".17" />
                    <stop offset="1" stopColor="var(--put)" stopOpacity=".02" />
                  </linearGradient>
                </defs>
                <path d={g.above} fill="url(#bw-above)" />
                <path d={g.below} fill="url(#bw-below)" />
                <path className="bw-p call" d={g.callPath.solid} />
                <path className="bw-p call gap" d={g.callPath.dotted} />
                <path className="bw-p put" d={g.putPath.solid} />
                <path className="bw-p put gap" d={g.putPath.dotted} />
                <path className="bw-p gap" d={g.path.dotted} />
                <path className="bw-p" d={g.path.solid} />
              </svg>
              {spot != null && (
                <span
                  className={`bw-dot${D.liveSlot >= 0 && t === D.liveSlot ? ' live' : ''}`}
                  style={{ left: x(t), top: Y(at) }}
                />
              )}
              <span ref={cross} className="bw-cross" />
            </div>
            {spot != null &&
              [
                ['call', Y(call), Y(at), call - spot],
                ['put', Y(at), Y(put), spot - put],
              ].map(
                ([side, y1, y2, d]) =>
                  y2 - y1 > 40 && (
                    <span key={side} className={`bw-gap ${side}`} style={{ top: y1 + 3, height: y2 - y1 - 6 }}>
                      <b>{pts(d)}</b>
                    </span>
                  )
              )}
          </div>

          {/* the price axis both sides share */}
          <div className="bw-axis">
            {g.ticks.map(([k, y]) => (
              <span key={k} style={{ top: y }}>
                {num(k)}
              </span>
            ))}
            <i className="bw-pain" style={{ top: Y(pain) }} />
            <b className="call" style={{ top: tags.call }}>{num(call)}</b>
            <b className="put" style={{ top: tags.put }}>{num(put)}</b>
            {spot != null && <b className="spot" style={{ top: tags.spot }}>{num(spot, 1)}</b>}
          </div>

          {/* OI at that price */}
          <div className="bw-oi" onMouseMove={readStrike} onMouseLeave={hideTip}>
            <div>
              {g.bars.map((q) => (
                <span
                  key={q.side + q.k}
                  className={`bw-bar ${q.side}${q.wall ? ' wall' : ''}`}
                  style={{ top: q.y, height: g.thick, width: `${(q.oi / g.top) * 100}%` }}
                >
                  {q.wall && <em>{fmt(q.oi)}</em>}
                </span>
              ))}
            </div>
          </div>

          <div className="bw-times">
            {TIMES.map((b) => (
              <span key={b} style={{ left: x(b) }}>
                {timeOf(b, null)}
              </span>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
});
