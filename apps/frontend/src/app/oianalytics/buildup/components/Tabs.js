"use client";

import React, { useLayoutEffect, useRef, useState } from 'react';
import './tabs.css';

/**
 * A row of choices, one of them on. The grid puts the pill under the chosen one, so it always
 * fits; on a change it slides over from the last one. The click is on the screen first and handed
 * on after that: drawing the table can take longer than a click may feel.
 * options: [value, text, tip, mark]. label: a word in front, for options that do not say what they are.
 */
export function Tabs({ id, name, label, options, value, onPick }) {
  const [picked, setPicked] = useState(null); // on the screen, not handed on yet
  const shown = picked ?? value;
  const clicks = useRef(0);
  const pill = useRef(null);
  const last = useRef(null);

  useLayoutEffect(() => {
    const el = pill.current;
    const now = { x: el.offsetLeft, w: el.offsetWidth };
    const was = last.current;
    last.current = now;
    if (!was?.w || !now.w || was.x === now.x || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    el.animate(
      [{ transform: `translateX(${was.x - now.x}px) scaleX(${was.w / now.w})` }, { transform: 'none' }],
      { duration: 220, easing: 'cubic-bezier(.22,.9,.3,1)' }
    );
  }, [shown]);

  const choose = (v) => {
    const click = ++clicks.current;
    setPicked(v);
    requestAnimationFrame(() =>
      setTimeout(() => {
        if (click !== clicks.current) return; // another choice was made meanwhile
        onPick(v);
        setPicked(null);
      })
    );
  };
  const first = label ? 2 : 1;
  return (
    <div className={`tb${label ? ' has-l' : ''}`} id={id} role="group" aria-label={name}>
      {label && <span className="tb-l">{label}</span>}
      <span className="tb-pill" data-v={shown} ref={pill} style={{ gridColumn: options.findIndex((o) => o[0] === shown) + first }} />
      {options.map(([v, text, tip, mark], i) => (
        <button
          key={v}
          type="button"
          data-v={v}
          title={tip}
          aria-pressed={v === shown}
          style={{ gridColumn: i + first }}
          onClick={() => choose(v)}
        >
          {mark}
          <span className="tb-t" data-t={text}>
            {text}
          </span>
        </button>
      ))}
    </div>
  );
}
