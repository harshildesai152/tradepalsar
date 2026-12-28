"use client";

import React from 'react';
import { num, fmt, sg, pctTxt } from '../utils/buildupEngine';

const STATE = { build: ['▲ Building', true], unwind: ['▼ Unwinding', false], hold: ['■ Holding', null] };

/** Colour by meaning, as in the table further down: red = calls built or puts cut, green = the opposite. */
const tone = (side, up) => (up == null ? 'flat' : (side === 'call') === up ? 'call' : 'put');
const upDown = (v) => (v == null ? undefined : v >= 0 ? 'up' : 'dn');

export const pts = (d) => `${num(Math.abs(d))} ${Math.round(Math.abs(d)) === 1 ? 'pt' : 'pts'}`;
export const fromSpot = (level, spot) => {
  if (spot == null) return '';
  const d = Math.round(level - spot);
  return d === 0 ? 'at spot' : `${pts(d)} ${d > 0 ? 'above' : 'below'} spot`;
};

/** What a wall does: its OI, and whether and how much it has grown since the open. */
export function WallState({ side, wall, t }) {
  const [text, up] = STATE[wall.state[t]] || [];
  const change = t > 0 ? wall.change[t] : null;
  return (
    <>
      <span className="bw-w1">
        <b>{fmt(wall.oi[t])}</b>
        {text && (
          <em className={tone(side, up)} title="Since 09:15">
            {text}
          </em>
        )}
      </span>
      {change != null && (
        <span className="bw-w2" title="Change since 09:15">
          <b className={tone(side, change === 0 ? null : change > 0)}>
            {fmt(change, true)} <i>{pctTxt(wall.change_pct[t])}</i>
          </b>
        </span>
      )}
    </>
  );
}

/**
 * The figures next to the picture: those of the whole chain, which the picture does not show.
 * The two walls are written into the picture; where it is too narrow for that they head this list.
 */
export function ChainFacts({ D, t }) {
  const spot = D.spot[t],
    pcr = D.pcr[t],
    dPcr = D.pcrChange[t],
    fut = D.fut[t],
    dFut = D.futChange[t],
    calls = D.callChange[t],
    puts = D.putChange[t],
    most = Math.max(Math.abs(calls ?? 0), Math.abs(puts ?? 0)) || 1;
  const since = (pct) => (pct == null ? null : <b title="Change since 09:15">{pctTxt(pct)}</b>);

  const facts = [
    { id: 'calls', name: 'ΔCall OI', v: calls == null ? '—' : fmt(calls, true), note: since(D.callChangePct[t]), bar: calls },
    { id: 'puts', name: 'ΔPut OI', v: puts == null ? '—' : fmt(puts, true), note: since(D.putChangePct[t]), bar: puts },
    {
      id: 'pcr',
      name: 'PCR (OI)',
      v: pcr == null ? '—' : pcr.toFixed(2),
      note: dPcr != null && (
        <>
          <b className={upDown(dPcr)}>{`${dPcr >= 0 ? '▲' : '▼'} ${Math.abs(dPcr).toFixed(3)}`}</b> today
        </>
      ),
    },
    { id: 'pain', name: 'Max pain', v: num(D.maxPain[t]), note: fromSpot(D.maxPain[t], spot) },
    {
      id: 'fut',
      name: 'Futures',
      v: fut == null ? '—' : num(fut, 1),
      note:
        fut == null ? (
          'Not available right now'
        ) : (
          <>
            {dFut != null && <><b className={upDown(dFut)}>{sg(dFut)}</b> today · </>}premium {sg(D.premium[t])}
          </>
        ),
    },
  ];

  return (
    <dl className="bw-facts" id="kpis">
      {[
        ['call', 'Call wall', D.callWall],
        ['put', 'Put wall', D.putWall],
      ].map(([side, name, wall]) => (
        <div key={side} className={`bw-fact bw-lv ${side}`}>
          <dt>
            <i aria-hidden="true" />
            {name}
          </dt>
          <dd className="w">
            <WallState side={side} wall={wall} t={t} />
          </dd>
          <dd className="far">{fromSpot(wall.strike[t], spot)}</dd>
        </div>
      ))}
      {facts.map((f) => (
        <div key={f.id} className={`bw-fact ${f.id}`}>
          <dt>
            <i aria-hidden="true" />
            {f.name}
          </dt>
          <dd className="v">{f.v}</dd>
          <dd className="n">{f.note}</dd>
          {f.bar != null && (
            <dd className="m" aria-hidden="true">
              <i className={f.bar < 0 ? 'cut' : undefined} style={{ width: `${(Math.abs(f.bar) / most) * 100}%` }} />
            </dd>
          )}
        </div>
      ))}
    </dl>
  );
}
