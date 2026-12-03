import { num, timeOf, clamp } from './buildupEngine';

export function spark(vals, color, w = 120, h = 30, area = true) {
  if (!vals || !vals.length) return '';
  const lo = Math.min(...vals),
    hi = Math.max(...vals),
    r = hi - lo || 1;
  const pts = vals.map((v, i) => [
    (i / (vals.length - 1)) * w,
    h - 2 - ((v - lo) / r) * (h - 4),
  ]);
  const d = pts
    .map((p, i) => (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1))
    .join('');
  return `<svg viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" aria-hidden="true">${
    area ? `<path d="${d}L${w} ${h}L0 ${h}Z" fill="${color}" opacity=".12"/>` : ''
  }<path d="${d}" fill="none" stroke="${color}" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round" opacity=".9"/><circle cx="${
    pts[pts.length - 1][0]
  }" cy="${pts[pts.length - 1][1]}" r="2.6" fill="${color}"/></svg>`;
}

export function lineChart(host, o, D, S, showTip, hideTip) {
  if (!host || !D) return;
  const W = host.clientWidth || 520,
    H = o.h || 220,
    m = { l: o.ml || 46, r: o.r1 ? 56 : 12, t: 10, b: 22 };
  const iw = W - m.l - m.r,
    ih = H - m.t - m.b,
    n = D.NB,
    t = clamp(S.t ?? n - 1, 0, n - 1);
  // Real time axis: the whole 09:15-15:30 session (3-min slots), not just the
  // slots stored so far, so the live edge advances across the day.
  const span = Math.max(n - 1, 125);
  const X = (i) => m.l + (iw * i) / span;
  // Only stored slots are drawn; carried-forward gap slots are skipped.
  const mask = (s) => s.mask || D.real || [];
  const ok = (s, i) => mask(s)[i] !== false && Number.isFinite(s.v[i]);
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
  // 15-min ticks when there is room, else 30-min; gridline on each.
  const every = iw / (span / 5) >= 46 ? 5 : 10;
  for (let b = 0; b <= span; b += every) {
    g += `<line class="grid" x1="${X(b)}" x2="${X(b)}" y1="${m.t}" y2="${m.t + ih}" opacity=".5"/>`;
    g += `<text x="${X(b)}" y="${H - 6}" text-anchor="${
      b === 0 ? 'start' : 'middle'
    }">${timeOf(b)}</text>`;
  }

  let paths = '';
  const live = D.liveSlot >= 0 && t === D.liveSlot;
  o.series.forEach((s) => {
    const ax = s.ax || 0;
    let d = '',
      prev = null;
    for (let i = 0; i <= t; i++) {
      if (!ok(s, i)) continue;
      const x = X(i),
        y = Y(ax, s.v[i]);
      if (prev === null) d += `M${x} ${y}`;
      else d += s.step ? `L${x} ${Y(ax, s.v[prev])}L${x} ${y}` : `L${x} ${y}`;
      prev = i;
    }
    if (prev === null) return;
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
  }">${g}${cur}${paths}<line id="xh" y1="${m.t}" y2="${
    m.t + ih
  }" stroke="var(--ink)" opacity="0"/><rect id="ov" x="${m.l}" y="${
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
    ov = svg?.querySelector('#ov'),
    xh = svg?.querySelector('#xh');
  if (!ov) return;
  ov.addEventListener('mousemove', (e) => {
    const r = svg.getBoundingClientRect(),
      mx = (e.clientX - r.left) * (W / r.width);
    const i = clamp(Math.round(((mx - m.l) / iw) * span), 0, t);
    xh.setAttribute('x1', X(i));
    xh.setAttribute('x2', X(i));
    xh.setAttribute('opacity', 0.35);
    if (showTip) {
      showTip(
        `<b>${timeOf(i)}${i === D.liveSlot ? ' · forming' : ''}</b>` +
          o.series
            .filter((s) => s.name)
            .map((s) => {
              // A gap slot shows the last stored value, labelled with its time.
              const j = lastOk(s, i);
              const v = ok(s, j) ? (s.tf || ((x) => num(x)))(s.v[j]) : '—';
              return `<div class="r"><span>${s.name}${
                j !== i && ok(s, j) ? ` (${timeOf(j)})` : ''
              }</span><span class="m">${v}</span></div>`;
            })
            .join(''),
        e
      );
    }
  });
  ov.addEventListener('mouseleave', () => {
    xh.setAttribute('opacity', 0);
    if (hideTip) hideTip();
  });
}
