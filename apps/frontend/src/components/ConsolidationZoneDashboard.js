"use client";

import React, { useState, useEffect, useRef, useMemo } from "react";

// Fallback stock metadata
const STOCK_METADATA = {
  TCS: { symbol: "NSE:TCS", exchange: "NSE" },
  INFY: { symbol: "NSE:INFY", exchange: "NSE" },
  HCLTECH: { symbol: "NSE:HCLTECH", exchange: "NSE" }
};

// Seeded LCG random number generator to ensure chart data remains stable and deterministic
function createDeterministicRandom(seedString) {
  let seed = 0;
  for (let i = 0; i < seedString.length; i++) {
    seed = (seed << 5) - seed + seedString.charCodeAt(i);
    seed |= 0;
  }
  return function () {
    seed = (seed * 1664525 + 1013904223) | 0;
    return (seed >>> 0) / 0xffffffff;
  };
}

// Generate realistic candlestick data with pre-structured consolidation and breakout phases
function generateDeterministicChartData(symbol, timeframe, count = 150, candleStyle = "TradingView Clean") {
  const random = createDeterministicRandom(symbol + timeframe);
  
  let price = 100;
  if (symbol.includes("TCS")) price = 4150;
  else if (symbol.includes("INFY")) price = 1475;
  else if (symbol.includes("HCLTECH")) price = 1540;

  const now = Date.now();
  let timeInterval = 24 * 60 * 60; // 1D in seconds
  if (timeframe === "1m") timeInterval = 60;
  else if (timeframe === "5m") timeInterval = 5 * 60;
  else if (timeframe === "15m") timeInterval = 15 * 60;
  else if (timeframe === "1H") timeInterval = 60 * 60;
  else if (timeframe === "4H") timeInterval = 4 * 60 * 60;

  const data = [];
  let currentPrice = price;

  // Define structured periods of consolidation and breakout to guarantee a perfect presentation:
  // CZ1: 20-40, CZ2: 60-80, CZ3: 105-125
  const isInsideZone = (idx) => {
    if (idx >= 20 && idx <= 40) return { zone: 1, center: price * 0.985, width: price * 0.005 }; // 0.5% half-width
    if (idx >= 60 && idx <= 80) return { zone: 2, center: price * 1.025, width: price * 0.005 };
    if (idx >= 105 && idx <= 125) return { zone: 3, center: price * 1.075, width: price * 0.004 };
    return null;
  };

  const isBreakoutCandle = (idx) => {
    if (idx === 41) return { zone: 1, jump: price * 0.015 }; // Bullish breakout!
    if (idx === 81) return { zone: 2, jump: price * 0.018 };
    if (idx === 126) return { zone: 3, jump: price * 0.020 };
    return null;
  };

  for (let i = 0; i < count; i++) {
    const time = Math.floor(now / 1000) - (count - i) * timeInterval;
    
    let open, close;
    const zoneInfo = isInsideZone(i);
    const breakoutInfo = isBreakoutCandle(i);

    if (zoneInfo) {
      // Sideways movement: keep price inside [center - width, center + width]
      const floor = zoneInfo.center - zoneInfo.width;
      const ceil = zoneInfo.center + zoneInfo.width;
      
      open = currentPrice;
      // Walk sideways
      let change = (random() - 0.5) * (price * 0.0025);
      let targetClose = open + change;
      
      // Force bounce if getting close to boundaries
      if (targetClose > ceil) targetClose = open - Math.abs(change);
      if (targetClose < floor) targetClose = open + Math.abs(change);
      
      // Clamp smooth bounds
      close = Math.max(floor + price * 0.0005, Math.min(ceil - price * 0.0005, targetClose));
      currentPrice = close;
    } else if (breakoutInfo) {
      // Bullish Breakout candle! Opens near previous close, closes significantly higher
      open = currentPrice;
      close = open + breakoutInfo.jump;
      currentPrice = close;
    } else {
      // Trend stages: drift upwards with random noise
      open = currentPrice;
      const drift = price * 0.0008; // upward bias
      const change = (random() - 0.43) * (price * 0.0035) + drift;
      close = open + change;
      currentPrice = close;
    }

    // Generate compact wicks (TradingView clean) or default long wicks
    const bodySize = Math.abs(open - close);
    let wickHighOffset, wickLowOffset;

    if (candleStyle === "TradingView Clean") {
      // Compact wicks: 10-20% of body size + tiny noise floor
      wickHighOffset = random() * (bodySize * 0.18 + price * 0.0002);
      wickLowOffset = random() * (bodySize * 0.18 + price * 0.0002);
    } else {
      // Classic long wicks: up to 100% of body size + large noise floor
      wickHighOffset = random() * (bodySize * 0.9 + price * 0.0016);
      wickLowOffset = random() * (bodySize * 0.9 + price * 0.0016);
    }
    
    const high = Math.max(open, close) + wickHighOffset;
    const low = Math.min(open, close) - wickLowOffset;

    data.push({
      time: time,
      open: parseFloat(open.toFixed(2)),
      high: parseFloat(high.toFixed(2)),
      low: parseFloat(low.toFixed(2)),
      close: parseFloat(close.toFixed(2))
    });
  }

  return data;
}

