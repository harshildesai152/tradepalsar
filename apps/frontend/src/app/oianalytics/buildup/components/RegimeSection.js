"use client";

import React from 'react';
import { num, fmt, timeOf, REG } from '../utils/buildupEngine';

export function RegimeSection({ D, S, setS, showTip, hideTip }) {
  if (!D) return null;

  const t = S.t,
    rg = D.regime[t] || { k: 'flat', d: 0, ds: 0 };

  return (
    <section className="panel c12" id="regime">
      <div className="ph" style={{ marginBottom: '14px' }}>
        <h3 style={{ fontSize: '16px' }}>Regime (Intraday)</h3>
      </div>
      <div className="quad">
        {['lb', 'sb', 'sc', 'lu'].map((k) => (
          <div
            key={k}
            className={`q ${rg.k === k ? 'on' : ''}`}
            style={{ '--rc': `var(${REG[k].v})` }}
            {...(rg.k === k ? { 'aria-current': 'true' } : {})}
          >
            <span className="ic">
              <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2.4"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
                dangerouslySetInnerHTML={{ __html: REG[k].ic }}
              />
            </span>
            <div>
              <div className="n">{REG[k].n}</div>
              <div className="c">{REG[k].c}</div>
            </div>
            {rg.k === k && <span className="now">Now</span>}
          </div>
        ))}
      </div>
      <div className="strip" id="strip" aria-label="Regime through the day">
        {D.regime.slice(3, t + 1).map((r, j) => {
          const b = j + 3;
          return (
            <span
              key={b}
              data-b={b}
              style={{
                background:
                  r.k === 'flat' ? 'var(--line)' : `var(${REG[r.k].v})`,
              }}
              onMouseMove={(e) => {
                showTip(
                  `<b>${timeOf(b, D.timestamps)}</b> ${
                    r.k === 'flat' ? 'Flat' : REG[r.k].n
                  }<div class="r"><span>ΔOI</span><span class="m">${fmt(
                    r.d,
                    true
                  )}</span></div><div class="r"><span>Δspot</span><span class="m">${
                    r.ds >= 0 ? '+' : '−'
                  }${num(Math.abs(r.ds), 1)}</span></div>`,
                  e
                );
              }}
              onMouseLeave={hideTip}
              onClick={() => setS((prev) => ({ ...prev, t: b }))}
            />
          );
        })}
      </div>
    </section>
  );
}
