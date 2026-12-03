import React from "react";
import { cn } from "@/lib/utils";
import { INDEX_STRIKES, INTRADAY_TIMES, formatLakhs, computePresetRanges } from "./constants";
import { VerticalOiChangeChart } from "./VerticalOiChangeChart";
import {
  ResponsiveContainer,
  ComposedChart,
  BarChart,
  Bar,
  Cell,
  LabelList,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip as RechartsTooltip,
  ReferenceLine,
} from "recharts";

const formatTimeAMPM = (timeStr) => {
  if (!timeStr) return "";
  const [hourStr, minStr] = timeStr.split(":");
  const hour = parseInt(hourStr, 10);
  const ampm = hour >= 12 ? "PM" : "AM";
  const displayHour = hour % 12 === 0 ? 12 : hour % 12;
  return `${displayHour}:${minStr} ${ampm}`;
};

const parseChangeNumber = (val) => {
  if (val == null) return 0;
  const clean = typeof val === "string" ? val.replace(/,/g, "") : val;
  const num = Number(clean);
  return isNaN(num) ? 0 : num;
};

const formatLakhsCr = (val, showSign = true) => {
  if (val == null || isNaN(val)) return "0";
  const num = typeof val === "string" ? parseChangeNumber(val) : val;
  const abs = Math.abs(num);
  const sign = showSign ? (num > 0 ? "+" : num < 0 ? "-" : "") : "";
  if (abs >= 1e7) {
    return `${sign}${(abs / 1e7).toFixed(2)} Cr`;
  }
  if (abs >= 1e5) {
    return `${sign}${(abs / 1e5).toFixed(1)} L`;
  }
  return `${sign}${abs.toLocaleString("en-IN")}`;
};

const formatPctVal = (pct, showSign = true) => {
  if (pct == null || isNaN(pct)) return "(0%)";
  const num = Number(pct);
  const sign = showSign ? (num > 0 ? "+" : "") : "";
  return `(${sign}${num.toFixed(1)}%)`;
};

// Unwinding is a reduction: always shown negative, whatever sign the source used.
const negAbs = (v) => -Math.abs(parseChangeNumber(v));

// "2026-12-02" -> "02 Dec"
const formatPrevDate = (iso) => {
  const m = typeof iso === "string" && iso.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (!m) return null;
  const mon = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][Number(m[2]) - 1];
  return mon ? `${m[3]} ${mon}` : null;
};

// Symmetric axis for the build-up charts: 5 evenly spaced ticks, one unit (L or Cr).
const symmetricAxis = (maxAbs) => {
  const half = Math.max(100000, maxAbs * 1.2) / 2;
  const mag = 10 ** Math.floor(Math.log10(half));
  const step = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((v) => v >= half);
  const max = step * 2;
  const div = max >= 1e7 ? 1e7 : 1e5;
  const unit = div === 1e7 ? "Cr" : "L";
  return {
    domain: [-max, max],
    ticks: [-max, -step, 0, step, max],
    format: (v) => (v === 0 ? "0" : `${v > 0 ? "+" : "-"}${Number((Math.abs(v) / div).toFixed(2))} ${unit}`),
  };
};

function CustomStrikeTick({ x, y, payload, atmStrike }) {
  if (!payload || payload.value == null) return null;
  const strikeVal = payload.value;
  const isAtm = atmStrike != null && Math.abs(Number(strikeVal) - Number(atmStrike)) < 1;

  return (
    <g transform={`translate(${x},${y})`}>
      <text
        x={0}
        y={0}
        dy={8}
        dx={-6}
        textAnchor="end"
        transform="rotate(-45)"
        fontSize={10}
        fontWeight={isAtm ? "bold" : "600"}
        fill={isAtm ? "#3B82F6" : "rgba(148, 163, 184, 0.9)"}
      >
        {strikeVal}
      </text>
    </g>
  );
}

function CustomChartTooltip({ active, payload }) {
  if (!active || !payload || !payload.length) return null;
  const item = payload[0].payload;
  return (
    <div className="bg-popover/95 backdrop-blur-md border border-border/80 px-3 py-2 rounded-xl text-[10px] font-medium text-popover-foreground z-50 shadow-xl pointer-events-none space-y-1 font-mono">
      <div className="font-extrabold text-[11px] text-foreground text-center border-b border-border/40 pb-0.5 mb-1 font-sans">
        Strike: {item.strike?.toLocaleString("en-IN")}
      </div>
      <div className="flex items-center justify-between gap-6 text-red-500 dark:text-red-400 font-bold">
        <span>Call OI:</span>
        <span>{formatLakhsCr((item.callAbs ?? item.call ?? 0) * 100000, false)}</span>
      </div>
      <div className="flex items-center justify-between gap-6 text-emerald-500 dark:text-emerald-400 font-bold">
        <span>Put OI:</span>
        <span>{formatLakhsCr((item.putAbs ?? item.put ?? 0) * 100000, false)}</span>
      </div>
      <div className="flex items-center justify-between gap-6 text-red-500/80 dark:text-red-400/80">
        <span>Call Chg:</span>
        <span>{formatLakhsCr((item.callChg || 0) * 100000)}</span>
      </div>
      <div className="flex items-center justify-between gap-6 text-emerald-500/80 dark:text-emerald-400/80">
        <span>Put Chg:</span>
        <span>{formatLakhsCr((item.putChg || 0) * 100000)}</span>
      </div>
    </div>
  );
}

function SpotPriceBadge({ viewBox, indexName, spotPrice }) {
  if (!viewBox) return null;
  const { x, y } = viewBox;
  const text = `${indexName || ""} ${spotPrice ? spotPrice.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : ""}`;
  return (
    <g transform={`translate(${x}, ${y - 10})`}>
      <rect
        x={-55}
        y={-14}
        width={110}
        height={20}
        rx={5}
        fill="#0F172A"
        stroke="#334155"
        strokeWidth={1}
        className="dark:fill-slate-900 dark:stroke-slate-700 fill-slate-900 stroke-slate-800 shadow-md"
      />
      <text
        x={0}
        y={0}
        textAnchor="middle"
        fontSize={9}
        fontWeight="900"
        fill="#F8FAFC"
        fontFamily="monospace"
      >
        {text}
      </text>
    </g>
  );
}

