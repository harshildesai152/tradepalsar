"use client";

import React, { memo, useMemo } from 'react';
import { num, fmt } from '../utils/buildupEngine';
import { Chart } from './Chart';

export const TrendsGrid = memo(function TrendsGrid({ D, t, showTip, hideTip }) {
  const { cum, pcr, pain } = useMemo(() => {
    const spot = (more) => ({ name: 'Spot', v: D.spot, w: 1.3, tf: (x) => num(x, 1), ...more });
    return {
      cum: {
        h: 220,
        r1: true,
        ml: 54,
        label: 'Cumulative build-up vs spot',
        f0: (x) => fmt(x),
        f1: (x) => num(x),
        series: [
          // OI added since the 09:15 open (prev-day close baseline).
          { name: 'Call ΔOI', v: D.callChange, color: 'var(--call)', tf: (x) => fmt(x, true) },
          { name: 'Put ΔOI', v: D.putChange, color: 'var(--put)', tf: (x) => fmt(x, true) },
          spot({ color: 'var(--faint)', ax: 1, dash: true }),
        ],
      },
      pcr: {
        h: 220,
        r1: true,
        label: 'PCR trend',
        f0: (x) => x.toFixed(3),
        f1: (x) => num(x),
        series: [
          { name: 'PCR (OI)', v: D.pcr, color: 'var(--accent)', tf: (x) => x.toFixed(3), ax: 0 },
          spot({ color: 'var(--faint)', ax: 1 }),
        ],
      },
      pain: {
        h: 220,
        ml: 52,
        label: 'Max pain migration',
        series: [
          { name: 'Max pain', v: D.maxPain, color: 'var(--amber)', step: true, tf: (x) => num(x) },
          spot({ color: 'var(--ink)' }),
        ],
      },
    };
  }, [D]);
  const chart = (o) => <Chart o={o} D={D} t={t} showTip={showTip} hideTip={hideTip} />;

  return (
    <div
      className="c12 tri"
      style={{
        display: 'grid',
        gridTemplateColumns: 'repeat(12,minmax(0,1fr))',
        gap: '16px',
        padding: 0,
      }}
    >
      <section className="panel c12">
        <div className="ph">
          <div>
            <h3>Cumulative build-up vs spot</h3>
            <p>Call and put OI added since the open</p>
          </div>
        </div>
        {chart(cum)}
      </section>
      <section className="panel c6">
        <div className="ph">
          <div>
            <h3>PCR (OI) trend</h3>
            <p>PCR on the left axis, spot on the right</p>
          </div>
        </div>
        {chart(pcr)}
      </section>
      <section className="panel c6">
        <div className="ph">
          <div>
            <h3>Max pain migration</h3>
            <p>Where option buyers lose the most at expiry</p>
          </div>
        </div>
        {chart(pain)}
      </section>
    </div>
  );
});
