"use client";

import React from 'react';
import { num, fmt, timeOf, REG } from '../utils/buildupEngine';

// 09:15 -> 15:30 in 3-min slots. The strip always has this many cells so a
// cell never moves: earlier it was cut at the selected time, every cell got
// wider on click, and the mouse then sat on an older bucket (click 12:00 ->
// tooltip / next click showed 11:33).
const SESSION_SLOTS = 126;

export function RegimeSection({ D, S, setS, showTip, hideTip }) {
  if (!D) return null;

  const last = D.NB - 1;
  const t = Math.max(0, Math.min(S.t ?? last, last));
  const rg = D.regime[t] || { k: 'flat', d: 0, ds: 0 };
  const live = t >= last;
  const total = Math.max(SESSION_SLOTS, D.NB);

  const goLive = () => setS((prev) => ({ ...prev, t: last }));

  return (
    <section className="panel c12" id="regime">
      <div
        className="ph"
        style={{ marginBottom: '14px', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '12px' }}
      >
        <h3 style={{ fontSize: '16px' }}>Regime (Intraday)</h3>
        {!live && (
          <button
            type="button"
            className="pchip"
            onClick={goLive}
            title="Stop viewing a past time and follow the live data again"
            style={{ cursor: 'pointer', border: 'none' }}
          >
            Viewing {timeOf(t, D.timestamps)} · Back to live
          </button>
        )}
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
            {rg.k === k && <span className="now">{live ? 'Now' : timeOf(t, D.timestamps)}</span>}
          </div>
        ))}
      </div>
      <div className="strip" id="strip" aria-label="Regime through the day">
        {Array.from({ length: total }, (_, b) => {
          // First 3 slots have no regime (needs 3 buckets of history); slots
          // after the latest bucket are the rest of the session, not clickable.
          if (b < 3 || b > last) {
            return <span key={b} style={{ cursor: 'default', background: 'transparent' }} />;
          }
          const r = D.regime[b] || { k: 'flat', d: 0, ds: 0 };
          const sel = b === t;
          return (
            <span
              key={b}
              data-b={b}
              aria-current={sel ? 'true' : undefined}
              style={{
                background: r.k === 'flat' ? 'var(--line)' : `var(${REG[r.k].v})`,
                // Buckets after the viewed time stay visible but dimmed.
                opacity: b > t ? 0.35 : 1,
                boxShadow: sel ? 'inset 0 0 0 2px var(--ink)' : undefined,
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
                  }${num(Math.abs(r.ds), 1)}</span></div>${
                    b === last ? '' : '<div class="r"><span>Click</span><span class="m">view this time</span></div>'
                  }`,
                  e
                );
              }}
              onMouseLeave={hideTip}
              // Clicking the newest bucket returns to live (the page follows
              // the live edge again on the next refresh).
              onClick={() => setS((prev) => ({ ...prev, t: b }))}
            />
          );
        })}
      </div>
    </section>
  );
}
