"use client";

import React, { useEffect, useRef } from 'react';
import { num, fmt, timeOf, atmIdx } from '../utils/buildupEngine';

const SIDES = [
  ['call', 'Call'],
  ['put', 'Put'],
  ['split', 'Split'],
  ['net', 'Net'],
];

export function HeatmapSection({ D, S, setS, showTip, hideTip, onToggleLeg }) {
  const containerRef = useRef(null);

  if (!D) return null;

  const t = S.t,
    n = S.bn,
    cols = [{ base: true, a: 0, b: 0 }];
  for (let s = 1; s <= t; s += n) cols.push({ a: s, b: Math.min(s + n - 1, t) });
  const ai = atmIdx(D, t),
    lo = Math.max(0, ai - S.range),
    hi = Math.min(D.n - 1, ai + S.range);
  const rows = [];
  for (let i = hi; i >= lo; i--) rows.push(i);
  const cwI = D.callWall[t],
    pwI = D.putWall[t];

  const val = (side, i, c) => {
    const cc = side === 'c' ? D.cC : D.cP;
    return S.metric === 'cum' ? cc[c.b][i] : cc[c.b][i] - cc[c.a - 1][i];
  };

  const cell = (i, c) => {
    if (c.base) {
      const C = D.oiC[0][i],
        P = D.oiP[0][i];
      return S.side === 'call'
        ? [C]
        : S.side === 'put'
        ? [P]
        : S.side === 'split'
        ? [C, P]
        : [P - C];
    }
    if (S.side === 'call') return [val('c', i, c)];
    if (S.side === 'put') return [val('p', i, c)];
    if (S.side === 'split') return [val('c', i, c), val('p', i, c)];
    return [val('p', i, c) - val('c', i, c)];
  };

  const cumM = S.metric === 'cum',
    sLo = cumM ? 1e5 : 1e4,
    sHi = cumM ? 1e7 : 1e6;
  const al = (v) => {
    const a = Math.abs(v);
    return a < sLo
      ? 0.06
      : 0.12 + 0.78 * Math.min(1, Math.log(a / sLo) / Math.log(sHi / sLo));
  };
  const alB = (v) => {
    const a = Math.abs(v);
    return a < 1e5 ? 0.05 : 0.05 + 0.4 * Math.min(1, Math.log(a / 1e5) / Math.log(100));
  };
  const tone = (v, sd) =>
    v === 0 ? 'z' : sd === 'c' ? (v > 0 ? 'cr' : 'cg') : v > 0 ? 'cg' : 'cr';
  const dark = (v) => (v !== 0 && al(v) > 0.62 ? ' hi' : '');
  const lab = (v) =>
    v === 0 ? '·' : `<span class="ar">${v > 0 ? '▲' : '▼'}</span>${fmt(Math.abs(v))}`;

  const wide = S.side === 'split',
    sdList = wide
      ? ['c', 'p']
      : S.side === 'call'
      ? ['c']
      : S.side === 'put'
      ? ['p']
      : ['n'];
  const cpLabel =
    S.side === 'call' ? 'Call' : S.side === 'put' ? 'Put' : 'Put − Call';

  /* Build table HTML string */
  let h = `<table class="hmt ${wide ? 'wide' : ''}"><thead><tr><th class="k">Strike</th>`;
  cols.forEach(
    (c, j) =>
      (h += `<th data-c="${j}" class="${c.base ? 'base' : ''}${
        j === cols.length - 1 ? ' last' : ''
      }">${timeOf(c.b)}${c.base ? '<span class="bh">OI</span>' : ''}</th>`)
  );
  h += `</tr><tr class="sp"><th class="k">Spot</th>`;
  cols.forEach(
    (c, j) =>
      (h += `<th data-c="${j}" class="${c.base ? 'base' : ''}">${Math.round(
        D.spot[c.b]
      )}</th>`)
  );
  h += `</tr><tr class="cp"><th class="k">${wide ? 'Call · Put' : ''}</th>`;
  cols.forEach((c, j) => {
    const b = c.base ? 'base' : '';
    h += wide
      ? `<th data-c="${j}" class="sp2 ${b}"><div><span class="lc">Call</span><span class="lp">Put</span></div></th>`
      : `<th data-c="${j}" class="${b} ${
          S.side === 'call' ? 'lc' : S.side === 'put' ? 'lp' : ''
        }">${cpLabel}</th>`;
  });
  h += '</tr></thead><tbody>';

  rows.forEach((i) => {
    const tags =
      (i === ai ? '<span class="wt atm">ATM</span>' : '') +
      (i === cwI ? '<span class="wt cw">Call wall</span>' : '') +
      (i === pwI ? '<span class="wt pw">Put wall</span>' : '');
    const isSel = S.legs.some((l) => l.k === D.K[i]);
    h += `<tr class="${i === ai ? 'atmrow' : ''}"><th class="k ${
      isSel ? 'sel' : ''
    }" data-k="${D.K[i]}" title="Add or remove ${num(D.K[i])} in the comparison">${num(
      D.K[i]
    )}${tags}</th>`;
    cols.forEach((c, j) => {
      const vs = cell(i, c),
        at = atmIdx(D, c.b) === i ? ' at' : '',
        bs = c.base ? ' base' : '';
      if (c.base) {
        h += `<td class="spl${bs}${at}" data-r="${i}" data-c="${j}"><div class="${
          vs.length === 1 ? 'one' : ''
        }">${vs
          .map(
            (v, q) =>
              `<span class="${tone(v, sdList[q])}" style="--a:${alB(v).toFixed(
                2
              )}">${v === 0 ? '·' : fmt(v, sdList[q] === 'n')}</span>`
          )
          .join('')}</div></td>`;
      } else if (wide) {
        h += `<td class="spl${at}" data-r="${i}" data-c="${j}"><div>${vs
          .map(
            (v, q) =>
              `<span class="${tone(v, q ? 'p' : 'c')}${dark(v)}" style="--a:${al(
                v
              ).toFixed(2)}">${lab(v)}</span>`
          )
          .join('')}</div></td>`;
      } else {
        const v = vs[0],
          cl = tone(v, sdList[0]);
        h += `<td class="${cl}${dark(v)}${at}" data-r="${i}" data-c="${j}" style="--a:${al(
          v
        ).toFixed(2)}">${lab(v)}</td>`;
      }
    });
    h += '</tr>';
  });
  h += '</tbody></table>';

  /* Attach DOM event listeners */
  useEffect(() => {
    const hm = containerRef.current;
    if (!hm) return;

    hm.scrollLeft = hm.scrollWidth;
    const tb = hm.querySelector('table');
    if (!tb) return;

    let prev = [];

    const onMouseOver = (e) => {
      prev.forEach((x) => x.classList.remove('hl'));
      prev = [];
      const td = e.target.closest('td');
      if (!td) {
        hideTip();
        return;
      }
      const r = +td.dataset.r,
        cI = +td.dataset.c;
      hm.querySelectorAll(`th[data-c="${cI}"]`).forEach((x) => {
        x.classList.add('hl');
        prev.push(x);
      });
      const rh = tb.querySelector(`th.k[data-k="${D.K[r]}"]`);
      if (rh) {
        rh.classList.add('hl');
        prev.push(rh);
      }
    };

    const onMouseMove = (e) => {
      const td = e.target.closest('td');
      if (!td) return;
      const r = +td.dataset.r,
        c = cols[+td.dataset.c];
      if (c.base) {
        showTip(
          `<b>${num(D.K[r])}</b> at ${timeOf(0)}<div class="r"><span>Call OI</span><span class="m">${fmt(
            D.oiC[0][r]
          )}</span></div><div class="r"><span>Put OI</span><span class="m">${fmt(
            D.oiP[0][r]
          )}</span></div>`,
          e
        );
        return;
      }
      const cv = val('c', r, c),
        pv = val('p', r, c),
        sp = (v) => `<span class="m">${v === 0 ? '0' : fmt(v, true)}</span>`;
      const span =
        S.metric === 'cum'
          ? `${timeOf(0)} to ${timeOf(c.b)}`
          : `${timeOf(c.a - 1)} to ${timeOf(c.b)}`;
      showTip(
        `<b>${num(
          D.K[r]
        )}</b> · ${span}<div class="r"><span>Call change</span>${sp(
          cv
        )}</div><div class="r"><span>Put change</span>${sp(
          pv
        )}</div><div class="r"><span>Call OI</span><span class="m">${fmt(
          D.oiC[c.b][r]
        )}</span></div><div class="r"><span>Put OI</span><span class="m">${fmt(
          D.oiP[c.b][r]
        )}</span></div>`,
        e
      );
    };

    const onMouseLeave = () => {
      prev.forEach((x) => x.classList.remove('hl'));
      hideTip();
    };

    const onClickTh = (e) => {
      const th = e.target.closest('th.k[data-k]');
      if (th && onToggleLeg) {
        onToggleLeg(+th.dataset.k);
      }
    };

    tb.addEventListener('mouseover', onMouseOver);
    tb.addEventListener('mousemove', onMouseMove);
    tb.addEventListener('mouseleave', onMouseLeave);
    tb.addEventListener('click', onClickTh);

    return () => {
      tb.removeEventListener('mouseover', onMouseOver);
      tb.removeEventListener('mousemove', onMouseMove);
      tb.removeEventListener('mouseleave', onMouseLeave);
      tb.removeEventListener('click', onClickTh);
    };
  }, [h, S.side, S.metric, S.bn, S.range, D, t]);

  const red = 'linear-gradient(90deg,rgba(var(--call-rgb),.12),rgba(var(--call-rgb),.9))';
  const grn = 'linear-gradient(90deg,rgba(var(--put-rgb),.12),rgba(var(--put-rgb),.9))';
  const scaleTxt = cumM ? '1L, 10L, 1Cr' : '10K, 1L, 10L';

  return (
    <section className="panel c12">
      <div className="ph">
        <div>
          <h3>Build-up by time and strike</h3>
          <p>
            The 09:15 column is the total open interest at the open. Every column
            after it is the change in that period. Higher strikes are at the top.
          </p>
        </div>
        <div className="ctl">
          <div className="seg" id="sSide" role="group" aria-label="Side">
            {SIDES.map(([v, l]) => (
              <button
                key={v}
                data-v={v}
                aria-pressed={S.side === v}
                onClick={() => setS((prev) => ({ ...prev, side: v }))}
              >
                {l}
              </button>
            ))}
          </div>
          <div className="seg" id="sMetric" role="group" aria-label="Measure">
            {[
              ['bucket', 'Per bucket'],
              ['cum', 'Since open'],
            ].map(([v, l]) => (
              <button
                key={v}
                data-v={v}
                aria-pressed={S.metric === v}
                onClick={() => setS((prev) => ({ ...prev, metric: v }))}
              >
                {l}
              </button>
            ))}
          </div>
          <div className="seg" id="sBucket" role="group" aria-label="Bucket size">
            {[
              [5, '15M'],
              [10, '30M'],
              [15, '45M'],
              [20, '1H'],
            ].map(([v, l]) => (
              <button
                key={v}
                data-v={v}
                aria-pressed={S.bn === v}
                onClick={() => setS((prev) => ({ ...prev, bn: v }))}
              >
                {l}
              </button>
            ))}
          </div>
          <div className="seg" id="sRange" role="group" aria-label="Strike range">
            {[
              [5, '±5'],
              [10, '±10'],
              [15, '±15'],
              [22, 'All'],
            ].map(([v, l]) => (
              <button
                key={v}
                data-v={v}
                aria-pressed={S.range === v}
                onClick={() => setS((prev) => ({ ...prev, range: v }))}
              >
                {l}
              </button>
            ))}
          </div>
        </div>
      </div>
      <div
        className="hm"
        id="hm"
        ref={containerRef}
        dangerouslySetInnerHTML={{ __html: h }}
      />
      <div className="legend" id="hmLegend">
        {S.side === 'net' ? (
          <>
            <span>
              <i style={{ background: grn }}></i>Put build-up leads
            </span>
            <span>
              <i style={{ background: red }}></i>Call build-up leads
            </span>
          </>
        ) : (
          <>
            <span>
              <i style={{ background: red }}></i>Red: call build-up ▲ or put
              unwinding ▼
            </span>
            <span>
              <i style={{ background: grn }}></i>Green: put build-up ▲ or call
              unwinding ▼
            </span>
          </>
        )}
        <span>Darker means more OI: {scaleTxt}</span>
        <span>
          <i
            style={{
              boxShadow: 'inset 0 0 0 1.5px var(--ink)',
              background: 'transparent',
            }}
          ></i>
          Strike nearest spot at that time
        </span>
      </div>
    </section>
  );
}
