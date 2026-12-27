"use client";

import React, { useEffect, useRef, useState } from 'react';

export const Bolt = ({ s = 10 }) => (
  <svg viewBox="0 0 12 12" width={s} height={s} aria-hidden="true" className="bolt">
    <path d="M7 .8 2 7h3.2L4.6 11.2 10 4.8H6.6L7 .8z" fill="currentColor" />
  </svg>
);

/** What the colours stand for with each choice of figures: [tone of the cell, text]. */
const COLOURS = {
  call: [['cr', '▲ Call build-up'], ['cg', '▼ Call unwinding']],
  put: [['cg', '▲ Put build-up'], ['cr', '▼ Put unwinding']],
  split: [['cr', '▲ Call build-up'], ['cg', '▲ Put build-up'], ['cg', '▼ Call unwinding'], ['cr', '▼ Put unwinding']],
  net: [['cg', 'Put build-up leads'], ['cr', 'Call build-up leads']],
  total: [['ca', '▲ OI added'], ['cu', '▼ OI cut']],
};

/**
 * The key to the table, behind the "i" next to its title: on the page it takes no room.
 * `limits`: the jump in % from which a cell is Active, Strong, Spike. `usual`: the same as
 * multiples of the usual jump. Both are the ones the table is drawn with.
 */
export function TableKey({ side, cumM, classic, limits, usual, bucket, sens }) {
  const [open, setOpen] = useState(false);
  const box = useRef(null);
  const button = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const onDown = (e) => {
      if (!box.current?.contains(e.target)) setOpen(false);
    };
    const onKey = (e) => {
      if (e.key !== 'Escape') return;
      setOpen(false);
      button.current?.focus();
    };
    document.addEventListener('pointerdown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('pointerdown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  const colours = COLOURS[side] || COLOURS.call;
  const tone = colours[0][0];
  const hasPct = side === 'call' || side === 'put' || side === 'split';
  const times = (x) => `${+x.toFixed(1)}× usual`;
  const levels = [
    ['Normal', 'routine'],
    ['Active', `${limits[0]}%+`],
    ['Strong', `${limits[1]}%+`, times(usual[1])],
    ['Spike', `${limits[2]}%+`, times(usual[2])],
  ];

  return (
    <div className="key" ref={box}>
      <button
        type="button"
        className="key-b"
        ref={button}
        aria-label="How to read this table"
        title={open ? undefined : 'How to read this table'}
        aria-expanded={open}
        aria-controls="hmKey"
        onClick={() => setOpen((o) => !o)}
      >
        <svg viewBox="0 0 20 20" width="18" height="18" aria-hidden="true">
          <circle cx="10" cy="10" r="7.6" fill="none" stroke="currentColor" strokeWidth="1.5" />
          <circle cx="10" cy="6.7" r="1.05" fill="currentColor" />
          <path d="M10 9.4v4.3" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
        </svg>
      </button>
      {open && (
        <div className="key-p" id="hmKey" role="region" aria-label="How to read this table">
          {classic ? (
            <>
              <h4>Darker means more OI</h4>
              <div className={`key-ramp hc ${tone}`} aria-hidden="true" />
              <div className="key-ramp-l">{(cumM ? ['1L', '10L', '1Cr'] : ['10K', '1L', '10L']).map((x) => <span key={x}>{x}</span>)}</div>
            </>
          ) : (
            <>
              <h4>Jump in OI</h4>
              <div className="key-lv">
                {levels.map(([name, ...rows], q) => (
                  <div key={name}>
                    <span className={`hc ${tone} t${q}`}>
                      <span className="pv">
                        {q === 3 && <Bolt s={9} />}
                        {name}
                      </span>
                    </span>
                    {rows.map((x) => <small key={x}>{x}</small>)}
                  </div>
                ))}
              </div>
              <p>
                In % of the strike&apos;s 09:15 OI. {cumM ? 'Limits of the newest column' : `Limits for ${bucket}`}, {sens} sensitivity.
              </p>
            </>
          )}
          <h4>Colour</h4>
          <div className="key-co">
            {colours.map(([c, text]) => (
              <span key={text} className={`hc ${c} t1`}>
                <span className="pv">{text}</span>
              </span>
            ))}
          </div>
          <h4>Cell</h4>
          <dl>
            <dt>
              <span className={`hc ${tone} t1`}>
                <span className="pv">▲ OI</span>
                {hasPct && <span className="pp">%</span>}
              </span>
            </dt>
            <dd>
              <span>{cumM ? 'Change since 09:15' : 'Change in that column'}</span>
              {hasPct && <span>{cumM ? 'The same in %' : 'Change since 09:15'}</span>}
            </dd>
            <dt>
              <span className={`hc b0 ${tone}`}>
                <span className="pv">09:15</span>
              </span>
            </dt>
            <dd>Total OI at the open</dd>
            <dt>
              <i className="key-atm" />
            </dt>
            <dd>Strike nearest the spot at that time</dd>
          </dl>
        </div>
      )}
    </div>
  );
}
