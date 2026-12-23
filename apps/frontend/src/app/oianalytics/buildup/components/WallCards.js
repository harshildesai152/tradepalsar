"use client";

import React, { memo } from 'react';
import { num, fmt } from '../utils/buildupEngine';
import { spark } from '../utils/svgHelpers';

export const WallCards = memo(function WallCards({ D, t }) {
  const renderWallCard = (side) => {
    const w = side === 'c' ? D.callWall : D.putWall,
      K = w.strike[t],
      oi = w.oi[t],
      dTot = w.change[t], // since 09:15 (the previous session's close)
      pct = w.change_pct[t],
      st = w.state[t], // what it did in the last 15 minutes
      pts = D.spot[t] == null ? null : K - D.spot[t];
    const i = D.at.get(K),
      series = (side === 'c' ? D.oiC : D.oiP).slice(0, t + 1).map((row) => row[i]);
    const col = side === 'c' ? 'var(--call)' : 'var(--put)';
    const stTxt = { build: '▲ Building', unwind: '▼ Unwinding', hold: '■ Holding' }[st];

    return (
      <section className="panel c6" id={side === 'c' ? 'wallC' : 'wallP'}>
        <div className="ph" style={{ marginBottom: '10px' }}>
          <h3>{side === 'c' ? 'Resistance wall' : 'Support wall'}</h3>
          <span className={`tag ${st}`} title="Its OI over the last 15 minutes">{stTxt}</span>
        </div>
        <div className="wall2">
          <div>
            <div className="big" style={{ color: col }}>
              {num(K)}
              <small>{side === 'c' ? 'CE' : 'PE'}</small>
            </div>
            <div className="muted" style={{ marginTop: '4px' }}>
              {pts == null ? '—' : `${num(Math.abs(pts))} pts ${pts >= 0 ? 'above' : 'below'} spot`}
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
                {dTot == null ? '—' : fmt(dTot, true)}
                <span
                  className="pchip"
                  style={{
                    '--pc': pct == null ? 'var(--faint)' : pct >= 0 ? col : side === 'c' ? 'var(--put)' : 'var(--call)',
                  }}
                  title="Change against this strike's OI at 9:15"
                >
                  {pct == null ? '—' : Math.round(pct) === 0 ? '0%' : `${pct >= 0 ? '+' : '−'}${Math.abs(Math.round(pct))}%`}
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
});
