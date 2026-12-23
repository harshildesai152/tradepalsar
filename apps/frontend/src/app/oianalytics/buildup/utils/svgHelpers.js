import { num, timeOf, clamp, LAST_SLOT } from './buildupEngine';

export function spark(values, color, w = 120, h = 30, area = true) {
  const vals = (values || []).filter((v) => Number.isFinite(v));
  if (!vals.length) return '';
  const lo = Math.min(...vals),
    hi = Math.max(...vals),
    r = hi - lo || 1,
    last = vals.length - 1;
  const pts = vals.map((v, i) => [
    last ? (i / last) * w : w, // a single value: just the dot
    hi === lo ? h / 2 : h - 2 - ((v - lo) / r) * (h - 4),
  ]);
  const d = pts
    .map((p, i) => (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1))
    .join('');
  return `<svg viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" style="overflow:visible" aria-hidden="true">${
    area ? `<path d="${d}L${w} ${h}L${pts[0][0].toFixed(1)} ${h}Z" fill="${color}" opacity=".12"/>` : ''
  }<path d="${d}" fill="none" stroke="${color}" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round" opacity=".9"/><circle cx="${
    pts[last][0]
  }" cy="${pts[last][1]}" r="2.6" fill="${color}"/></svg>`;
}

/**
 * Draws a chart of per-slot series into `host`.
 * o = {h, series: [{name, v, color, ax, dash, step, w, tf}], ml, r1, f0, f1, label};
 * null values are not drawn. `t` = the slot being viewed.
 */
