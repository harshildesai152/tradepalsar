"use client";

import React from "react";
import { clockLabel } from "./ui";

const PRESETS = ["Last 5 mins", "Last 10 mins", "Last 15 mins", "Last 30 mins", "Last 1 Hr", "Last 2 Hrs", "Last 3 Hrs", "Full Day"];
const STRIKE_OPTIONS = [["Show All", "Show All"], [5, "5"], [10, "10"], [15, "15"]];

/**
 * Intraday window + strike range. Purely controlled: the page owns the state
 * (same slot axis and presets as before) and the backend computes the numbers.
 * Every change is measured vs the previous day's close, so only the END handle
 * moves the totals; the start handle is the window the user is looking at.
 */
export function RangePanel({
  times, startIndex, endIndex, maxIndex, onRangeChange,
  selectedPreset, onPreset, strikeCount, onStrikeCount,
}) {
  const last = Math.max(1, times.length - 1);
  const cap = Math.min(last, Math.max(1, maxIndex ?? last));
  const pct = (i) => (i / last) * 100;
  const s = Math.min(startIndex, cap - 1), e = Math.min(Math.max(endIndex, s + 1), cap);
  const close = pct(e) - pct(s) < 14;

  return (
    <div className="rp">
      <div className="rp-label">Intraday range</div>
      <div className="rp-row">
        <span className="rp-end mono">{clockLabel(times[0], true)}</span>
        <div className="rp-slider">
          <div className="rp-track" />
          <div className="rp-fill" style={{ left: `${pct(s)}%`, width: `${pct(e) - pct(s)}%` }} />
          {close ? (
            <span className="rp-bubble mono" style={{ left: `${(pct(s) + pct(e)) / 2}%` }}>
              {clockLabel(times[s])} – {clockLabel(times[e])}
            </span>
          ) : (
            <>
              <span className="rp-bubble mono" style={{ left: `${pct(s)}%` }}>{clockLabel(times[s])}</span>
              <span className="rp-bubble mono" style={{ left: `${pct(e)}%` }}>{clockLabel(times[e])}</span>
            </>
          )}
          <input type="range" aria-label="Range start" min={0} max={last} step={1} value={s}
            onChange={(ev) => onRangeChange(Math.min(+ev.target.value, e - 1), e)} />
          <input type="range" aria-label="Range end" min={0} max={last} step={1} value={e}
            onChange={(ev) => onRangeChange(s, Math.min(cap, Math.max(+ev.target.value, s + 1)))} />
        </div>
        <span className="rp-end mono">{clockLabel(times[last], true)}</span>
      </div>
      <div className="rp-chips">
        {PRESETS.map((p) => (
          <button key={p} type="button" className={`rp-chip ${selectedPreset === p ? "on" : ""}`} onClick={() => onPreset(p)}>
            {p}
          </button>
        ))}
      </div>
      <div className="rp-divider" />
      <div className="rp-strike">
        <div className="rp-strike-l">
          <span className="rp-label" style={{ margin: 0 }}>Strike price range</span>
        </div>
        <div className="rp-pills">
          {STRIKE_OPTIONS.map(([v, l]) => (
            <button key={l} type="button" className={`rp-pill ${v === "Show All" ? "wide" : ""} ${String(strikeCount) === String(v) ? "on" : ""}`}
              onClick={() => onStrikeCount(v)}>{l}</button>
          ))}
        </div>
      </div>
    </div>
  );
}
