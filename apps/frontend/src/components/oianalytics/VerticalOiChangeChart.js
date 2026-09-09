import React from "react";
import { cn } from "@/lib/utils";

export function VerticalOiChangeChart({ selectedIndex, selectedTime, indicesData, distributionData, loading }) {
  const [hoveredData, setHoveredData] = React.useState(null);
  const wrapperRef = React.useRef(null);

  if (loading) {
    return (
      <div className="relative border border-border/60 rounded-xl p-4 bg-card/40 mt-3 h-[200px] flex items-center justify-center animate-pulse">
        <div className="flex items-end justify-between w-full h-full max-w-lg mx-auto gap-2 px-4">
          {Array.from({ length: 15 }).map((_, idx) => (
            <div key={idx} className="flex gap-1 items-end h-[80%] w-full">
              <div className="bg-muted h-[40%] w-full rounded-t-xs"></div>
              <div className="bg-muted h-[60%] w-full rounded-t-xs"></div>
            </div>
          ))}
        </div>
      </div>
    );
  }

  const spotPrice = indicesData[selectedIndex]?.price || 0;

  // Derive the strike list from distributionData so spot-line and x-axis labels work
  const strikes = (distributionData || []).map(d => d.strike);

  // Use real API data if available (distributionData has call/put OI and chg per strike)
  const hasRealData = Array.isArray(distributionData) && distributionData.length > 0;
  const allChangesZero = hasRealData && distributionData.every(d => d.call === 0 && d.put === 0);

  let chartData;
  if (hasRealData) {
    chartData = distributionData.map(item => ({
      strike: item.strike,
      putOi: parseFloat((item.put).toFixed(1)),
      putChange: parseFloat((item.putChg ?? 0).toFixed(1)),
      callOi: parseFloat((item.call).toFixed(1)),
      callChange: parseFloat((item.callChg ?? 0).toFixed(1)),
    }));
  } else {
    // No live chain -> render nothing. Never synthesize strikes: fabricated OI
    // change is indistinguishable from real and a trader would frame decisions
    // on it.
    chartData = [];
  }

  // 4. Calculate max value for scaling the Y-axis
  // The total visual height of a bar is:
  // - If change > 0: baseline + change
  // - If change < 0: baseline
  let maxVal = 10;
  chartData.forEach((d) => {
    const putTotal = d.putChange > 0 ? d.putOi + d.putChange : d.putOi;
    const callTotal = d.callChange > 0 ? d.callOi + d.callChange : d.callOi;
    if (putTotal > maxVal) maxVal = putTotal;
    if (callTotal > maxVal) maxVal = callTotal;
  });
  
  // Pad the max value slightly so the bars don't touch the very top
  maxVal = maxVal * 1.15;

  // 5. Y-Axis label formatters (matches Lakhs/Crores)
  const formatYLabel = (val) => {
    if (val === 0) return "0";
    if (val >= 100) {
      return `${(val / 100).toFixed(1)}Cr`.replace(".0", "");
    }
    return `${Math.round(val)}L`;
  };

  // Y-axis grid thresholds (100%, 75%, 50%, 25%, 0%)
  const gridLevels = [1.0, 0.75, 0.5, 0.25, 0.0];

  // 6. Calculate spot line horizontal offset pct
  const firstStrike = strikes[0];
  const lastStrike = strikes[strikes.length - 1];
  const spotLinePct = ((spotPrice - firstStrike) / (lastStrike - firstStrike)) * 100;

  const handleMouseMove = (e, item) => {
    if (!wrapperRef.current) return;
    const rect = wrapperRef.current.getBoundingClientRect();
    setHoveredData({
      x: e.clientX - rect.left,
      y: e.clientY - rect.top,
      strike: item.strike,
      callVal: `${item.callOi.toFixed(1)}L`,
      callChange: item.callChange,
      putVal: `${item.putOi.toFixed(1)}L`,
      putChange: item.putChange
    });
  };

  return (
    <div ref={wrapperRef} className="space-y-4 relative">
      {allChangesZero && (
        <div className="text-[10px] font-semibold text-amber-600 dark:text-amber-400 bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800/50 rounded-lg px-3 py-1.5 flex items-center gap-1.5">
          <svg className="w-3 h-3 shrink-0" fill="currentColor" viewBox="0 0 20 20"><path fillRule="evenodd" d="M8.257 3.099c.765-1.36 2.722-1.36 3.486 0l5.58 9.92c.75 1.334-.213 2.98-1.742 2.98H4.42c-1.53 0-2.493-1.646-1.743-2.98l5.58-9.92zM11 13a1 1 0 11-2 0 1 1 0 012 0zm-1-8a1 1 0 00-1 1v3a1 1 0 002 0V6a1 1 0 00-1-1z" clipRule="evenodd"/></svg>
          Change in OI data not yet available for this time slot — showing absolute OI
        </div>
      )}
      {!hasRealData && (
        <div className="text-[10px] font-semibold text-muted-foreground bg-secondary/40 border border-border rounded-lg px-3 py-1.5">
          Strike-wise OI change data not available yet.
        </div>
      )}
      {/* Dynamic styling for diagonal stripes inside bars */}
      <style>{`
        .striped-green {
          background: repeating-linear-gradient(
            45deg,
            #10B981,
            #10B981 2.5px,
            rgba(16, 185, 129, 0.2) 2.5px,
            rgba(16, 185, 129, 0.2) 5.5px
          );
        }
        .striped-red {
          background: repeating-linear-gradient(
            45deg,
            #EF4444,
            #EF4444 2.5px,
            rgba(239, 68, 68, 0.2) 2.5px,
            rgba(239, 68, 68, 0.2) 5.5px
          );
        }
      `}</style>

      {/* Main Chart Container */}
      <div className="relative border border-border/60 rounded-xl p-4 bg-card/40 mt-3 pt-8 pb-3">
        
        {/* Plot Workspace Grid (Y-axis + Bars Area) */}
        <div className="flex h-[200px] w-full relative">
          
          {/* Left Y-Axis Grid labels */}
          <div className="flex flex-col justify-between text-[9px] font-bold text-muted-foreground w-10 text-right pr-2 select-none h-full font-mono">
            {gridLevels.map((lvl) => (
              <span key={lvl}>{formatYLabel(maxVal * lvl)}</span>
            ))}
          </div>

          {/* Grid lines + Bars plot area */}
          <div className="flex-1 h-full relative border-l border-b border-border/80">
            
            {/* Horizontal Grid lines */}
            {gridLevels.slice(0, 4).map((lvl, index) => (
              <div 
                key={lvl}
                style={{ bottom: `${lvl * 100}%` }}
                className="absolute w-full border-t border-border/30 border-dashed"
              />
            ))}

            {/* Vertical Spot Price Line */}
            {spotLinePct >= 0 && spotLinePct <= 100 && (
              <div 
                style={{ left: `${spotLinePct}%` }}
                className="absolute top-0 bottom-0 border-l border-dashed border-foreground/60 z-20 flex flex-col justify-start"
              >
                {/* Spot Price tooltip badge at top */}
                <div className="absolute -top-7 -translate-x-1/2 bg-popover text-popover-foreground border border-border shadow px-1.5 py-0.5 rounded text-[8px] font-black font-mono tracking-tight shrink-0 whitespace-nowrap z-20 select-none">
                  {selectedIndex} {spotPrice.toLocaleString("en-IN", { minimumFractionDigits: 2 })}
                </div>
              </div>
            )}

            {/* Grouped Bars */}
            <div className="absolute inset-0 flex justify-between px-1.5 select-none z-10">
              {chartData.map((d) => {
                // Safe bar geometry. The old code divided by `oi` directly when
                // the change was negative, so a 0 OI with a negative change
                // produced Infinity/NaN heights and a collapsed bar. Every
                // percentage is clamped to [0, 100] and the bar is skipped when
                // there is nothing to draw.
                const barPct = (oi, change) => {
                  const total = change > 0 ? oi + change : oi;
                  if (!(total > 0)) return 0;
                  return Math.max(0, Math.min(100, (total / maxVal) * 100));
                };
                const basePct = (oi, change) => {
                  if (change > 0) {
                    const total = oi + change;
                    if (!(total > 0)) return 0;
                    return Math.max(0, Math.min(100, (oi / total) * 100));
                  }
                  if (!(oi > 0)) return 100;
                  return Math.max(0, Math.min(100, ((oi + change) / oi) * 100));
                };

                // 1. Put geometry
                const putTotalPct = barPct(d.putOi, d.putChange);
                const putBasePct = basePct(d.putOi, d.putChange);
                const putChangePct = Math.max(0, 100 - putBasePct);

                // 2. Call geometry
                const callTotalPct = barPct(d.callOi, d.callChange);
                const callBasePct = basePct(d.callOi, d.callChange);
                const callChangePct = Math.max(0, 100 - callBasePct);

                return (
                  <div 
                    key={d.strike} 
                    className="h-full flex items-end justify-center gap-[2.5px] w-full max-w-[28px] mx-auto hover:bg-secondary/20 rounded-md transition-colors duration-150 cursor-help"
                    onMouseMove={(e) => handleMouseMove(e, d)}
                    onMouseLeave={() => setHoveredData(null)}
                  >
                    
                    {/* Put Bar (Green) */}
                    <div 
                      style={{ height: `${putTotalPct}%` }}
                      className="w-[7px] flex flex-col justify-end overflow-hidden rounded-t-[1.5px] transition-all pointer-events-none"
                    >
                      {/* Top segment (change) */}
                      {d.putChange > 0 ? (
                        <div style={{ height: `${putChangePct}%` }} className="w-full striped-green shrink-0" />
                      ) : (
                        <div style={{ height: `${putChangePct}%` }} className="w-full bg-transparent border-t-2 border-x-2 border-emerald-500 shrink-0" />
                      )}
                      {/* Bottom segment (base) */}
                      <div style={{ height: `${putBasePct}%` }} className="w-full bg-emerald-500 shrink-0" />
                    </div>

                    {/* Call Bar (Red) */}
                    <div 
                      style={{ height: `${callTotalPct}%` }}
                      className="w-[7px] flex flex-col justify-end overflow-hidden rounded-t-[1.5px] transition-all pointer-events-none"
                    >
                      {/* Top segment (change) */}
                      {d.callChange > 0 ? (
                        <div style={{ height: `${callChangePct}%` }} className="w-full striped-red shrink-0" />
                      ) : (
                        <div style={{ height: `${callChangePct}%` }} className="w-full bg-transparent border-t-2 border-x-2 border-red-500 shrink-0" />
                      )}
                      {/* Bottom segment (base) */}
                      <div style={{ height: `${callBasePct}%` }} className="w-full bg-red-500 shrink-0" />
                    </div>

                  </div>
                );
              })}
            </div>

          </div>
        </div>

        {/* X-Axis Strike Price labels */}
        <div className="flex w-full select-none pl-10">
          <div className="flex-1 flex justify-between px-1.5 mt-2 pt-1.5 border-t border-border/40">
            {strikes.map((strike, idx) => (
              <div 
                key={strike} 
                className={cn(
                  "w-full text-center text-[9px] font-bold text-muted-foreground font-mono tracking-tight leading-none truncate",
                  idx % 2 !== 0 ? "hidden sm:block" : ""
                )}
              >
                {strike}
              </div>
            ))}
          </div>
        </div>

      </div>

      {/* Legends matching reference mockup */}
      <div className="flex flex-wrap items-center justify-center gap-x-6 gap-y-2 text-[10px] font-extrabold text-muted-foreground uppercase pt-1 border-t border-border/40 select-none">
        
        {/* Put Legend */}
        <div className="flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded bg-emerald-500 shadow-sm" />
          <span>Put OI</span>
        </div>
        <div className="flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded striped-green shadow-sm" />
          <span>Increase</span>
        </div>
        <div className="flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded border border-emerald-500 bg-transparent shadow-sm" />
          <span>Decrease</span>
        </div>

        <span className="text-muted-foreground/30 font-light select-none">|</span>

        {/* Call Legend */}
        <div className="flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded bg-red-500 shadow-sm" />
          <span>Call OI</span>
        </div>
        <div className="flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded striped-red shadow-sm" />
          <span>Increase</span>
        </div>
        <div className="flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded border border-red-500 bg-transparent shadow-sm" />
          <span>Decrease</span>
        </div>

      </div>

      {/* Hover Tooltip Box */}
      {hoveredData && (
        <div 
          className="absolute bg-popover/95 backdrop-blur-md border border-border/80 px-3 py-2 rounded-xl text-[10px] font-medium text-popover-foreground z-40 shadow-xl pointer-events-none space-y-1 transition-all duration-75 flex flex-col font-mono"
          style={{ 
            left: `${hoveredData.x}px`, 
            top: `${hoveredData.y}px`,
            transform: "translate(-50%, -100%) translateY(-12px)" 
          }}
        >
          <div className="font-extrabold text-[11px] text-foreground text-center border-b border-border/40 pb-0.5 mb-1 font-sans">
            Strike: {hoveredData.strike.toLocaleString("en-IN")}
          </div>
          <div className="flex items-center justify-between gap-6 text-red-500 dark:text-red-400 font-bold">
            <span>Call OI:</span>
            <span>{hoveredData.callVal}</span>
          </div>
          <div className="flex items-center justify-between gap-6 text-red-400 dark:text-red-300 text-[9px] pl-2">
            <span>Change:</span>
            <span>{hoveredData.callChange >= 0 ? "+" : ""}{hoveredData.callChange.toFixed(1)}L</span>
          </div>
          <div className="flex items-center justify-between gap-6 text-emerald-500 dark:text-emerald-400 font-bold">
            <span>Put OI:</span>
            <span>{hoveredData.putVal}</span>
          </div>
          <div className="flex items-center justify-between gap-6 text-emerald-400 dark:text-emerald-300 text-[9px] pl-2">
            <span>Change:</span>
            <span>{hoveredData.putChange >= 0 ? "+" : ""}{hoveredData.putChange.toFixed(1)}L</span>
          </div>
        </div>
      )}
    </div>
  );
}
