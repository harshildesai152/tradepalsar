"use client";

import React from 'react';
import { num, fmt, wallState, sumWin } from '../utils/buildupEngine';
import { spark } from '../utils/svgHelpers';

export function WallCards({ A, D, S }) {
  if (!A || !D) return null;

  const renderWallCard = (side) => {
    const i = side === 'c' ? A.cw : A.pw,
      t = S.t,
      K = D.K[i],
      oiA = side === 'c' ? D.oiC : D.oiP;
    const oi = oiA[t][i],
      st = wallState(side, i, D, t),
      pts = K - D.spot[t];
    // Since 09:15 = now minus this strike's opening (prev-day close) OI.
    const oi0 = oiA[0][i],
      dTot = D.openKnown ? oi - oi0 : null,
      pct = dTot !== null && oi0 > 0 ? (dTot / oi0) * 100 : null;
    const series = [];
    for (let b = 0; b <= t; b++) series.push(oiA[b][i]);
    const col = side === 'c' ? 'var(--call)' : 'var(--put)';
    const stTxt = { build: '▲ Building', unwind: '▼ Unwinding', hold: '■ Holding' }[st];

    return (
      <section className="panel c6" id={side === 'c' ? 'wallC' : 'wallP'}>
        <div className="ph" style={{ marginBottom: '10px' }}>
          <h3>{side === 'c' ? 'Resistance wall' : 'Support wall'}</h3>
          <span className={`tag ${st}`}>{stTxt}</span>
        </div>
        <div className="wall2">
          <div>
            <div className="big" style={{ color: col }}>
              {num(K)}
              <small>{side === 'c' ? 'CE' : 'PE'}</small>
            </div>
            <div className="muted" style={{ marginTop: '4px' }}>
              {num(Math.abs(pts))} pts {pts >= 0 ? 'above' : 'below'} spot
            </div>
          </div>
          <div
            className="w-spark"
            dangerouslySetInnerHTML={{
              __html: spark(series, col, 240, 64),
            }}
          />
          <div className="w-stats">
            <div>
              <div className="k">Open interest</div>
              <div className="v">{fmt(oi)}</div>
            </div>
            <div>
              <div className="k">{side === 'c' ? 'ΔCall OI' : 'ΔPut OI'} since 9:15</div>
              <div className="v">
                {dTot === null ? '—' : fmt(dTot, true)}
                <span
                  className="pchip"
                  style={{
                    '--pc': pct === null ? 'var(--faint)' : pct >= 0 ? col : side === 'c' ? 'var(--put)' : 'var(--call)',
                  }}
                  title="Change against this strike's OI at 9:15"
                >
                  {pct === null ? '—' : Math.round(pct) === 0 ? '0%' : `${pct >= 0 ? '+' : '−'}${Math.abs(Math.round(pct))}%`}
                </span>
              </div>
            </div>
          </div>
        </div>
      </section>
    );
  };

  return (
    <>
      {renderWallCard('c')}
      {renderWallCard('p')}
    </>
  );
}
