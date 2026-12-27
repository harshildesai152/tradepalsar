"use client";

import React, { memo, useEffect, useRef, useState } from 'react';
import { expiryText } from '../utils/buildupEngine';
import { IndexCards } from './IndexCards';
import './top.css';

/**
 * The expiry and, only when there is something to say, a `note` (the data is late, incomplete or
 * being refreshed) and the way back from an earlier time. Shown in the first card and in the bar.
 */
export const ChainTools = memo(function ChainTools({ exp, expiries, onSelectExpiry, note, warn, viewing, live, onLatest }) {
  return (
    <>
      {note && (
        <span className={`bd-note${warn ? ' warn' : ''}`} role="status">
          {note}
        </span>
      )}
      {viewing && (
        <button type="button" className="bd-back" onClick={onLatest}>
          Viewing {viewing}
          <b>Back to {live ? 'live' : 'latest'}</b>
        </button>
      )}
      <label className="bd-exp">
        <span>Expiry</span>
        <select aria-label="Expiry" value={exp} onChange={(e) => onSelectExpiry(e.target.value)}>
          {expiries.map((e) => (
            <option key={e} value={e}>
              {expiryText(e)}
            </option>
          ))}
        </select>
        <svg viewBox="0 0 12 12" aria-hidden="true">
          <path d="m2.5 4.5 3.5 3.5 3.5-3.5" />
        </svg>
      </label>
    </>
  );
});

/**
 * The index cards and, once they are scrolled away, a bar over the content with the same choice as
 * tabs. The bar takes no room of its own. The page title is in the header, so it is not repeated.
 */
export const ScrubDock = memo(function ScrubDock({ idx, quotes, indices, onSelectIndex, viewing, tools }) {
  const cards = useRef(null);
  const [stuck, setStuck] = useState(false);
  useEffect(() => {
    const seen = new IntersectionObserver(([e]) => setStuck(!e.isIntersecting));
    seen.observe(cards.current);
    return () => seen.disconnect();
  }, []);

  // Rendered even without data so the user can still switch the index.
  return (
    <>
      <IndexCards ref={cards} quotes={quotes} idx={idx} indices={indices} onSelect={onSelectIndex} />
      <div className="bd-dock">
        {stuck && (
          <div className={`bd${viewing ? ' viewing' : ''}`}>
            <div className="bd-row">
              <nav className="bd-tabs" id="tabs" aria-label="Index">
                {indices.map(({ id, name }) => (
                  <button key={id} type="button" data-i={id} aria-pressed={id === idx} onClick={() => onSelectIndex(id)}>
                    {name}
                  </button>
                ))}
              </nav>
              <div className="bd-r">{tools}</div>
            </div>
          </div>
        )}
      </div>
    </>
  );
});
