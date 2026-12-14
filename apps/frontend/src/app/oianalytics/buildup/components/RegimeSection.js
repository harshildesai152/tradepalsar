"use client";

import React from 'react';
import { num, fmt, timeOf, REG } from '../utils/buildupEngine';

// 09:15 -> 15:30 in 3-min slots. The strip always spans the whole session so
// a block never moves: earlier it was cut at the selected time, every cell got
// wider on click, and the mouse then sat on an older bucket (click 12:00 ->
// tooltip / next click showed 11:33).
const SESSION_SLOTS = 126;
// The strip is drawn in 15-minute blocks (5 slots of 3 min). Every 3-min slot
// is kept: each block shows its slots as small marks and lists them in the
// tooltip. The block's main colour is the regime seen most often inside it.
const SLOTS_PER_BLOCK = 5;
const SHORT = { lb: 'LB', sb: 'SB', sc: 'SC', lu: 'LU', flat: '–' };

const CSS = `
.rgx .rg-strip{display:grid;gap:4px;margin-top:16px}
.rgx .rg-blk{position:relative;display:flex;flex-direction:column;gap:3px;min-width:0;padding:0;border:0;background:transparent;cursor:pointer;border-radius:7px}
.rgx .rg-blk.off{cursor:default}
.rgx .rg-main{display:grid;place-items:center;height:26px;border-radius:6px;background:var(--line2);color:var(--on-solid);font:700 10.5px var(--sans);letter-spacing:.02em;overflow:hidden;transition:filter .12s,box-shadow .12s}
.rgx .rg-blk:not(.off):hover .rg-main{filter:brightness(1.1)}
.rgx .rg-blk.sel .rg-main{box-shadow:0 0 0 2px var(--surface),0 0 0 4px var(--ink)}
.rgx .rg-blk.dim{opacity:.38}
.rgx .rg-main.flat{background:var(--line);color:var(--muted)}
.rgx .rg-main.empty{background:var(--line2)}
.rgx .rg-slots{display:grid;gap:1px;height:6px}
.rgx .rg-slots i{display:block;border-radius:1.5px;background:var(--line2)}
.rgx .rg-slots i.on{outline:1.5px solid var(--ink);outline-offset:1px}
.rgx .rg-axis{position:relative;height:16px;margin-top:6px;font:11px var(--mono);color:var(--faint)}
.rgx .rg-axis span{position:absolute;top:0;white-space:nowrap;transform:translateX(-50%)}
.rgx .rg-axis span.s{transform:none}
.rgx .rg-axis span.e{transform:translateX(-100%)}
.rgx .rg-note{font-size:12px;color:var(--muted);margin-top:4px}
@media(max-width:1100px){.rgx .rg-main{font-size:0}}
@media(max-width:600px){.rgx .rg-axis span.ev{display:none}.rgx .rg-strip{gap:2px}.rgx .rg-slots{display:none}.rgx .rg-main{height:22px;border-radius:4px}}
`;

