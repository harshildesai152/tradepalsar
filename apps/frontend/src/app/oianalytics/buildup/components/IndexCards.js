"use client";

import React, { forwardRef, memo } from 'react';
import { Icon, fmtNum } from '@/components/oianalytics/dashboard/ui';
import { num } from '../utils/buildupEngine';
import './top.css';

/* The four indices in the order, names, icons and colours of the Market Dashboard's cards. */
export const INDEXES = [
  { id: 'NIFTY 50', name: 'NIFTY 50', icon: 'trendUp', from: '#5b7cff', to: '#3b4fe0' },
  { id: 'BANK NIFTY', name: 'BANK NIFTY', icon: 'bank', from: '#1fc28d', to: '#0a9367' },
  { id: 'SENSEX', name: 'SENSEX', icon: 'sensex', from: '#ff4d63', to: '#e01a3c' },
  { id: 'FIN NIFTY', name: 'FINNIFTY', icon: 'coin', from: '#ff9a3d', to: '#f26b0f' },
];

const val = (v) => (v == null ? '—' : fmtNum(v));
const whole = (v) => (v == null ? '—' : num(v));

/** `quotes` come with every answer of the page: {index: {price, change, change_pct, high, low}}, null = not known. */
export const IndexCards = memo(
  forwardRef(function IndexCards({ quotes, idx, indices, onSelect }, ref) {
    return (
      <div className="ix" ref={ref}>
        <div className="ix-row" id="cards" role="group" aria-label="Index">
          {indices.map(({ id, name, icon, from, to }) => {
            const q = quotes?.[id] || {};
            const down = q.change < 0;
            return (
              <button key={id} type="button" className="ix-card" data-i={id} aria-pressed={id === idx} onClick={() => onSelect(id)}>
                <span className="ix-top">
                  <span className="ix-badge" style={{ background: `linear-gradient(135deg, ${from}, ${to})` }}>
                    <Icon name={icon} size={16} stroke={2.2} />
                  </span>
                  <span className="ix-name">{name}</span>
                  <span className="ix-go">
                    <Icon name="arrowRight" size={17} stroke={2.2} />
                  </span>
                </span>
                <span className="ix-price">{val(q.price)}</span>
                <span className={`ix-chg ${q.change ? (down ? 'dn' : 'up') : ''}`}>
                  {q.change == null
                    ? '—'
                    : `${q.change ? (down ? '▼ ' : '▲ ') : ''}${fmtNum(Math.abs(q.change))} (${down ? '−' : q.change ? '+' : ''}${Math.abs(q.change_pct).toFixed(2)}%)`}
                </span>
                <span className="ix-foot">
                  <span>
                    High <b>{val(q.high)}</b>
                  </span>
                  <span>
                    Low <b>{val(q.low)}</b>
                  </span>
                </span>
                {/* the same for narrow cards */}
                <span className="ix-short" aria-hidden="true">
                  <span>
                    H <b>{whole(q.high)}</b>
                  </span>
                  <span>
                    L <b>{whole(q.low)}</b>
                  </span>
                </span>
              </button>
            );
          })}
        </div>
      </div>
    );
  })
);
