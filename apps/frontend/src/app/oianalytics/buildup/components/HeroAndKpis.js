"use client";

import React, { memo } from 'react';
import { num, fmt, sg } from '../utils/buildupEngine';
import { spark } from '../utils/svgHelpers';

const Spark = ({ values, color }) => (
  <div dangerouslySetInnerHTML={{ __html: spark(values, color, 130, 28) }} />
);
const upDown = (v) => (v == null ? '' : v >= 0 ? 'up' : 'dn');

export const HeroAndKpis = memo(function HeroAndKpis({ D, t }) {
  /* ---------- ladder: where the markers go ---------- */
  const cwK = D.callWall.strike[t],
    pwK = D.putWall.strike[t],
    mp = D.maxPain[t],
    spotNow = D.spot[t],
    sp = spotNow ?? D.K[D.atm[t]];
  const lo0 = Math.min(pwK, sp, mp),
    hi0 = Math.max(cwK, sp, mp),
    pd = (hi0 - lo0) * 0.07 || 1,
    lo = lo0 - pd,
    hi = hi0 + pd;
  const P = (v) => ((v - lo) / (hi - lo)) * 100;
  const dPut = sp - pwK,
    dCall = cwK - sp;

  /* ---------- KPIs: "today" is against the previous close, OI against 09:15 ---------- */
  const fuNow = D.fut[t],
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
      {/* HERO Section */}
      <section className="panel c12" id="hero">
        <div className="ph">
          <div>
            <h3>Where price sits between the walls</h3>
            <p>
              Call wall: strike at or above spot with the most call OI. Put
              wall: strike at or below spot with the most put OI.
            </p>
          </div>
        </div>
        <div className="ladder">
          <div className="lad-track"></div>
          <div
            className="lad-zone"
            style={{ left: `${P(pwK)}%`, width: `${P(cwK) - P(pwK)}%` }}
          ></div>
          {/* display: the page's other .wall rule is a grid and pushed the labels off their marker */}
          <div className="mk wall" style={{ display: 'block', left: `${P(pwK)}%` }}>
            <div className="stem" style={{ background: 'var(--put)' }}></div>
            <div
              className="val"
              style={{
                position: 'absolute',
                top: '76px',
                left: '-24px',
                color: 'var(--put)',
              }}
            >
              {num(pwK)}
            </div>
            <div
              className="lbl"
              style={{ position: 'absolute', top: '92px', left: '-24px' }}
            >
              Put wall
            </div>
          </div>
          <div className="mk wall" style={{ display: 'block', left: `${P(cwK)}%` }}>
            <div className="stem" style={{ background: 'var(--call)' }}></div>
            <div
              className="val"
              style={{
                position: 'absolute',
                top: '76px',
                left: '-24px',
                color: 'var(--call)',
              }}
            >
              {num(cwK)}
            </div>
            <div
              className="lbl"
              style={{ position: 'absolute', top: '92px', left: '-24px' }}
            >
              Call wall
            </div>
          </div>
          <div className="mk spot" style={{ left: `${P(sp)}%` }}>
            <div className="dot"></div>
            <div
              className="val"
              style={{ position: 'absolute', top: '20px', left: '-30px' }}
            >
              {spotNow == null ? '—' : num(spotNow, 1)}
            </div>
            <div
              className="lbl"
              style={{ position: 'absolute', top: '2px', left: '-10px' }}
            >
              Spot
            </div>
          </div>
          <div className="mk pain" style={{ left: `${P(mp)}%` }}>
            <div className="dia"></div>
            <div
              className="lbl"
              style={{
                position: 'absolute',
                top: '108px', // below the wall labels: max pain is often a wall's strike
                left: '-22px',
                color: 'var(--amber)',
              }}
            >
              Max pain {num(mp)}
            </div>
          </div>
        </div>
        <div className="muted" style={{ fontSize: '12px', marginTop: '10px' }}>
          {spotNow == null
            ? 'Spot was not recorded for this time, so the marker is at the nearest strike'
            : `${num(dPut)} pts above the put wall · ${num(dCall)} pts below the call wall`}
        </div>
      </section>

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
