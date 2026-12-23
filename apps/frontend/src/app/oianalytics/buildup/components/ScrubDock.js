"use client";

import React, { memo } from 'react';

const STATUS = {
  live: ['Live', 'var(--put)', 'Fresh from the market feed'],
  delayed: ['Delayed', 'var(--amber)', 'The market feed is behind; the time of the data is shown below'],
  closed: ['Market closed', 'var(--faint)', "Today's closing data"],
  pre_open: ['Pre-open', 'var(--faint)', 'The last session is shown until 09:15'],
  previous: ['Last session', 'var(--faint)', 'No trading today yet; the last session is shown'],
  loading: ['Updating…', 'var(--faint)', 'Loading fresh data'],
  error: ['Reconnecting', 'var(--amber)', 'The last request failed; trying again'],
  no_data: ['No data', 'var(--faint)', 'Nothing stored for this expiry yet'],
};

export const ScrubDock = memo(function ScrubDock({ idx, exp, status, indices, expiries, onSelectIndex, onSelectExpiry }) {
  const [label, color, title] = STATUS[status] || STATUS.loading;

  // Rendered even without data so the user can still switch index/expiry.
  return (
    <div className="dock">
      {/* Phones: the title is already in the header above; this bar stays on screen, so it is kept low. */}
      <style>{'@media(max-width:700px){.dock .brand{display:none}}'}</style>
      <header className="top">
        <div className="brand">
          <div className="logo" aria-hidden="true">
            OI
          </div>
          <div>
            <h2>OI build-up · Intraday</h2>
            <p>How index option writers build and unwind through the day</p>
          </div>
        </div>
        <nav className="tabs" id="tabs" aria-label="Index">
          {indices.map((k) => (
            <button key={k} data-i={k} aria-pressed={k === idx} onClick={() => onSelectIndex(k)}>
              {k}
            </button>
          ))}
        </nav>
        <div className="top-r">
          <select
            className="sel"
            id="expiry"
            aria-label="Expiry"
            value={exp}
            onChange={(e) => onSelectExpiry(e.target.value)}
          >
            {expiries.map((e) => (
              <option key={e} value={e}>
                {e}
              </option>
            ))}
          </select>
          <span className="pill" id="status" title={title} role="status">
            <i style={{ background: color, boxShadow: `0 0 0 3px color-mix(in srgb, ${color} 20%, transparent)` }}></i>
            {label}
          </span>
        </div>
      </header>
    </div>
  );
});
