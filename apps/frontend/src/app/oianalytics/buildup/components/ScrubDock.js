"use client";

import React from 'react';
import { INDICES, EXPIRIES, timeOf } from '../utils/buildupEngine';

export function ScrubDock({
  S,
  D,
  onSelectIndex,
  onSelectExpiry,
  onTogglePlay,
  onSliderChange,
  onJumpLive,
}) {
  if (!D) return null;

  const isReplay = S.t < D.NB - 1;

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
          {Object.keys(INDICES).map((k) => (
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
            {EXPIRIES.map((e) => (
              <option key={e} value={e}>
                {e}
              </option>
            ))}
          </select>
          <span className="pill">
            <i></i>Market open
          </span>
          <span
            className="pill sample"
            title="All numbers on this page are generated for the demo"
          >
            Sample data
          </span>
        </div>
      </header>
      <div className="scrub">
        <button
          className="play"
          id="play"
          aria-label="Replay the day"
          onClick={onTogglePlay}
        >
          {S.play ? (
            <svg viewBox="0 0 12 12" fill="currentColor">
              <rect x="1.5" y="1" width="3.2" height="10" rx="1" />
              <rect x="7.3" y="1" width="3.2" height="10" rx="1" />
            </svg>
          ) : (
            <svg viewBox="0 0 12 12" fill="currentColor">
              <path d="M2.5 1.2v9.6a.6.6 0 0 0 .9.5l7.6-4.8a.6.6 0 0 0 0-1L3.4.7a.6.6 0 0 0-.9.5z" />
            </svg>
          )}
        </button>
        <div className="rail">
          <input
            type="range"
            id="slider"
            min="3"
            max={D.NB - 1}
            value={S.t}
            onChange={(e) => onSliderChange(+e.target.value)}
            aria-label="Time of day"
          />
          <div className="ticks">
            <span>09:15</span>
            <span>10:15</span>
            <span>11:15</span>
            <span>12:15</span>
            <span id="endtick">{timeOf(D.NB - 1)}</span>
          </div>
        </div>
        <div className="asof">
          <span id="asof">{timeOf(S.t)}</span> IST
          <small>
            {isReplay && <span className="replay-flag">Replaying · </span>}
            <span id="delay">
              {isReplay ? 'Not live' : 'Data delayed about 15 min'}
            </span>
          </small>
        </div>
        <button className="btn" id="live" onClick={onJumpLive}>
          Jump to latest
        </button>
      </div>
    </div>
  );
}
