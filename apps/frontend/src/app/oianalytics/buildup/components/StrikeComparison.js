"use client";

import React, { useEffect, useRef } from 'react';
import { num, fmt, cssv, atmIdx } from '../utils/buildupEngine';
import { lineChart } from '../utils/svgHelpers';

export function StrikeComparison({ D, S, setS, showTip, hideTip, theme }) {
  const chartCRef = useRef(null);
  const chartPRef = useRef(null);
  const chartMRef = useRef(null);

  /* Ensure legs contain valid strikes for current dataset D */
  useEffect(() => {
    if (!D || !D.K || D.K.length === 0) return;
    const validLegs = (S.legs || []).filter((l) => D.K.includes(l.k));
    if (validLegs.length === 0) {
      const safeT = Math.max(0, Math.min(S.t ?? 0, (D.NB || 1) - 1));
      const cwK = D.K[D.callWall?.[safeT] ?? 0] ?? D.K[0];
      const pwK = D.K[D.putWall?.[safeT] ?? 0] ?? D.K[0];
      setS((prev) => ({
        ...prev,
        legs: [
          { k: cwK, c: true, p: false },
          { k: pwK, c: false, p: true },
        ],
      }));
    } else if (validLegs.length !== S.legs.length) {
      setS((prev) => ({
        ...prev,
        legs: validLegs,
      }));
    }
  }, [D, S.legs, S.t, setS]);

  if (!D) return null;

  const t = S.t,
    isBuild = S.lab === 'build';

  /* Calculate leg series data */
  const legSeries = () => {
    const seen = new Set(),
      legs = [];
    S.legs.forEach((l) => {
      if (D.K.indexOf(l.k) < 0) return;
      ['c', 'p'].forEach((sd) => {
        if (!l[sd]) return;
        const id = l.k + sd;
        if (seen.has(id)) return;
        seen.add(id);
        const i = D.K.indexOf(l.k),
          src = isBuild
            ? sd === 'c'
              ? D.cC
              : D.cP
            : sd === 'c'
            ? D.oiC
            : D.oiP,
          v = [];
        for (let b = 0; b < D.NB; b++) v.push(src[b][i]);
        legs.push({ k: l.k, s: sd, v, cur: v[t] });
      });
    });

    ['c', 'p'].forEach((sd) =>
      legs
        .filter((l) => l.s === sd)
        .sort((a, b) => b.cur - a.cur)
        .forEach((l, j) => {
          l.rank = j;
        })
    );

    const pat = [false, '6 4', '2 4', '9 3 2 3'];
    return legs.map((l) => ({
      name: `${num(l.k)} ${l.s === 'c' ? 'CE' : 'PE'}`,
      v: l.v,
      s: l.s,
      color: cssv(l.s === 'c' ? '--call' : '--put'),
      dash: pat[Math.min(l.rank, 3)],
      w: l.rank ? 1.9 : 2.5,
      tf: (x) => fmt(x, isBuild && x > 0),
    }));
  };

  const series = legSeries();
  const hasC = series.some((x) => x.s === 'c'),
    hasP = series.some((x) => x.s === 'p'),
    both = hasC && hasP;

  const fx = (x) => fmt(x, isBuild && x > 0);
  const what = isBuild ? 'build-up and unwinding' : 'open interest';

  /* Render charts when dependencies or layout change */
  useEffect(() => {
    if (both && S.view === 'split') {
      if (chartCRef.current) {
        lineChart(
          chartCRef.current,
          {
            h: 270,
            ml: 58,
            label: `Call ${what}`,
            f0: fx,
            series: series.filter((x) => x.s === 'c'),
          },
          D,
          S,
          showTip,
          hideTip
        );
      }
      if (chartPRef.current) {
        lineChart(
          chartPRef.current,
          {
            h: 270,
            ml: 58,
            label: `Put ${what}`,
            f0: fx,
            series: series.filter((x) => x.s === 'p'),
          },
          D,
          S,
          showTip,
          hideTip
        );
      }
    } else {
      if (chartMRef.current) {
        const title =
          (series.length <= 2
            ? series.map((x) => x.name).join(' vs ')
            : 'Selected strikes') +
          ' · ' +
          what;
        lineChart(
          chartMRef.current,
          { h: 330, ml: 58, label: title, f0: fx, series },
          D,
          S,
          showTip,
          hideTip
        );
      }
    }
  }, [series, S.view, S.lab, S.t, D, both, theme]);

  /* Options list for dropdown */
  const opts = [...D.K]
    .reverse()
    .map((k) => (
      <option key={k} value={k}>
        {num(k)}
      </option>
    ));

  /* Leg controls handlers */
  const updateLegK = (i, newK) => {
    const legs = [...S.legs];
    legs[i] = { ...legs[i], k: +newK };
    setS((prev) => ({ ...prev, legs }));
  };

  const toggleLegSide = (i, sd) => {
    const legs = S.legs.map((l, idx) => {
      if (idx !== i) return l;
      const ot = sd === 'c' ? 'p' : 'c';
      if (l[sd] && !l[ot]) return l;
      return { ...l, [sd]: !l[sd] };
    });
    setS((prev) => ({ ...prev, legs }));
  };

  const removeLeg = (i) => {
    const legs = S.legs.filter((_, idx) => idx !== i);
    setS((prev) => ({ ...prev, legs }));
  };

  const addLeg = () => {
    const a = D.K[atmIdx(D, S.t)];
    const legs = [...S.legs, { k: a, c: true, p: true }];
    if (legs.length > 4) legs.shift();
    setS((prev) => ({ ...prev, legs }));
  };

  const applyPreset = (preset) => {
    const t = S.t;
    const legs =
      preset === 'walls'
        ? [
            { k: D.K[D.callWall[t]], c: true, p: false },
            { k: D.K[D.putWall[t]], c: false, p: true },
          ]
        : [{ k: D.K[atmIdx(D, t)], c: true, p: true }];
    setS((prev) => ({ ...prev, legs }));
  };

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
              ['net', 'Net OI'],
            ].map(([v, l]) => (
              <button
                key={v}
                data-v={v}
                aria-pressed={S.lab === v}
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
                aria-pressed={S.view === v}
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
        {S.legs.map((l, i) => (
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
              onChange={(e) => updateLegK(i, e.target.value)}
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
            {S.legs.length > 1 && (
              <button
                className="x"
                aria-label="Remove this strike"
                onClick={() => removeLeg(i)}
              >
                ×
              </button>
            )}
          </div>
        ))}
        <button
          className="btn"
          id="legAdd"
          disabled={S.legs.length >= 4}
          onClick={addLeg}
        >
          + Add strike
        </button>
        <span className="presets">
          <button className="btn" onClick={() => applyPreset('walls')}>
            Call wall vs put wall
          </button>
          <button className="btn" onClick={() => applyPreset('atm')}>
            ATM call and put
          </button>
        </span>
      </div>

      {/* Grid container */}
      <div className={`lab-grid ${both && S.view === 'split' ? '' : 'one'}`}>
        {both && S.view === 'split' ? (
          <>
            <div>
              <div className="lab-h">
                <h4>Call {what}</h4>
              </div>
              <div className="chart" ref={chartCRef}></div>
            </div>
            <div>
              <div className="lab-h">
                <h4>Put {what}</h4>
              </div>
              <div className="chart" ref={chartPRef}></div>
            </div>
          </>
        ) : (
          <div>
            <div className="lab-h">
              <h4>
                {(series.length <= 2
                  ? series.map((x) => x.name).join(' vs ')
                  : 'Selected strikes') +
                  ' · ' +
                  what}
              </h4>
            </div>
            <div className="chart" ref={chartMRef}></div>
          </div>
        )}
      </div>
    </section>
  );
}