function CustomBuildUpTooltip({ active, payload }) {
  if (!active || !payload || !payload.length) return null;
  const item = payload[0].payload;
  const color = item.isBuildup
    ? (item.name.includes("Put") ? "#10B981" : "#EF4444")
    : (item.name.includes("Put") ? "#059669" : "#DC2626");
  return (
    <div className="bg-popover/95 backdrop-blur-md border border-border/80 px-3 py-2 rounded-xl text-[10px] font-medium text-popover-foreground z-50 shadow-xl pointer-events-none space-y-1 font-mono">
      <div className="font-extrabold text-[11px] text-foreground text-center border-b border-border/40 pb-0.5 mb-1 font-sans">
        {item.name}
      </div>
      <div className="flex items-center justify-between gap-4 font-bold" style={{ color }}>
        <span>Value:</span>
        <span>{formatLakhsCr(item.rawVal)}</span>
      </div>
      <div className="flex items-center justify-between gap-4 text-muted-foreground text-[9px]">
        <span>Percentage:</span>
        <span>{formatPctVal(item.pct)}</span>
      </div>
    </div>
  );
}

function CustomBarValueLabel(props) {
  const { x, y, width, height, value, payload } = props;
  if (value == null || isNaN(value) || value === 0) return null;
  const isPositive = value >= 0;
  const displayVal = formatLakhsCr(value, true);

  const isPut = payload?.name ? payload.name.toLowerCase().includes("put") : true;

  const color = isPut
    ? (isPositive ? "#10B981" : "#059669")
    : (isPositive ? "#EF4444" : "#DC2626");

  const textX = x + width / 2;
  // Above the bar's top edge (the zero line for a negative bar), so it never
  // collides with the x-axis label under the chart.
  const textY = Math.min(y, y + (height || 0)) - 6;

  return (
    <text
      x={textX}
      y={textY}
      fill={color}
      textAnchor="middle"
      fontSize={10}
      fontWeight="800"
      fontFamily="monospace"
    >
      {displayVal}
    </text>
  );
}

