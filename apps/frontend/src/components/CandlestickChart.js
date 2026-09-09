"use client";

import React, { useState, useEffect, useRef } from "react";

// Pre-defined initial candlestick data (x, open, high, low, close)
// Y-coordinate starts from top, so higher prices have lower Y values.
// SVG viewBox is 600 x 260 for the chart area.
const initialCandles = [
  { x: 40, open: 180, high: 210, low: 170, close: 195 },
  { x: 75, open: 195, high: 200, low: 160, close: 170 },
  { x: 110, open: 170, high: 190, low: 155, close: 185 },
  { x: 145, open: 185, high: 220, low: 180, close: 210 },
  { x: 180, open: 210, high: 215, low: 185, close: 190 },
  { x: 215, open: 190, high: 205, low: 165, close: 175 },
  { x: 250, open: 175, high: 210, low: 170, close: 205 },
  { x: 285, open: 205, high: 230, low: 195, close: 220 },
  { x: 320, open: 220, high: 225, low: 180, close: 185 },
  { x: 355, open: 185, high: 200, low: 160, close: 175 },
  { x: 390, open: 175, high: 215, low: 170, close: 210 },
  { x: 425, open: 210, high: 240, low: 200, close: 235 },
  { x: 460, open: 235, high: 245, low: 215, close: 220 },
  { x: 495, open: 220, high: 230, low: 185, close: 195 },
  { x: 530, open: 195, high: 225, low: 190, close: 215 },
];

