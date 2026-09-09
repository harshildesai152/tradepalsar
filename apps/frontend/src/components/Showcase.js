"use client";

import React, { useState, useEffect } from "react";
import dynamic from "next/dynamic";
import { ModuleRegistry, AllCommunityModule } from "ag-charts-community";

// Register all community features for AG Charts
ModuleRegistry.registerModules([AllCommunityModule]);

// Dynamically import AgCharts with SSR disabled for Next.js compatibility
const AgCharts = dynamic(
  () => import("ag-charts-react").then((mod) => mod.AgCharts),
  { ssr: false }
);

export function Showcase() {
  // --- States for Crude Oil ---
  const [crudePrice, setCrudePrice] = useState(79.48);
  const [crudeChange, setCrudeChange] = useState(1.06);
  const [crudePercent, setCrudePercent] = useState(1.35);
  const [crudeHigh, setCrudeHigh] = useState(80.12);
  const [crudeLow, setCrudeLow] = useState(78.21);
  const [crudeOpen] = useState(78.55);
  const [crudeVolume] = useState(256.32); // in K

  const [crudeData, setCrudeData] = useState([
    { time: "00:00", price: 78.55 },
    { time: "01:00", price: 78.35 },
    { time: "02:00", price: 78.75 },
    { time: "03:00", price: 78.60 },
    { time: "04:00", price: 79.10 },
    { time: "05:00", price: 78.90 },
    { time: "06:00", price: 79.35 },
    { time: "07:00", price: 79.15 },
    { time: "08:00", price: 79.50 },
    { time: "09:00", price: 79.30 },
    { time: "10:00", price: 79.65 },
    { time: "11:00", price: 79.40 },
    { time: "12:00", price: 79.80 },
    { time: "13:00", price: 79.55 },
    { time: "14:00", price: 79.90 },
    { time: "15:00", price: 79.60 },
    { time: "16:00", price: 80.15 },
    { time: "17:00", price: 79.95 },
    { time: "18:00", price: 80.30 },
    { time: "19:00", price: 80.10 },
    { time: "20:00", price: 80.45 },
    { time: "21:00", price: 80.25 },
    { time: "22:00", price: 80.65 },
    { time: "23:00", price: 80.40 },
    { time: "24:00", price: 80.89 },
  ]);

  // --- States for Silver ---
  const [silverPrice, setSilverPrice] = useState(28.65);
  const [silverChange, setSilverChange] = useState(0.26);
  const [silverPercent, setSilverPercent] = useState(0.92);
  const [silverHigh, setSilverHigh] = useState(28.89);
  const [silverLow, setSilverLow] = useState(28.31);
  const [silverOpen] = useState(28.42);
  const [silverVolume] = useState(89.41);

  const [silverData, setSilverData] = useState([
    { time: "00:00", price: 28.25 },
    { time: "01:00", price: 28.20 },
    { time: "02:00", price: 28.35 },
    { time: "03:00", price: 28.30 },
    { time: "04:00", price: 28.45 },
    { time: "05:00", price: 28.40 },
    { time: "06:00", price: 28.55 },
    { time: "07:00", price: 28.48 },
    { time: "08:00", price: 28.60 },
    { time: "09:00", price: 28.53 },
    { time: "10:00", price: 28.68 },
    { time: "11:00", price: 28.60 },
    { time: "12:00", price: 28.72 },
    { time: "13:00", price: 28.65 },
    { time: "14:00", price: 28.78 },
    { time: "15:00", price: 28.70 },
    { time: "16:00", price: 28.82 },
    { time: "17:00", price: 28.75 },
    { time: "18:00", price: 28.88 },
    { time: "19:00", price: 28.80 },
    { time: "20:00", price: 28.92 },
    { time: "21:00", price: 28.85 },
    { time: "22:00", price: 28.98 },
    { time: "23:00", price: 28.90 },
    { time: "24:00", price: 28.95 },
  ]);

  // --- States for Gold ---
  const [goldPrice, setGoldPrice] = useState(2352.45);
  const [goldChange, setGoldChange] = useState(15.82);
  const [goldPercent, setGoldPercent] = useState(0.68);
  const [goldHigh, setGoldHigh] = useState(2358.90);
  const [goldLow, setGoldLow] = useState(2336.75);
  const [goldOpen] = useState(2337.20);
  const [goldVolume] = useState(112.26);

  const [goldData, setGoldData] = useState([
    { time: "00:00", price: 2328.50 },
    { time: "01:00", price: 2325.00 },
    { time: "02:00", price: 2332.00 },
    { time: "03:00", price: 2328.00 },
    { time: "04:00", price: 2335.00 },
    { time: "05:00", price: 2332.00 },
    { time: "06:00", price: 2341.00 },
    { time: "07:00", price: 2337.00 },
    { time: "08:00", price: 2344.00 },
    { time: "09:00", price: 2340.00 },
    { time: "10:00", price: 2347.50 },
    { time: "11:00", price: 2343.00 },
    { time: "12:00", price: 2350.00 },
    { time: "13:00", price: 2346.00 },
    { time: "14:00", price: 2352.00 },
    { time: "15:00", price: 2348.00 },
    { time: "16:00", price: 2354.50 },
    { time: "17:00", price: 2351.00 },
    { time: "18:00", price: 2356.00 },
    { time: "19:00", price: 2353.00 },
    { time: "20:00", price: 2358.00 },
    { time: "21:00", price: 2355.00 },
    { time: "22:00", price: 2359.50 },
    { time: "23:00", price: 2356.00 },
    { time: "24:00", price: 2358.50 },
  ]);

  // --- Ticking Price Simulation ---
  useEffect(() => {
    const interval = setInterval(() => {
      // 1. Crude Oil
      setCrudePrice((prevPrice) => {
        const tick = (Math.random() - 0.46) * 0.12;
        const newPrice = parseFloat((prevPrice + tick).toFixed(2));
        setCrudeData((prevData) => {
          const next = [...prevData];
          if (next.length > 0) {
            next[next.length - 1] = { ...next[next.length - 1], price: newPrice };
          }
          return next;
        });
        const newChange = parseFloat((newPrice - crudeOpen).toFixed(2));
        setCrudeChange(newChange);
        setCrudePercent(parseFloat(((newChange / crudeOpen) * 100).toFixed(2)));
        setCrudeHigh((prevHigh) => Math.max(prevHigh, newPrice));
        setCrudeLow((prevLow) => Math.min(prevLow, newPrice));
        return newPrice;
      });

      // 2. Silver
      setSilverPrice((prevPrice) => {
        const tick = (Math.random() - 0.46) * 0.04;
        const newPrice = parseFloat((prevPrice + tick).toFixed(2));
        setSilverData((prevData) => {
          const next = [...prevData];
          if (next.length > 0) {
            next[next.length - 1] = { ...next[next.length - 1], price: newPrice };
          }
          return next;
        });
        const newChange = parseFloat((newPrice - silverOpen).toFixed(2));
        setSilverChange(newChange);
        setSilverPercent(parseFloat(((newChange / silverOpen) * 100).toFixed(2)));
        setSilverHigh((prevHigh) => Math.max(prevHigh, newPrice));
        setSilverLow((prevLow) => Math.min(prevLow, newPrice));
        return newPrice;
      });

      // 3. Gold
      setGoldPrice((prevPrice) => {
        const tick = (Math.random() - 0.46) * 3.2;
        const newPrice = parseFloat((prevPrice + tick).toFixed(2));
        setGoldData((prevData) => {
          const next = [...prevData];
          if (next.length > 0) {
            next[next.length - 1] = { ...next[next.length - 1], price: newPrice };
          }
          return next;
        });
        const newChange = parseFloat((newPrice - goldOpen).toFixed(2));
        setGoldChange(newChange);
        setGoldPercent(parseFloat(((newChange / goldOpen) * 100).toFixed(2)));
        setGoldHigh((prevHigh) => Math.max(prevHigh, newPrice));
        setGoldLow((prevLow) => Math.min(prevLow, newPrice));
        return newPrice;
      });
    }, 1500);

    return () => clearInterval(interval);
  }, [crudeOpen, silverOpen, goldOpen]);

  // --- AG Charts configuration option builders ---
  const getChartOptions = (data, strokeColor, fillColor, minVal, maxVal) => {
    return {
      theme: "ag-default-dark",
      data: data,
      background: {
        fill: "transparent",
      },
      padding: {
        top: 12,
        right: 4,
        bottom: 12,
        left: 28,
      },
      legend: {
        enabled: false,
      },
      series: [
        {
          type: "area",
          xKey: "time",
          yKey: "price",
          stroke: strokeColor,
          strokeWidth: 2,
          fill: fillColor,
          marker: {
            enabled: true,
            size: 0,
            formatter: (params) => {
              const isLast = params.datum.time === "24:00";
              return {
                size: isLast ? 4.5 : 0,
                fill: isLast ? strokeColor : "transparent",
                stroke: isLast ? "#ffffff" : "transparent",
                strokeWidth: isLast ? 1.5 : 0,
              };
            },
          },
        },
      ],
      axes: {
        x: {
          type: "category",
          position: "bottom",
          line: {
            stroke: "rgba(255, 255, 255, 0.08)",
          },
          tick: {
            enabled: false,
          },
          label: {
            color: "#475569",
            fontSize: 7.5,
            fontFamily: "var(--font-sans)",
            formatter: (params) => {
              const val = params.value;
              if (["00:00", "06:00", "12:00", "18:00", "24:00"].includes(val)) {
                return val;
              }
              return "";
            },
          },
          gridLine: {
            enabled: true,
            style: [
              {
                stroke: "rgba(255, 255, 255, 0.03)",
                lineDash: [2, 2],
              },
            ],
          },
        },
        y: {
          type: "number",
          position: "left",
          min: minVal,
          max: maxVal,
          line: {
            stroke: "rgba(255, 255, 255, 0.08)",
          },
          tick: {
            enabled: false,
          },
          label: {
            color: "#475569",
            fontSize: 7.5,
            fontFamily: "var(--font-sans)",
            formatter: (params) => {
              return params.value.toLocaleString(undefined, {
                minimumFractionDigits: 2,
                maximumFractionDigits: 2,
              });
            },
          },
          gridLine: {
            enabled: true,
            style: [
              {
                stroke: "rgba(255, 255, 255, 0.03)",
                lineDash: [2, 2],
              },
            ],
          },
        },
      },
    };
  };

  const crudeChartOptions = getChartOptions(
    crudeData,
    "#10b981",
    "rgba(16, 185, 129, 0.12)",
    77.0,
    81.0
  );

  const silverChartOptions = getChartOptions(
    silverData,
    "#cbd5e1",
    "rgba(203, 213, 225, 0.12)",
    28.0,
    29.0
  );

  const goldChartOptions = getChartOptions(
    goldData,
    "#fbbf24",
    "rgba(245, 158, 11, 0.12)",
    2320.0,
    2360.0
  );

  return (
    <section className="relative overflow-hidden pt-2 pb-16 lg:pt-2 lg:pb-24 border-none border-0" style={{ border: "none", borderWidth: 0 }}>
      <style dangerouslySetInnerHTML={{
        __html: `
        @keyframes live-pulse {
          0%, 100% { opacity: 1; transform: scale(1); }
          50% { opacity: 0.4; transform: scale(1.15); }
        }
        .animate-live-pulse {
          animation: live-pulse 2s infinite ease-in-out;
        }
        .glow-card-blue:hover {
          box-shadow: 0 12px 45px -5px rgba(59, 130, 246, 0.25), inset 0 1px 1px 0 rgba(255, 255, 255, 0.08) !important;
          border-color: rgba(59, 130, 246, 0.4) !important;
        }
        .glow-card-amber:hover {
          box-shadow: 0 12px 45px -5px rgba(245, 158, 11, 0.25), inset 0 1px 1px 0 rgba(255, 255, 255, 0.08) !important;
          border-color: rgba(245, 158, 11, 0.4) !important;
        }
        .glow-card-emerald:hover {
          box-shadow: 0 12px 45px -5px rgba(16, 185, 129, 0.25), inset 0 1px 1px 0 rgba(255, 255, 255, 0.08) !important;
          border-color: rgba(16, 185, 129, 0.4) !important;
        }
        .perspective-container {
          perspective: 1200px;
          transform-style: preserve-3d;
        }
        .card-curve-left {
          transform: rotateY(7deg) translateZ(0);
          transition: transform 0.6s cubic-bezier(0.2, 0.8, 0.2, 1), box-shadow 0.6s, border-color 0.6s;
          transform-style: preserve-3d;
        }
        .card-curve-left:hover {
          transform: rotateY(2deg) translateY(-4px) translateZ(10px) !important;
        }
        .card-curve-right {
          transform: rotateY(-7deg) translateZ(0);
          transition: transform 0.6s cubic-bezier(0.2, 0.8, 0.2, 1), box-shadow 0.6s, border-color 0.6s;
          transform-style: preserve-3d;
        }
        .card-curve-right:hover {
          transform: rotateY(-2deg) translateY(-4px) translateZ(10px) !important;
        }
        .card-curve-center {
          transform: rotateY(0deg) translateZ(0);
          transition: transform 0.6s cubic-bezier(0.2, 0.8, 0.2, 1), box-shadow 0.6s, border-color 0.6s;
          transform-style: preserve-3d;
        }
        .card-curve-center:hover {
          transform: rotateY(0deg) translateY(-4px) translateZ(10px) !important;
        }
      `}} />

      {/* Wavy shape divider behind the TV monitor */}
      <div className="absolute top-[35%] left-0 right-0 bottom-0 overflow-hidden leading-none z-0 pointer-events-none border-0 border-none outline-none bg-transparent" style={{ background: "transparent", border: "none" }}>
        <svg viewBox="0 0 1440 120" preserveAspectRatio="none" className="relative block w-full h-full border-0 border-none outline-none bg-transparent" style={{ border: "none", outline: "none", background: "transparent", boxShadow: "none" }}>
          <path d="M0,50 C280,100 560,20 840,80 C1120,140 1320,70 1440,50 L1440,120 L0,120 Z" className="border-0 border-none outline-none" style={{ fill: "#ffffff", stroke: "none", strokeWidth: 0, border: "none", outline: "none" }}></path>
        </svg>
      </div>

      {/* TV Screen Container */}
      <div className="relative z-10 w-full px-0 sm:px-4 mt-6">
        {/* Main TV Frame Container with Container Queries and fixed aspect ratio enabled */}
        <div className="relative w-full max-w-[1600px] mx-auto aspect-[1536/592] @container">
          {/* TV Screen Image Frame (absolute positioned inside the aspect ratio box) */}
          <img
            src="/media__1781932781418.png"
            alt="Curved TV Screen Monitor"
            className="absolute left-0 w-full pointer-events-none z-10"
            style={{
              height: "172.97%",
              top: "-26.69%",
            }}
          />

          {/* Screen Content Wrapper - Transparent background, positioned precisely inside active screen area */}
          <div
            className="absolute top-[7.5%] left-[9%] right-[9%] bottom-[18.5%] overflow-visible flex flex-col justify-center py-[0.5cqw] px-[1.2cqw] text-[#1e293b] z-20"
            style={{
              fontFamily: "var(--font-sans)",
            }}
          >
            {/* Three Cards Layout */}
            <div className="grid grid-cols-3 gap-[1.0cqw] my-auto perspective-container">

              {/* Card 1: Crude Oil */}
              <div
                className="rounded-[1.0cqw] flex flex-col justify-between group glow-card-emerald relative overflow-hidden card-curve-left"
                style={{
                  padding: "0.65cqw",
                  height: "27.0cqw",
                  background: "linear-gradient(135deg, rgba(13, 16, 23, 0.94) 0%, rgba(8, 10, 15, 0.96) 100%)",
                  border: "1px solid rgba(255, 255, 255, 0.08)",
                  boxShadow: "0 10px 40px -10px rgba(0, 0, 0, 0.5), inset 0 1px 1px 0 rgba(255, 255, 255, 0.05)",
                }}
              >
                {/* Background ambient radial glow */}
                <div className="absolute top-0 right-0 w-[10cqw] h-[10cqw] bg-emerald-500/10 rounded-full blur-[5cqw] pointer-events-none group-hover:bg-emerald-500/20 transition-all duration-500" />

                {/* Header Section */}
                <div className="relative z-10 flex items-center justify-between">
                  <div className="flex items-center gap-[0.5cqw]">
                    {/* Circle Icon Badge */}
                    <div
                      className="h-[2.4cqw] w-[2.4cqw] rounded-full flex items-center justify-center border"
                      style={{
                        background: "radial-gradient(circle, #f1f5f9 0%, #cbd5e1 100%)",
                        borderColor: "rgba(255, 255, 255, 0.15)",
                      }}
                    >
                      {/* Oil drop icon */}
                      <svg className="h-[1.2cqw] w-[1.2cqw] text-neutral-900" viewBox="0 0 24 24" fill="currentColor">
                        <path d="M12 2C12 2 6 10 6 15C6 18.3 8.7 21 12 21C15.3 21 18 18.3 18 15C18 10 12 2 12 2Z" />
                      </svg>
                    </div>
                    <div className="flex flex-col">
                      <h3 className="font-extrabold text-white leading-tight group-hover:text-emerald-400 transition-colors" style={{ fontSize: "0.95cqw" }}>
                        CRUDE OIL
                      </h3>
                      <span className="text-slate-500 font-extrabold" style={{ fontSize: "0.65cqw" }}>
                        WTI • USD / BBL
                      </span>
                    </div>
                  </div>

                  {/* Percentage Change Badge */}
                  <span className="flex items-center gap-[0.2cqw] rounded-full px-[0.5cqw] py-[0.1cqw] font-bold bg-emerald-500/10 text-emerald-400 border border-emerald-500/20" style={{ fontSize: "0.65cqw" }}>
                    ▲ {crudePercent.toFixed(2)}%
                  </span>
                </div>

                {/* Price & Metrics Row */}
                <div className="relative z-10 grid grid-cols-2 gap-[0.5cqw] items-center mt-[0.2cqw]">
                  <div className="flex flex-col justify-center">
                    <div className="flex items-baseline">
                      <span className="font-black text-white leading-none font-mono" style={{ fontSize: "1.8cqw" }}>
                        {crudePrice.toFixed(2)}
                      </span>
                      <span className="text-slate-500 font-bold ml-[0.3cqw]" style={{ fontSize: "0.75cqw" }}>
                        USD
                      </span>
                    </div>
                    <span className="text-emerald-400 font-bold mt-[0.1cqw]" style={{ fontSize: "0.75cqw" }}>
                      {crudeChange >= 0 ? "+" : ""}{crudeChange.toFixed(2)} ({crudePercent >= 0 ? "+" : ""}{crudePercent.toFixed(2)}%)
                    </span>
                  </div>

                  {/* High, Low, Prev Close */}
                  <div className="flex flex-col gap-[0.15cqw] pl-[1.0cqw] border-l border-white/5">
                    <div className="flex justify-between items-center text-[0.6cqw]">
                      <span className="text-slate-500 font-bold uppercase">High</span>
                      <span className="text-white font-extrabold font-mono">{crudeHigh.toFixed(2)}</span>
                    </div>
                    <div className="flex justify-between items-center text-[0.6cqw]">
                      <span className="text-slate-500 font-bold uppercase">Low</span>
                      <span className="text-white font-extrabold font-mono">{crudeLow.toFixed(2)}</span>
                    </div>
                    <div className="flex justify-between items-center text-[0.6cqw]">
                      <span className="text-slate-500 font-bold uppercase">Prev. Close</span>
                      <span className="text-white font-extrabold font-mono">{crudeOpen.toFixed(2)}</span>
                    </div>
                  </div>
                </div>

                {/* Timeframe Selector */}
                <div className="flex justify-between text-slate-500 font-extrabold mt-[0.2cqw] border-b border-white/5 pb-[0.2cqw]" style={{ fontSize: "0.68cqw" }}>
                  <span className="text-blue-400 bg-blue-500/15 px-[0.4cqw] py-[0.05cqw] rounded-[0.25cqw] border border-blue-500/25">1D</span>
                  <span className="hover:text-neutral-300 transition-colors cursor-pointer px-[0.4cqw]">1W</span>
                  <span className="hover:text-neutral-300 transition-colors cursor-pointer px-[0.4cqw]">1M</span>
                  <span className="hover:text-neutral-300 transition-colors cursor-pointer px-[0.4cqw]">3M</span>
                  <span className="hover:text-neutral-300 transition-colors cursor-pointer px-[0.4cqw]">1Y</span>
                  <span className="hover:text-neutral-300 transition-colors cursor-pointer px-[0.4cqw]">5Y</span>
                </div>

                {/* Chart Container */}
                <div className="w-full h-[9.6cqw] relative bg-[#07080b]/60 rounded-[0.5cqw] border border-slate-900 overflow-hidden mt-[0.3cqw] select-none flex items-center justify-center">
                  <div className="absolute inset-0 w-full h-full">
                    <AgCharts options={crudeChartOptions} />
                  </div>
                </div>

                {/* Bottom Stats Grid */}
                <div className="grid grid-cols-4 gap-[0.2cqw] border-t border-white/5 pt-[0.3cqw] text-center mt-[0.2cqw]">
                  <div className="flex flex-col">
                    <span className="text-slate-500 font-bold uppercase" style={{ fontSize: "0.58cqw" }}>Open</span>
                    <span className="text-white font-extrabold font-mono" style={{ fontSize: "0.7cqw" }}>{crudeOpen.toFixed(2)}</span>
                  </div>
                  <div className="flex flex-col">
                    <span className="text-slate-500 font-bold uppercase" style={{ fontSize: "0.58cqw" }}>Volume</span>
                    <span className="text-white font-extrabold font-mono" style={{ fontSize: "0.7cqw" }}>{crudeVolume.toFixed(2)}K</span>
                  </div>
                  <div className="flex flex-col">
                    <span className="text-slate-500 font-bold uppercase" style={{ fontSize: "0.58cqw" }}>52W High</span>
                    <span className="text-white font-extrabold font-mono" style={{ fontSize: "0.7cqw" }}>93.68</span>
                  </div>
                  <div className="flex flex-col">
                    <span className="text-slate-500 font-bold uppercase" style={{ fontSize: "0.58cqw" }}>52W Low</span>
                    <span className="text-white font-extrabold font-mono" style={{ fontSize: "0.7cqw" }}>63.64</span>
                  </div>
                </div>

                {/* Footer Link */}
                <div className="flex items-center justify-between text-slate-500 font-bold mt-[0.2cqw] hover:text-white transition-colors cursor-pointer" style={{ fontSize: "0.68cqw" }}>
                  <span>View Details</span>
                  <span>&gt;</span>
                </div>
              </div>

              {/* Card 2: Silver */}
              <div
                className="rounded-[1.0cqw] flex flex-col justify-between group glow-card-blue relative overflow-hidden card-curve-center"
                style={{
                  padding: "0.65cqw",
                  height: "27.0cqw",
                  background: "linear-gradient(135deg, rgba(13, 16, 23, 0.94) 0%, rgba(8, 10, 15, 0.96) 100%)",
                  border: "1px solid rgba(255, 255, 255, 0.08)",
                  boxShadow: "0 10px 40px -10px rgba(0, 0, 0, 0.5), inset 0 1px 1px 0 rgba(255, 255, 255, 0.05)",
                }}
              >
                {/* Background ambient radial glow */}
                <div className="absolute top-0 right-0 w-[10cqw] h-[10cqw] bg-slate-400/10 rounded-full blur-[5cqw] pointer-events-none group-hover:bg-slate-400/20 transition-all duration-500" />

                {/* Header Section */}
                <div className="relative z-10 flex items-center justify-between">
                  <div className="flex items-center gap-[0.5cqw]">
                    {/* Circle Icon Badge */}
                    <div
                      className="h-[2.4cqw] w-[2.4cqw] rounded-full flex items-center justify-center border"
                      style={{
                        background: "radial-gradient(circle, #f8fafc 0%, #cbd5e1 100%)",
                        borderColor: "rgba(255, 255, 255, 0.15)",
                      }}
                    >
                      {/* Silver bars SVG */}
                      <svg className="h-[1.2cqw] w-[1.2cqw] text-neutral-900" viewBox="0 0 24 24" fill="currentColor">
                        <path d="M3 16.5L7.5 12h9L21 16.5H3z" opacity="0.95" />
                        <path d="M6 10L9.5 6.5h5L18 10H6z" opacity="0.8" />
                      </svg>
                    </div>
                    <div className="flex flex-col">
                      <h3 className="font-extrabold text-white leading-tight group-hover:text-blue-400 transition-colors" style={{ fontSize: "0.95cqw" }}>
                        SILVER
                      </h3>
                      <span className="text-slate-500 font-extrabold" style={{ fontSize: "0.65cqw" }}>
                        XAG • USD / OZ
                      </span>
                    </div>
                  </div>

                  {/* Percentage Change Badge */}
                  <span className="flex items-center gap-[0.2cqw] rounded-full px-[0.5cqw] py-[0.1cqw] font-bold bg-emerald-500/10 text-emerald-400 border border-emerald-500/20" style={{ fontSize: "0.65cqw" }}>
                    ▲ {silverPercent.toFixed(2)}%
                  </span>
                </div>

                {/* Price & Metrics Row */}
                <div className="relative z-10 grid grid-cols-2 gap-[0.5cqw] items-center mt-[0.2cqw]">
                  <div className="flex flex-col justify-center">
                    <div className="flex items-baseline">
                      <span className="font-black text-white leading-none font-mono" style={{ fontSize: "1.8cqw" }}>
                        {silverPrice.toFixed(2)}
                      </span>
                      <span className="text-slate-500 font-bold ml-[0.3cqw]" style={{ fontSize: "0.75cqw" }}>
                        USD
                      </span>
                    </div>
                    <span className="text-emerald-400 font-bold mt-[0.1cqw]" style={{ fontSize: "0.75cqw" }}>
                      {silverChange >= 0 ? "+" : ""}{silverChange.toFixed(2)} ({silverPercent >= 0 ? "+" : ""}{silverPercent.toFixed(2)}%)
                    </span>
                  </div>

                  {/* High, Low, Prev Close */}
                  <div className="flex flex-col gap-[0.15cqw] pl-[1.0cqw] border-l border-white/5">
                    <div className="flex justify-between items-center text-[0.6cqw]">
                      <span className="text-slate-500 font-bold uppercase">High</span>
                      <span className="text-white font-extrabold font-mono">{silverHigh.toFixed(2)}</span>
                    </div>
                    <div className="flex justify-between items-center text-[0.6cqw]">
                      <span className="text-slate-500 font-bold uppercase">Low</span>
                      <span className="text-white font-extrabold font-mono">{silverLow.toFixed(2)}</span>
                    </div>
                    <div className="flex justify-between items-center text-[0.6cqw]">
                      <span className="text-slate-500 font-bold uppercase">Prev. Close</span>
                      <span className="text-white font-extrabold font-mono">{silverOpen.toFixed(2)}</span>
                    </div>
                  </div>
                </div>

                {/* Timeframe Selector */}
                <div className="flex justify-between text-slate-500 font-extrabold mt-[0.2cqw] border-b border-white/5 pb-[0.2cqw]" style={{ fontSize: "0.68cqw" }}>
                  <span className="text-blue-400 bg-blue-500/15 px-[0.4cqw] py-[0.05cqw] rounded-[0.25cqw] border border-blue-500/25">1D</span>
                  <span className="hover:text-neutral-300 transition-colors cursor-pointer px-[0.4cqw]">1W</span>
                  <span className="hover:text-neutral-300 transition-colors cursor-pointer px-[0.4cqw]">1M</span>
                  <span className="hover:text-neutral-300 transition-colors cursor-pointer px-[0.4cqw]">3M</span>
                  <span className="hover:text-neutral-300 transition-colors cursor-pointer px-[0.4cqw]">1Y</span>
                  <span className="hover:text-neutral-300 transition-colors cursor-pointer px-[0.4cqw]">5Y</span>
                </div>

                {/* Chart Container */}
                <div className="w-full h-[9.6cqw] relative bg-[#07080b]/60 rounded-[0.5cqw] border border-slate-900 overflow-hidden mt-[0.3cqw] select-none flex items-center justify-center">
                  <div className="absolute inset-0 w-full h-full">
                    <AgCharts options={silverChartOptions} />
                  </div>
                </div>

                {/* Bottom Stats Grid */}
                <div className="grid grid-cols-4 gap-[0.2cqw] border-t border-white/5 pt-[0.3cqw] text-center mt-[0.2cqw]">
                  <div className="flex flex-col">
                    <span className="text-slate-500 font-bold uppercase" style={{ fontSize: "0.58cqw" }}>Open</span>
                    <span className="text-white font-extrabold font-mono" style={{ fontSize: "0.7cqw" }}>{silverOpen.toFixed(2)}</span>
                  </div>
                  <div className="flex flex-col">
                    <span className="text-slate-500 font-bold uppercase" style={{ fontSize: "0.58cqw" }}>Volume</span>
                    <span className="text-white font-extrabold font-mono" style={{ fontSize: "0.7cqw" }}>{silverVolume.toFixed(2)}K</span>
                  </div>
                  <div className="flex flex-col">
                    <span className="text-slate-500 font-bold uppercase" style={{ fontSize: "0.58cqw" }}>52W High</span>
                    <span className="text-white font-extrabold font-mono" style={{ fontSize: "0.7cqw" }}>32.49</span>
                  </div>
                  <div className="flex flex-col">
                    <span className="text-slate-500 font-bold uppercase" style={{ fontSize: "0.58cqw" }}>52W Low</span>
                    <span className="text-white font-extrabold font-mono" style={{ fontSize: "0.7cqw" }}>22.01</span>
                  </div>
                </div>

                {/* Footer Link */}
                <div className="flex items-center justify-between text-slate-500 font-bold mt-[0.2cqw] hover:text-white transition-colors cursor-pointer" style={{ fontSize: "0.68cqw" }}>
                  <span>View Details</span>
                  <span>&gt;</span>
                </div>
              </div>

              {/* Card 3: Gold */}
              <div
                className="rounded-[1.0cqw] flex flex-col justify-between group glow-card-amber relative overflow-hidden card-curve-right"
                style={{
                  padding: "0.65cqw",
                  height: "27.0cqw",
                  background: "linear-gradient(135deg, rgba(13, 16, 23, 0.94) 0%, rgba(8, 10, 15, 0.96) 100%)",
                  border: "1px solid rgba(255, 255, 255, 0.08)",
                  boxShadow: "0 10px 40px -10px rgba(0, 0, 0, 0.5), inset 0 1px 1px 0 rgba(255, 255, 255, 0.05)",
                }}
              >
                {/* Background ambient radial glow */}
                <div className="absolute top-0 right-0 w-[10cqw] h-[10cqw] bg-amber-500/10 rounded-full blur-[5cqw] pointer-events-none group-hover:bg-amber-500/25 transition-all duration-500" />

                {/* Header Section */}
                <div className="relative z-10 flex items-center justify-between">
                  <div className="flex items-center gap-[0.5cqw]">
                    {/* Circle Icon Badge */}
                    <div
                      className="h-[2.4cqw] w-[2.4cqw] rounded-full flex items-center justify-center border"
                      style={{
                        background: "radial-gradient(circle, #fef08a 0%, #ca8a04 100%)",
                        borderColor: "rgba(255, 255, 255, 0.15)",
                      }}
                    >
                      {/* Gold bars SVG */}
                      <svg className="h-[1.2cqw] w-[1.2cqw] text-amber-950" viewBox="0 0 24 24" fill="currentColor">
                        <path d="M3 16.5L7.5 12h9L21 16.5H3z" opacity="0.95" />
                        <path d="M6 10L9.5 6.5h5L18 10H6z" opacity="0.8" />
                      </svg>
                    </div>
                    <div className="flex flex-col">
                      <h3 className="font-extrabold text-white leading-tight group-hover:text-amber-400 transition-colors" style={{ fontSize: "0.95cqw" }}>
                        GOLD
                      </h3>
                      <span className="text-slate-500 font-extrabold" style={{ fontSize: "0.65cqw" }}>
                        XAU • USD / OZ
                      </span>
                    </div>
                  </div>

                  {/* Percentage Change Badge */}
                  <span className="flex items-center gap-[0.2cqw] rounded-full px-[0.5cqw] py-[0.1cqw] font-bold bg-emerald-500/10 text-emerald-400 border border-emerald-500/20" style={{ fontSize: "0.65cqw" }}>
                    ▲ {goldPercent.toFixed(2)}%
                  </span>
                </div>

                {/* Price & Metrics Row */}
                <div className="relative z-10 grid grid-cols-2 gap-[0.5cqw] items-center mt-[0.2cqw]">
                  <div className="flex flex-col justify-center">
                    <div className="flex items-baseline">
                      <span className="font-black text-white leading-none font-mono" style={{ fontSize: "1.8cqw" }}>
                        {goldPrice.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                      </span>
                      <span className="text-slate-500 font-bold ml-[0.3cqw]" style={{ fontSize: "0.75cqw" }}>
                        USD
                      </span>
                    </div>
                    <span className="text-emerald-400 font-bold mt-[0.1cqw]" style={{ fontSize: "0.75cqw" }}>
                      {goldChange >= 0 ? "+" : ""}{goldChange.toFixed(2)} ({goldPercent >= 0 ? "+" : ""}{goldPercent.toFixed(2)}%)
                    </span>
                  </div>

                  {/* High, Low, Prev Close */}
                  <div className="flex flex-col gap-[0.15cqw] pl-[1.0cqw] border-l border-white/5">
                    <div className="flex justify-between items-center text-[0.6cqw]">
                      <span className="text-slate-500 font-bold uppercase">High</span>
                      <span className="text-white font-extrabold font-mono">{goldHigh.toLocaleString(undefined, { minimumFractionDigits: 2 })}</span>
                    </div>
                    <div className="flex justify-between items-center text-[0.6cqw]">
                      <span className="text-slate-500 font-bold uppercase">Low</span>
                      <span className="text-white font-extrabold font-mono">{goldLow.toLocaleString(undefined, { minimumFractionDigits: 2 })}</span>
                    </div>
                    <div className="flex justify-between items-center text-[0.6cqw]">
                      <span className="text-slate-500 font-bold uppercase">Prev. Close</span>
                      <span className="text-white font-extrabold font-mono">{goldOpen.toLocaleString(undefined, { minimumFractionDigits: 2 })}</span>
                    </div>
                  </div>
                </div>

                {/* Timeframe Selector */}
                <div className="flex justify-between text-slate-500 font-extrabold mt-[0.2cqw] border-b border-white/5 pb-[0.2cqw]" style={{ fontSize: "0.68cqw" }}>
                  <span className="text-blue-400 bg-blue-500/15 px-[0.4cqw] py-[0.05cqw] rounded-[0.25cqw] border border-blue-500/25">1D</span>
                  <span className="hover:text-neutral-300 transition-colors cursor-pointer px-[0.4cqw]">1W</span>
                  <span className="hover:text-neutral-300 transition-colors cursor-pointer px-[0.4cqw]">1M</span>
                  <span className="hover:text-neutral-300 transition-colors cursor-pointer px-[0.4cqw]">3M</span>
                  <span className="hover:text-neutral-300 transition-colors cursor-pointer px-[0.4cqw]">1Y</span>
                  <span className="hover:text-neutral-300 transition-colors cursor-pointer px-[0.4cqw]">5Y</span>
                </div>

                {/* Chart Container */}
                <div className="w-full h-[9.6cqw] relative bg-[#07080b]/60 rounded-[0.5cqw] border border-slate-900 overflow-hidden mt-[0.3cqw] select-none flex items-center justify-center">
                  <div className="absolute inset-0 w-full h-full">
                    <AgCharts options={goldChartOptions} />
                  </div>
                </div>

                {/* Bottom Stats Grid */}
                <div className="grid grid-cols-4 gap-[0.2cqw] border-t border-white/5 pt-[0.3cqw] text-center mt-[0.2cqw]">
                  <div className="flex flex-col">
                    <span className="text-slate-500 font-bold uppercase" style={{ fontSize: "0.58cqw" }}>Open</span>
                    <span className="text-white font-extrabold font-mono" style={{ fontSize: "0.7cqw" }}>{goldOpen.toLocaleString(undefined, { minimumFractionDigits: 0 })}</span>
                  </div>
                  <div className="flex flex-col">
                    <span className="text-slate-500 font-bold uppercase" style={{ fontSize: "0.58cqw" }}>Volume</span>
                    <span className="text-white font-extrabold font-mono" style={{ fontSize: "0.7cqw" }}>{goldVolume.toFixed(2)}K</span>
                  </div>
                  <div className="flex flex-col">
                    <span className="text-slate-500 font-bold uppercase" style={{ fontSize: "0.58cqw" }}>52W High</span>
                    <span className="text-white font-extrabold font-mono" style={{ fontSize: "0.7cqw" }}>2,450</span>
                  </div>
                  <div className="flex flex-col">
                    <span className="text-slate-500 font-bold uppercase" style={{ fontSize: "0.58cqw" }}>52W Low</span>
                    <span className="text-white font-extrabold font-mono" style={{ fontSize: "0.7cqw" }}>1,984</span>
                  </div>
                </div>

                {/* Footer Link */}
                <div className="flex items-center justify-between text-slate-500 font-bold mt-[0.2cqw] hover:text-white transition-colors cursor-pointer" style={{ fontSize: "0.68cqw" }}>
                  <span>View Details</span>
                  <span>&gt;</span>
                </div>
              </div>
            </div>

          </div>
        </div>
      </div>
    </section>
  );
}
