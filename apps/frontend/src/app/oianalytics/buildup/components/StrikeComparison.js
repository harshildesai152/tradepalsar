"use client";

import React, { memo, useMemo } from 'react';
import { num, fmt } from '../utils/buildupEngine';
import { Chart } from './Chart';

const MAX_LEGS = 4;
const DASHES = [false, '6 4', '2 4', '9 3 2 3']; // by size at the viewed time, biggest first

/** The strikes to start with: the call wall against the put wall. */
export const wallLegs = (D, t) => [
  { k: D.callWall.strike[t], c: true, p: false },
  { k: D.putWall.strike[t], c: false, p: true },
];

export const StrikeComparison = memo(function StrikeComparison({ D, t, legs, lab, view, setS, showTip, hideTip }) {
  const isBuild = lab === 'build';
  const what = isBuild ? 'build-up and unwinding' : 'open interest';
  const setLegs = (next) => setS((prev) => ({ ...prev, legs: next }));

  /* One line per chosen strike and side */
  const series = useMemo(() => {
    const seen = new Set(),
      lines = [];
    legs.forEach((l) => {
      const i = D.at.get(l.k);
      if (i === undefined) return;
      ['c', 'p'].forEach((sd) => {
        if (!l[sd] || seen.has(l.k + sd)) return;
        seen.add(l.k + sd);
        const oi = sd === 'c' ? D.oiC : D.oiP;
        const v = oi.map((row) => (!isBuild ? row[i] : D.openKnown ? row[i] - oi[0][i] : null));
        lines.push({ k: l.k, s: sd, v });
      });
    });
    const rank = new Map();
    ['c', 'p'].forEach((sd) =>
      lines
        .filter((l) => l.s === sd)
        .sort((a, b) => b.v[t] - a.v[t])
        .forEach((l, j) => rank.set(l, j))
    );
    return lines.map((l) => ({
      name: `${num(l.k)} ${l.s === 'c' ? 'CE' : 'PE'}`,
      v: l.v,
      s: l.s,
      color: l.s === 'c' ? 'var(--call)' : 'var(--put)',
      dash: DASHES[Math.min(rank.get(l), DASHES.length - 1)],
      w: rank.get(l) ? 1.9 : 2.5,
      tf: (x) => fmt(x, isBuild && x > 0),
    }));
  }, [D, t, legs, isBuild]);

  const both = series.some((x) => x.s === 'c') && series.some((x) => x.s === 'p');
  const split = both && view === 'split';
  const title = `${series.length <= 2 ? series.map((x) => x.name).join(' vs ') : 'Selected strikes'} · ${what}`;

  const charts = useMemo(() => {
    const chart = (h, label, list) => ({ h, ml: 58, label, what: isBuild ? 'OI change since 09:15' : 'OI', f0: (x) => fmt(x, isBuild && x > 0), series: list });
    return split
      ? [
          chart(270, `Call ${what}`, series.filter((x) => x.s === 'c')),
          chart(270, `Put ${what}`, series.filter((x) => x.s === 'p')),
        ]
      : [chart(330, title, series)];
  }, [split, series, title, what, isBuild]);

  const opts = useMemo(
    () =>
      [...D.K].reverse().map((k) => (
        <option key={k} value={k}>
          {num(k)}
        </option>
      )),
    [D.K]
  );

  const toggleLegSide = (i, sd) =>
    setLegs(
      legs.map((l, idx) => {
        if (idx !== i) return l;
        const ot = sd === 'c' ? 'p' : 'c';
        return l[sd] && !l[ot] ? l : { ...l, [sd]: !l[sd] };
      })
    );
  const atm = D.K[D.atm[t]];

  return (
    <section className="panel c12" id="lab">
      <div className="ph">
        <div>
          <h3>Strike comparison</h3>
          <p id="labSub">
            {isBuild
              ? 'Pick strikes, then turn CE and PE on or off for each. Above zero is building, below zero is unwinding.'
              : 'Pick strikes, then turn CE and PE on or off for each. Lines show total open interest.'}
          </p>
        </div>
        <div className="ctl">
          <div className="seg" id="sLab" role="group" aria-label="Measure">
            {[
              ['build', 'Intraday build-up'],
              ['oi', 'Open interest'],
            ].map(([v, l]) => (
              <button
                key={v}
                data-v={v}
                aria-pressed={lab === v}
                onClick={() => setS((prev) => ({ ...prev, lab: v }))}
              >
                {l}
              </button>
            ))}
          </div>
          <div
            className="seg"
            id="sView"
            role="group"
            aria-label="Chart layout"
            style={{ display: both ? '' : 'none' }}
          >
            {[
              ['merged', 'One chart'],
              ['split', 'CE and PE apart'],
            ].map(([v, l]) => (
              <button
                key={v}
                data-v={v}
                aria-pressed={view === v}
                onClick={() => setS((prev) => ({ ...prev, view: v }))}
              >
                {l}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Legs bar */}
      <div className="legs-bar" id="legs">
        {legs.map((l, i) => (
          <div
            key={i}
            className={`leg-chip ${l.c && l.p ? 'both' : ''}`}
            data-i={i}
            style={{
              '--c': l.c && !l.p ? 'var(--call)' : 'var(--put)',
            }}
          >
            <select
              className="sel"
              aria-label={`Strike ${i + 1}`}
              value={l.k}
              onChange={(e) => setLegs(legs.map((x, idx) => (idx === i ? { ...x, k: +e.target.value } : x)))}
            >
              {opts}
            </select>
            <div className="seg" role="group" aria-label="Sides, pick one or both">
              <button
                data-s="c"
                aria-pressed={!!l.c}
                onClick={() => toggleLegSide(i, 'c')}
              >
                CE
              </button>
              <button
                data-s="p"
                aria-pressed={!!l.p}
                onClick={() => toggleLegSide(i, 'p')}
              >
                PE
              </button>
            </div>
            {legs.length > 1 && (
              <button
                className="x"
                aria-label="Remove this strike"
                onClick={() => setLegs(legs.filter((_, idx) => idx !== i))}
              >
                ×
              </button>
            )}
          </div>
        ))}
        <button
          className="btn"
          id="legAdd"
          disabled={legs.length >= MAX_LEGS}
          onClick={() => setLegs([...legs, { k: atm, c: true, p: true }].slice(-MAX_LEGS))}
        >
          + Add strike
        </button>
        <span className="presets">
          <button className="btn" onClick={() => setLegs(wallLegs(D, t))}>
            Call wall vs put wall
          </button>
          <button className="btn" onClick={() => setLegs([{ k: atm, c: true, p: true }])}>
            ATM call and put
          </button>
        </span>
      </div>

      {/* Grid container */}
      <div className={`lab-grid ${split ? '' : 'one'}`}>
        {charts.map((o, j) => (
          <div key={split ? `split${j}` : 'one'}>
            <div className="lab-h">
              <h4>{o.label}</h4>
            </div>
            <Chart o={o} D={D} t={t} showTip={showTip} hideTip={hideTip} />
          </div>
        ))}
      </div>
    </section>
  );
});
