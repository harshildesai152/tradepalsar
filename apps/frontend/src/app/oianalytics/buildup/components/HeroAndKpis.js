"use client";

import React, { memo } from 'react';
import { num, fmt, sg } from '../utils/buildupEngine';
import { spark } from '../utils/svgHelpers';
import { BetweenWalls } from './BetweenWalls';

const Spark = ({ values, color }) => (
  <div dangerouslySetInnerHTML={{ __html: spark(values, color, 130, 28) }} />
);
const upDown = (v) => (v == null ? '' : v >= 0 ? 'up' : 'dn');

export const HeroAndKpis = memo(function HeroAndKpis({ D, t, tools, showTip, hideTip }) {
  /* ---------- KPIs: "today" is against the previous close, OI against 09:15 ---------- */
  const mp = D.maxPain[t],
    spotNow = D.spot[t],
    fuNow = D.fut[t],
    dS = D.spotChange[t],
    dF = D.futChange[t],
    dP = D.pcrChange[t],
    cD = D.callChange[t],
    pD = D.putChange[t];
  const upto = (arr) => arr.slice(0, t + 1);

  const chip = (pc, side) => pc == null ? <span className="pchip">—</span> : (
    <span
      className="pchip"
      style={{
        '--pc':
          pc >= 0
            ? side === 'c'
              ? 'var(--call)'
              : 'var(--put)'
            : side === 'c'
            ? 'var(--put)'
            : 'var(--call)',
      }}
    >
      {Math.round(pc) === 0 ? '' : pc >= 0 ? '+' : '−'}
      {Math.abs(Math.round(pc))}%
    </span>
  );

  return (
    <>
      <BetweenWalls D={D} t={t} tools={tools} showTip={showTip} hideTip={hideTip} />

      {/* KPI Cards */}
      <section className="panel c12 kpis" id="kpis">
        <div className="kpi">
          <div className="k">Spot</div>
          <div className="v">{spotNow == null ? '—' : num(spotNow, 1)}</div>
          <div className="d">
            <span className={upDown(dS)}>{sg(dS)} pts today</span>
          </div>
          <Spark values={upto(D.spot)} color="var(--ink)" />
        </div>
        <div className="kpi">
          <div className="k">Futures</div>
          <div className="v">{fuNow == null ? '—' : num(fuNow, 1)}</div>
          <div className="d">
            <span className={upDown(dF)}>{sg(dF)} pts today</span> · premium {sg(D.premium[t])}
          </div>
          <Spark values={upto(D.fut)} color="var(--amber)" />
        </div>
        <div className="kpi">
          <div className="k">PCR (OI)</div>
          <div className="v">{D.pcr[t] == null ? '—' : D.pcr[t].toFixed(2)}</div>
          <div className="d">
            <span className={upDown(dP)}>
              {dP == null ? '—' : `${dP >= 0 ? '▲' : '▼'} ${Math.abs(dP).toFixed(3)}`} today
            </span>
          </div>
          <Spark values={upto(D.pcr)} color="var(--accent)" />
        </div>
        <div className="kpi">
          <div className="k">Max pain</div>
          <div className="v">{num(mp)}</div>
          <div className="d">{sg(spotNow == null ? null : mp - spotNow, 0)} pts from spot</div>
          <Spark values={upto(D.maxPain)} color="var(--faint)" />
        </div>
        <div className="kpi">
          <div className="k">ΔCall OI</div>
          <div className="v" style={{ color: 'var(--call)' }}>
            {cD == null ? '—' : fmt(cD, true)}
          </div>
          <div className="d">
            {chip(D.callChangePct[t], 'c')}vs 9:15
          </div>
          <Spark values={upto(D.callChange)} color="var(--call)" />
        </div>
        <div className="kpi">
          <div className="k">ΔPut OI</div>
          <div className="v" style={{ color: 'var(--put)' }}>
            {pD == null ? '—' : fmt(pD, true)}
          </div>
          <div className="d">
            {chip(D.putChangePct[t], 'p')}vs 9:15
          </div>
          <Spark values={upto(D.putChange)} color="var(--put)" />
        </div>
      </section>
    </>
  );
});
