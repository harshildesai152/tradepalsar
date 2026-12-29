"use client";

import { useRef, useState } from "react";
import { CLOSE_MIN, FULL, OPEN_MIN, PRESETS, istISO, resolveRange, sessionEnd, t12 } from "./oiSession";

/* Controls shared by Sectorial OI and Stock OI. Styles: stockOi.css (.oic-*). */

const SPAN = CLOSE_MIN - OPEN_MIN;
const pos = (m) => `${((m - OPEN_MIN) / SPAN) * 100}%`;
const HOURS = [];
for (let m = 600; m < CLOSE_MIN; m += 60) HOURS.push(m);

/* Time range. Drag either handle, or press anywhere on the track: the END jumps there and can be
   dragged on in the same move (pressed before the start: the start returns to 09:15).
   An end left at the newest snapshot keeps following it; any other end stays where it was put.
     sel / onChange   the selection, see oiSession.js
     live, dataEnd    today's data?, minute of the newest snapshot of the day
     busy             a range is being loaded */
export function OiTimeline({ sel, onChange, live, dataEnd, busy }) {
  const track = useRef(null);
  const [drag, setDrag] = useState(null);   // "from" | "to" while a handle is held
  const [hover, setHover] = useState(null); // minute under the pointer
  const r = resolveRange(sel, live, dataEnd);
  const end = sessionEnd(live, dataEnd);

  const minuteAt = (e) => {
    const box = track.current.getBoundingClientRect();
    return Math.round(OPEN_MIN + Math.min(1, Math.max(0, (e.clientX - box.left) / box.width)) * SPAN);
  };
  const emit = (from, to) => {
    const atEnd = to >= end;
    onChange(atEnd && from === OPEN_MIN ? FULL : { from, to: atEnd ? null : to });
  };
  const move = (handle, m) => {
    if (handle === "from") emit(Math.max(OPEN_MIN, Math.min(m, r.to - 1)), r.to);
    else emit(r.from, Math.max(r.from + 1, Math.min(m, end)));
  };

  const down = (e) => {
    if (e.button) return;
    const handle = e.target.dataset.handle;
    e.currentTarget.setPointerCapture(e.pointerId);
    setDrag(handle || "to");
    if (handle) return;
    const m = Math.min(minuteAt(e), end);
    if (m > r.from) move("to", m);
    else emit(OPEN_MIN, Math.max(m, OPEN_MIN + 1));
  };
  const over = (e) => {
    const m = Math.min(minuteAt(e), end);
    setHover(m);
    if (drag) move(drag, m);
  };
  const up = (e) => {
    setDrag(null);
    if (e.pointerType !== "mouse") setHover(null);
  };
  const key = (handle) => (e) => {
    const now = handle === "from" ? r.from : r.to;
    const to = { ArrowLeft: now - 1, ArrowDown: now - 1, ArrowRight: now + 1, ArrowUp: now + 1, PageDown: now - 15, PageUp: now + 15, Home: OPEN_MIN, End: end }[e.key];
    if (to == null) return;
    e.preventDefault();
    move(handle, to);
  };

  // Quick ranges end at the current END point; while that is the newest snapshot they slide with it.
  const quick = (n) => onChange(r.to >= end ? { preset: n } : { from: Math.max(OPEN_MIN, r.to - n), to: r.to });
  const isOn = (n) => sel.preset === n || (!sel.preset && r.to - r.from === n);
  const isFull = r.from === OPEN_MIN && r.to >= end;
  const mins = r.to - r.from;
  const span = mins >= 60 ? `${Math.floor(mins / 60)}h${mins % 60 ? ` ${mins % 60}m` : ""}` : `${mins}m`;
  const tip = drag ? r[drag] : hover;

  const handle = (name, label) => (
    <span
      className={`oic-handle${drag === name ? " on" : ""}`} data-handle={name}
      role="slider" tabIndex={0} aria-label={label} aria-valuemin={OPEN_MIN} aria-valuemax={end} aria-valuenow={r[name]} aria-valuetext={t12(r[name])}
      // near the right edge both handles can meet: the start must stay reachable
      style={{ left: pos(r[name]), zIndex: name === "from" && r.from > OPEN_MIN + SPAN / 2 ? 4 : 3 }}
      onKeyDown={key(name)}
    />
  );

  return (
    <section className="oic-card oic-tl" aria-label="Time range" aria-busy={busy || undefined}>
      <div className="oic-tl-row num">
        <span className="oic-time">{t12(r.from)}</span>
        <div className="oic-track" ref={track} onPointerDown={down} onPointerMove={over} onPointerUp={up} onPointerCancel={up} onPointerLeave={() => !drag && setHover(null)}>
          <div className="oic-rail" />
          {end < CLOSE_MIN && <div className="oic-future" style={{ left: pos(end) }} title="No data yet" />}
          <div className="oic-fill" style={{ left: pos(r.from), width: `${(mins / SPAN) * 100}%` }} />
          {HOURS.map((m) => <i key={m} className="oic-tick" style={{ left: pos(m) }}><span>{t12(m).replace(":00", "")}</span></i>)}
          {tip != null && (
            <div className="oic-tip" style={{ left: pos(tip) }}>
              <span style={{ transform: `translateX(${tip < OPEN_MIN + 20 ? "-20%" : tip > CLOSE_MIN - 20 ? "-80%" : "-50%"})` }}>{t12(tip)}</span>
            </div>
          )}
          {handle("from", "Start time")}
          {handle("to", "End time")}
        </div>
        <span className="oic-time end">{t12(r.to)}{live && r.to >= end ? <small>latest</small> : null}</span>
      </div>
      <div className="oic-quick-row">
        <div className="oic-quick" role="group" aria-label="Quick ranges">
          {PRESETS.map(([n, label]) => <button type="button" key={n} aria-pressed={!isFull && isOn(n)} onClick={() => quick(n)}>{label}</button>)}
          <button type="button" aria-pressed={isFull} onClick={() => onChange(FULL)}>Full Day</button>
        </div>
        <div className="oic-sum num">
          {r.to < end && <button type="button" className="oic-latest" onClick={() => emit(r.from, end)}>Go to {live ? "latest" : "close"} ({t12(end)})</button>}
          <span>{busy ? "Updating" : "Window"} <b>{span}</b></span>
        </div>
      </div>
    </section>
  );
}