// Algorithmic Consolidation Zone & Breakout scanner
function detectConsolidationZones(candles, sensitivity = "Normal", rrRatio = 2.5, entryModel = "Breakout Close") {
  if (candles.length < 30) return [];

  // Determine height threshold based on sensitivity
  let maxRangePct = 1.3;
  if (sensitivity === "Tight") maxRangePct = 0.95;
  else if (sensitivity === "Wide") maxRangePct = 1.9;

  const minLen = 10;
  const maxLen = 25;

  const candidates = [];
  
  // Slide window to find sideways ranges
  for (let i = 0; i <= candles.length - minLen; i++) {
    for (let len = minLen; len <= maxLen; len++) {
      const j = i + len - 1;
      if (j >= candles.length) break;

      const sub = candles.slice(i, j + 1);
      const high = Math.max(...sub.map((c) => c.high));
      const low = Math.min(...sub.map((c) => c.low));
      const rangePct = ((high - low) / low) * 100;

      if (rangePct <= maxRangePct) {
        // Validate oscillation (price bounces near top and bottom boundaries)
        const mid = (high + low) / 2;
        const halfHeight = (high - low) / 2;
        let bounces = 0;
        let lastState = null;

        sub.forEach((c) => {
          if (c.high >= high - halfHeight * 0.35) {
            if (lastState !== "up") {
              bounces++;
              lastState = "up";
            }
          } else if (c.low <= low + halfHeight * 0.35) {
            if (lastState !== "down") {
              bounces++;
              lastState = "down";
            }
          }
        });

        // Zone requires at least 2 bounces to confirm consolidation
        if (bounces >= 2) {
          const score = len / rangePct; // longer length and tighter range = higher score
          candidates.push({
            startIndex: i,
            endIndex: j,
            high: parseFloat(high.toFixed(2)),
            low: parseFloat(low.toFixed(2)),
            rangePct: rangePct,
            score: score,
            bounces: bounces
          });
        }
      }
    }
  }

  // Sort candidates by quality score descending
  candidates.sort((a, b) => b.score - a.score);

  // Greedy filter to select non-overlapping zones
  const selectedZones = [];
  for (const cand of candidates) {
    const overlaps = selectedZones.some(
      (z) => cand.startIndex <= z.endIndex && z.startIndex <= cand.endIndex
    );
    if (!overlaps) {
      selectedZones.push(cand);
      if (selectedZones.length >= 5) break; // Limit to a clean list of 4-5 zones
    }
  }

  // Sort chronologically
  selectedZones.sort((a, b) => a.startIndex - b.startIndex);

  // Map to detailed zone info and calculate breakouts
  return selectedZones.map((z, idx) => {
    const startTime = candles[z.startIndex].time;
    const endTime = candles[z.endIndex].time;
    const lengthPct = z.rangePct.toFixed(2) + "%";

    // Scan for a bullish breakout within 15 candles after the zone ends
    let breakoutIdx = -1;
    for (let k = z.endIndex + 1; k < Math.min(z.endIndex + 16, candles.length); k++) {
      if (candles[k].close > z.high) {
        breakoutIdx = k;
        break;
      }
    }

    let longPosition = null;
    if (breakoutIdx !== -1) {
      const entryPrice = entryModel === "Breakout Close" ? candles[breakoutIdx].close : z.high;
      // Stop Loss slightly below the CZ lower boundary
      const stopLoss = parseFloat((z.low - (z.high - z.low) * 0.15).toFixed(2));
      const risk = entryPrice - stopLoss;
      const takeProfit = parseFloat((entryPrice + risk * rrRatio).toFixed(2));
      
      // Setup the position tool timeframe bounds (extend 20 candles into the future)
      const positionEndIdx = Math.min(breakoutIdx + 20, candles.length - 1);
      const positionEndTime = candles[positionEndIdx].time;

      // Scan dynamic trade outcome
      let status = "Active";
      let hitIdx = -1;
      for (let k = breakoutIdx + 1; k < candles.length; k++) {
        if (candles[k].high >= takeProfit) {
          status = "Target Hit";
          hitIdx = k;
          break;
        }
        if (candles[k].low <= stopLoss) {
          status = "Stop Loss Hit";
          hitIdx = k;
          break;
        }
      }

      longPosition = {
        breakoutIdx,
        breakoutTime: candles[breakoutIdx].time,
        entryPrice,
        stopLoss,
        takeProfit,
        riskRewardRatio: rrRatio,
        positionEndIdx,
        positionEndTime,
        status,
        hitIdx
      };
    }

    return {
      id: `cz_${idx + 1}`,
      name: `CZ${idx + 1}`,
      startIndex: z.startIndex,
      endIndex: z.endIndex,
      startTime,
      endTime,
      high: z.high,
      low: z.low,
      length: lengthPct,
      range: `${z.low.toFixed(2)} - ${z.high.toFixed(2)}`,
      longPosition
    };
  });
}

