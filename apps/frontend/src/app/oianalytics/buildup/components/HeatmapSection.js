"use client";

import React, { useState, useEffect, useRef } from 'react';
import { num, fmt, timeOf, atmIdx } from '../utils/buildupEngine';

const SIDES = [
  ['call', 'Call'],
  ['put', 'Put'],
  ['split', 'Split'],
  ['net', 'Net', 'Net = Put − Call (green: put build-up leads, red: call build-up leads)'],
  ['total', 'Total', 'Total = Put + Call (overall OI added or cut, no direction)'],
];

export function HeatmapSection({ D, S, setS, showTip, hideTip, onToggleLeg }) {
  const containerRef = useRef(null);
  const [activeCol, setActiveCol] = useState(null);
  const [activeRow, setActiveRow] = useState(null);

  // Auto-scroll to the rightmost column when data or state updates
  useEffect(() => {
    if (containerRef.current) {
      containerRef.current.scrollLeft = containerRef.current.scrollWidth;
    }
  }, [D, S.bn, S.range]);

  if (!D || !D.NB) return null;

  const t = Math.max(0, Math.min(S.t ?? 0, D.NB - 1));
  const n = S.bn || 5;

  const cols = [{ base: true, a: 0, b: 0 }];
  for (let s = 1; s <= t; s += n) {
    cols.push({ a: s, b: Math.min(s + n - 1, t) });
  }

  // A column with no stored bucket is "no data", not "no change".
  const missing = (c) => !c.base && D.real && !D.real.slice(c.a, c.b + 1).some(Boolean);
  // A per-bucket column right after a "no data" column also holds the change
  // that happened during that gap (it is measured from the last stored value).
  const afterGap = (j) =>
    S.metric !== 'cum' && j > 1 && !missing(cols[j]) && missing(cols[j - 1]);
  const gapStart = (j) => {
    let k = j - 1;
    while (k > 1 && missing(cols[k - 1])) k--;
    return cols[k];
  };

  const ai = atmIdx(D, t);
  const range = S.range || 10;
  const lo = Math.max(0, ai - range);
  const hi = Math.min((D.n || 1) - 1, ai + range);
  const rows = [];
  for (let i = hi; i >= lo; i--) rows.push(i);

  const cwI = D.callWall?.[t] ?? -1;
  const pwI = D.putWall?.[t] ?? -1;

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

  const fmtPct = (v) => {
    if (v === null || v === undefined || isNaN(v)) return '—';
    const s = v >= 0 ? '+' : '−';
    return s + Math.abs(v).toFixed(2) + '%';
  };

  const cumM = S.metric === 'cum';
  const sLo = cumM ? 1e5 : 1e4;
  const sHi = cumM ? 1e7 : 1e6;

  const al = (v) => {
    const a = Math.abs(v);
    return a < sLo
      ? 0.06
      : 0.12 + 0.78 * Math.min(1, Math.log(a / sLo) / Math.log(sHi / sLo));
  };
  const alB = (v) => {
    const a = Math.abs(v);
    return a < 1e5 ? 0.05 : 0.05 + 0.4 * Math.min(1, Math.log(a / 1e5) / Math.log(100));
  };
  const tone = (v, sd) =>
    v === 0
      ? 'z'
      : sd === 't'
      ? v > 0 ? 'ca' : 'cu'
      : sd === 'c'
      ? v > 0 ? 'cr' : 'cg'
      : v > 0 ? 'cg' : 'cr';
  const dark = (v) => (v !== 0 && al(v) > 0.62 ? ' hi' : '');
  const lab = (v) =>
    v === 0 ? '·' : `<span class="ar">${v > 0 ? '▲' : '▼'}</span>${fmt(Math.abs(v))}`;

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
  const cpLabel =
    S.side === 'call'
      ? 'Call'
      : S.side === 'put'
      ? 'Put'
      : S.side === 'total'
      ? 'Put + Call'
      : 'Put − Call';

  /* Handlers for Tooltips */
  const handleCellMouseMove = (rIdx, c, e, j) => {
    const strikePrice = D.K?.[rIdx];
    if (strikePrice === undefined) return;

    const safeB = Math.max(0, Math.min(c.b ?? 0, (D.NB || 1) - 1));
    const safeAPrev = Math.max(0, Math.min(Math.max(0, (c.a ?? 1) - 1), (D.NB || 1) - 1));
    const safeI = Math.max(0, Math.min(rIdx, (D.n || 1) - 1));

    if (c.base) {
      const callOI = D.oiC?.[0]?.[safeI] ?? 0;
      const putOI = D.oiP?.[0]?.[safeI] ?? 0;
      const callPct = pctChange(D.oiC, 0, safeI);
      const putPct = pctChange(D.oiP, 0, safeI);
      showTip(
        `<b>${num(strikePrice)}</b> at ${timeOf(0, D.timestamps)}<div class="r"><span>Call OI</span><span class="m">${fmt(callOI)}</span>${callPct != null ? `<span class="pct">${callPct >= 0 ? '+' : '−'}${Math.abs(callPct).toFixed(2)}%</span>` : ''}</div><div class="r"><span>Put OI</span><span class="m">${fmt(putOI)}</span>${putPct != null ? `<span class="pct">${putPct >= 0 ? '+' : '−'}${Math.abs(putPct).toFixed(2)}%</span>` : ''}</div>`,
        e
      );
      return;
    }

    const cv = val('c', safeI, c);
    const pv = val('p', safeI, c);
    const callOI = D.oiC?.[safeB]?.[safeI] ?? 0;
    const putOI = D.oiP?.[safeB]?.[safeI] ?? 0;
    const cPct = pctChange(D.oiC, safeB, safeI);
    const pPct = pctChange(D.oiP, safeB, safeI);

    const sp = (v) => `<span class="m">${v === 0 ? '0' : fmt(v, true)}</span>`;
    const fromB = j !== undefined && afterGap(j) ? Math.max(0, gapStart(j).a - 1) : safeAPrev;
    const span =
      S.metric === 'cum'
        ? `${timeOf(0, D.timestamps)} to ${timeOf(safeB, D.timestamps)}`
        : `${timeOf(fromB, D.timestamps)} to ${timeOf(safeB, D.timestamps)}${
            fromB !== safeAPrev ? ' (includes a no-data gap)' : ''
          }`;

    showTip(
      `<b>${num(
        strikePrice
      )}</b> · ${span}<div class="r"><span>Call change</span>${sp(
        cv
      )}${cPct != null ? `<span class="pct">${cPct >= 0 ? '+' : '−'}${Math.abs(cPct).toFixed(2)}%</span>` : ''}</div><div class="r"><span>Put change</span>${sp(
        pv
      )}${pPct != null ? `<span class="pct">${pPct >= 0 ? '+' : '−'}${Math.abs(pPct).toFixed(2)}%</span>` : ''}</div><div class="r"><span>Call OI</span><span class="m">${fmt(
        callOI
      )}</span></div><div class="r"><span>Put OI</span><span class="m">${fmt(
        putOI
      )}</span></div>`,
      e
    );
  };

  const handleHeaderMouseMove = (c, e) => {
    const timeStr = c.base
      ? `at ${timeOf(0, D.timestamps)}`
      : S.metric === 'cum'
      ? `${timeOf(0, D.timestamps)} to ${timeOf(c.b, D.timestamps)}`
      : `${timeOf(Math.max(0, (c.a ?? 1) - 1), D.timestamps)} to ${timeOf(c.b, D.timestamps)}`;
    const spotVal = D.spot?.[c.b] ?? 0;
    showTip(
      `<b>Time: ${timeStr}</b><div class="r"><span>Spot Price</span><span class="m">${num(spotVal, 1)}</span></div>`,
      e
    );
  };

  const handleStrikeMouseMove = (strikePrice, e) => {
    const currentSpot = D.spot?.[t] ?? 0;
    const diff = strikePrice - currentSpot;
    const distStr = diff >= 0 ? `+${num(diff, 1)}` : num(diff, 1);
    showTip(
      `<b>Strike ${num(strikePrice)}</b><div class="r"><span>Distance to Spot</span><span class="m">${distStr}</span></div>`,
      e
    );
  };

  const handleTableMouseLeave = () => {
    setActiveCol(null);
    setActiveRow(null);
    hideTip();
  };

  const red = 'linear-gradient(90deg,rgba(var(--call-rgb),.12),rgba(var(--call-rgb),.9))';
  const grn = 'linear-gradient(90deg,rgba(var(--put-rgb),.12),rgba(var(--put-rgb),.9))';
  const scaleTxt = cumM ? '1L, 10L, 1Cr' : '10K, 1L, 10L';

  return (
    <section className="panel c12">
      <div className="ph">
        <div>
          <h3>Build-up by time and strike</h3>
          <p>
            The 09:15 column is the total open interest at the open. Every column
            after it is the change in that period. Higher strikes are at the top.
          </p>
        </div>
        <div className="ctl">
          <div className="seg" id="sSide" role="group" aria-label="Side">
            {SIDES.map(([v, l, tip]) => (
              <button
                key={v}
                data-v={v}
                title={tip}
                aria-pressed={S.side === v}
                onClick={() => setS((prev) => ({ ...prev, side: v }))}
              >
                {l}
              </button>
            ))}
          </div>
          <div className="seg" id="sMetric" role="group" aria-label="Measure">
            {[
              ['bucket', 'Per bucket'],
              ['cum', 'Since open'],
            ].map(([v, l]) => (
              <button
                key={v}
                data-v={v}
                aria-pressed={S.metric === v}
                onClick={() => setS((prev) => ({ ...prev, metric: v }))}
              >
                {l}
              </button>
            ))}
          </div>
          <div className="seg" id="sBucket" role="group" aria-label="Bucket size">
            {[
              [1, '3M'],
              [5, '15M'],
              [10, '30M'],
              [15, '45M'],
              [20, '1H'],
            ].map(([v, l]) => (
              <button
                key={v}
                data-v={v}
                aria-pressed={S.bn === v}
                onClick={() => setS((prev) => ({ ...prev, bn: v }))}
              >
                {l}
              </button>
            ))}
          </div>
          <div className="seg" id="sRange" role="group" aria-label="Strike range">
            {[
              [5, '±5'],
              [10, '±10'],
              [15, '±15'],
              [22, 'All'],
            ].map(([v, l]) => (
              <button
                key={v}
                data-v={v}
                aria-pressed={S.range === v}
                onClick={() => setS((prev) => ({ ...prev, range: v }))}
              >
                {l}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div
        className="hm"
        id="hm"
        ref={containerRef}
        onMouseLeave={handleTableMouseLeave}
      >
        <table className={`hmt ${wide ? 'wide' : ''}`}>
          <thead>
            <tr>
              <th className="k">Strike</th>
              {cols.map((c, j) => (
                <th
                  key={j}
                  data-c={j}
                  className={`${c.base ? 'base' : ''}${
                    j === cols.length - 1 ? ' last' : ''
                  }${activeCol === j ? ' hl' : ''}`}
                  onMouseEnter={() => setActiveCol(j)}
                  onMouseMove={(e) => handleHeaderMouseMove(c, e)}
                >
                  {timeOf(c.b, D.timestamps)}
                  {c.base && <span className="bh">OI</span>}
                  {!c.base && c.b === D.liveSlot && <span className="bh">live</span>}
                  {missing(c) && <span className="bh" title="No bucket stored for this time (collector gap)">no data</span>}
                  {afterGap(j) && (
                    <span
                      className="bh"
                      title={`Includes the change from ${timeOf(Math.max(0, gapStart(j).a - 1), D.timestamps)}, because the previous column has no data`}
                    >
                      +gap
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
                  className={`${c.base ? 'base' : ''}${
                    activeCol === j ? ' hl' : ''
                  }`}
                  onMouseEnter={() => setActiveCol(j)}
                  onMouseMove={(e) => handleHeaderMouseMove(c, e)}
                >
                  {Math.round(D.spot?.[c.b] ?? 0)}
                </th>
              ))}
            </tr>
            <tr className="cp">
              <th className="k">{wide ? 'Call · Put' : ''}</th>
              {cols.map((c, j) => {
                const b = c.base ? 'base' : '';
                return wide ? (
                  <th
                    key={j}
                    data-c={j}
                    className={`sp2 ${b}${activeCol === j ? ' hl' : ''}`}
                    onMouseEnter={() => setActiveCol(j)}
                    onMouseMove={(e) => handleHeaderMouseMove(c, e)}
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
                    className={`${b} ${
                      S.side === 'call' ? 'lc' : S.side === 'put' ? 'lp' : ''
                    }${activeCol === j ? ' hl' : ''}`}
                    onMouseEnter={() => setActiveCol(j)}
                    onMouseMove={(e) => handleHeaderMouseMove(c, e)}
                  >
                    {cpLabel}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {rows.map((i) => {
              const isAtm = i === ai;
              const isCw = i === cwI;
              const isPw = i === pwI;
              const isSel = S.legs?.some((l) => l.k === D.K[i]);
              const isRowHl = activeRow === i;

              return (
                <tr key={i} className={isAtm ? 'atmrow' : ''}>
                  <th
                    className={`k ${isSel ? 'sel' : ''}${isRowHl ? ' hl' : ''}`}
                    data-k={D.K[i]}
                    title={`Add or remove ${num(D.K[i])} in the comparison`}
                    onClick={() => onToggleLeg && onToggleLeg(D.K[i])}
                    onMouseEnter={() => setActiveRow(i)}
                    onMouseMove={(e) => handleStrikeMouseMove(D.K[i], e)}
                  >
                    {num(D.K[i])}
                    {isAtm && <span className="wt atm">ATM</span>}
                    {isCw && <span className="wt cw">Call wall</span>}
                    {isPw && <span className="wt pw">Put wall</span>}
                  </th>
                  {cols.map((c, j) => {
                    const vs = cell(i, c);
                    const at = atmIdx(D, c.b) === i ? ' at' : '';
                    const bs = c.base ? ' base' : '';
                    const isColHl = activeCol === j;

                    if (c.base) {
                      const cPct = pctChange(D.oiC, 0, i);
                      const pPct = pctChange(D.oiP, 0, i);
                      return (
                        <td
                          key={j}
                          className={`spl${bs}${at}${isColHl ? ' hl' : ''}`}
                          data-r={i}
                          data-c={j}
                          onMouseEnter={() => {
                            setActiveCol(j);
                            setActiveRow(i);
                          }}
                          onMouseMove={(e) => handleCellMouseMove(i, c, e, j)}
                        >
                          <div className={vs.length === 1 ? 'one' : ''}>
                            {vs.map((v, q) => {
                              const pct = q === 0 ? cPct : pPct;
                              const sd = sdList[q];
                              return (
                                <span
                                  key={q}
                                  className={tone(v, sd)}
                                  style={{ '--a': alB(v).toFixed(2) }}
                                >
                                  {!D.openKnown ? '—' : v === 0 ? '·' : fmt(v, sd === 'n')}
                                  {pct != null && (
                                    <span className="pct">
                                      {pct >= 0 ? '+' : '−'}
                                      {Math.abs(pct).toFixed(2)}%
                                    </span>
                                  )}
                                </span>
                              );
                            })}
                          </div>
                        </td>
                      );
                    }

                    // Non-base columns: show value with percentage
                    const cPct = pctChange(D.oiC, c.b, i);
                    const pPct = pctChange(D.oiP, c.b, i);

                    if (wide) {
                      return (
                        <td
                          key={j}
                          className={`spl${at}${isColHl ? ' hl' : ''}`}
                          data-r={i}
                          data-c={j}
                          onMouseEnter={() => {
                            setActiveCol(j);
                            setActiveRow(i);
                          }}
                          onMouseMove={(e) => handleCellMouseMove(i, c, e, j)}
                        >
                          <div>
                            {vs.map((v, q) => {
                              const pctVal = q === 0 ? cPct : pPct;
                              return (
                                <span
                                  key={q}
                                  className={`${tone(v, q ? 'p' : 'c')}${dark(v)}`}
                                  style={{ '--a': al(v).toFixed(2) }}
                                >
                                  {missing(c) ? '—' : v === 0 ? '·' : fmt(v, true)}
                                  {pctVal != null && !missing(c) && (
                                    <span className="pct">
                                      {pctVal >= 0 ? '+' : '−'}
                                      {Math.abs(pctVal).toFixed(1)}%
                                    </span>
                                  )}
                                </span>
                              );
                            })}
                          </div>
                        </td>
                      );
                    }

                    const v = vs[0];
                    const cl = tone(v, sdList[0]);
                    const pctVal = sdList[0] === 'c' ? cPct : sdList[0] === 'p' ? pPct : null;
                    return (
                      <td
                        key={j}
                        className={`${cl}${dark(v)}${at}${isColHl ? ' hl' : ''}`}
                        data-r={i}
                        data-c={j}
                        style={{ '--a': al(v).toFixed(2) }}
                        onMouseEnter={() => {
                          setActiveCol(j);
                          setActiveRow(i);
                        }}
                        onMouseMove={(e) => handleCellMouseMove(i, c, e, j)}
                      >
                        <span dangerouslySetInnerHTML={{ __html: missing(c) ? '—' : lab(v) }} />
                        {pctVal != null && !missing(c) && (
                          <span className="pct">
                            {pctVal >= 0 ? '+' : '−'}
                            {Math.abs(pctVal).toFixed(1)}%
                          </span>
                        )}
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div className="legend" id="hmLegend">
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
              <i style={{ background: red }}></i>Red: call build-up ▲ or put
              unwinding ▼
            </span>
            <span>
              <i style={{ background: grn }}></i>Green: put build-up ▲ or call
              unwinding ▼
            </span>
          </>
        )}
        <span>Darker means more OI: {scaleTxt}</span>
        <span>
          <i
            style={{
              boxShadow: 'inset 0 0 0 1.5px var(--ink)',
              background: 'transparent',
            }}
          ></i>
          Strike nearest spot at that time
        </span>
      </div>
    </section>
  );
}