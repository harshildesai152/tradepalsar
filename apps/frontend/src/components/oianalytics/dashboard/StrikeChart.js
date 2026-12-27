"use client";

import React, { memo, useMemo, useState } from "react";
import { clockLabel, fmtNum, fmtOI, fmtSignedOI, niceMax, useWidth } from "./ui";

// One unit for the whole axis, decided by its top tick: a scale that read
// "50 L" under "1.00 Cr" made two neighbouring gridlines look unrelated.
const axisFmt = (top) => (top >= 100
  ? (v) => `${(v / 100).toFixed(2)} Cr`
  : (v) => (Math.abs(v) < 1 ? fmtOI(v * 1e5) : `${+v.toFixed(1)} L`));

// Strikes are whole numbers: 25000 -> "25,000" (fmtNum always shows paise).
const fmtK = (k) => Number(k || 0).toLocaleString("en-IN", { maximumFractionDigits: 0 });

const TT_W = 236; // tooltip width (px), used to keep it beside the hovered strike
const H = 352, PAD = { l: 56, r: 14, t: 30, b: 34 }, IH = H - PAD.t - PAD.b;
const yOf = (v, top) => PAD.t + ((top - v) / top) * IH;
const layout = (width, count) => {
  const iw = Math.max(200, width - PAD.l - PAD.r);
  return { iw, band: iw / Math.max(1, count) };
};

// Bar with only its top corners rounded: a flat foot sits better on the axis
// than the all-round rect, which looked detached on short bars.
const barPath = (x, yTop, w, yBase) => {
  const h = yBase - yTop;
  const r = Math.min(3.5, w / 2, h);
  return `M${x},${yBase}L${x},${yTop + r}Q${x},${yTop} ${x + r},${yTop}`
    + `L${x + w - r},${yTop}Q${x + w},${yTop} ${x + w},${yTop + r}L${x + w},${yBase}Z`;
};

// Every bar and strike label (~190 strikes at "Show All"). Memoized on its own:
// a new index price every second only moves the spot marker, not these.
const StrikeBars = memo(function StrikeBars({ strikes, top, width, atm, hover, onHover }) {
  const { band } = layout(width, strikes.length);
  const bw = Math.min(20, Math.max(2, band * 0.36));
  // Horizontal labels need ~38px of clear space; rotated ones used to need 22.
  const labelEvery = Math.max(1, Math.ceil(38 / band));
  const atmI = strikes.findIndex((s) => s.k === atm);
  const y0 = yOf(0, top);
  const bar = (v, x, grad) => {
    const yTop = yOf(v, top);
    return y0 - yTop < 0.5 ? null : <path d={barPath(x, yTop, bw, y0)} fill={`url(#${grad})`} />;
  };
  return (
    <>
      {strikes.map((s, i) => {
        const cx = PAD.l + i * band + band / 2;
        const shown = s.k === atm || (i - Math.max(0, atmI)) % labelEvery === 0;
        return (
          <g key={s.k} className={hover === i ? "sc-g on" : "sc-g"}>
            {bar(s.put, cx - bw - 1.5, "oiGPut")}
            {bar(s.call, cx + 1.5, "oiGCall")}
            {shown && (
              <text x={cx} y={PAD.t + IH + 15} fontSize="10" textAnchor="middle" className="num"
                fill={s.k === atm ? "var(--accent)" : "var(--muted)"} fontWeight={s.k === atm ? 700 : 500}>{s.k}</text>
            )}
            <rect x={PAD.l + i * band} y={PAD.t} width={band} height={IH} fill="transparent" onMouseEnter={() => onHover(i)} />
          </g>
        );
      })}
    </>
  );
});

/**
 * Strike-wise Call / Put OI. `rows` come straight from the dashboard API
 * ({strike, call_oi, put_oi} as quantities: lots x lot size); this only scales
 * them to lakhs. Nothing is derived or added here beyond that scaling.
 */