export function ConsolidationZoneDashboard({ defaultStock = "TCS" } = {}) {
  const [activeStock, setActiveStock] = useState(defaultStock);
  const [timeframe, setTimeframe] = useState("5m");
  const [hoveredCzId, setHoveredCzId] = useState(null);
  const [selectedCzId, setSelectedCzId] = useState(null);
  const [isLoaded, setIsLoaded] = useState(false);

  // Settings states
  const [sensitivity, setSensitivity] = useState("Normal");
  const [rrRatio, setRrRatio] = useState(2.5);
  const [entryModel, setEntryModel] = useState("Breakout Close");
  const [candleStyle, setCandleStyle] = useState("TradingView Clean");

  const containerId = "tradingview_cz_chart_container";
  const chartContainerRef = useRef(null);
  const canvasRef = useRef(null);
  const chartRef = useRef(null);
  const seriesRef = useRef(null);

  const meta = STOCK_METADATA[activeStock];

  // 1. Generate realistic candles
  const candles = useMemo(() => {
    return generateDeterministicChartData(activeStock, timeframe, 150, candleStyle);
  }, [activeStock, timeframe, candleStyle]);

  // 2. Extract price metrics
  const lastCandle = useMemo(() => candles[candles.length - 1], [candles]);
  const firstCandle = useMemo(() => candles[0], [candles]);
  const ltp = lastCandle.close;
  const changePct = useMemo(() => {
    return ((lastCandle.close - firstCandle.close) / firstCandle.close) * 100;
  }, [lastCandle, firstCandle]);

  // 3. Detect zones and breakout setups dynamically
  const czList = useMemo(() => {
    return detectConsolidationZones(candles, sensitivity, rrRatio, entryModel);
  }, [candles, sensitivity, rrRatio, entryModel]);

  // Sync state reference to prevent event closure lag
  const stateRef = useRef({ czList, hoveredCzId, selectedCzId, candles });
  useEffect(() => {
    stateRef.current = { czList, hoveredCzId, selectedCzId, candles };
  }, [czList, hoveredCzId, selectedCzId, candles]);

  // Focus and center chart directly on a zone and its setup
  const focusOnZone = (cz) => {
    const chart = chartRef.current;
    if (!chart) return;

    let interval = 24 * 60 * 60;
    if (timeframe === "1m") interval = 60;
    else if (timeframe === "5m") interval = 5 * 60;
    else if (timeframe === "15m") interval = 15 * 60;
    else if (timeframe === "1H") interval = 60 * 60;
    else if (timeframe === "4H") interval = 4 * 60 * 60;

    const bufferLeft = 12 * interval;
    const bufferRight = 25 * interval;

    const targetEnd = cz.longPosition ? cz.longPosition.positionEndTime : cz.endTime;

    chart.timeScale().setVisibleRange({
      from: cz.startTime - bufferLeft,
      to: targetEnd + bufferRight
    });
  };

  // Helper to draw rounded rectangle on canvas (with safety fallback)
  const drawRoundRect = (ctx, x, y, w, h, r) => {
    if (ctx.roundRect) {
      ctx.roundRect(x, y, w, h, r);
    } else {
      ctx.rect(x, y, w, h);
    }
  };

  // 4. Custom canvas overlay rendering (anchored perfectly to logical indices)
  const drawOverlays = () => {
    const chart = chartRef.current;
    const series = seriesRef.current;
    const canvas = canvasRef.current;
    if (!chart || !series || !canvas) return;

    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const container = chartContainerRef.current;
    const canvases = container.getElementsByTagName("canvas");
    const mainCanvas = canvases[0];
    if (!mainCanvas) return;

    // Direct geometric lock: auto-align the overlay canvas size and left/top bounds to the main grid area
    const dpr = window.devicePixelRatio || 1;
    const w = mainCanvas.clientWidth;
    const h = mainCanvas.clientHeight;
    const left = mainCanvas.style.left;
    const top = mainCanvas.style.top;

    if (
      canvas.width !== w * dpr ||
      canvas.height !== h * dpr ||
      canvas.style.width !== `${w}px` ||
      canvas.style.height !== `${h}px` ||
      canvas.style.left !== left ||
      canvas.style.top !== top
    ) {
      canvas.width = w * dpr;
      canvas.height = h * dpr;
      canvas.style.width = `${w}px`;
      canvas.style.height = `${h}px`;
      canvas.style.left = left;
      canvas.style.top = top;
    }

    ctx.clearRect(0, 0, canvas.width, canvas.height);

    const { czList, hoveredCzId, selectedCzId, candles } = stateRef.current;
    const visibleRange = chart.timeScale().getVisibleRange();
    if (!visibleRange || !czList || czList.length === 0) return;

    ctx.save();
    ctx.scale(dpr, dpr);

    const clientWidth = canvas.clientWidth;
    const clientHeight = canvas.clientHeight;

    // Calculate dynamic candle spacing to adjust boundaries
    let spacing = 6;
    if (candles.length > 1) {
      const x0 = chart.timeScale().logicalToCoordinate(0);
      const x1 = chart.timeScale().logicalToCoordinate(1);
      if (x0 !== null && x1 !== null) {
        spacing = Math.abs(x1 - x0);
      }
    }

    czList.forEach((cz) => {
      // Anchoring coordinates strictly to logical index mappings (anti-shifting fix)
      const xStartCenter = chart.timeScale().logicalToCoordinate(cz.startIndex);
      const xEndCenter = chart.timeScale().logicalToCoordinate(cz.endIndex);
      if (xStartCenter === null || xEndCenter === null) return;

      // Expand bounds to wrap around full candle blocks
      const xStart = xStartCenter - spacing / 2;
      const xEnd = xEndCenter + spacing / 2;
      
      const yTop = series.priceToCoordinate(cz.high);
      const yBottom = series.priceToCoordinate(cz.low);

      if (yTop === null || yBottom === null) return;

      const width = xEnd - xStart;
      const height = yBottom - yTop;

      const isHighlighted = hoveredCzId === cz.id || selectedCzId === cz.id;

      // Draw CZ box fill (TradingView blue dashed box)
      ctx.fillStyle = isHighlighted ? "rgba(38, 132, 255, 0.15)" : "rgba(38, 132, 255, 0.05)";
      ctx.fillRect(xStart, yTop, width, height);

      // Draw dashed border
      ctx.strokeStyle = isHighlighted ? "#1a73e8" : "#4285f4";
      ctx.lineWidth = isHighlighted ? 2.0 : 1.5;
      ctx.setLineDash([4, 4]);
      ctx.strokeRect(xStart, yTop, width, height);
      ctx.setLineDash([]); // Reset line dash

      // Draw label
      ctx.fillStyle = "#174ea6";
      ctx.font = "bold 9.5px sans-serif";
      const labelText = cz.name;
      ctx.fillText(labelText, xStart + 6, yTop + 13);

      // Draw confirmed breakout and Long Position setup
      const lp = cz.longPosition;
      if (lp) {
        // Draw breakout arrow below candle
        const xBreakout = chart.timeScale().logicalToCoordinate(lp.breakoutIdx);
        const yBreakoutLow = series.priceToCoordinate(candles[lp.breakoutIdx].low);
        if (xBreakout !== null && yBreakoutLow !== null) {
          ctx.fillStyle = "#089981";
          ctx.beginPath();
          ctx.moveTo(xBreakout, yBreakoutLow + 6);
          ctx.lineTo(xBreakout - 5, yBreakoutLow + 13);
          ctx.lineTo(xBreakout - 2, yBreakoutLow + 13);
          ctx.lineTo(xBreakout - 2, yBreakoutLow + 20);
          ctx.lineTo(xBreakout + 2, yBreakoutLow + 20);
          ctx.lineTo(xBreakout + 2, yBreakoutLow + 13);
          ctx.lineTo(xBreakout + 5, yBreakoutLow + 13);
          ctx.closePath();
          ctx.fill();

          ctx.font = "bold 8.5px sans-serif";
          ctx.textAlign = "center";
          ctx.fillText("B", xBreakout, yBreakoutLow + 28);
        }

        // Draw Long Position setup
        const xLpStart = chart.timeScale().logicalToCoordinate(lp.breakoutIdx);
        const xLpEnd = chart.timeScale().logicalToCoordinate(lp.positionEndIdx);
        const yEntry = series.priceToCoordinate(lp.entryPrice);
        const yTarget = series.priceToCoordinate(lp.takeProfit);
        const yStop = series.priceToCoordinate(lp.stopLoss);

        if (xLpStart !== null && xLpEnd !== null && yEntry !== null && yTarget !== null && yStop !== null) {
          const lpWidth = xLpEnd - xLpStart;
          const targetHeight = yEntry - yTarget; 
          const stopHeight = yStop - yEntry;    

          // 1. Draw Profit green area
          ctx.fillStyle = "rgba(8, 153, 129, 0.16)";
          ctx.fillRect(xLpStart, yTarget, lpWidth, targetHeight);
          
          // 2. Draw Stop red area
          ctx.fillStyle = "rgba(242, 54, 69, 0.16)";
          ctx.fillRect(xLpStart, yEntry, lpWidth, stopHeight);

          // 3. Draw outlines
          ctx.lineWidth = 1;
          ctx.strokeStyle = "rgba(8, 153, 129, 0.4)";
          ctx.strokeRect(xLpStart, yTarget, lpWidth, targetHeight);
          ctx.strokeStyle = "rgba(242, 54, 69, 0.4)";
          ctx.strokeRect(xLpStart, yEntry, lpWidth, stopHeight);

          // 4. Draw horizontal levels
          // Entry Level (dashed dark gray)
          ctx.beginPath();
          ctx.strokeStyle = "rgba(71, 85, 105, 0.75)";
          ctx.lineWidth = 1.25;
          ctx.setLineDash([3, 3]);
          ctx.moveTo(xLpStart, yEntry);
          ctx.lineTo(xLpEnd, yEntry);
          ctx.stroke();
          ctx.setLineDash([]);

          // Take Profit Level
          ctx.beginPath();
          ctx.strokeStyle = "rgba(8, 153, 129, 0.75)";
          ctx.lineWidth = 1.25;
          ctx.moveTo(xLpStart, yTarget);
          ctx.lineTo(xLpEnd, yTarget);
          ctx.stroke();

          // Stop Loss Level
          ctx.beginPath();
          ctx.strokeStyle = "rgba(242, 54, 69, 0.75)";
          ctx.lineWidth = 1.25;
          ctx.moveTo(xLpStart, yStop);
          ctx.lineTo(xLpEnd, yStop);
          ctx.stroke();

          // 5. Draw Price capsules on the right side of the levels
          ctx.font = "bold 9px sans-serif";
          ctx.textAlign = "left";

          const drawCapsuleLabel = (priceVal, yVal, bgColor, textColor, labelPrefix) => {
            const txt = labelPrefix + priceVal.toFixed(2);
            const wTxt = ctx.measureText(txt).width;
            const px = 4;
            const py = 2;
            const rW = wTxt + px * 2;
            const rH = 11 + py * 2;
            const rX = xLpEnd - rW - 3;
            const rY = yVal - rH / 2;

            ctx.fillStyle = bgColor;
            ctx.beginPath();
            drawRoundRect(ctx, rX, rY, rW, rH, 3);
            ctx.fill();

            ctx.fillStyle = textColor;
            ctx.fillText(txt, rX + px, rY + 9.5);
          };

          drawCapsuleLabel(lp.takeProfit, yTarget, "#089981", "#ffffff", "TP: ");
          drawCapsuleLabel(lp.entryPrice, yEntry, "#475569", "#ffffff", "EP: ");
          drawCapsuleLabel(lp.stopLoss, yStop, "#f23645", "#ffffff", "SL: ");

          // 6. Draw Dashboard metrics boxes inside the regions
          const midX = xLpStart + lpWidth / 2;
          
          // Target details box
          const midYTarget = yTarget + targetHeight / 2;
          ctx.save();
          ctx.font = "bold 9px sans-serif";
          ctx.textAlign = "center";
          
          const profitPct = ((lp.takeProfit - lp.entryPrice) / lp.entryPrice * 100).toFixed(2);
          const profitPts = (lp.takeProfit - lp.entryPrice).toFixed(2);
          const tText = `Target: +${profitPct}% (+${profitPts} pts)`;
          const rrText = `R:R Ratio: 1:${lp.riskRewardRatio.toFixed(1)}`;
          const boxW = Math.max(ctx.measureText(tText).width, ctx.measureText(rrText).width) + 12;
          const boxH = 26;

          ctx.fillStyle = "rgba(15, 23, 42, 0.78)";
          ctx.beginPath();
          drawRoundRect(ctx, midX - boxW / 2, midYTarget - boxH / 2, boxW, boxH, 4);
          ctx.fill();

          ctx.fillStyle = "#ffffff";
          ctx.fillText(tText, midX, midYTarget - 2);
          ctx.fillText(rrText, midX, midYTarget + 8);
          ctx.restore();

          // Stop loss details box
          const midYStop = yEntry + stopHeight / 2;
          ctx.save();
          ctx.font = "bold 9px sans-serif";
          ctx.textAlign = "center";

          const lossPct = ((lp.entryPrice - lp.stopLoss) / lp.entryPrice * 100).toFixed(2);
          const lossPts = (lp.entryPrice - lp.stopLoss).toFixed(2);
          const sText = `Stop: -${lossPct}% (-${lossPts} pts)`;
          const riskText = `Risk: ${lossPts} pts`;
          const boxWRed = Math.max(ctx.measureText(sText).width, ctx.measureText(riskText).width) + 12;
          const boxHRed = 26;

          ctx.fillStyle = "rgba(15, 23, 42, 0.78)";
          ctx.beginPath();
          drawRoundRect(ctx, midX - boxWRed / 2, midYStop - boxHRed / 2, boxWRed, boxHRed, 4);
          ctx.fill();

          ctx.fillStyle = "#ffffff";
          ctx.fillText(sText, midX, midYStop - 2);
          ctx.fillText(riskText, midX, midYStop + 8);
          ctx.restore();
        }
      }
    });

    ctx.restore();
  };

  // 5. Load Lightweight Charts script CDN
  useEffect(() => {
    if (typeof window !== "undefined") {
      if (window.LightweightCharts) {
        setIsLoaded(true);
        return;
      }
      const scriptId = "lightweight-charts-script";
      let script = document.getElementById(scriptId);
      if (!script) {
        script = document.createElement("script");
        script.id = scriptId;
        script.src = "https://unpkg.com/lightweight-charts@4.1.1/dist/lightweight-charts.standalone.production.js";
        script.type = "text/javascript";
        script.onload = () => setIsLoaded(true);
        document.head.appendChild(script);
      } else {
        script.addEventListener("load", () => setIsLoaded(true));
      }
    }
  }, []);

  // 6. Initialize Lightweight Chart instance
  useEffect(() => {
    if (!isLoaded || !chartContainerRef.current) return;

    const container = chartContainerRef.current;
    container.innerHTML = "";

    const chart = window.LightweightCharts.createChart(container, {
      width: container.clientWidth,
      height: 380,
      layout: {
        background: { type: "solid", color: "#ffffff" },
        textColor: "#64748b",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: "#f1f5f9" },
        horzLines: { color: "#f1f5f9" },
      },
      crosshair: {
        mode: window.LightweightCharts.CrosshairMode.Normal,
        vertLine: {
          color: "#cbd5e1",
          width: 1,
          style: 3,
        },
        horzLine: {
          color: "#cbd5e1",
          width: 1,
          style: 3,
        },
      },
      rightPriceScale: {
        borderColor: "#f1f5f9",
        scaleMargins: {
          top: 0.15,
          bottom: 0.15,
        },
      },
      timeScale: {
        borderColor: "#f1f5f9",
        timeVisible: true,
        secondsVisible: false,
      },
    });

    // Up/down colors match TradingView standard palettes
    const series = chart.addCandlestickSeries({
      upColor: "#089981",
      downColor: "#f23645",
      borderUpColor: "#089981",
      borderDownColor: "#f23645",
      wickUpColor: "#089981",
      wickDownColor: "#f23645",
    });

    series.setData(candles);
    chart.timeScale().fitContent();

    chartRef.current = chart;
    seriesRef.current = series;

    // Create the overlay canvas inside the chart's pane container
    const canvases = container.getElementsByTagName("canvas");
    const mainCanvas = canvases[0];
    if (!mainCanvas) return;

    const canvas = document.createElement("canvas");
    canvasRef.current = canvas;
    canvas.className = "absolute pointer-events-none z-30";
    mainCanvas.parentNode.appendChild(canvas);

    const syncCanvas = () => {
      const dpr = window.devicePixelRatio || 1;
      const w = mainCanvas.clientWidth;
      const h = mainCanvas.clientHeight;
      canvas.width = w * dpr;
      canvas.height = h * dpr;
      canvas.style.width = `${w}px`;
      canvas.style.height = `${h}px`;
      canvas.style.left = mainCanvas.style.left;
      canvas.style.top = mainCanvas.style.top;
      canvas.style.position = "absolute";
      drawOverlays();
    };

    syncCanvas();

    // Redraw and scale overlay canvas on time scale movements
    const unsubscribeTime = chart.timeScale().subscribeVisibleTimeRangeChange(drawOverlays);
    const unsubscribeLogical = chart.timeScale().subscribeVisibleLogicalRangeChange(drawOverlays);

    // Crosshair hover check
    chart.subscribeCrosshairMove((param) => {
      if (!param.point || !param.time) {
        setHoveredCzId(null);
        return;
      }
      const price = series.coordinateToPrice(param.point.y);
      if (price === null) {
        setHoveredCzId(null);
        return;
      }

      const { czList } = stateRef.current;
      const timeVal = typeof param.time === "number" ? param.time : new Date(param.time).getTime() / 1000;
      
      const foundCz = czList.find((cz) => {
        return timeVal >= cz.startTime && timeVal <= cz.endTime && price >= cz.low && price <= cz.high;
      });

      setHoveredCzId(foundCz ? foundCz.id : null);
    });

    // Chart click check
    chart.subscribeClick((param) => {
      if (!param.point || !param.time) {
        setSelectedCzId(null);
        return;
      }
      const price = series.coordinateToPrice(param.point.y);
      if (price === null) {
        setSelectedCzId(null);
        return;
      }

      const { czList } = stateRef.current;
      const timeVal = typeof param.time === "number" ? param.time : new Date(param.time).getTime() / 1000;
      
      const foundCz = czList.find((cz) => {
        return timeVal >= cz.startTime && timeVal <= cz.endTime && price >= cz.low && price <= cz.high;
      });

      setSelectedCzId(foundCz ? foundCz.id : null);
    });

    // Container size tracking
    const resizeObserver = new ResizeObserver((entries) => {
      if (entries.length === 0) return;
      const { width, height } = entries[0].contentRect;
      chart.resize(width, height);
      syncCanvas();
    });
    resizeObserver.observe(container);

    return () => {
      resizeObserver.disconnect();
      if (chartRef.current) {
        chartRef.current.timeScale().unsubscribeVisibleTimeRangeChange(drawOverlays);
        chartRef.current.timeScale().unsubscribeVisibleLogicalRangeChange(drawOverlays);
      }
      if (canvas && canvas.parentNode) {
        canvas.parentNode.removeChild(canvas);
      }
      chart.remove();
      chartRef.current = null;
      seriesRef.current = null;
      canvasRef.current = null;
    };
  }, [isLoaded, candles]);

  // Redraw when hover or selection states change
  useEffect(() => {
    drawOverlays();
  }, [hoveredCzId, selectedCzId]);

  return (
    <div className="w-full relative z-20 bg-[#fafafa] pb-16">
      <section className="relative w-full max-w-7xl mx-auto px-4 z-10">
        
        {/* Header Ribbon */}
        <div className="text-left mb-6 border-b border-dashed border-slate-200 pb-4 flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div>
            <h2 className="text-xs font-black tracking-widest text-slate-400 uppercase flex items-center gap-2">
              <span className="h-2 w-2 rounded-full bg-blue-500 animate-pulse" />
              Orbit Pro Lab // Dynamic Technical Overlays
            </h2>
            <h1 className="text-2xl font-black text-slate-800 tracking-tight mt-1">
              TradingView-style Consolidation Zones & Long Setup
            </h1>
          </div>
          <div className="flex items-center gap-2 self-start md:self-auto">
            <span className="text-[10px] font-black text-slate-400 uppercase">Engine status:</span>
            <span className="text-blue-600 bg-blue-50 px-2.5 py-0.5 rounded-full border border-blue-100 text-[10px] font-bold uppercase tracking-wider shadow-sm">
              Live CZ Analyzer
            </span>
          </div>
        </div>

        {/* Dashboard Frame */}
        <div className="grid grid-cols-1 lg:grid-cols-[1fr_2.4fr] gap-8">
          
          {/* LEFT SIDEBAR: Setup Parameters & CZ List */}
          <div className="flex flex-col gap-6">
            
            {/* Widget 2: Multiple Consolidation Zones List */}
            <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-5 hover:shadow-md transition-shadow duration-300 flex-1 flex flex-col min-h-[320px]">
              
              <div className="flex items-center justify-between pb-3 border-b border-slate-100 mb-4">
                <div className="flex items-center gap-2">
                  <span className="h-6 w-6 rounded-full bg-blue-600 text-white font-extrabold text-[11px] flex items-center justify-center shadow-sm">
                    8
                  </span>
                  <h3 className="font-extrabold text-xs text-slate-700 uppercase tracking-wider">
                    Detected Zones ({czList.length})
                  </h3>
                </div>
                
                {/* Micro badge */}
                <span className="text-[9px] font-black text-slate-400 bg-slate-100 px-2 py-0.5 rounded">
                  CLICK TO FOCUS
                </span>
              </div>

              {/* Stock Selectors */}
              <div className="flex bg-slate-100 p-0.5 rounded-lg border border-slate-200/80 mb-4">
                {["TCS", "INFY", "HCLTECH"].map((stockName) => (
                  <button
                    key={stockName}
                    onClick={() => {
                      setActiveStock(stockName);
                      setSelectedCzId(null);
                    }}
                    className={`flex-1 text-center py-1 text-xs font-black rounded cursor-pointer transition-all ${
                      activeStock === stockName
                        ? "bg-white text-blue-600 shadow-sm font-extrabold border border-slate-200/20"
                        : "text-slate-500 hover:text-slate-800"
                    }`}
                  >
                    {stockName}
                  </button>
                ))}
              </div>

              {/* Scrollable list */}
              <div className="space-y-3 flex-1 overflow-y-auto max-h-[300px] pr-1">
                {czList.length === 0 ? (
                  <div className="text-center text-slate-400 font-semibold text-xs py-8">
                    No zones match current sensitivity.
                  </div>
                ) : (
                  czList.map((cz) => {
                    const isHovered = hoveredCzId === cz.id;
                    const isSelected = selectedCzId === cz.id;
                    const outcome = cz.longPosition?.status;

                    return (
                      <div
                        key={cz.id}
                        onClick={() => {
                          const newSelection = isSelected ? null : cz.id;
                          setSelectedCzId(newSelection);
                          if (newSelection) {
                            focusOnZone(cz);
                          }
                        }}
                        onMouseEnter={() => setHoveredCzId(cz.id)}
                        onMouseLeave={() => setHoveredCzId(null)}
                        className={`flex flex-col p-3 rounded-xl border cursor-pointer transition-all duration-250 ${
                          isSelected
                            ? "bg-blue-50/50 border-blue-500 shadow-md translate-x-1"
                            : isHovered
                            ? "bg-slate-50/50 border-blue-300 shadow-sm translate-x-1"
                            : "bg-white border-slate-100 hover:bg-slate-50/20 hover:border-slate-200"
                        }`}
                      >
                        <div className="flex items-center justify-between">
                          <div className="flex items-center gap-2">
                            <span className={`h-4.5 px-2 text-[9px] font-black rounded flex items-center justify-center uppercase border ${
                              isSelected
                                ? "bg-blue-600 text-white border-blue-700 shadow-sm"
                                : "bg-slate-100 text-slate-500 border-slate-200"
                            }`}>
                              {cz.name}
                            </span>
                            <span className="text-[11.5px] font-black text-slate-700 tracking-tight">
                              {cz.range}
                            </span>
                          </div>

                          {/* Outcome badge */}
                          {cz.longPosition ? (
                            <span className={`text-[8.5px] font-black uppercase px-2 py-0.5 rounded-full border shadow-sm ${
                              outcome === "Target Hit"
                                ? "bg-emerald-50 text-emerald-600 border-emerald-100"
                                : outcome === "Stop Loss Hit"
                                ? "bg-rose-50 text-rose-600 border-rose-100"
                                : "bg-blue-50 text-blue-600 border-blue-100"
                            }`}>
                              {outcome === "Target Hit" ? "Target Hit 🎯" : outcome === "Stop Loss Hit" ? "Stop Out 🛑" : "Active 📈"}
                            </span>
                          ) : (
                            <span className="text-[8.5px] font-black uppercase px-2 py-0.5 rounded-full border bg-slate-50 text-slate-400 border-slate-100">
                              No Breakout
                            </span>
                          )}
                        </div>

                        <div className="flex items-center justify-between text-[10px] text-slate-400 font-semibold mt-2.5 pt-2 border-t border-slate-100/60">
                          <span>Band Width: <b className="text-slate-600">{cz.length}</b></span>
                          <span>Bounces: <b className="text-slate-600">{candles.slice(cz.startIndex, cz.endIndex + 1).length} bars</b></span>
                        </div>
                      </div>
                    );
                  })
                )}
              </div>

              {/* Explanation note */}
              <div className="mt-4 border-t border-slate-100 pt-3">
                <div className="rounded-xl bg-slate-50 border border-slate-200/50 p-3 text-[10.5px] leading-relaxed text-slate-500 font-semibold">
                  <span className="text-slate-800 font-extrabold block mb-0.5">ℹ️ Layout Auto-Focus</span>
                  Clicking any card above will trigger the chart to smoothly focus and scale around the consolidation zone and its breakout setup.
                </div>
              </div>
            </div>

          </div>

          {/* RIGHT SIDE: Interactive Lightweight Chart */}
          <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-5 hover:shadow-md transition-shadow duration-300 flex flex-col min-h-[480px]">
            
            {/* Chart Toolbar */}
            <div className="flex flex-col sm:flex-row sm:items-center justify-between pb-4 border-b border-slate-100 gap-3">
              <div className="flex items-center gap-2.5">
                <span className="h-7 w-7 rounded-full bg-blue-600 text-white font-extrabold text-xs flex items-center justify-center shadow-sm">
                  9
                </span>
                <div>
                  <h3 className="font-extrabold text-sm text-slate-800 uppercase tracking-wider">
                    Consolidation Zones Overlay Chart
                  </h3>
                  <div className="flex items-center gap-1.5 text-[10px] font-mono text-slate-400 font-bold mt-0.5">
                    <span className="text-blue-600 font-black">{activeStock}</span>
                    <span>·</span>
                    <span>{timeframe}</span>
                    <span>·</span>
                    <span>{meta.exchange}</span>
                  </div>
                </div>
              </div>

              {/* Timeframe Selectors */}
              <div className="flex items-center gap-1 bg-slate-100 p-0.5 rounded-lg border border-slate-200 text-[10.5px] font-bold shadow-sm">
                {["1m", "5m", "15m", "1H", "4H"].map((tf) => (
                  <button
                    key={tf}
                    onClick={() => {
                      setTimeframe(tf);
                      setSelectedCzId(null);
                    }}
                    className={`px-3 py-1 rounded cursor-pointer transition-all ${
                      timeframe === tf
                        ? "bg-white text-blue-600 shadow-sm font-black"
                        : "text-slate-500 hover:text-slate-800"
                    }`}
                  >
                    {tf}
                  </button>
                ))}
              </div>
            </div>

            {/* Price Readout Ticker */}
            <div className="flex-1 flex flex-col pt-4">
              
              <div className="flex flex-wrap items-center justify-between bg-slate-50 border border-slate-200/60 rounded-xl px-4 py-2 mb-4 text-[11px] font-mono text-slate-500 font-semibold gap-2 shadow-inner">
                <div>
                  <span className="text-slate-800 font-black mr-2">{activeStock}</span>
                  <span>O</span> <span className="text-slate-700 font-bold mr-2">{(ltp * 0.998).toFixed(2)}</span>
                  <span>H</span> <span className="text-emerald-600 font-bold mr-2">{(ltp * 1.003).toFixed(2)}</span>
                  <span>L</span> <span className="text-rose-600 font-bold mr-2">{(ltp * 0.996).toFixed(2)}</span>
                  <span>C</span> <span className="text-slate-700 font-bold">{(ltp).toFixed(2)}</span>
                </div>
                <div className={`font-bold flex items-center gap-1 ${changePct >= 0 ? "text-emerald-600" : "text-rose-600"}`}>
                  <span>{changePct >= 0 ? "▲" : "▼"}</span>
                  <span>{(ltp * (changePct / 100)).toFixed(2)} ({changePct >= 0 ? "+" : ""}{changePct.toFixed(2)}%)</span>
                </div>
              </div>

              {/* Chart Slot */}
              <div className="flex-1 min-h-[380px] border border-slate-200/80 bg-white rounded-xl relative overflow-hidden">
                {!isLoaded && (
                  <div className="absolute inset-0 flex items-center justify-center bg-slate-50 text-slate-400 font-semibold text-xs gap-2">
                    <svg className="animate-spin h-4 w-4 text-blue-600" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle>
                      <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
                    </svg>
                    <span>Loading interactive chart engine...</span>
                  </div>
                )}
                
                {/* Native Lightweight Chart Div */}
                <div id={containerId} ref={chartContainerRef} className="w-full h-full min-h-[380px] rounded-xl overflow-hidden relative" />
              </div>
            </div>

          </div>

        </div>

        {/* BOTTOM METRICS: Breakout Performance & Summary */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-8 mt-8">
          
          {/* Card A: Technical Indicators / Breakdown */}
          <div className="bg-white rounded-2xl border border-slate-100 p-5 shadow-sm">
            <h4 className="font-extrabold text-xs text-slate-400 uppercase tracking-widest border-b border-slate-100 pb-2.5 mb-3 flex items-center gap-1.5">
              <span>📈</span>
              Breakout Legend & Style Profile
            </h4>
            
            <div className="grid grid-cols-2 gap-4 text-xs font-semibold text-slate-500">
              <div className="flex items-center gap-3">
                <span className="h-4 w-10 text-[9px] font-black rounded bg-blue-50 text-blue-700 border border-blue-200 flex items-center justify-center shadow-sm">CZ Box</span>
                <div>
                  <span className="text-slate-800 font-extrabold block">Consolidation Channel</span>
                  <span className="text-[10px] text-slate-400">Light blue dashed borders enclosing sideways wicks</span>
                </div>
              </div>
              <div className="flex items-center gap-3">
                <span className="h-5 w-5 rounded-lg bg-emerald-50 text-emerald-600 flex items-center justify-center font-bold shadow-sm border border-emerald-100">B</span>
                <div>
                  <span className="text-slate-800 font-extrabold block">Breakout Signal</span>
                  <span className="text-[10px] text-slate-400">Green bullish arrow indicating confirmed breakout close</span>
                </div>
              </div>
              <div className="flex items-center gap-3">
                <div className="h-5 w-8 rounded border border-emerald-500/20 bg-emerald-500/10 flex items-center justify-center text-[9px] font-black text-emerald-600">TP</div>
                <div>
                  <span className="text-slate-800 font-extrabold block">Take Profit Zone</span>
                  <span className="text-[10px] text-slate-400">Target zone green fill matching the selected R:R ratio</span>
                </div>
              </div>
              <div className="flex items-center gap-3">
                <div className="h-5 w-8 rounded border border-rose-500/20 bg-rose-500/10 flex items-center justify-center text-[9px] font-black text-rose-600">SL</div>
                <div>
                  <span className="text-slate-800 font-extrabold block">Stop Loss Zone</span>
                  <span className="text-[10px] text-slate-400">Risk boundary drawn slightly below consolidation floor</span>
                </div>
              </div>
            </div>
          </div>

          {/* Card B: Live Analytics Summary */}
          <div className="bg-white rounded-2xl border border-slate-100 p-5 shadow-sm flex flex-col justify-between">
            <h4 className="font-extrabold text-xs text-slate-400 uppercase tracking-widest border-b border-slate-100 pb-2.5 mb-3 flex items-center gap-1.5">
              <span>🎯</span>
              Automatic Scan Performance
            </h4>
            
            <div className="grid grid-cols-3 gap-2 text-center">
              <div className="bg-slate-50 border border-slate-200/50 rounded-xl p-3.5 shadow-inner">
                <span className="text-slate-400 font-bold uppercase text-[9px]">Total Scanned</span>
                <div className="text-xl font-black text-slate-800 mt-1">150 Bars</div>
              </div>
              <div className="bg-slate-50 border border-slate-200/50 rounded-xl p-3.5 shadow-inner">
                <span className="text-slate-400 font-bold uppercase text-[9px]">Zones Found</span>
                <div className="text-xl font-black text-blue-600 mt-1">{czList.length} CZs</div>
              </div>
              <div className="bg-slate-50 border border-slate-200/50 rounded-xl p-3.5 shadow-inner">
                <span className="text-slate-400 font-bold uppercase text-[9px]">Active Trades</span>
                <div className="text-xl font-black text-emerald-600 mt-1">
                  {czList.filter(z => z.longPosition && z.longPosition.status === "Target Hit").length} / {czList.filter(z => z.longPosition).length}
                </div>
              </div>
            </div>
            
            <p className="text-[10.5px] leading-relaxed text-slate-400 font-semibold mt-3 text-center">
              Engine calculates a quality index (`bars / range%`) to filter out weak clusters, ensuring that only the most reliable sideways consolidation zones are plotted.
            </p>
          </div>

        </div>

      </section>
    </div>
  );
}
