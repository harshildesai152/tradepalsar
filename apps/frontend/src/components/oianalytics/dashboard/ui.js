"use client";

// Shared presentation helpers for the OI Analytics page.
// No business maths here: every number arrives computed from
// GET /api/oi/index/{index}/dashboard. These only format and draw.
import React, { useEffect, useRef, useState } from "react";

export const fmtNum = (n) =>
  Number(n || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

// "14:27" -> "2:27 PM" (or "02:27 PM" with pad)
export const clockLabel = (hhmm, pad = false) => {
  if (!hhmm) return "";
  const [hs, ms] = String(hhmm).split(":");
  const h24 = parseInt(hs, 10);
  const h = h24 % 12 || 12;
  return `${pad ? String(h).padStart(2, "0") : h}:${ms} ${h24 >= 12 ? "PM" : "AM"}`;
};

// Axis scaling for charts (drawing only).
export const niceMax = (v) => {
  if (!(v > 0)) return 1;
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  const n = v / p;
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 4 ? 4 : n <= 5 ? 5 : 10) * p;
};

export const polar = (cx, cy, r, deg) => {
  const a = (deg * Math.PI) / 180;
  return [cx + r * Math.cos(a), cy - r * Math.sin(a)];
};

// Raw OI -> "17.21 Cr" / "38.3 L" / "32K" / "8.2K" / "640".
// Thousands are rounded and shown with K, never as a long raw number.
export const fmtOI = (n) => {
  const v = Number(n);
  if (!Number.isFinite(v)) return "—";
  const a = Math.abs(v);
  if (a >= 1e7) return `${(a / 1e7).toFixed(2)} Cr`;
  if (a >= 1e5) return `${(a / 1e5).toFixed(1)} L`;
  if (a >= 1e4) return `${Math.round(a / 1e3)}K`;
  if (a >= 1e3) return `${+(a / 1e3).toFixed(1)}K`;
  return String(Math.round(a));
};
export const signOf = (v) => (v < 0 ? "−" : "+");
export const fmtSignedOI = (n) => `${signOf(n)}${fmtOI(n)}`;
export const fmtPct = (p, digits = 1) => `${signOf(p)}${Math.abs(Number(p) || 0).toFixed(digits)}%`;
// Unwinding is OI removed, so its % always shows as negative.
export const fmtRemovedPct = (p, digits = 1) => `−${Math.abs(Number(p) || 0).toFixed(digits)}%`;

// Backend flow side -> the display strings the cards use.
export function sideView(s) {
  if (!s) return null;
  return {
    prev: fmtOI(s.prev), prevVal: s.prev / 1e7,
    current: fmtOI(s.current), currentVal: s.current / 1e7,
    net: fmtSignedOI(s.net), netVal: s.net / 1e7, netPct: fmtPct(s.net_pct),
    buildUp: fmtOI(s.buildup), buildUpVal: s.buildup / 1e7, buildUpPct: fmtPct(s.buildup_pct),
    unwind: fmtOI(s.unwinding), unwindVal: s.unwinding / 1e7, unwindPct: fmtRemovedPct(s.unwinding_pct),
  };
}

export function useWidth() {
  const ref = useRef(null);
  const [w, setW] = useState(900);
  useEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver(([e]) => {
      const next = Math.floor(e.contentRect.width);
      setW((prev) => (Math.abs(prev - next) > 1 ? next : prev));
    });
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

const I = {
  trendUp: <><path d="M22 7l-8.5 8.5-5-5L2 17" /><path d="M16 7h6v6" /></>,
  bank: <><rect x="4" y="2" width="16" height="20" rx="2" /><path d="M9 22v-4h6v4M8 6h.01M12 6h.01M16 6h.01M8 10h.01M12 10h.01M16 10h.01M8 14h.01M12 14h.01M16 14h.01" /></>,
  sensex: <><circle cx="12" cy="12" r="4" /><path d="M12 2v3M12 19v3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M2 12h3M19 12h3M4.9 19.1L7 17M17 7l2.1-2.1" /></>,
  coin: <><circle cx="12" cy="12" r="9" /><path d="M9 8h6M9 11h6M13 8c2 0 2 3 0 3H9l5 5" /></>,
  arrowRight: <path d="M5 12h14M13 6l6 6-6 6" />,
  down: <path d="M6 9l6 6 6-6" />,
  info: <><circle cx="12" cy="12" r="10" /><path d="M12 16v-4M12 8h.01" /></>,
  layers: <><path d="M12 2l10 5-10 5L2 7l10-5z" /><path d="M2 17l10 5 10-5M2 12l10 5 10-5" /></>,
};

export const Icon = ({ name, size = 16, stroke = 2, style }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth={stroke} strokeLinecap="round" strokeLinejoin="round" style={style} aria-hidden="true">{I[name]}</svg>
);