export function OiDistribution({
  selectedIndex,
  selectedTime,
  setSelectedTime,
  viewByDistribution,
  setViewByDistribution,
  selectedStrikeCount,
  setSelectedStrikeCount,
  distributionData,
  maxOiValue,
  indicesData,
  loading,
  oiData,
  intradayTimes = [],
  startIndex = 0,
  setStartIndex,
  endIndex = 0,
  setEndIndex,
  selectedPreset,
  setSelectedPreset,
  onRangeChange
}) {
  // T5b: when /history returns empty (count:0, summary:[], strikes:[]),
  // treat oiData as empty so cached PUT/CALL + Bulls/Bears don't render.
  const isEmptyHistory = oiData && (
    oiData.count === 0 ||
    (Array.isArray(oiData.summary) && oiData.summary.length === 0) ||
    (Array.isArray(oiData.strikes) && oiData.strikes.length === 0)
  );
  // T5b correction: show breakdown always; when empty render 0/empty values (not hidden).
  const displayData = isEmptyHistory ? {
    expiry: null, startTime: null, endTime: null,
    prev_total_call_oi: 0, prev_total_put_oi: 0,
    total_call_oi: 0, total_put_oi: 0,
    total_call_oi_change: 0, total_put_oi_change: 0,
    pcr: 0, pcr_oi: 0, max_pain: 0,
    call_buildup: 0, call_unwinding: 0, put_buildup: 0, put_unwinding: 0,
    call_buildup_pct: 0, call_unwinding_pct: 0, put_buildup_pct: 0, put_unwinding_pct: 0,
    call_change_pct: 0, put_change_pct: 0, oi_change_pct: 0,
    spot: 0, atm_strike: null,
  } : oiData;
  const prevCloseLabel = `${formatPrevDate(displayData?.prev_close_date) || "prev day"} close`;
  const pctBase = displayData?.startTime
    ? `% of total OI at ${formatTimeAMPM(displayData.startTime)}`
    : "% of previous day total OI";
  const [hoveredData, setHoveredData] = React.useState(null);
  const trackRef = React.useRef(null);

  const [dragging, setDragging] = React.useState(null); // "start" | "end" | null

  // Track previous indices to detect when the user actually changed the range
  const prevStartIndex = React.useRef(startIndex);
  const prevEndIndex = React.useRef(endIndex);
  // Capture positions at drag start to compare against drag end
  const dragStartRef = React.useRef(startIndex);
  const dragEndRef = React.useRef(endIndex);

  // Propagate changes to the parent component
  const updateRange = (startIdx, endIdx) => {
    // Guard: skip if nothing actually changed (avoids re-render loop)
    if (startIdx === prevStartIndex.current && endIdx === prevEndIndex.current) return;
    setStartIndex(startIdx);
    setEndIndex(endIdx);
    prevStartIndex.current = startIdx;
    prevEndIndex.current = endIdx;
    setSelectedTime(intradayTimes[endIdx]);
    if (setSelectedPreset) setSelectedPreset(null);
  };

  const getClientX = (e) => {
    if (e.clientX !== undefined) return e.clientX;
    if (e.touches && e.touches.length > 0) return e.touches[0].clientX;
    if (e.changedTouches && e.changedTouches.length > 0) return e.changedTouches[0].clientX;
    return 0;
  };

  const handleTrackMouseDown = (e) => {
    if (!trackRef.current) return;
    const rect = trackRef.current.getBoundingClientRect();
    const clickX = getClientX(e) - rect.left;
    const pct = Math.max(0, Math.min(1, clickX / rect.width));
    const index = Math.round(pct * (intradayTimes.length - 1));

    const distStart = Math.abs(index - startIndex);
    const distEnd = Math.abs(index - endIndex);

    // Capture positions at drag start for comparison at drag end
    dragStartRef.current = prevStartIndex.current;
    dragEndRef.current = prevEndIndex.current;

    if (distStart < distEnd) {
      const newStart = Math.min(index, endIndex - 1);
      updateRange(newStart, endIndex);
      setDragging("start");
    } else {
      const newEnd = Math.max(index, startIndex + 1);
      updateRange(startIndex, newEnd);
      setDragging("end");
    }
  };

  // Define handlers as refs so they don't get recreated on every render
  const handleMouseMoveRef = React.useRef((e) => {
    if (!trackRef.current) return;
    const rect = trackRef.current.getBoundingClientRect();
    const moveX = getClientX(e) - rect.left;
    const pct = Math.max(0, Math.min(1, moveX / rect.width));
    const index = Math.round(pct * (intradayTimes.length - 1));

    // Use refs for current dragging state and indices
    if (draggingRef.current === "start") {
      const newStart = Math.min(index, prevEndIndex.current - 1);
      updateRange(newStart, prevEndIndex.current);
    } else if (draggingRef.current === "end") {
      const newEnd = Math.max(index, prevStartIndex.current + 1);
      updateRange(prevStartIndex.current, newEnd);
    }
  });

  // Keep onRangeChange ref up-to-date so handleMouseUpRef always calls the latest prop
  const onRangeChangeRef = React.useRef(onRangeChange);
  React.useEffect(() => {
    onRangeChangeRef.current = onRangeChange;
  }, [onRangeChange]);

  const handleMouseUpRef = React.useRef(() => {
    setDragging(null);
    draggingRef.current = null;
    // Use refs (updated synchronously in updateRange)
    const currentStart = prevStartIndex.current;
    const currentEnd = prevEndIndex.current;
    // Fire if either handle actually moved from its position when drag started
    if (onRangeChangeRef.current && (currentStart !== dragStartRef.current || currentEnd !== dragEndRef.current)) {
      onRangeChangeRef.current(currentStart, currentEnd);
    }
    // Absolute OI is the end-time level and ignores the start, so a moved start
    // handle would look like it filters nothing: show the window's change instead.
    if (currentStart !== dragStartRef.current && currentStart > 0 && setViewByDistribution) {
      setViewByDistribution("Change in OI");
    }
  });

  // Track dragging state in a ref for the mouseMove handler
  const draggingRef = React.useRef(dragging);
  React.useEffect(() => {
    draggingRef.current = dragging;
  }, [dragging]);

  React.useEffect(() => {
    if (dragging === null) return;

    const moveHandler = handleMouseMoveRef.current;
    const upHandler = handleMouseUpRef.current;
    window.addEventListener("mousemove", moveHandler);
    window.addEventListener("mouseup", upHandler);
    window.addEventListener("touchmove", moveHandler, { passive: false });
    window.addEventListener("touchend", upHandler);

    return () => {
      window.removeEventListener("mousemove", moveHandler);
      window.removeEventListener("mouseup", upHandler);
      window.removeEventListener("touchmove", moveHandler);
      window.removeEventListener("touchend", upHandler);
    };
  }, [dragging]);

  const handleMouseMoveData = (e, item) => {
    setHoveredData({
      clientX: e.clientX,
      clientY: e.clientY,
      strike: item.strike,
      callVal: formatLakhs(item.call),
      putVal: formatLakhs(item.put)
    });
  };

  const strikes = (distributionData || []).map(d => d.strike);
  const minStrike = strikes[0] || 0;
  const maxStrike = strikes[strikes.length - 1] || 0;
  const spotPrice = indicesData[selectedIndex]?.price || 0;
  let spotLinePct = -1;
  if (maxStrike > minStrike) {
    spotLinePct = ((spotPrice - minStrike) / (maxStrike - minStrike)) * 100;
  }

  // ATM strike row index — the plotted strike closest to the live spot — so we
  // can always highlight the ATM label regardless of how many strikes render.
  const atmIdx = distributionData && distributionData.length
    ? distributionData.reduce((best, d, i, arr) =>
      Math.abs((d.strike || 0) - spotPrice) < Math.abs((arr[best].strike || 0) - spotPrice) ? i : best, 0)
    : 0;

  const maxVal = Math.max(10, ...(distributionData || []).map(d => Math.max(d.call, d.put)));
  const yAxisMax = maxVal * 1.15;
  const gridLevels = [1.0, 0.75, 0.5, 0.25, 0.0];

  const formatYAxisLabel = (val) => {
    if (val === 0) return "0";
    if (val >= 100) {
      return `${(val / 100).toFixed(1)}Cr`.replace(".0", "");
    }
    return `${Math.round(val)}L`;
  };

  // Preset windows shared with the parent — resolved against the full session
  // axis so thumbs position to the REQUESTED window, not the returned data span.
  const presetRanges = React.useMemo(() => computePresetRanges(intradayTimes), [intradayTimes]);

  // Check if current range matches any preset (slider-driven highlight)
  const activePreset = Object.keys(presetRanges).find(presetName => {
    const range = presetRanges[presetName];
    return intradayTimes[startIndex] === range.start && intradayTimes[endIndex] === range.end;
  });

  // A preset click drives the REAL window: set the parent preset (which fetches
  // /history?from=&to=) and move the slider to the matching range for visual
  // consistency. The parent owns the data; we only reflect it here.
  const handlePreset = (presetName) => {
    if (setSelectedPreset) setSelectedPreset(presetName);
    const range = presetRanges[presetName];
    const startIdx = intradayTimes.indexOf(range.start);
    const endIdx = intradayTimes.indexOf(range.end);
    if (startIdx !== -1 && endIdx !== -1) {
      updateRange(startIdx, endIdx);
    }
  };

  return (
    <div className="space-y-2 relative">

      {/* Distribution Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <div className="flex items-center gap-1.5">
          <h3 className="text-sm font-bold font-display tracking-tight text-foreground">
            OI Distribution <span className="text-muted-foreground font-medium">· Strike wise</span>
          </h3>
          <button className="text-muted-foreground hover:text-foreground shrink-0 cursor-help" title="Strike price open interest counts">
            <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
              <path strokeLinecap="round" strokeLinejoin="round" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
            </svg>
          </button>
        </div>

        <div className="flex items-center gap-4 flex-wrap">
          {/* Legend markers (rendered only for Absolute OI; Change in OI has its own legends at the bottom) */}
          {viewByDistribution === "Absolute OI" && (
            <div className="flex items-center gap-4 text-[10px] font-extrabold text-muted-foreground uppercase">
              <div className="flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded bg-rose-500 shadow-sm" />
                <span>Call OI</span>
              </div>
              <div className="flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded bg-emerald-500 shadow-sm" />
                <span>Put OI</span>
              </div>
            </div>
          )}

          {/* Absolute vs Change selector */}
          <div className="flex bg-secondary/70 p-1 rounded-xl border border-border">
            {["Absolute OI", "Change in OI"].map((mode) => (
              <button
                key={mode}
                onClick={() => setViewByDistribution(mode)}
                className={cn(
                  "px-3 py-1 text-[10px] font-extrabold rounded-lg cursor-pointer transition-all",
                  viewByDistribution === mode
                    ? "bg-card text-primary shadow-sm"
                    : "text-muted-foreground hover:text-foreground"
                )}
              >
                {mode}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Custom Range Slider & Strike controls */}
      <div className="flex flex-col gap-4 rounded-xl border border-border bg-secondary/30 p-4">
        {/* Header line for Range */}
        <div className="flex items-center justify-between px-1">
          <span className="text-[10px] font-extrabold text-muted-foreground uppercase tracking-wider">
            Intraday Range
          </span>
        </div>

        {/* Custom Range Slider: static session bounds + floating selected-time badges */}
        <div className="flex items-center gap-3 px-1.5 select-none w-full">
          {/* Static left bound — market open, never follows the selected window */}
          <span className="text-xs font-bold font-mono text-muted-foreground min-w-[65px] shrink-0">
            09:15 AM
          </span>

          {/* Slider Track Wrapper — extra top padding so floating badges don't clip */}
          <div className="flex-1 relative pt-7 pb-3">
            {/* The Track Container */}
            <div
              ref={trackRef}
              onMouseDown={handleTrackMouseDown}
              onTouchStart={handleTrackMouseDown}
              className="relative h-1.5 w-full bg-border rounded-full cursor-pointer"
            >
              {/* Highlighted Selected Range */}
              <div
                className="absolute h-full bg-gradient-to-r from-primary to-accent rounded-full transition-all duration-75"
                style={{
                  left: `${(startIndex / (intradayTimes.length - 1)) * 100}%`,
                  width: `${((endIndex - startIndex) / (intradayTimes.length - 1)) * 100}%`
                }}
              />

              {/* Left Handle Thumb (Circular Blue Dot) */}
              <div
                className="absolute top-1/2 -translate-y-1/2 w-5 h-5 bg-primary rounded-full border-[3px] border-card shadow-md ring-1 ring-primary/30 cursor-grab active:cursor-grabbing hover:scale-110 transition-all z-10"
                style={{
                  left: `calc(${(startIndex / (intradayTimes.length - 1)) * 100}% - 10px)`
                }}
                onMouseDown={(e) => {
                  e.stopPropagation();
                  // Capture positions at drag start for comparison at drag end
                  dragStartRef.current = prevStartIndex.current;
                  dragEndRef.current = prevEndIndex.current;
                  setDragging("start");
                }}
                onTouchStart={(e) => {
                  e.stopPropagation();
                  // Capture positions at drag start for comparison at drag end
                  dragStartRef.current = prevStartIndex.current;
                  dragEndRef.current = prevEndIndex.current;
                  setDragging("start");
                }}
              >
                <span className="absolute -top-7 left-1/2 -translate-x-1/2 whitespace-nowrap pointer-events-none rounded-md bg-foreground px-1.5 py-0.5 font-mono text-[10px] font-semibold leading-none text-background shadow-sm">
                  {formatTimeAMPM(intradayTimes[startIndex])}
                </span>
              </div>

              {/* Right Handle Thumb (Circular Blue Dot) */}
              <div
                className="absolute top-1/2 -translate-y-1/2 w-5 h-5 bg-primary rounded-full border-[3px] border-card shadow-md ring-1 ring-primary/30 cursor-grab active:cursor-grabbing hover:scale-110 transition-all z-10"
                style={{
                  left: `calc(${(endIndex / (intradayTimes.length - 1)) * 100}% - 10px)`
                }}
                onMouseDown={(e) => {
                  e.stopPropagation();
                  // Capture positions at drag start for comparison at drag end
                  dragStartRef.current = prevStartIndex.current;
                  dragEndRef.current = prevEndIndex.current;
                  setDragging("end");
                }}
                onTouchStart={(e) => {
                  e.stopPropagation();
                  // Capture positions at drag start for comparison at drag end
                  dragStartRef.current = prevStartIndex.current;
                  dragEndRef.current = prevEndIndex.current;
                  setDragging("end");
                }}
              >
                <span className="absolute -top-7 left-1/2 -translate-x-1/2 whitespace-nowrap pointer-events-none rounded-md bg-foreground px-1.5 py-0.5 font-mono text-[10px] font-semibold leading-none text-background shadow-sm">
                  {formatTimeAMPM(intradayTimes[endIndex])}
                </span>
              </div>
            </div>
          </div>

          {/* Static right bound — market close, never follows the selected window */}
          <span className="text-xs font-bold font-mono text-muted-foreground min-w-[65px] shrink-0 text-right">
            03:40 PM
          </span>
        </div>

        {/* Presets Row */}
        <div className="flex flex-wrap gap-2 px-1">
          {Object.keys(presetRanges).map((presetName) => {
            const isActive = activePreset === presetName;
            return (
              <button
                key={presetName}
                onClick={() => handlePreset(presetName)}
                className={cn(
                  "px-3 py-1.5 text-[11px] font-semibold rounded-lg border transition-all cursor-pointer",
                  (selectedPreset === presetName || isActive)
                    ? "border-primary bg-primary text-primary-foreground font-bold shadow-sm"
                    : "border-border bg-card text-muted-foreground hover:border-primary/40 hover:text-foreground"
                )}
              >
                {presetName}
              </button>
            );
          })}
        </div>

        {/* Strike Count Selector */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-4 px-1 mt-1">
          <span className="text-[10px] font-extrabold text-muted-foreground uppercase tracking-wider">
            Strike Price Range
          </span>
          <div className="flex items-center gap-1.5 shrink-0">
            {["Show All", "5", "10", "15"].map((count) => (
              <button
                key={count}
                onClick={() => setSelectedStrikeCount(count)}
                className={cn(
                  "px-2.5 py-1 text-[10px] font-bold rounded-lg cursor-pointer transition-all border shrink-0",
                  selectedStrikeCount === count
                    ? "border-primary bg-primary text-primary-foreground shadow-sm"
                    : "border-border bg-card text-muted-foreground hover:border-primary/40 hover:text-foreground"
                )}
              >
                {count}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Conditional Chart Rendering */}
      {loading ? (
        <div className="space-y-2.5 max-w-4xl mx-auto py-4 animate-pulse">
          {Array.from({ length: 7 }).map((_, idx) => (
            <div key={idx} className="grid grid-cols-9 items-center px-2">
              <div className="col-span-4 flex items-center justify-end">
                <div className="bg-muted h-2.5 w-[60%] rounded-sm"></div>
              </div>
              <div className="col-span-1 flex justify-center">
                <div className="bg-muted h-4.5 w-14 rounded-md"></div>
              </div>
              <div className="col-span-4 flex items-center justify-start">
                <div className="bg-muted h-2.5 w-[50%] rounded-sm"></div>
              </div>
            </div>
          ))}
        </div>
      ) : viewByDistribution === "Change in OI" ? (
        <VerticalOiChangeChart
          selectedIndex={selectedIndex}
          selectedTime={selectedTime}
          indicesData={indicesData}
          distributionData={distributionData}
          loading={loading}
        />
      ) : (
        <div className="space-y-4 relative w-full pt-4">

          {/* Main Chart Container with Recharts */}
          <div className="relative border border-border rounded-2xl p-4 bg-gradient-to-b from-secondary/30 to-card mt-3 pt-6 pb-2">
            <div className="w-full h-[280px]">
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart
                  data={distributionData}
                  margin={{ top: 28, right: 16, left: 4, bottom: 25 }}
                  barGap={3}
                  barCategoryGap={distributionData && distributionData.length > 20 ? "15%" : "25%"}
                >
                  <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="rgba(148, 163, 184, 0.2)" />
                  <XAxis
                    dataKey="strike"
                    tickLine={false}
                    axisLine={{ stroke: "rgba(148, 163, 184, 0.4)" }}
                    interval={Math.max(0, Math.ceil((distributionData?.length || 0) / 24) - 1)}
                    tick={
                      <CustomStrikeTick
                        atmStrike={
                          distributionData && distributionData[atmIdx]
                            ? distributionData[atmIdx].strike
                            : spotPrice
                        }
                      />
                    }
                    height={45}
                  />
                  <YAxis
                    tickFormatter={formatYAxisLabel}
                    tick={{ fill: "rgba(148, 163, 184, 0.8)", fontSize: 10, fontFamily: "monospace" }}
                    tickLine={false}
                    axisLine={false}
                    width={48}
                  />
                  <RechartsTooltip content={<CustomChartTooltip />} cursor={{ fill: "rgba(59, 130, 246, 0.06)" }} />
                  {distributionData && distributionData.length > 0 && (
                    <ReferenceLine
                      x={
                        distributionData.reduce((best, d) =>
                          Math.abs((d.strike || 0) - spotPrice) < Math.abs((best.strike || 0) - spotPrice) ? d : best, distributionData[0]
                        )?.strike
                      }
                      stroke="rgba(148, 163, 184, 0.7)"
                      strokeDasharray="3 3"
                      strokeWidth={1.5}
                      label={<SpotPriceBadge indexName={selectedIndex} spotPrice={spotPrice} />}
                    />
                  )}
                  <Bar
                    dataKey="put"
                    name="Put OI"
                    fill="#10B981"
                    radius={[2, 2, 0, 0]}
                    maxBarSize={18}
                    isAnimationActive={false}
                  />
                  <Bar
                    dataKey="call"
                    name="Call OI"
                    fill="#EF4444"
                    radius={[2, 2, 0, 0]}
                    maxBarSize={18}
                    isAnimationActive={false}
                  />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
          </div>

          {/* Legends centered at the bottom */}
          <div className="flex items-center justify-center gap-6 text-[10px] font-extrabold text-muted-foreground uppercase pt-1 select-none">
            <div className="flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full bg-emerald-500 shadow-sm" />
              <span>Put OI</span>
            </div>
            <div className="flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full bg-red-500 shadow-sm" />
              <span>Call OI</span>
            </div>
          </div>

          <div className="text-center text-[9px] font-semibold text-muted-foreground mt-0.5">
            Values in Lakhs/Crores
          </div>
        </div>
      )}

      {/* Expiries Overview Panel: "OI Change (vs Prev. Day)" - uses multi-expiry aggregated data from oiData/windowStats */}
      {displayData && (
        <div className="border border-border rounded-2xl p-5 bg-secondary/20 mt-6 space-y-5">
          {/* Styles for striped/grid patterns */}
          <style>{`
            .pattern-stripe-green-bg {
              background: repeating-linear-gradient(
                45deg,
                rgba(34, 197, 94, 0.15),
                rgba(34, 197, 94, 0.15) 3px,
                transparent 3px,
                transparent 8px
              );
            }
            .pattern-stripe-red-bg {
              background: repeating-linear-gradient(
                45deg,
                rgba(239, 68, 68, 0.15),
                rgba(239, 68, 68, 0.15) 3px,
                transparent 3px,
                transparent 8px
              );
            }
            .pattern-grid-green-bg {
              background-image: radial-gradient(rgba(34, 197, 94, 0.25) 1.5px, transparent 1.5px);
              background-size: 6px 6px;
            }
            .pattern-grid-red-bg {
              background-image: radial-gradient(rgba(239, 68, 68, 0.25) 1.5px, transparent 1.5px);
              background-size: 6px 6px;
            }
            .pattern-stripe-green-legend {
              background: repeating-linear-gradient(
                45deg,
                #22c55e,
                #22c55e 1.5px,
                transparent 1.5px,
                transparent 4px
              );
            }
            .pattern-stripe-red-legend {
              background: repeating-linear-gradient(
                45deg,
                #ef4444,
                #ef4444 1.5px,
                transparent 1.5px,
                transparent 4px
              );
            }
            .pattern-grid-green-legend {
              background-image: radial-gradient(#22c55e 1px, transparent 1px);
              background-size: 3px 3px;
            }
            .pattern-grid-red-legend {
              background-image: radial-gradient(#ef4444 1px, transparent 1px);
              background-size: 3px 3px;
            }
          `}</style>

          {/* Header Row */}
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <span className="text-sm font-bold font-display tracking-tight text-foreground">
                {selectedIndex} {(() => {
                  if (!displayData?.expiry) return "";
                  const match = displayData.expiry.match(/^(\d+)([A-Z]+)(\d+)$/i);
                  return match ? `${match[1]} ${match[2].toUpperCase()} ${match[3]}` : displayData.expiry;
                })()}
              </span>
              <span className="bg-primary/10 text-primary text-[10px] px-2 py-0.5 rounded-full font-extrabold uppercase">
                Expiry
              </span>
            </div>
            <div className="flex items-center gap-1.5 text-xs text-muted-foreground font-semibold">
              <span>
                OI Change ({displayData?.startTime && displayData?.endTime ? `${formatTimeAMPM(displayData.startTime)} - ${formatTimeAMPM(displayData.endTime)}` : "vs Prev. Day Close"})
              </span>
              {!displayData?.startTime && displayData?.change_basis === "unavailable" && (
                <span className="text-[10px] font-bold text-amber-600 dark:text-amber-400">
                  Prev data unavailable. OI change not shown.
                </span>
              )}
              <svg className="w-3.5 h-3.5 text-muted-foreground/80 cursor-help" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                <path strokeLinecap="round" strokeLinejoin="round" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
              </svg>
            </div>
          </div>

          {/* KPI Summary Row for Breakdown */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {/* Put OI Change Card */}
            <div className="border border-emerald-500/30 rounded-2xl p-4 bg-gradient-to-br from-emerald-500/10 to-card space-y-3 shadow-sm">
              <div className="flex items-center justify-between border-b border-emerald-500/20 pb-2">
                <div className="flex items-center gap-2">
                  <span className="h-2.5 w-2.5 rounded-full bg-emerald-500 shadow-xs" />
                  <span className="text-xs font-black tracking-wider uppercase text-emerald-600 dark:text-emerald-400">
                    PUT OI Change Breakdown
                  </span>
                </div>
                <span className="text-[10px] font-bold text-muted-foreground">
                  {displayData?.startTime ? `Start (${formatTimeAMPM(displayData.startTime)})` : `Prev: ${prevCloseLabel}`}: {formatLakhsCr(displayData?.prev_total_put_oi, false)}
                </span>
              </div>

              <div className="grid grid-cols-3 gap-2 text-center">
                <div className="bg-card p-2.5 rounded-xl border border-border">
                  <span className="text-[9px] font-bold text-muted-foreground uppercase block">
                    {displayData?.startTime ? `Start (${formatTimeAMPM(displayData.startTime)})` : "Prev Total"}
                  </span>
                  <span className="text-xs font-black font-mono text-foreground">{formatLakhsCr(displayData?.prev_total_put_oi, false)}</span>
                </div>
                <div className="bg-card p-2.5 rounded-xl border border-border">
                  <span className="text-[9px] font-bold text-muted-foreground uppercase block">
                    {displayData?.endTime ? `End (${formatTimeAMPM(displayData.endTime)})` : "Current Total"}
                  </span>
                  <span className="text-xs font-black font-mono text-foreground">{formatLakhsCr(displayData?.total_put_oi, false)}</span>
                </div>
                <div className="bg-card p-2.5 rounded-xl border border-emerald-500/40">
                  <span className="text-[9px] font-bold text-emerald-600 dark:text-emerald-400 uppercase block">Net Put Change</span>
                  <span className="text-xs font-black font-mono text-emerald-600 dark:text-emerald-400">
                    {formatLakhsCr(displayData?.total_put_oi_change)}
                  </span>
                  <span className="text-[9px] font-extrabold font-mono text-emerald-500 block">
                    {formatPctVal(displayData?.put_change_pct)}
                  </span>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3 pt-1">
                <div className="flex items-center justify-between bg-emerald-500/10 px-3 py-2 rounded-lg border border-emerald-500/20">
                  <div>
                    <span className="text-[9px] font-bold text-muted-foreground uppercase block">Put Build Up</span>
                    <span className="text-xs font-black text-emerald-600 dark:text-emerald-400 font-mono">
                      {formatLakhsCr(displayData?.put_buildup, false)}
                    </span>
                  </div>
                  <span title={pctBase}
                    className="text-[10px] font-black text-emerald-600 dark:text-emerald-400 bg-emerald-500/20 px-1.5 py-0.5 rounded font-mono">
                    {formatPctVal(displayData?.put_buildup_pct)}
                  </span>
                </div>
                <div className="flex items-center justify-between bg-emerald-500/5 px-3 py-2 rounded-lg border border-emerald-500/20">
                  <div>
                    <span className="text-[9px] font-bold text-muted-foreground uppercase block">Put Unwinding</span>
                    <span className="text-xs font-black text-rose-600 dark:text-rose-400 font-mono">
                      {formatLakhsCr(negAbs(displayData?.put_unwinding))}
                    </span>
                  </div>
                  <span title={pctBase}
                    className="text-[10px] font-black text-rose-600 dark:text-rose-400 bg-rose-500/20 px-1.5 py-0.5 rounded font-mono">
                    {formatPctVal(negAbs(displayData?.put_unwinding_pct))}
                  </span>
                </div>
              </div>
            </div>

            {/* Call OI Change Card */}
            <div className="border border-rose-500/30 rounded-2xl p-4 bg-gradient-to-br from-rose-500/10 to-card space-y-3 shadow-sm">
              <div className="flex items-center justify-between border-b border-rose-500/20 pb-2">
                <div className="flex items-center gap-2">
                  <span className="h-2.5 w-2.5 rounded-full bg-rose-500 shadow-xs" />
                  <span className="text-xs font-black tracking-wider uppercase text-rose-600 dark:text-rose-400">
                    CALL OI Change Breakdown
                  </span>
                </div>
                <span className="text-[10px] font-bold text-muted-foreground">
                  {displayData?.startTime ? `Start (${formatTimeAMPM(displayData.startTime)})` : `Prev: ${prevCloseLabel}`}: {formatLakhsCr(displayData?.prev_total_call_oi, false)}
                </span>
              </div>

              <div className="grid grid-cols-3 gap-2 text-center">
                <div className="bg-card p-2.5 rounded-xl border border-border">
                  <span className="text-[9px] font-bold text-muted-foreground uppercase block">
                    {displayData?.startTime ? `Start (${formatTimeAMPM(displayData.startTime)})` : "Prev Total"}
                  </span>
                  <span className="text-xs font-black font-mono text-foreground">{formatLakhsCr(displayData?.prev_total_call_oi, false)}</span>
                </div>
                <div className="bg-card p-2.5 rounded-xl border border-border">
                  <span className="text-[9px] font-bold text-muted-foreground uppercase block">
                    {displayData?.endTime ? `End (${formatTimeAMPM(displayData.endTime)})` : "Current Total"}
                  </span>
                  <span className="text-xs font-black font-mono text-foreground">{formatLakhsCr(displayData?.total_call_oi, false)}</span>
                </div>
                <div className="bg-card p-2.5 rounded-xl border border-rose-500/40">
                  <span className="text-[9px] font-bold text-rose-600 dark:text-rose-400 uppercase block">Net Call Change</span>
                  <span className="text-xs font-black font-mono text-rose-600 dark:text-rose-400">
                    {formatLakhsCr(displayData?.total_call_oi_change)}
                  </span>
                  <span className="text-[9px] font-extrabold font-mono text-rose-500 block">
                    {formatPctVal(displayData?.call_change_pct)}
                  </span>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3 pt-1">
                <div className="flex items-center justify-between bg-rose-500/10 px-3 py-2 rounded-lg border border-rose-500/20">
                  <div>
                    <span className="text-[9px] font-bold text-muted-foreground uppercase block">Call Build Up</span>
                    <span className="text-xs font-black text-rose-600 dark:text-rose-400 font-mono">
                      {formatLakhsCr(displayData?.call_buildup, false)}
                    </span>
                  </div>
                  <span title={pctBase}
                    className="text-[10px] font-black text-rose-600 dark:text-rose-400 bg-rose-500/20 px-1.5 py-0.5 rounded font-mono">
                    {formatPctVal(displayData?.call_buildup_pct)}
                  </span>
                </div>
                <div className="flex items-center justify-between bg-rose-500/5 px-3 py-2 rounded-lg border border-rose-500/20">
                  <div>
                    <span className="text-[9px] font-bold text-muted-foreground uppercase block">Call Unwinding</span>
                    <span className="text-xs font-black text-rose-600 dark:text-rose-400 font-mono">
                      {formatLakhsCr(negAbs(displayData?.call_unwinding))}
                    </span>
                  </div>
                  <span title={pctBase}
                    className="text-[10px] font-black text-rose-600 dark:text-rose-400 bg-rose-500/20 px-1.5 py-0.5 rounded font-mono">
                    {formatPctVal(negAbs(displayData?.call_unwinding_pct))}
                  </span>
                </div>
              </div>
            </div>
          </div>

          {/* Side-by-side Charts */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6 pt-2">
            {/* Put Build Up vs Unwinding Chart (Bi-directional Zero-Centered Recharts) */}
            <div className="border border-border rounded-2xl p-4 bg-card shadow-sm flex flex-col">
              <div className="flex items-center justify-between mb-2">
                <div className="flex items-center gap-1.5">
                  <svg className="w-4 h-4 text-emerald-500" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                    <path strokeLinecap="round" strokeLinejoin="round" d="M7 12l3-3 3 3 4-4M8 21h8a2 2 0 002-2V5a2 2 0 00-2-2H8a2 2 0 00-2 2v14a2 2 0 002 2z" />
                  </svg>
                  <span className="text-[11px] font-extrabold text-foreground tracking-wide uppercase">
                    Put Build Up vs Unwinding
                  </span>
                </div>
                <span className="text-[10px] font-bold font-mono text-emerald-600 dark:text-emerald-400">
                  Net: {formatLakhsCr(displayData?.total_put_oi_change)}
                </span>
              </div>

              {(() => {
                const absBuildUp = Math.abs(parseChangeNumber(displayData?.put_buildup));
                const absUnwinding = Math.abs(parseChangeNumber(displayData?.put_unwinding));
                const axis = symmetricAxis(Math.max(absBuildUp, absUnwinding));

                const putBarData = [
                  {
                    name: "Put Build Up",
                    label: "Put Build Up (▲ UP)",
                    val: absBuildUp,
                    rawVal: displayData?.put_buildup,
                    pct: displayData?.put_buildup_pct,
                    isBuildup: true,
                  },
                  {
                    name: "Put Unwinding",
                    label: "Put Unwinding (▼ DOWN)",
                    val: -absUnwinding,
                    rawVal: negAbs(displayData?.put_unwinding),
                    pct: negAbs(displayData?.put_unwinding_pct),
                    isBuildup: false,
                  },
                ];

                return (
                  <div className="space-y-2 flex flex-col">
                    <div className="w-full h-[250px]">
                      <ResponsiveContainer width="100%" height="100%">
                        <BarChart
                          data={putBarData}
                          margin={{ top: 32, right: 20, left: 10, bottom: 36 }}
                        >
                          <defs>
                            <pattern id="greenStripePattern" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
                              <line x1="0" y1="0" x2="0" y2="8" stroke="#10B981" strokeWidth="4" />
                              <line x1="4" y1="0" x2="4" y2="8" stroke="rgba(16, 185, 129, 0.25)" strokeWidth="4" />
                            </pattern>
                          </defs>
                          <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="rgba(148, 163, 184, 0.2)" />
                          <XAxis
                            dataKey="name"
                            tickLine={false}
                            axisLine={{ stroke: "rgba(148, 163, 184, 0.4)" }}
                            tick={{ fill: "#10B981", fontSize: 10, fontWeight: "bold" }}
                          />
                          <YAxis
                            domain={axis.domain}
                            ticks={axis.ticks}
                            interval={0}
                            tickFormatter={axis.format}
                            tick={{ fill: "rgba(148, 163, 184, 0.8)", fontSize: 9, fontFamily: "monospace" }}
                            tickLine={false}
                            axisLine={false}
                            width={55}
                          />
                          <ReferenceLine y={0} stroke="rgba(148, 163, 184, 0.6)" strokeWidth={1.5} />
                          <RechartsTooltip content={<CustomBuildUpTooltip />} cursor={{ fill: "rgba(16, 185, 129, 0.05)" }} />
                          <Bar dataKey="val" maxBarSize={48} radius={[4, 4, 4, 4]} isAnimationActive={false}>
                            {putBarData.map((entry, index) => (
                              <Cell
                                key={`cell-put-${index}`}
                                fill={entry.isBuildup ? "#10B981" : "url(#greenStripePattern)"}
                              />
                            ))}
                            <LabelList dataKey="val" content={<CustomBarValueLabel />} />
                          </Bar>
                        </BarChart>
                      </ResponsiveContainer>
                    </div>

                    {/* Column Labels */}
                    <div className="flex w-full select-none pl-14">
                      <div className="w-1/2 text-center text-[10px] font-extrabold text-emerald-600 dark:text-emerald-400 uppercase">
                        Put Build Up (▲ UP)
                      </div>
                      <div className="w-1/2 text-center text-[10px] font-extrabold text-emerald-600/80 dark:text-emerald-400/80 uppercase">
                        Put Unwinding (▼ DOWN)
                      </div>
                    </div>

                    {/* Legends for PUT */}
                    <div className="flex items-center justify-around text-[9px] font-bold text-muted-foreground uppercase pl-10 pt-2 border-t border-border/20">
                      <div className="flex items-center gap-1.5">
                        <span className="w-3 h-3 rounded bg-emerald-500 shadow-sm" />
                        <span>PUT Build Up (Added)</span>
                      </div>
                      <div className="flex items-center gap-1.5">
                        <span className="w-3 h-3 rounded border border-emerald-500/50 pattern-stripe-green-legend shadow-sm" />
                        <span>PUT Unwinding (Removed)</span>
                      </div>
                    </div>
                  </div>
                );
              })()}
            </div>

            {/* Call Build Up vs Unwinding Chart (Bi-directional Zero-Centered Recharts) */}
            <div className="border border-border rounded-2xl p-4 bg-card shadow-sm flex flex-col">
              <div className="flex items-center justify-between mb-2">
                <div className="flex items-center gap-1.5">
                  <svg className="w-4 h-4 text-red-500" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                    <path strokeLinecap="round" strokeLinejoin="round" d="M13 17h8m0 0V9m0 8l-8-8-4 4-6-6" />
                  </svg>
                  <span className="text-[11px] font-extrabold text-foreground tracking-wide uppercase">
                    Call Build Up vs Unwinding
                  </span>
                </div>
                <span className="text-[10px] font-bold font-mono text-rose-600 dark:text-rose-400">
                  Net: {formatLakhsCr(displayData?.total_call_oi_change)}
                </span>
              </div>

              {(() => {
                const absBuildUp = Math.abs(parseChangeNumber(displayData?.call_buildup));
                const absUnwinding = Math.abs(parseChangeNumber(displayData?.call_unwinding));
                const axis = symmetricAxis(Math.max(absBuildUp, absUnwinding));

                const callBarData = [
                  {
                    name: "Call Build Up",
                    label: "Call Build Up (▲ UP)",
                    val: absBuildUp,
                    rawVal: displayData?.call_buildup,
                    pct: displayData?.call_buildup_pct,
                    isBuildup: true,
                  },
                  {
                    name: "Call Unwinding",
                    label: "Call Unwinding (▼ DOWN)",
                    val: -absUnwinding,
                    rawVal: negAbs(displayData?.call_unwinding),
                    pct: negAbs(displayData?.call_unwinding_pct),
                    isBuildup: false,
                  },
                ];

                return (
                  <div className="space-y-2 flex flex-col">
                    <div className="w-full h-[250px]">
                      <ResponsiveContainer width="100%" height="100%">
                        <BarChart
                          data={callBarData}
                          margin={{ top: 32, right: 20, left: 10, bottom: 36 }}
                        >
                          <defs>
                            <pattern id="redStripePattern" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
                              <line x1="0" y1="0" x2="0" y2="8" stroke="#EF4444" strokeWidth="4" />
                              <line x1="4" y1="0" x2="4" y2="8" stroke="rgba(239, 68, 68, 0.25)" strokeWidth="4" />
                            </pattern>
                          </defs>
                          <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="rgba(148, 163, 184, 0.2)" />
                          <XAxis
                            dataKey="name"
                            tickLine={false}
                            axisLine={{ stroke: "rgba(148, 163, 184, 0.4)" }}
                            tick={{ fill: "#EF4444", fontSize: 10, fontWeight: "bold" }}
                          />
                          <YAxis
                            domain={axis.domain}
                            ticks={axis.ticks}
                            interval={0}
                            tickFormatter={axis.format}
                            tick={{ fill: "rgba(148, 163, 184, 0.8)", fontSize: 9, fontFamily: "monospace" }}
                            tickLine={false}
                            axisLine={false}
                            width={55}
                          />
                          <ReferenceLine y={0} stroke="rgba(148, 163, 184, 0.6)" strokeWidth={1.5} />
                          <RechartsTooltip content={<CustomBuildUpTooltip />} cursor={{ fill: "rgba(239, 68, 68, 0.05)" }} />
                          <Bar dataKey="val" maxBarSize={48} radius={[4, 4, 4, 4]} isAnimationActive={false}>
                            {callBarData.map((entry, index) => (
                              <Cell
                                key={`cell-call-${index}`}
                                fill={entry.isBuildup ? "#EF4444" : "url(#redStripePattern)"}
                              />
                            ))}
                            <LabelList dataKey="val" content={<CustomBarValueLabel />} />
                          </Bar>
                        </BarChart>
                      </ResponsiveContainer>
                    </div>



                    {/* Column Labels */}
                    <div className="flex w-full select-none pl-14">
                      <div className="w-1/2 text-center text-[10px] font-extrabold text-rose-600 dark:text-rose-400 uppercase">
                        Call Build Up (▲ UP)
                      </div>
                      <div className="w-1/2 text-center text-[10px] font-extrabold text-rose-600/80 dark:text-rose-400/80 uppercase">
                        Call Unwinding (▼ DOWN)
                      </div>
                    </div>

                    {/* Legends for CALL */}
                    <div className="flex items-center justify-around text-[9px] font-bold text-muted-foreground uppercase pl-10 pt-2 border-t border-border/20">
                      <div className="flex items-center gap-1.5">
                        <span className="w-3 h-3 rounded bg-rose-500 shadow-sm" />
                        <span>CALL Build Up (Added)</span>
                      </div>
                      <div className="flex items-center gap-1.5">
                        <span className="w-3 h-3 rounded border border-rose-500/50 pattern-stripe-red-legend shadow-sm" />
                        <span>CALL Unwinding (Removed)</span>
                      </div>
                    </div>
                  </div>
                );
              })()}
            </div>
          </div>


          {/* Definitions Footer Bar */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 pt-4 border-t border-border/40 text-[9px] text-muted-foreground font-semibold">
            <div className="flex items-start gap-2">
              <span className="w-4 h-4 rounded border border-emerald-500/20 pattern-stripe-green-legend shrink-0" />
              <div>
                <p className="font-extrabold text-foreground text-[10px]">Build Up (Long Build)</p>
                <p>New long positions added</p>
              </div>
            </div>
            <div className="flex items-start gap-2">
              <span className="w-4 h-4 rounded border border-emerald-500/20 pattern-grid-green-legend shrink-0" />
              <div>
                <p className="font-extrabold text-foreground text-[10px]">Unwinding (Long Unwind)</p>
                <p>Long positions reduced</p>
              </div>
            </div>
            <div className="flex items-start gap-2">
              <span className="w-4 h-4 rounded border border-red-500/20 pattern-stripe-red-legend shrink-0" />
              <div>
                <p className="font-extrabold text-foreground text-[10px]">Build Up (Short Build)</p>
                <p>New short positions added</p>
              </div>
            </div>
            <div className="flex items-start gap-2">
              <span className="w-4 h-4 rounded border border-red-500/20 pattern-grid-red-legend shrink-0" />
              <div>
                <p className="font-extrabold text-foreground text-[10px]">Unwinding (Short Covering)</p>
                <p>Short positions reduced</p>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Floating Tooltip Box */}
      {hoveredData && (
        <div
          className="fixed bg-popover/95 backdrop-blur-md border border-border/80 px-3 py-2 rounded-xl text-[10px] font-medium text-popover-foreground z-50 shadow-xl pointer-events-none space-y-1 transition-all duration-75 flex flex-col font-mono"
          style={{
            left: `${hoveredData.clientX}px`,
            top: `${hoveredData.clientY}px`,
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
          <div className="flex items-center justify-between gap-6 text-emerald-500 dark:text-emerald-400 font-bold">
            <span>Put OI:</span>
            <span>{hoveredData.putVal}</span>
          </div>
        </div>
      )}
    </div>
  );
}


