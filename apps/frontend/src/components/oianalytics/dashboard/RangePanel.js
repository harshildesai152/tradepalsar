"use client";

import React, { useRef, useState } from "react";
import { clockLabel } from "./ui";

const PRESETS = ["Last 5 mins", "Last 10 mins", "Last 15 mins", "Last 30 mins", "Last 1 Hr", "Last 2 Hrs", "Last 3 Hrs"];
const FULL = "Full Day";
const STRIKE_OPTIONS = [["Show All", "Show All"], [5, "5"], [10, "10"], [15, "15"]];

/**
 * Intraday window + strike range. Purely controlled: the page owns the state
 * (same slot axis and presets as before) and the backend computes the numbers.
 * A start at 9:15 measures vs the previous day's close; a later start gives the
 * change between the two times. Hovering the track shows the time under the
 * cursor; clicking (or click-dragging) the track moves the nearest handle there.
 * While the range ends before the newest time, Full Day is the way back to it, so
 * it stands out and says so, as on the Stock OI timeline. `live`: that newest time
 * is the running session's.
 */
export function RangePanel({
  times, startIndex, endIndex, maxIndex, onRangeChange,
  live, selectedPreset, onPreset, strikeCount, onStrikeCount,
}) {
  const last = Math.max(1, times.length - 1);
  const cap = Math.min(last, Math.max(1, maxIndex ?? last));
  const pct = (i) => (i / last) * 100;
  const s = Math.min(startIndex, cap - 1), e = Math.min(Math.max(endIndex, s + 1), cap);
  const close = pct(e) - pct(s) < 14;
  const back = e < cap;

  const sliderRef = useRef(null);
  const dragRef = useRef(null); // "start" | "end" while dragging from a track click
  const [hover, setHover] = useState(null);

  const idxAt = (clientX) => {
    const r = sliderRef.current?.getBoundingClientRect();
    if (!r || r.width <= 0) return null;
    return Math.round(Math.min(1, Math.max(0, (clientX - r.left) / r.width)) * last);
  };
  const moveHandle = (which, i) => {
    if (which === "start") onRangeChange(Math.max(0, Math.min(i, e - 1)), e);
    else onRangeChange(s, Math.min(cap, Math.max(i, s + 1)));
  };
  const onPointerDown = (ev) => {
    if (ev.target.tagName === "INPUT" || ev.button !== 0) return; // the thumbs drag themselves
    const i = idxAt(ev.clientX);
    if (i === null) return;
    const which = i <= s ? "start" : i >= e ? "end" : (i - s <= e - i ? "start" : "end");
    dragRef.current = which;
    ev.currentTarget.setPointerCapture?.(ev.pointerId);
    moveHandle(which, i);
  };
  const onPointerMove = (ev) => {
    const i = idxAt(ev.clientX);
    setHover(i);
    if (dragRef.current && i !== null) moveHandle(dragRef.current, i);
  };
  const endDrag = (ev) => {
    dragRef.current = null;
    ev.currentTarget.releasePointerCapture?.(ev.pointerId);
  };
  // A thumb bubble right under the hover bubble is hidden so they never overlap.
  const near = (i) => hover !== null && Math.abs(pct(i) - pct(hover)) < 9;

  return (
    <div className="rp">
      <div className="rp-label">Intraday range</div>
      <div className="rp-row">
        <span className="rp-end mono">{clockLabel(times[0], true)}</span>
        <div className="rp-slider" ref={sliderRef}
          onPointerDown={onPointerDown} onPointerMove={onPointerMove}
          onPointerUp={endDrag} onPointerCancel={endDrag} onPointerLeave={() => { if (!dragRef.current) setHover(null); }}>
          <div className="rp-track" />
          <div className="rp-fill" style={{ left: `${pct(s)}%`, width: `${pct(e) - pct(s)}%` }} />
          {close ? (
            !(near(s) || near(e)) && (
              <span className="rp-bubble mono" style={{ left: `${(pct(s) + pct(e)) / 2}%` }}>
                {clockLabel(times[s])} – {clockLabel(times[e])}
              </span>
            )
          ) : (
            <>
              {!near(s) && <span className="rp-bubble mono" style={{ left: `${pct(s)}%` }}>{clockLabel(times[s])}</span>}
              {!near(e) && <span className="rp-bubble mono" style={{ left: `${pct(e)}%` }}>{clockLabel(times[e])}</span>}
            </>
          )}
          {hover !== null && (
            <>
              <span className="rp-hover-dot" style={{ left: `${pct(hover)}%` }} />
              <span className={`rp-bubble rp-hover mono ${hover > cap ? "future" : ""}`} style={{ left: `${pct(hover)}%` }}>
                {clockLabel(times[hover])}
              </span>
            </>
          )}
          <input type="range" aria-label="Range start" min={0} max={last} step={1} value={s}
            onChange={(ev) => onRangeChange(Math.min(+ev.target.value, e - 1), e)} />
          <input type="range" aria-label="Range end" min={0} max={last} step={1} value={e}
            onChange={(ev) => onRangeChange(s, Math.min(cap, Math.max(+ev.target.value, s + 1)))} />
        </div>
        <span className="rp-end mono">{clockLabel(times[last], true)}</span>
      </div>
      {/* Preset windows on the left, strike range on the right end of the same
          row: one band instead of two, so the panel gives the charts below it
          back a row of vertical space. Both groups wrap on narrow screens. */}
      <div className="rp-controls">
        <div className="rp-chips">
          {PRESETS.map((p) => (
            <button key={p} type="button" className={`rp-chip ${selectedPreset === p ? "on" : ""}`} onClick={() => onPreset(p)}>
              {p}
            </button>
          ))}
          <button type="button" className={`rp-chip ${back ? "back" : selectedPreset === FULL ? "on" : ""}`} onClick={() => onPreset(FULL)}
            title={back ? `Back to ${live ? "the current time" : "the latest reading"} (${clockLabel(times[cap])})` : undefined}>
            {back ? <><i className={live ? "live" : ""} />{live ? "Live" : "Latest"}<span>&middot; {FULL}</span></> : FULL}
          </button>
        </div>
        <div className="rp-strike">
          <span className="rp-label rp-strike-cap">Strike range</span>
          <div className="rp-pills">
            {STRIKE_OPTIONS.map(([v, l]) => (
              <button key={l} type="button" className={`rp-pill ${v === "Show All" ? "wide" : ""} ${String(strikeCount) === String(v) ? "on" : ""}`}
                onClick={() => onStrikeCount(v)}>{l}</button>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
