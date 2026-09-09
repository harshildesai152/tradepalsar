"use client";

import React, { useState, useEffect } from "react";

const IMAGES = [
  { id: 0, src: "/aa2ce4d4-8412-4ac9-8348-ee967b4dc906-removebg-preview.png", alt: "Active Trading App" },
  { id: 1, src: "/stock_chart_mockup.png", alt: "Stock Candlestick Analytics" },
  { id: 2, src: "/portfolio_mockup.png", alt: "Portfolio Growth Dashboard" },
  { id: 3, src: "/crypto_mockup.png", alt: "Crypto Assets Tickers" },
];

const STATES = [
  "pos-hidden", // 0: waiting hidden at bottom
  "pos-enter",  // 1: entering from bottom
  "pos-center", // 2: center active
  "pos-exit",   // 3: exiting to top-right
];

export default function DeviceMockups() {
  const [tick, setTick] = useState(2); // Start with Image 0 in center (state 2)
  const [mousePos, setMousePos] = useState({ x: 0, y: 0 });

  useEffect(() => {
    const interval = setInterval(() => {
      setTick((prev) => (prev + 1) % 4);
    }, 3500); // 3.5s per cycle (1.2s transition + 2.3s rest)
    return () => clearInterval(interval);
  }, []);

  const handleMouseMove = (e) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const x = (e.clientX - rect.left - rect.width / 2) / 25;
    const y = (e.clientY - rect.top - rect.height / 2) / 25;
    setMousePos({ x, y });
  };

  const handleMouseLeave = () => {
    setMousePos({ x: 0, y: 0 });
  };

  return (
    <div 
      className="mockups-carousel-container"
      onMouseMove={handleMouseMove}
      onMouseLeave={handleMouseLeave}
    >
      {/* Background glow effects */}
      <div className="glow glow-purple"></div>
      <div className="glow glow-cyan"></div>
      <div className="glow glow-blue"></div>
      <div className="glow glow-white"></div>

      {/* Background circular grid patterns to enhance depth */}
      <div className="carousel-grid-lines">
        <div className="grid-ring grid-ring-1"></div>
        <div className="grid-ring grid-ring-2"></div>
        <div className="grid-ring grid-ring-3"></div>
      </div>

      {/* Glassmorphism info cards around the center laptop */}
      <div className="info-card card-aapl float-card-1">
        <div className="card-dot" style={{ backgroundColor: "#22c55e" }}></div>
        <span>AAPL: +2.1%</span>
      </div>
      <div className="info-card card-btc float-card-2">
        <div className="card-dot" style={{ backgroundColor: "#f59e0b" }}></div>
        <span>BTC: $69K</span>
      </div>
      <div className="info-card card-portfolio float-card-3">
        <span className="card-lbl">Portfolio Value</span>
        <span className="card-val">$187,24.80</span>
      </div>
      <div className="info-card card-alert float-card-4">
        <div className="card-dot pulse-dot" style={{ backgroundColor: "#3b82f6" }}></div>
        <span>New Alert: NASDAQ</span>
      </div>

      {/* Rotating mockups wrapper */}
      <div 
        className="carousel-wrapper"
        style={{
          transform: `translate(${mousePos.x}px, ${mousePos.y}px)`,
          transition: "transform 0.15s ease-out",
        }}
      >
        {IMAGES.map((img, i) => {
          const stateIndex = (tick - i + 4) % 4;
          const positionClass = STATES[stateIndex];

          return (
            <div 
              key={img.id}
              className={`mockup-item ${positionClass}`}
            >
              <img
                src={img.src}
                alt={img.alt}
                className="mockup-img"
              />
            </div>
          );
        })}
      </div>

      {/* Static 3D Floor Shadow under center image */}
      <div className="mockup-shadow"></div>
    </div>
  );
}