/* Expiries Included: tick which F&O expiries the OI is summed over. At least one stays ticked.
   list = [{ date, label, days }] */
export function OiExpiryPicker({ list, active, onToggle }) {
  if (!list.length) return null;
  return (
    <div className="oic-exp" role="group" aria-label="Expiries included">
      <span className="oic-lbl">Expiries Included</span>
      <div className="oic-exp-list">
        {list.map((e) => {
          const on = active.includes(e.date);
          return (
            <button
              key={e.date} type="button" role="checkbox" aria-checked={on} disabled={e.days < 0}
              className="oic-chk" title={on && active.length === 1 ? "At least one expiry stays selected" : undefined}
              onClick={() => onToggle(e.date)}
            >
              <i><svg viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 6.5l2.2 2.2 4.8-5.2" /></svg></i>
              <b>{e.label}</b>
              <span className="num">({e.days < 0 ? "expired" : `${e.days} day${e.days === 1 ? "" : "s"}`})</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

export function OiDateField({ value, onChange, label = "Trading date" }) {
  return (
    <label className="oic-date"><span className="oic-lbl">{label}</span>
      <input type="date" className="num" value={value} max={istISO()} onChange={(e) => e.target.value && onChange(e.target.value)} />
    </label>
  );
}

// "2026-12-29" -> { date, label: "29 Dec", days } with days counted from `from` (also YYYY-MM-DD)
export function expiryItem(date, from) {
  const at = (iso) => { const [y, m, d] = iso.split("-").map(Number); return new Date(y, m - 1, d); };
  return {
    date,
    label: at(date).toLocaleDateString("en-GB", { day: "numeric", month: "short" }),
    days: Math.round((at(date) - at(from)) / 86400000),
  };
}
