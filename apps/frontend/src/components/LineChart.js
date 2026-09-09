"use client";

import React, { useState, useEffect, useRef } from "react";

const initialPoints = [140, 130, 150, 125, 135, 110, 118, 95, 105, 85, 92, 70, 78, 62, 50];

export default function LineChart() {
  const [points, setPoints] = useState(initialPoints);
  const [currentVal, setCurrentVal] = useState(694.20);
  const [percentChange, setPercentChange] = useState(4.82);
  const intervalRef = useRef(null);

  useEffect(() => {
    intervalRef.current = setInterval(() => {
      setPoints((prevPoints) => {
        const next = [...prevPoints];
        next.shift();
        
        // Fluctuating value towards the top (lower Y is higher price)
        const lastVal = next[next.length - 1];
        const change = (Math.random() - 0.52) * 16;
        const newVal = Math.max(20, Math.min(180, lastVal + change));
        next.push(newVal);
        return next;
      });

      setCurrentVal((v) => {
        const change = (Math.random() - 0.5) * 1.5;
        setPercentChange((p) => +(p + change * 0.02).toFixed(2));
        return +(v + change).toFixed(2);
      });
    }, 1200);

    return () => {
      if (intervalRef.current) clearInterval(intervalRef.current);
    };
  }, []);

  // Compute SVG Path
  const width = 150;
  const height = 130;
  const padding = 10;
  const step = (width - padding * 2) / (points.length - 1);
  
  const pathD = points
    .map((y, idx) => {
      const x = padding + idx * step;
      return `${idx === 0 ? "M" : "L"} ${x} ${y}`;
    })
    .join(" ");

  // Path for gradient area underneath
  const areaD = `
    ${pathD} 
    L ${padding + (points.length - 1) * step} ${height} 
    L ${padding} ${height} 
    Z
  `;

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        height: "100%",
        width: "100%",
        padding: "0.75rem",
        color: "#ffffff",
      }}
    >
      {/* Header */}
      <div style={{ marginBottom: "0.5rem" }}>
        <span style={{ fontSize: "0.55rem", color: "#64748b", fontWeight: 700, letterSpacing: "0.05em" }}>
          BTC / USD
        </span>
        <div style={{ display: "flex", alignItems: "baseline", gap: "0.25rem", marginTop: "0.1rem" }}>
          <span style={{ fontSize: "0.9rem", fontWeight: 800 }}>
            ${currentVal.toLocaleString("en-US", { minimumFractionDigits: 2 })}
          </span>
          <span
            style={{
              fontSize: "0.55rem",
              fontWeight: 700,
              color: percentChange >= 0 ? "#10b981" : "#ef4444",
            }}
          >
            {percentChange >= 0 ? "▲" : "▼"} {Math.abs(percentChange)}%
          </span>
        </div>
      </div>

      {/* SVG Path */}
      <div style={{ flex: 1, position: "relative" }}>
        <svg width="100%" height="100%" viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none">
          <defs>
            <linearGradient id="chart-gradient" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#10b981" stopOpacity="0.8" />
              <stop offset="100%" stopColor="#3b82f6" stopOpacity="0.8" />
            </linearGradient>
            <linearGradient id="area-gradient" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#10b981" stopOpacity="0.25" />
              <stop offset="100%" stopColor="#10b981" stopOpacity="0" />
            </linearGradient>
          </defs>

          {/* Grid Lines */}
          <line x1="0" y1="32" x2={width} y2="32" stroke="rgba(255,255,255,0.03)" strokeWidth="1" />
          <line x1="0" y1="65" x2={width} y2="65" stroke="rgba(255,255,255,0.03)" strokeWidth="1" />
          <line x1="0" y1="98" x2={width} y2="98" stroke="rgba(255,255,255,0.03)" strokeWidth="1" />

          {/* Area under the line */}
          <path d={areaD} className="chart-gradient-fill" style={{ transition: "d 0.3s ease" }} />

          {/* The line itself */}
          <path d={pathD} className="chart-line-main" style={{ transition: "d 0.3s ease" }} />
          <path d={pathD} className="chart-line-glow" style={{ transition: "d 0.3s ease" }} />

          {/* Interactive dot at the end */}
          {points.length > 0 && (
            <circle
              cx={padding + (points.length - 1) * step}
              cy={points[points.length - 1]}
              r="3"
              fill="#ffffff"
              stroke="#10b981"
              strokeWidth="1.5"
            />
          )}
        </svg>
      </div>
    </div>
  );
}