export default function CandlestickChart() {
  const [candles, setCandles] = useState(initialCandles);
  const [currentPrice, setCurrentPrice] = useState(174.85);
  const [priceChange, setPriceChange] = useState(2.1);
  const intervalRef = useRef(null);

  useEffect(() => {
    // Periodically update the last candle and the price to simulate a real-time feed
    intervalRef.current = setInterval(() => {
      setCandles((prevCandles) => {
        const next = [...prevCandles];
        const lastIndex = next.length - 1;
        const lastCandle = next[lastIndex];

        // Random price fluctuation
        const change = (Math.random() - 0.48) * 6;
        const newClose = Math.max(
          140,
          Math.min(250, lastCandle.close + change)
        );
        const newHigh = Math.max(lastCandle.high, newClose, lastCandle.open);
        const newLow = Math.min(lastCandle.low, newClose, lastCandle.open);

        next[lastIndex] = {
          ...lastCandle,
          close: newClose,
          high: newHigh,
          low: newLow,
        };

        // If we've fluctuated a lot, occasionally push a new candle and remove the first
        if (Math.random() > 0.85) {
          const nextX = lastCandle.x + 35;
          // Shift all candles left
          const shifted = next.map((c) => ({ ...c, x: c.x - 35 }));
          shifted.shift(); // remove first
          shifted.push({
            x: 530,
            open: newClose,
            high: newClose + Math.random() * 10,
            low: newClose - Math.random() * 10,
            close: newClose + (Math.random() - 0.5) * 5,
          });
          return shifted;
        }

        return next;
      });

      // Update current price label
      setCurrentPrice((prev) => {
        const diff = (Math.random() - 0.48) * 0.8;
        const newP = Math.max(150, prev + diff);
        setPriceChange((c) => +(c + diff * 0.05).toFixed(2));
        return +newP.toFixed(2);
      });
    }, 1500);

    return () => {
      if (intervalRef.current) clearInterval(intervalRef.current);
    };
  }, []);

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        height: "100%",
        width: "100%",
        padding: "1rem",
        color: "#ffffff",
      }}
    >
      {/* Chart Header */}
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          marginBottom: "1rem",
          borderBottom: "1px solid rgba(255, 255, 255, 0.05)",
          paddingBottom: "0.75rem",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: "0.75rem" }}>
          <span
            style={{
              fontSize: "0.9rem",
              fontWeight: 700,
              letterSpacing: "0.05em",
              color: "#94a3b8",
            }}
          >
            AAPL / USD
          </span>
          <span
            style={{
              backgroundColor: "rgba(16, 185, 129, 0.15)",
              color: "#10b981",
              fontSize: "0.7rem",
              fontWeight: 700,
              padding: "0.15rem 0.4rem",
              borderRadius: "4px",
            }}
          >
            LIVE
          </span>
        </div>

        <div style={{ display: "flex", alignItems: "baseline", gap: "0.5rem" }}>
          <span
            style={{
              fontSize: "1.2rem",
              fontWeight: 800,
              fontFamily: "var(--font-heading)",
            }}
          >
            ${currentPrice.toLocaleString("en-US", { minimumFractionDigits: 2 })}
          </span>
          <span
            style={{
              fontSize: "0.75rem",
              fontWeight: 700,
              color: priceChange >= 0 ? "#10b981" : "#ef4444",
            }}
          >
            {priceChange >= 0 ? "+" : ""}
            {priceChange}%
          </span>
        </div>

        {/* Time intervals */}
        <div
          style={{
            display: "flex",
            gap: "0.4rem",
            fontSize: "0.65rem",
            fontWeight: 700,
            color: "#64748b",
          }}
        >
          {["1D", "1W", "1M", "1Y"].map((t) => (
            <span
              key={t}
              style={{
                padding: "0.2rem 0.4rem",
                borderRadius: "3px",
                backgroundColor: t === "1D" ? "rgba(255,255,255,0.08)" : "transparent",
                color: t === "1D" ? "#ffffff" : "#64748b",
                cursor: "pointer",
              }}
            >
              {t}
            </span>
          ))}
        </div>
      </div>

      {/* SVG Canvas */}
      <div style={{ flex: 1, position: "relative" }}>
        <svg
          width="100%"
          height="100%"
          viewBox="0 0 600 240"
          preserveAspectRatio="none"
        >
          <defs>
            <linearGradient id="volume-gradient" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#10b981" stopOpacity="0.2" />
              <stop offset="100%" stopColor="#10b981" stopOpacity="0" />
            </linearGradient>
          </defs>

          {/* Grid lines */}
          <line x1="0" y1="40" x2="600" y2="40" className="chart-grid" />
          <line x1="0" y1="90" x2="600" y2="90" className="chart-grid" />
          <line x1="0" y1="140" x2="600" y2="140" className="chart-grid" />
          <line x1="0" y1="190" x2="600" y2="190" className="chart-grid" />
          <line x1="100" y1="0" x2="100" y2="240" className="chart-grid" />
          <line x1="200" y1="0" x2="200" y2="240" className="chart-grid" />
          <line x1="300" y1="0" x2="300" y2="240" className="chart-grid" />
          <line x1="400" y1="0" x2="400" y2="240" className="chart-grid" />
          <line x1="500" y1="0" x2="500" y2="240" className="chart-grid" />

          {/* Candlesticks */}
          {candles.map((candle, idx) => {
            const isGreen = candle.close >= candle.open;
            const bodyY = isGreen ? candle.close : candle.open;
            const bodyHeight = Math.max(1.5, Math.abs(candle.close - candle.open));
            const colorClass = isGreen ? "candle-green" : "candle-red";

            return (
              <g key={idx} style={{ transition: "all 0.3s ease" }}>
                {/* Wick line */}
                <line
                  x1={candle.x}
                  y1={240 - candle.high}
                  x2={candle.x}
                  y2={240 - candle.low}
                  className={colorClass}
                  strokeWidth="1.5"
                />
                {/* Candle body */}
                <rect
                  x={candle.x - 6}
                  y={240 - bodyY}
                  width="12"
                  height={bodyHeight}
                  className={colorClass}
                  rx="1"
                />
                {/* Volume bar at bottom */}
                <rect
                  x={candle.x - 4}
                  y={240 - (candle.high - candle.low) * 0.4}
                  width="8"
                  height={(candle.high - candle.low) * 0.4}
                  fill={isGreen ? "#10b981" : "#ef4444"}
                  opacity="0.15"
                  rx="1"
                />
              </g>
            );
          })}

          {/* Crosshair & Current Price Line */}
          {candles.length > 0 && (
            <g>
              <line
                x1="0"
                y1={240 - candles[candles.length - 1].close}
                x2="600"
                y2={240 - candles[candles.length - 1].close}
                className="chart-crosshair"
              />
              <circle
                cx={candles[candles.length - 1].x}
                cy={240 - candles[candles.length - 1].close}
                r="4"
                fill="#ffffff"
                stroke="#10b981"
                strokeWidth="2"
              />
            </g>
          )}
        </svg>
      </div>

      {/* Footer Metrics */}
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          fontSize: "0.65rem",
          color: "#475569",
          marginTop: "0.5rem",
          fontWeight: 700,
        }}
      >
        <span>Vol: 14.82M</span>
        <span>PE: 28.4</span>
        <span>Cap: 2.89T</span>
      </div>
    </div>
  );
}
