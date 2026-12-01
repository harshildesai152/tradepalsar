"use client";

import React from 'react';
export function ScrubDock({
  S,
  indicesList,
  expiriesList,
  onSelectIndex,
  onSelectExpiry,
}) {
  // Rendered even without data so the user can still switch index/expiry.
  const availableIndices = indicesList || [];
  const availableExpiries = expiriesList || [];

  return (
    <div className="dock">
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
          {availableIndices.map((k) => (
            <button
              key={k}
              data-i={k}
              aria-pressed={k === S.idx}
              onClick={() => onSelectIndex(k)}
            >
              {k}
            </button>
          ))}
        </nav>
        <div className="top-r">
          <select
            className="sel"
            id="expiry"
            aria-label="Expiry"
            value={S.exp}
            onChange={(e) => onSelectExpiry(e.target.value)}
          >
            {availableExpiries.map((e) => (
              <option key={e} value={e}>
                {e}
              </option>
            ))}
          </select>
          <span className="pill">
            <i></i>Live API
          </span>
        </div>
      </header>
    </div>
  );
}
