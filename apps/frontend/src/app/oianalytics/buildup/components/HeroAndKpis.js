"use client";

import React from 'react';
import { num, fmt } from '../utils/buildupEngine';
import { spark } from '../utils/svgHelpers';

export function HeroAndKpis({ A, D, S }) {
  if (!A || !D) return null;

  const t = S.t;

  /* ---------- ladder calculation ---------- */
  const cwK = D.K[A.cw],
    pwK = D.K[A.pw],
    sp = A.sp,
    mp = A.mp;
  const lo0 = Math.min(pwK, sp, mp),
    hi0 = Math.max(cwK, sp, mp),
    pd = (hi0 - lo0) * 0.07,
    lo = lo0 - pd,
    hi = hi0 + pd;
  const P = (v) => ((v - lo) / (hi - lo)) * 100;
  const dPut = sp - pwK,
    dCall = cwK - sp;

  /* ---------- KPIs calculation ---------- */
  // "pts today" is vs each instrument's previous close; unknown -> null -> "—".
  const spotNow = D.spot[t],
    dS = D.spotPrev ? spotNow - D.spotPrev : null;
  const pcrNow = D.pcr[t],
    dP = pcrNow - D.pcr[0];
  const fuNow = D.fut ? D.fut[t] : null,
    dF = fuNow && D.futPrev ? fuNow - D.futPrev : null,
    prem = fuNow ? fuNow - spotNow : null;
  // Since 09:15 = now minus the opening (prev-day close) total; "—" without one.
  const cD = D.openKnown ? D.totC[t] - D.totC[0] : null,
    pD = D.openKnown ? D.totP[t] - D.totP[0] : null;
  const cPct = cD !== null && D.totC[0] > 0 ? (cD / D.totC[0]) * 100 : null,
    pPct = pD !== null && D.totP[0] > 0 ? (pD / D.totP[0]) * 100 : null;

  const upto = (arr) => arr.slice(0, t + 1);
  const cv = [],
    qv = [];
  for (let b = 0; b <= t; b++) {
    cv.push(D.totC[b] - D.totC[0]);
    qv.push(D.totP[b] - D.totP[0]);
  }

  const sg = (v, d = 1) => (v === null ? '—' : (v >= 0 ? '+' : '−') + num(Math.abs(v), d));
  const chip = (pc, side) => pc === null ? <span className="pchip">—</span> : (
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
          <div className="mk wall" style={{ left: `${P(pwK)}%` }}>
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
          <div className="mk wall" style={{ left: `${P(cwK)}%` }}>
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
              {num(sp, 1)}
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
                top: '70px',
                left: '-22px',
                color: 'var(--amber)',
              }}
            >
              Max pain {num(mp)}
            </div>
          </div>
        </div>
        <div className="muted" style={{ fontSize: '12px', marginTop: '2px' }}>
          {num(dPut)} pts above the put wall · {num(dCall)} pts below the call wall
        </div>
      </section>

      {/* KPI Cards */}
      <section className="panel c12 kpis" id="kpis">
        <div className="kpi">
          <div className="k">Spot</div>
          <div className="v">{num(spotNow, 1)}</div>
          <div className={`d ${dS === null ? '' : dS >= 0 ? 'up' : 'dn'}`}>{sg(dS)} pts today</div>
          <div
            dangerouslySetInnerHTML={{
              __html: spark(upto(D.spot), 'var(--ink)', 130, 28),
            }}
          />
        </div>
        <div className="kpi">
          <div className="k">Futures</div>
          <div className="v">{fuNow ? num(fuNow, 1) : '—'}</div>
          <div className="d">
            <span className={dF === null ? '' : dF >= 0 ? 'up' : 'dn'}>{sg(dF)} pts today</span> ·
            premium {sg(prem)}
          </div>
          {D.fut && upto(D.fut).filter((v) => v != null).length > 1 && (
            <div
              dangerouslySetInnerHTML={{
                __html: spark(upto(D.fut).filter((v) => v != null), 'var(--amber)', 130, 28),
              }}
            />
          )}
        </div>
        <div className="kpi">
          <div className="k">PCR (OI)</div>
          <div className="v">{pcrNow.toFixed(2)}</div>
          <div className={`d ${dP >= 0 ? 'up' : 'dn'}`}>
            {dP >= 0 ? '▲' : '▼'} {Math.abs(dP).toFixed(3)} today
          </div>
          <div
            dangerouslySetInnerHTML={{
              __html: spark(upto(D.pcr), 'var(--accent)', 130, 28),
            }}
          />
        </div>
        <div className="kpi">
          <div className="k">Max pain</div>
          <div className="v">{num(A.mp)}</div>
          <div className="d">{sg(A.mp - spotNow, 0)} pts from spot</div>
          <div
            dangerouslySetInnerHTML={{
              __html: spark(upto(D.maxPain), 'var(--faint)', 130, 28),
            }}
          />
        </div>
        <div className="kpi">
          <div className="k">ΔCall OI</div>
          <div className="v" style={{ color: 'var(--call)' }}>
            {cD === null ? '—' : fmt(cD, true)}
          </div>
          <div className="d">
            {chip(cPct, 'c')}vs 9:15
          </div>
          <div
            dangerouslySetInnerHTML={{
              __html: spark(cv, 'var(--call)', 130, 28),
            }}
          />
        </div>
        <div className="kpi">
          <div className="k">ΔPut OI</div>
          <div className="v" style={{ color: 'var(--put)' }}>
            {pD === null ? '—' : fmt(pD, true)}
          </div>
          <div className="d">
            {chip(pPct, 'p')}vs 9:15
          </div>
          <div
            dangerouslySetInnerHTML={{
              __html: spark(qv, 'var(--put)', 130, 28),
            }}
          />
        </div>
      </section>
    </>
  );
}
