"use client";

import React, { memo, useMemo, useState } from "react";
import { clockLabel, fmtNum, fmtOI, fmtSignedOI, niceMax, useWidth } from "./ui";

// Lakh axis label: 33 -> "33 L", 150 -> "1.50 Cr", 0.4 -> "40K"
const fmtL = (v) => {
  const a = Math.abs(v);
  if (a < 1) return fmtOI(a * 1e5);
  return a >= 100 ? `${(a / 100).toFixed(2)} Cr` : `${+a.toFixed(1)} L`;
};

const TT_W = 236; // tooltip width (px), used to keep it beside the hovered strike
const H = 360, PAD = { l: 52, r: 12, t: 30, b: 54 }, IH = H - PAD.t - PAD.b;
const yOf = (v, top) => PAD.t + ((top - v) / top) * IH;
const layout = (width, count) => {
  const iw = Math.max(200, width - PAD.l - PAD.r);
  return { iw, band: iw / Math.max(1, count) };
};

// Every bar and strike label (~190 strikes). Memoized on its own: a new index
// price every second only moves the spot marker, it does not redraw these.
const StrikeBars = memo(function StrikeBars({ strikes, top, width, atm, hover, onHover }) {
  const { band } = layout(width, strikes.length);
  const bw = Math.min(22, band * 0.32);
  const labelEvery = Math.max(1, Math.ceil(22 / band)); // keep strike labels ~22px apart
  const atmI = strikes.findIndex((s) => s.k === atm);
  const y0 = yOf(0, top);
  const bar = (v, x, grad) => {
    const h = Math.abs(yOf(v, top) - y0);
    return h < 0.5 ? null : <rect x={x} y={yOf(v, top)} width={bw} height={h} rx="3" fill={`url(#${grad})`} />;
  };
  return (
    <>
      {atmI >= 0 && <rect x={PAD.l + atmI * band} y={PAD.t} width={band} height={IH} fill="var(--accentSoft)" rx="6" />}
      {strikes.map((s, i) => {
        const cx = PAD.l + i * band + band / 2;
        const dim = hover !== null && hover !== i;
        return (
          <g key={s.k} style={{ opacity: dim ? 0.35 : 1, transition: "opacity .15s" }}>
            {bar(s.put, cx - bw - 1.5, "oiGPut")}
            {bar(s.call, cx + 1.5, "oiGCall")}
            {(s.k === atm || (i - Math.max(0, atmI)) % labelEvery === 0) && (
              <text x={cx} y={PAD.t + IH + 18} fontSize="10.5" textAnchor="end" className="num"
                transform={`rotate(-40 ${cx} ${PAD.t + IH + 18})`}
                fill={s.k === atm ? "var(--accent)" : "var(--muted)"} fontWeight={s.k === atm ? 700 : 400}>{s.k}</text>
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
 * them to lakhs.
 */
export const StrikeChart = memo(function StrikeChart({ rows, spot, atm, symbol = "NIFTY 50", windowStart = null, windowEnd = null }) {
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
  const step = niceMax(Math.max(1e-6, vMax) / 4);
  const top = Math.max(step, Math.ceil(vMax / step) * step);
  const y = (v) => yOf(v, top);
  const ticks = [];
  for (let v = 0; v <= top + 1e-9; v += step) ticks.push(+v.toFixed(6));
  const y0 = y(0);

  const sp = Number(spot) || 0;
  const showSpot = sp > 0;
  // Like Sensibull: the spot line sits on the strike nearest to spot, exactly
  // between that strike's Put and Call bars (the label still shows the real spot).
  let spotI = -1;
  strikes.forEach((s, i) => {
    if (spotI < 0 || Math.abs(s.k - sp) < Math.abs(strikes[spotI].k - sp)) spotI = i;
  });
  const spotX = spotI >= 0 ? PAD.l + spotI * band + band / 2 : PAD.l + iw / 2;
  const spotLblW = symbol.length * 6.4 + 70;
  const spotLblX = Math.min(PAD.l + iw - spotLblW / 2, Math.max(spotLblW / 2, spotX));

  return (
    <div ref={ref} className="measure" style={{ position: "relative", overflow: "visible" }} onMouseLeave={() => setHover(null)}>
      <svg width="100%" height={H} viewBox={`0 0 ${width} ${H}`} style={{ display: "block" }} role="img"
        aria-label={`${symbol} strike-wise call and put open interest`}>
        <defs>
          <linearGradient id="oiGPut" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="var(--put)" /><stop offset="1" stopColor="var(--put)" stopOpacity=".45" /></linearGradient>
          <linearGradient id="oiGCall" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="var(--call)" /><stop offset="1" stopColor="var(--call)" stopOpacity=".45" /></linearGradient>
        </defs>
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
            <line x1={spotX} x2={spotX} y1={PAD.t - 4} y2={PAD.t + IH} stroke="var(--text)" strokeOpacity=".55" strokeDasharray="4 4" pointerEvents="none" />
            <g transform={`translate(${spotLblX},${PAD.t - 14})`}>
              <rect x={-spotLblW / 2} y="-12" width={spotLblW} height="22" rx="7" fill="var(--text)" />
              <text y="3" textAnchor="middle" fontSize="10.5" fontWeight="700" fill="var(--solid)" className="num">{symbol} {fmtNum(sp)}</text>
            </g>
          </>
        )}
      </svg>
      {hover !== null && strikes[hover] && (() => {
        const s = strikes[hover];
        const cx = PAD.l + hover * band + band / 2;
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
            <div className="tt-title num">Strike {s.k}{s.k === atm && <span className="tag">ATM</span>}</div>
            {side("Put", "var(--put)", s.putOI, s.putChg)}
            {side("Call", "var(--call)", s.callOI, s.callChg)}
          </div>
        );
      })()}
    </div>
  );
});