export const StrikeChart = memo(function StrikeChart({
  rows, spot, atm, symbol = "NIFTY 50", windowStart = null, windowEnd = null,
}) {
  const [ref, width] = useWidth();
  const [hover, setHover] = useState(null);
  const strikes = useMemo(
    () => (rows || []).map((r) => ({
      k: r.strike,
      put: (r.put_oi || 0) / 1e5, call: (r.call_oi || 0) / 1e5,
      putOI: r.put_oi || 0, callOI: r.call_oi || 0,
      putChg: r.put_chg ?? null, callChg: r.call_chg ?? null,
    })),
    [rows]
  );
  if (!strikes.length) {
    return <div className="chart-empty">No strike data for this window yet.</div>;
  }

  const { iw, band } = layout(width, strikes.length);
  const vMax = Math.max(0, ...strikes.flatMap((s) => [s.put, s.call]));
  // 5 gridlines instead of 4: the tallest wall used to sit a long way below the
  // top of the scale, which wasted a third of the plot.
  const step = niceMax(Math.max(1e-6, vMax) / 5);
  const top = Math.max(step, Math.ceil(vMax / step) * step);
  const y = (v) => yOf(v, top);
  const ticks = [];
  for (let v = 0; v <= top + 1e-9; v += step) ticks.push(+v.toFixed(6));
  const y0 = y(0);
  const fmtL = axisFmt(top);
  const xOfIndex = (i) => PAD.l + i * band + band / 2;
  const indexOfStrike = (k) => strikes.findIndex((s) => s.k === k);

  const sp = Number(spot) || 0;
  const showSpot = sp > 0;
  // Like Sensibull: the spot line sits on the strike nearest to spot, exactly
  // between that strike's Put and Call bars (the label still shows the real spot).
  let spotI = -1;
  strikes.forEach((s, i) => {
    if (spotI < 0 || Math.abs(s.k - sp) < Math.abs(strikes[spotI].k - sp)) spotI = i;
  });
  const spotX = spotI >= 0 ? xOfIndex(spotI) : PAD.l + iw / 2;
  const spotLblW = symbol.length * 6.4 + 70;
  const spotLblX = Math.min(PAD.l + iw - spotLblW / 2, Math.max(PAD.l + spotLblW / 2, spotX));

  const atmI = indexOfStrike(atm);

  // Highlight columns are weighted to the foot of the plot -- a flat full-height
  // tint read as an empty slab floating over the bars. The outline only appears
  // once a band is wide enough to carry it (at "Show All" it would be all edge).
  const column = (i, kind) => (i < 0 ? null : (
    <rect className={`sc-col ${kind}${band >= 12 ? "" : " bare"}`}
      x={PAD.l + i * band + 0.5} y={PAD.t} width={Math.max(1, band - 1)} height={IH}
      fill={`url(#oiCol${kind === "atm" ? "Atm" : "Hov"})`} rx={Math.min(7, band / 2)} />
  ));

  return (
    <>
      <div className="sc-head">
        <div className="sc-ttl">Strike-wise OI</div>
        <div className="legend">
          <span><i className="lg-put" />PUT OI</span>
          <span><i className="lg-call" />CALL OI</span>
          <span><i className="lg-atm" />ATM</span>
        </div>
      </div>

      <div ref={ref} className="measure sc-plot" style={{ position: "relative", overflow: "visible" }} onMouseLeave={() => setHover(null)}>
        <svg width="100%" height={H} viewBox={`0 0 ${width} ${H}`} style={{ display: "block" }} role="img"
          aria-label={`${symbol} strike-wise call and put open interest`}>
          <defs>
            {/* Stop colours live in oiDashboard.css: var() and calc() inside an
                SVG presentation attribute are unreliable outside Chrome, so the
                stops carry classes and the stylesheet does the theming. */}
            <linearGradient id="oiGPut" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" className="g-put-0" /><stop offset=".11" className="g-put-1" />
              <stop offset=".6" className="g-put-1" /><stop offset="1" className="g-put-2" />
            </linearGradient>
            <linearGradient id="oiGCall" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" className="g-call-0" /><stop offset=".11" className="g-call-1" />
              <stop offset=".6" className="g-call-1" /><stop offset="1" className="g-call-2" />
            </linearGradient>
            <linearGradient id="oiColAtm" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" className="g-atm-0" /><stop offset=".45" className="g-atm-1" /><stop offset="1" className="g-atm-2" />
            </linearGradient>
            <linearGradient id="oiColHov" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" className="g-hov-0" /><stop offset="1" className="g-hov-1" />
            </linearGradient>
          </defs>

          {column(atmI, "atm")}
          {hover !== null && hover !== atmI && column(hover, "hov")}

          {ticks.map((t) => (
            <g key={t}>
              {t !== 0 && <line x1={PAD.l} x2={PAD.l + iw} y1={y(t)} y2={y(t)} stroke="var(--line)" strokeDasharray="3 5" />}
              <text x={PAD.l - 10} y={y(t) + 4} textAnchor="end" fontSize="10.5" fill="var(--muted)" className="num">{t === 0 ? "0" : fmtL(t)}</text>
            </g>
          ))}

          <StrikeBars strikes={strikes} top={top} width={width} atm={atm} hover={hover} onHover={setHover} />
          <line x1={PAD.l} x2={PAD.l + iw} y1={y0} y2={y0} stroke="var(--text)" strokeOpacity={0.25} strokeWidth={1} />

          {showSpot && (
            <>
              <line x1={spotX} x2={spotX} y1={PAD.t - 2} y2={y0} stroke="var(--text)" strokeOpacity=".55" strokeDasharray="4 4" pointerEvents="none" />
              <g transform={`translate(${spotLblX},${PAD.t - 14})`}>
                <rect x={-spotLblW / 2} y="-11" width={spotLblW} height="22" rx="7" fill="var(--text)" />
                <text y="4" textAnchor="middle" fontSize="10.5" fontWeight="700" fill="var(--solid)" className="num">{symbol} {fmtNum(sp)}</text>
              </g>
            </>
          )}
        </svg>

        {hover !== null && strikes[hover] && (() => {
          const s = strikes[hover];
          const cx = xOfIndex(hover);
          // Beside the hovered strike (never on top of its bars), flipping left near the right edge.
          const right = cx + 16 + TT_W <= width;
          const startLbl = windowStart ? `at ${clockLabel(windowStart)}` : "at prev close";
          const endLbl = windowEnd ? `at ${clockLabel(windowEnd)}` : "now";
          const side = (name, color, oi, chg) => {
            const known = chg !== null && chg !== undefined;
            return (
              <div className="tt-side" style={{ "--c": color }}>
                <div className="tt-h"><i className="tt-sw" />{name} OI</div>
                {known && (
                  <>
                    <span className="tt-l">{startLbl}</span><b className="num">{fmtOI(oi - chg)}</b>
                    <span className="tt-l">Change</span>
                    <b className={`num ${chg > 0 ? "up" : chg < 0 ? "dn" : ""}`}>{chg === 0 ? "0" : fmtSignedOI(chg)}</b>
                  </>
                )}
                <span className="tt-l tt-end">{known ? endLbl : "Open interest"}</span><b className="num tt-end">{fmtOI(oi)}</b>
              </div>
            );
          };
          return (
            <div className="tooltip strike-tt" style={{
              width: TT_W, top: PAD.t + 4,
              left: right ? cx + 16 : cx - 16,
              transform: right ? "none" : "translateX(-100%)",
            }}>
              <div className="tt-title num">Strike {fmtK(s.k)}{s.k === atm && <span className="tag">ATM</span>}</div>
              {side("Put", "var(--put)", s.putOI, s.putChg)}
              {side("Call", "var(--call)", s.callOI, s.callChg)}
            </div>
          );
        })()}
      </div>
    </>
  );
});