export function lineChart(host, o, D, t, showTip, hideTip) {
  if (!host || !D) return;
  const W = host.clientWidth || 520,
    H = o.h || 220,
    m = { l: o.ml || 46, r: o.r1 ? 56 : 12, t: 10, b: 22 };
  const iw = W - m.l - m.r,
    ih = H - m.t - m.b;
  // Real time axis: the whole 09:15-15:40 session (3-min slots), not just the
  // slots stored so far, so the live edge advances across the day.
  const span = LAST_SLOT;
  const X = (i) => m.l + (iw * i) / span;
  // Only stored slots are drawn; carried-forward gap slots are skipped.
  const ok = (s, i) => D.real[i] && Number.isFinite(s.v[i]);
  const lastOk = (s, i) => {
    while (i > 0 && !ok(s, i)) i--;
    return i;
  };
  const rng = (ax) => {
    let lo = Infinity,
      hi = -Infinity;
    o.series
      .filter((s) => (s.ax || 0) === ax)
      .forEach((s) =>
        s.v.forEach((x, i) => {
          if (!ok(s, i)) return;
          lo = Math.min(lo, x);
          hi = Math.max(hi, x);
        })
      );
    if (!isFinite(lo)) return null;
    if (hi - lo < 1e-9) {
      hi += 1;
      lo -= 1;
    }
    const p = (hi - lo) * 0.12;
    return [lo - p, hi + p];
  };
  const R = [rng(0), rng(1)];
  const Y = (ax, v) => m.t + ih - ((v - R[ax][0]) / (R[ax][1] - R[ax][0])) * ih;
  let g = '';
  for (let j = 0; j < 4; j++) {
    const y = m.t + (ih * j) / 3;
    g += `<line class="grid" x1="${m.l}" x2="${W - m.r}" y1="${y}" y2="${y}"/>`;
    [0, 1].forEach((ax) => {
      if (!R[ax]) return;
      const v = R[ax][1] - ((R[ax][1] - R[ax][0]) * j) / 3;
      const f = (ax ? o.f1 : o.f0) || ((x) => num(x));
      g += `<text x="${ax ? W - m.r + 6 : m.l - 6}" y="${y + 3}" text-anchor="${
        ax ? 'start' : 'end'
      }">${f(v)}</text>`;
    });
  }
  // A label every 15 minutes, or as many as fit without touching.
  const every = [5, 10, 20, 40].find((n) => (iw * n) / span >= 42) || 40;
  for (let b = 0; b <= span; b += every) {
    g += `<line class="grid" x1="${X(b)}" x2="${X(b)}" y1="${m.t}" y2="${m.t + ih}" opacity=".5"/>`;
    g += `<text x="${X(b)}" y="${H - 6}" text-anchor="middle">${timeOf(b, D.timestamps)}</text>`;
  }

  let paths = '';
  const live = D.liveSlot >= 0 && t === D.liveSlot;
  o.series.forEach((s) => {
    const ax = s.ax || 0;
    let d = '',
      holes = '',
      prev = null;
    for (let i = 0; i <= t; i++) {
      if (!ok(s, i)) continue;
      const x = X(i),
        y = Y(ax, s.v[i]);
      if (prev === null) d += `M${x} ${y}l0 0`;
      else if (i - prev > 1) {
        // Nothing was stored in between: dotted, so it does not read as data.
        holes += `M${X(prev)} ${Y(ax, s.v[prev])}L${x} ${y}`;
        d += `M${x} ${y}l0 0`;
      } else d += s.step ? `L${x} ${Y(ax, s.v[prev])}L${x} ${y}` : `L${x} ${y}`;
      prev = i;
    }
    if (prev === null) return;
    if (holes)
      paths += `<path d="${holes}" fill="none" stroke="${s.color}" stroke-width="1.2" stroke-dasharray="1 5" stroke-linecap="round" opacity=".7"/>`;
    paths += `<path d="${d}" fill="none" stroke="${s.color}" stroke-width="${
      s.w || 1.7
    }" ${
      s.dash ? `stroke-dasharray="${typeof s.dash === 'string' ? s.dash : '6 4'}"` : ''
    } stroke-linejoin="round" stroke-linecap="round" opacity="${s.op || 1}"/>`;
    // Last drawn point; hollow while its bucket is still forming.
    paths += `<circle cx="${X(prev)}" cy="${Y(ax, s.v[prev])}" r="3" fill="${
      live && prev === t ? 'var(--surface)' : s.color
    }" stroke="${s.color}" stroke-width="1.6"/>`;
  });
  if (R[0] && R[0][0] < 0 && R[0][1] > 0)
    g += `<line x1="${m.l}" x2="${W - m.r}" y1="${Y(0, 0)}" y2="${Y(
      0,
      0
    )}" stroke="var(--faint)" opacity=".7"/>`;
  if (o.zl && R[0] && R[0][0] < 0 && R[0][1] > 0)
    g += `<text x="${m.l + 6}" y="${
      Y(0, 0) - 6
    }">▲ Building</text><text x="${m.l + 6}" y="${
      Y(0, 0) + 14
    }">▼ Unwinding</text>`;
  const cur = `<line x1="${X(t)}" x2="${X(t)}" y1="${m.t}" y2="${
    m.t + ih
  }" stroke="var(--faint)" stroke-dasharray="2 3" opacity=".7"/>`;
  host.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${
    o.label || 'chart'
  }">${g}${cur}${paths}<line class="xh" y1="${m.t}" y2="${
    m.t + ih
  }" stroke="var(--ink)" opacity="0"/><rect class="ov" x="${m.l}" y="${
    m.t
  }" width="${iw}" height="${ih}" fill="transparent"/></svg>${
    o.noLeg
      ? ''
      : `<div class="leg">${o.series
          .filter((s) => s.name)
          .map(
            (s) =>
              `<span><i style="background:${
                s.dash
                  ? `repeating-linear-gradient(90deg,${s.color} 0 5px,transparent 5px 8px)`
                  : s.color
              }"></i>${s.name}</span>`
          )
          .join('')}</div>`
  }`;
  const svg = host.querySelector('svg'),
    ov = svg?.querySelector('.ov'),
    xh = svg?.querySelector('.xh');
  if (!ov) return;
  const point = (e) => {
    host.pointer = { clientX: e.clientX, clientY: e.clientY };
    const r = svg.getBoundingClientRect(),
      mx = (e.clientX - r.left) * (W / r.width);
    const i = clamp(Math.round(((mx - m.l) / iw) * span), 0, t);
    xh.setAttribute('x1', X(i));
    xh.setAttribute('x2', X(i));
    xh.setAttribute('opacity', 0.35);
    showTip(
      `<b>${timeOf(i, D.timestamps)}${i === D.liveSlot ? ' · forming' : ''}</b>` +
        o.series
          .filter((s) => s.name)
          .map((s) => {
            // A gap slot shows the last stored value, labelled with its time.
            const j = lastOk(s, i);
            const v = ok(s, j) ? (s.tf || ((x) => num(x)))(s.v[j]) : '—';
            return `<div class="r"><span>${s.name}${
              j !== i && ok(s, j) ? ` (${timeOf(j, D.timestamps)})` : ''
            }</span><span class="m">${v}</span></div>`;
          })
          .join(''),
      e
    );
  };
  const leave = () => {
    host.pointer = null;
    xh.setAttribute('opacity', 0);
    hideTip();
  };
  // Mouse events also cover touch: a tap shows the values until the next tap elsewhere.
  ov.addEventListener('mousemove', point);
  ov.addEventListener('mouseleave', leave);
  // Fresh data redraws the chart: keep an open readout under a resting pointer.
  if (host.pointer && host.matches(':hover') && document.getElementById('tip')?.style.opacity === '1') point(host.pointer);
}