export function RegimeSection({ D, S, setS, showTip, hideTip }) {
  if (!D) return null;

  const last = D.NB - 1;
  const t = Math.max(0, Math.min(S.t ?? last, last));
  const rg = D.regime[t] || { k: 'flat', d: 0, ds: 0 };
  const live = t >= last;
  const total = Math.max(SESSION_SLOTS, D.NB);

  const goLive = () => setS((prev) => ({ ...prev, t: last }));

  // Group slots into 15-min blocks. A short leftover at the end (15:30) joins
  // the previous block so no block is a sliver.
  const blocks = [];
  for (let s = 0; s < total; s += SLOTS_PER_BLOCK) blocks.push([s, Math.min(s + SLOTS_PER_BLOCK - 1, total - 1)]);
  if (blocks.length > 1 && blocks[blocks.length - 1][1] - blocks[blocks.length - 1][0] + 1 < 3) {
    const tail = blocks.pop();
    blocks[blocks.length - 1][1] = tail[1];
  }
  const maxSlots = Math.max(...blocks.map(([a, b]) => b - a + 1));

  const slotOf = (b) => (b < 3 || b > last ? null : D.regime[b] || { k: 'flat', d: 0, ds: 0 });
  const colorOf = (k) => (k === 'flat' ? 'var(--line)' : `var(${REG[k].v})`);
  const nameOf = (k) => (k === 'flat' ? 'Flat' : REG[k].n);

  // Main colour of a block: the regime seen most often in its available slots;
  // a tie goes to whichever of the tied regimes appeared last.
  const blockInfo = (a, b) => {
    const slots = [];
    for (let s = a; s <= b; s++) slots.push({ s, r: slotOf(s) });
    const have = slots.filter((x) => x.r);
    if (!have.length) return { slots, k: null, cnt: 0, have: 0 };
    const count = {};
    have.forEach((x) => (count[x.r.k] = (count[x.r.k] || 0) + 1));
    let k = null;
    let best = -1;
    for (let i = have.length - 1; i >= 0; i--) {
      const kk = have[i].r.k;
      if (count[kk] > best) {
        best = count[kk];
        k = kk;
      }
    }
    return { slots, k, cnt: best, have: have.length, count };
  };

  const pick = (b) => setS((prev) => ({ ...prev, t: b }));
  const endOf = (b) => timeOf(b + 1 < total ? b + 1 : b, D.timestamps);

  const blockTip = (a, b, info, e) => {
    const head =
      info.k == null
        ? `<b>${timeOf(a, D.timestamps)}–${endOf(b)}</b> no regime yet`
        : `<b>${timeOf(a, D.timestamps)}–${endOf(b)}</b> mostly ${nameOf(info.k)} (${info.cnt} of ${info.have})`;
    const rows = info.slots
      .map(({ s, r }) => {
        if (!r) return '';
        return `<div class="r"><span><i style="display:inline-block;width:8px;height:8px;border-radius:2px;margin-right:6px;background:${colorOf(
          r.k
        )}"></i>${timeOf(s, D.timestamps)} ${nameOf(r.k)}</span><span class="m">${fmt(r.d, true)} · ${
          r.ds >= 0 ? '+' : '−'
        }${num(Math.abs(r.ds), 1)}</span></div>`;
      })
      .join('');
    showTip(
      `${head}${rows ? `<div class="r" style="opacity:.7;margin-top:4px"><span>Slot</span><span class="m">ΔOI · Δspot</span></div>${rows}` : ''}${
        b <= last || a <= last ? '<div style="opacity:.7;margin-top:4px">Click to view this block</div>' : ''
      }`,
      e
    );
  };

  // Axis: block starts that fall on a full hour, plus the first and last time.
  const ticks = [];
  blocks.forEach(([a], j) => {
    const tm = timeOf(a, D.timestamps);
    if (j === 0 || (tm.endsWith(':00') && j / blocks.length < 0.9)) ticks.push({ j, tm });
  });
  const endTm = timeOf(total - 1, D.timestamps);

  return (
    <section className="panel c12 rgx" id="regime">
      <style>{CSS}</style>
      <div
        className="ph"
        style={{ marginBottom: '14px', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '12px' }}
      >
        <h3 style={{ fontSize: '16px' }}>Regime (Intraday)</h3>
        {!live && (
          <button
            type="button"
            className="pchip"
            onClick={goLive}
            title="Stop viewing a past time and follow the live data again"
            style={{ cursor: 'pointer', border: 'none' }}
          >
            Viewing {timeOf(t, D.timestamps)} · Back to live
          </button>
        )}
      </div>
      <div className="quad">
        {['lb', 'sb', 'sc', 'lu'].map((k) => (
          <div
            key={k}
            className={`q ${rg.k === k ? 'on' : ''}`}
            style={{ '--rc': `var(${REG[k].v})` }}
            {...(rg.k === k ? { 'aria-current': 'true' } : {})}
          >
            <span className="ic">
              <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2.4"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
                dangerouslySetInnerHTML={{ __html: REG[k].ic }}
              />
            </span>
            <div>
              <div className="n">{REG[k].n}</div>
              <div className="c">{REG[k].c}</div>
            </div>
            {rg.k === k && <span className="now">{live ? 'Now' : timeOf(t, D.timestamps)}</span>}
          </div>
        ))}
      </div>

      <div
        className="rg-strip"
        id="strip"
        aria-label="Regime through the day, in 15-minute blocks"
        style={{ gridTemplateColumns: `repeat(${blocks.length}, minmax(0, 1fr))` }}
      >
        {blocks.map(([a, b], j) => {
          const info = blockInfo(a, b);
          const off = a > last; // block entirely in the future
          const sel = t >= a && t <= b;
          const dim = !off && a > t; // after the viewed time
          const target = Math.min(b, last);
          return (
            <div
              key={a}
              role="button"
              tabIndex={off ? -1 : 0}
              aria-disabled={off || undefined}
              aria-current={sel ? 'true' : undefined}
              aria-label={`${timeOf(a, D.timestamps)} to ${endOf(b)}: ${
                info.k ? `mostly ${nameOf(info.k)}` : 'no regime yet'
              }`}
              className={`rg-blk${off ? ' off' : ''}${sel ? ' sel' : ''}${dim ? ' dim' : ''}`}
              data-b={a}
              onMouseMove={(e) => (off ? hideTip() : blockTip(a, b, info, e))}
              onMouseLeave={hideTip}
              onClick={() => !off && pick(target)}
              onKeyDown={(e) => {
                if (!off && (e.key === 'Enter' || e.key === ' ')) {
                  e.preventDefault();
                  pick(target);
                }
              }}
            >
              <span
                className={`rg-main${info.k === 'flat' ? ' flat' : ''}${info.k == null ? ' empty' : ''}`}
                style={info.k && info.k !== 'flat' ? { background: colorOf(info.k) } : undefined}
              >
                {info.k ? SHORT[info.k] : ''}
              </span>
              <span className="rg-slots" style={{ gridTemplateColumns: `repeat(${maxSlots}, minmax(0, 1fr))` }}>
                {info.slots.map(({ s, r }) => (
                  <i
                    key={s}
                    className={s === t ? 'on' : undefined}
                    style={{
                      background: r ? colorOf(r.k) : undefined,
                      opacity: r && s > t ? 0.35 : 1,
                    }}
                    onClick={(e) => {
                      // A slot mark picks that exact 3-min time.
                      if (!r) return;
                      e.stopPropagation();
                      pick(s);
                    }}
                  />
                ))}
              </span>
            </div>
          );
        })}
      </div>
      <div className="rg-axis" aria-hidden="true">
        {ticks.map(({ j, tm }) => (
          <span
            key={j}
            className={j === 0 ? 's' : parseInt(tm, 10) % 2 === 0 ? 'ev' : undefined}
            style={{ left: `${(j / blocks.length) * 100}%` }}
          >
            {tm}
          </span>
        ))}
        <span className="e" style={{ left: '100%' }}>
          {endTm}
        </span>
      </div>
      <div className="rg-note">
        Each block is 15 minutes, coloured by the regime seen most often in it. The small marks under it are its 3-minute
        readings; click a block or a mark to view that time.
      </div>
    </section>
  );
}
