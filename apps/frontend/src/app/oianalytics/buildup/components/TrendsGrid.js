"use client";

import React, { useEffect, useRef } from 'react';
import { num, fmt, cssv, totWin } from '../utils/buildupEngine';
import { lineChart } from '../utils/svgHelpers';

export function TrendsGrid({ D, S, showTip, hideTip, theme }) {
  const pcrRef = useRef(null);
  const painRef = useRef(null);
  const cumRef = useRef(null);

  if (!D) return null;

  useEffect(() => {
    const ink = cssv('--ink'),
      acc = cssv('--accent'),
      am = cssv('--amber'),
      cl = cssv('--call'),
      pt = cssv('--put'),
      fa = cssv('--faint');

    if (pcrRef.current) {
      lineChart(
        pcrRef.current,
        {
          h: 220,
          r1: true,
          label: 'PCR trend',
          f0: (x) => x.toFixed(3),
          f1: (x) => num(x),
          series: [
            {
              name: 'PCR (OI)',
              v: D.pcr,
              color: acc,
              tf: (x) => x.toFixed(3),
              ax: 0,
            },
            {
              name: 'Spot',
              v: D.spot,
              mask: D.spotReal,
              color: fa,
              ax: 1,
              w: 1.3,
              tf: (x) => num(x, 1),
            },
          ],
        },
        D,
        S,
        showTip,
        hideTip
      );
    }

    if (painRef.current) {
      lineChart(
        painRef.current,
        {
          h: 220,
          label: 'Max pain migration',
          ml: 52,
          series: [
            {
              name: 'Max pain',
              v: D.maxPain,
              color: am,
              step: true,
              tf: (x) => num(x),
            },
            {
              name: 'Spot',
              v: D.spot,
              mask: D.spotReal,
              color: ink,
              w: 1.3,
              tf: (x) => num(x, 1),
            },
          ],
        },
        D,
        S,
        showTip,
        hideTip
      );
    }

    if (cumRef.current) {
      const cc = [],
        pp = [];
      for (let b = 0; b < D.NB; b++) {
        // OI added since the 09:15 open (prev-day close baseline).
        cc.push(totWin(D, 'c', 1, Math.max(1, b)) * (b ? 1 : 0));
        pp.push(totWin(D, 'p', 1, Math.max(1, b)) * (b ? 1 : 0));
      }
      lineChart(
        cumRef.current,
        {
          h: 220,
          r1: true,
          ml: 54,
          label: 'Cumulative build-up vs spot',
          f0: (x) => fmt(x),
          f1: (x) => num(x),
          series: [
            {
              name: 'Call ΔOI',
              v: cc,
              color: cl,
              tf: (x) => fmt(x, true),
            },
            {
              name: 'Put ΔOI',
              v: pp,
              color: pt,
              tf: (x) => fmt(x, true),
            },
            {
              name: 'Spot',
              v: D.spot,
              mask: D.spotReal,
              color: fa,
              ax: 1,
              dash: true,
              w: 1.3,
              tf: (x) => num(x, 1),
            },
          ],
        },
        D,
        S,
        showTip,
        hideTip
      );
    }
  }, [D, S.t, theme]);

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
        <div className="chart" id="chCum" ref={cumRef}></div>
      </section>
      <section className="panel c6">
        <div className="ph">
          <div>
            <h3>PCR (OI) trend</h3>
            <p>PCR on the left axis, spot on the right</p>
          </div>
        </div>
        <div className="chart" id="chPcr" ref={pcrRef}></div>
      </section>
      <section className="panel c6">
        <div className="ph">
          <div>
            <h3>Max pain migration</h3>
            <p>Where option buyers lose the most at expiry</p>
          </div>
        </div>
        <div className="chart" id="chPain" ref={painRef}></div>
      </section>
    </div>
  );
}
