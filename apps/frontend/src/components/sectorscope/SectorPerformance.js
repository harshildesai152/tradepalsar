"use client";

import React, { useState, useEffect } from "react";
import { cn } from "@/lib/utils";
import { apiGet } from "@/lib/api";
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  AreaChart,
  Area,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Cell,
  ReferenceLine
} from "recharts";

// Helper to render sector SVGs
function SectorIcon({ type, className = "w-5 h-5" }) {
  switch (type) {
    case "bank":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
          <path strokeLinecap="round" strokeLinejoin="round" d="M3 21h18M3 10h18M5 6l7-3 7 3M4 10v11M20 10v11M8 14v3M12 14v3M16 14v3" />
        </svg>
      );
    case "finance":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
          <path strokeLinecap="round" strokeLinejoin="round" d="M12 2v20M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6" />
        </svg>
      );
    case "monitor":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
          <rect x="2" y="3" width="20" height="14" rx="2" ry="2" />
          <line x1="8" y1="21" x2="16" y2="21" />
          <line x1="12" y1="17" x2="12" y2="21" />
        </svg>
      );
    case "building":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
          <rect x="4" y="2" width="16" height="20" rx="2" ry="2" />
          <line x1="9" y1="22" x2="9" y2="16" />
          <path d="M9 16h6v6" />
          <line x1="8" y1="6" x2="10" y2="6" />
          <line x1="14" y1="6" x2="16" y2="6" />
          <line x1="8" y1="11" x2="10" y2="11" />
          <line x1="14" y1="11" x2="16" y2="11" />
        </svg>
      );
    case "car":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
          <path strokeLinecap="round" strokeLinejoin="round" d="M19 17h2c.6 0 1-.4 1-1v-3c0-.9-.7-1.7-1.5-1.9C18.7 10.6 16 10 16 10s-1.3-1.4-2.2-2.3c-.5-.4-1.1-.7-1.8-.7H5c-.6 0-1.1.4-1.4.9l-1.4 2.9A3.7 3.7 0 001 13v3c0 .6.4 1 1 1h2m10 0h4" />
          <circle cx="7" cy="17" r="2" />
          <circle cx="17" cy="17" r="2" />
        </svg>
      );
    case "metal":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
          <circle cx="12" cy="12" r="3" />
          <path strokeLinecap="round" strokeLinejoin="round" d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
        </svg>
      );
    case "pharma":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
          <path strokeLinecap="round" strokeLinejoin="round" d="M4.5 12.5l8-8a6 6 0 0 1 8.5 8.5l-8 8a6 6 0 0 1-8.5-8.5z" />
          <line x1="9" y1="9" x2="15" y2="15" />
        </svg>
      );
    case "cart":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
          <circle cx="9" cy="21" r="1" />
          <circle cx="20" cy="21" r="1" />
          <path strokeLinecap="round" strokeLinejoin="round" d="M1 1h4l2.68 13.39a2 2 0 0 0 2 1.61h9.72a2 2 0 0 0 2-1.61L23 6H6" />
        </svg>
      );
    case "lightning":
      return (
        <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
          <polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2" />
        </svg>
      );
    default:
      return null;
  }
}

// Map a sector name string to an icon type
function getSectorIcon(name) {
  const n = (name || "").toUpperCase();
  if (n.includes("BANK")) return "bank";
  if (n.includes("FINANCE") || n.includes("FIN")) return "finance";
  if (n.includes("IT") || n.includes("TECH")) return "monitor";
  if (n.includes("AUTO")) return "car";
  if (n.includes("METAL")) return "metal";
  if (n.includes("PHARMA") || n.includes("HEALTH")) return "pharma";
  if (n.includes("FMCG") || n.includes("CONSUMER")) return "cart";
  if (n.includes("POWER") || n.includes("ENERGY") || n.includes("OIL")) return "lightning";
  return "building"; // CAPGOODS, INFRA, REALTY, etc.
}

// Background and text styling configuration for sector icon circles
const getSectorIconStyles = (sectorId) => {
  const id = (sectorId || "").toLowerCase();
  if (id.includes("bank")) return "bg-indigo-500/10 text-indigo-600 dark:bg-indigo-500/20 dark:text-indigo-400";
  if (id.includes("finance") || id.includes("fin")) return "bg-purple-500/10 text-purple-600 dark:bg-purple-500/20 dark:text-purple-400";
  if (id.includes("it") || id.includes("tech")) return "bg-blue-500/10 text-blue-600 dark:bg-blue-500/20 dark:text-blue-400";
  if (id.includes("infra") || id.includes("capgoods") || id.includes("cap") || id.includes("realty")) return "bg-amber-500/10 text-amber-600 dark:bg-amber-500/20 dark:text-amber-400";
  if (id.includes("auto")) return "bg-rose-500/10 text-rose-600 dark:bg-rose-500/20 dark:text-rose-400";
  if (id.includes("metal")) return "bg-teal-500/10 text-teal-600 dark:bg-teal-500/20 dark:text-teal-400";
  if (id.includes("pharma") || id.includes("health")) return "bg-sky-500/10 text-sky-600 dark:bg-sky-500/20 dark:text-sky-400";
  if (id.includes("fmcg") || id.includes("consumer")) return "bg-yellow-500/10 text-yellow-600 dark:bg-yellow-500/20 dark:text-yellow-400";
  if (id.includes("power") || id.includes("energy") || id.includes("oil")) return "bg-orange-500/10 text-orange-600 dark:bg-orange-500/20 dark:text-orange-400";
  return "bg-secondary text-muted-foreground";
};

// Inline sparkline chart for sector rows/cards
function SectorSparkline({ points, color }) {
  const uniqueId = React.useId();
  const width = 120;
  const height = 28;
  const paddingY = 3;

  if (!points || points.length === 0) return null;

  const minVal = Math.min(...points);
  const maxVal = Math.max(...points);
  const range = maxVal - minVal || 1;

  const stepX = width / (points.length - 1 || 1);
  const coords = points.map((val, idx) => {
    const x = idx * stepX;
    const y = height - paddingY - ((val - minVal) / range) * (height - 2 * paddingY);
    return { x, y };
  });

  const pathD = coords
    .map((p, idx) => `${idx === 0 ? "M" : "L"} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`)
    .join(" ");

  const areaD = `
    ${pathD}
    L ${width} ${height}
    L 0 ${height}
    Z
  `;

  let strokeColor = "#10b981"; // default green
  let stopColor = "#10b981";
  // Safe SVG ID using React.useId()
  const gradientId = `gradient-${uniqueId.replace(/:/g, "-")}`;

  if (color === "red") {
    strokeColor = "#ef4444";
    stopColor = "#ef4444";
  }

  return (
    <svg width="100%" height={height} viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" className="overflow-visible">
      <defs>
        <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={stopColor} stopOpacity="0.2" />
          <stop offset="100%" stopColor={stopColor} stopOpacity="0.0" />
        </linearGradient>
      </defs>
      <path d={areaD} fill={`url(#${gradientId})`} />
      <path d={pathD} fill="none" stroke={strokeColor} strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
      {coords.length > 0 && (
        <circle
          cx={coords[coords.length - 1].x}
          cy={coords[coords.length - 1].y}
          r="2"
          fill={strokeColor}
          stroke="#ffffff"
          strokeWidth="0.8"
        />
      )}
    </svg>
  );
}

// Custom Progress Ring component
function ProgressRing({ percent, colorClass, size = 44, strokeWidth = 4.5 }) {
  const radius = (size - strokeWidth) / 2;
  const circumference = radius * 2 * Math.PI;
  const offset = circumference - (Math.min(100, Math.max(0, percent)) / 100) * circumference;

  return (
    <svg width={size} height={size} className="transform -rotate-90">
      {/* Background Circle */}
      <circle
        className="text-secondary"
        strokeWidth={strokeWidth}
        stroke="currentColor"
        fill="transparent"
        r={radius}
        cx={size / 2}
        cy={size / 2}
      />
      {/* Active Arc */}
      <circle
        className={cn("transition-all duration-500 ease-out", colorClass)}
        strokeWidth={strokeWidth}
        strokeDasharray={circumference}
        strokeDashoffset={offset}
        strokeLinecap="round"
        stroke="currentColor"
        fill="transparent"
        r={radius}
        cx={size / 2}
        cy={size / 2}
      />
    </svg>
  );
}

export function SectorPerformance({ selectedSector, onSelectSector }) {
  const [viewMode, setViewMode] = useState("table"); // 'table' | 'grid'
  const [sliderIndex, setSliderIndex] = useState(4); // default 11:15 AM (index 4)
  const [chartType, setChartType] = useState("bar"); // 'bar' | 'area'
  const [sortBy, setSortBy] = useState("default"); // 'default' | 'desc' | 'asc'
  const [isLive, setIsLive] = useState(true);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);

  const DEFAULT_TIMESTAMPS = [
    "09:15", "09:45", "10:15", "10:45", "11:15", "11:45",
    "12:15", "12:45", "13:15", "13:45", "14:15", "14:45", "15:15",
  ];

  // Start empty. Fabricated fixture values seeded here previously rendered as
  // if they were live data when the API failed — never show fake numbers as real.
  const [timesteps, setTimesteps] = useState(DEFAULT_TIMESTAMPS);
  const [sectorsData, setSectorsData] = useState([]);

  useEffect(() => {
    let cancelled = false;

    apiGet("/api/sector-performance")
      .then(data => {
        if (cancelled || !data || typeof data !== "object") return;
        setLoading(false);

        // Resolve timestamps
        const ts =
          (Array.isArray(data.timestamps) && data.timestamps.length && data.timestamps) ||
          (Array.isArray(data.timesteps) && data.timesteps.length && data.timesteps) ||
          DEFAULT_TIMESTAMPS;

        // Resolve the sector→values dict from common response shapes:
        //   { CAPGOODS: [55, 56, ...], FINANCE: [...] }
        //   { data: { CAPGOODS: [...] }, timestamps: [...] }
        //   { sectors: { CAPGOODS: [...] } }
        //   [ { sector: "CAPGOODS", values: [...], strength: 65 } ]
        let sectorDict = null;

        // Shape: array of sector objects, either as the top-level response
        // or (backend's actual shape) under data.sectors.
        const sectorArray = Array.isArray(data)
          ? data
          : (Array.isArray(data.sectors) ? data.sectors : null);
        if (sectorArray) {
          const sectors = sectorArray
            .filter(item => item && (item.sector || item.name))
            .map(item => {
              // Backend `values` are already % change (e.g. -0.84, 0.61) — use as-is.
              const raw = (Array.isArray(item.values) ? item.values : []).map(Number);
              const lastRaw = raw.length ? raw[raw.length - 1] : 0;
              return {
                id: (item.sector || item.name).toLowerCase().replace(/\W+/g, "_"),
                name: item.sector || item.name,
                icon: getSectorIcon(item.sector || item.name),
                strength: typeof item.strength === "number" ? item.strength : lastRaw,
                values: raw,
              };
            });
          if (sectors.length) {
            setTimesteps(ts);
            setSectorsData(sectors);
          }
          return;
        }

        const META_KEYS = new Set(["timestamps", "timesteps", "date", "interval", "data", "sectors"]);
        if (data.data && typeof data.data === "object") sectorDict = data.data;
        else if (data.sectors && !Array.isArray(data.sectors)) sectorDict = data.sectors;
        else sectorDict = data;

        const sectors = Object.entries(sectorDict)
          .filter(([key]) => !META_KEYS.has(key) && Array.isArray(sectorDict[key]))
          .map(([name, rawVals]) => {
            const raw = rawVals.map(Number);
            const lastRaw = raw.length ? raw[raw.length - 1] : 0;
            return {
              id: name.toLowerCase().replace(/\W+/g, "_"),
              name,
              icon: getSectorIcon(name),
              strength: lastRaw,
              values: raw,
            };
          });

        if (sectors.length) {
          setTimesteps(ts);
          setSectorsData(sectors);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setLoading(false);
          setLoadError(err?.message || "Failed to load sector performance.");
        }
      });

    return () => {
      cancelled = true;
    };
  }, []);

  // Auto ticking to advance the slider timeline when Live is active
  useEffect(() => {
    if (!isLive) return;
    const interval = setInterval(() => {
      setSliderIndex((prev) => {
        if (prev >= timesteps.length - 1) return 0;
        return prev + 1;
      });
    }, 4500);
    return () => clearInterval(interval);
  }, [isLive, timesteps.length]);

  // Extract selected time
  const selectedTime = timesteps[sliderIndex];

  // Format the visual clock range
  const formatTimeRange = () => {
    const start = "09:15 AM";
    const endHour = selectedTime.split(":")[0];
    const endMin = selectedTime.split(":")[1];
    const isPM = parseInt(endHour) >= 12 || (parseInt(endHour) === 1 && parseInt(endHour) !== 9 && parseInt(endHour) !== 10 && parseInt(endHour) !== 11);

    // Simple format converter
    let suffix = "AM";
    let formattedHour = endHour;
    if (endHour === "12") suffix = "PM";
    else if (endHour === "01") { formattedHour = "01"; suffix = "PM"; }
    else if (endHour === "02") { formattedHour = "02"; suffix = "PM"; }
    else if (endHour === "03") { formattedHour = "03"; suffix = "PM"; }

    return `${start} → ${formattedHour}:${endMin} ${suffix}`;
  };

  // Process data for the selected slider index
  const processedSectors = sectorsData.map((sector) => {
    const currentVal = sector.values[sliderIndex];
    // historical values up to the selected timeline point
    const history = sector.values.slice(0, sliderIndex + 1);

    // Calculate dynamic strength percentage
    const baseVal = sector.values[4]; // 11:15 AM reference point
    const delta = currentVal - baseVal;
    const computedStrength = Math.min(99, Math.max(5, Math.round(sector.strength + delta * 20)));

    return {
      ...sector,
      currentVal,
      history,
      computedStrength,
    };
  });

  // Sort sectors if requested
  const sortedSectors = [...processedSectors].sort((a, b) => {
    if (sortBy === "desc") return b.currentVal - a.currentVal;
    if (sortBy === "asc") return a.currentVal - b.currentVal;
    return 0; // default (ranking order)
  });

  // Calculate summary metrics for the selected index
  const advancingSectors = processedSectors.filter(s => s.currentVal > 0);
  const decliningSectors = processedSectors.filter(s => s.currentVal <= 0);

  const totalSectors = processedSectors.length;
  const advancingCount = advancingSectors.length;
  const decliningCount = decliningSectors.length;
  const advancingPercent = totalSectors ? Math.round((advancingCount / totalSectors) * 100) : 0;
  const decliningPercent = totalSectors ? Math.round((decliningCount / totalSectors) * 100) : 0;

  const averageChange = totalSectors
    ? processedSectors.reduce((sum, s) => sum + s.currentVal, 0) / totalSectors
    : 0;
  const bestPerforming = [...processedSectors].sort((a, b) => b.currentVal - a.currentVal)[0] || {
    name: "—",
    id: "none",
    currentVal: 0,
  };

  // Helper for rendering columns of the table dynamically
  const getTableColumns = () => {
    // We want to show 5 timestamps ending at the selected slider index.
    // If sliderIndex < 4, show first 5 timestamps (0 to 4).
    const end = Math.max(4, sliderIndex);
    const start = end - 4;
    return timesteps.slice(start, end + 1).map((time, offsetIdx) => {
      const globalIdx = start + offsetIdx;
      return { time, globalIdx };
    });
  };

  // Sparkline/trend data to display in the table
  const tableColumns = getTableColumns();

  const renderOverviewChart = () => {
    const chartData = [...processedSectors]
      .sort((a, b) => b.currentVal - a.currentVal)
      .map((s) => ({
        name: s.name,
        value: s.currentVal,
        id: s.id
      }));

    const CustomTooltip = ({ active, payload }) => {
      if (active && payload && payload.length) {
        const data = payload[0].payload;
        return (
          <div className="bg-card border border-border px-3 py-2 rounded-xl shadow-md text-xs">
            <p className="font-extrabold text-foreground uppercase tracking-wide">{data.name}</p>
            <p className={`font-mono font-black mt-0.5 ${data.value >= 0 ? "text-emerald-600 dark:text-emerald-400" : "text-rose-600 dark:text-rose-400"}`}>
              {data.value >= 0 ? "+" : ""}{data.value.toFixed(2)}%
            </p>
          </div>
        );
      }
      return null;
    };

    return (
      <div className="w-full h-[260px]">
        <ResponsiveContainer width="100%" height="100%">
          {chartType === "bar" ? (
            <BarChart
              data={chartData}
              margin={{ top: 20, right: 10, left: -20, bottom: 20 }}
            >
              <defs>
                <linearGradient id="recharts-bar-green" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#10b981" stopOpacity={0.85} />
                  <stop offset="100%" stopColor="#059669" stopOpacity={0.6} />
                </linearGradient>
                <linearGradient id="recharts-bar-red" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#ef4444" stopOpacity={0.85} />
                  <stop offset="100%" stopColor="#dc2626" stopOpacity={0.6} />
                </linearGradient>
              </defs>
              <CartesianGrid strokeDasharray="3 3" vertical={false} className="stroke-muted/20" />
              <XAxis
                dataKey="name"
                tickLine={false}
                axisLine={false}
                tick={{ fill: "var(--muted-foreground)", fontSize: 11, fontWeight: 900 }}
                interval={0}
                dy={12}
              />
              <YAxis
                tickLine={false}
                axisLine={false}
                tickFormatter={(val) => `${val > 0 ? "+" : ""}${val.toFixed(2)}%`}
                tick={{ fill: "var(--muted-foreground)", fontSize: 9, fontFamily: "monospace", fontWeight: 700 }}
                domain={[-0.50, 1.50]}
                ticks={[-0.50, 0.00, 0.50, 1.00, 1.50]}
              />
              <Tooltip content={<CustomTooltip />} cursor={{ fill: "var(--secondary)", opacity: 0.15 }} />
              <ReferenceLine y={0} stroke="var(--border)" strokeWidth={1.5} />
              <Bar dataKey="value" radius={[3, 3, 0, 0]} maxBarSize={28}>
                {chartData.map((entry, index) => (
                  <Cell
                    key={`cell-${index}`}
                    fill={entry.value >= 0 ? "url(#recharts-bar-green)" : "url(#recharts-bar-red)"}
                  />
                ))}
              </Bar>
            </BarChart>
          ) : (
            <AreaChart
              data={chartData}
              margin={{ top: 20, right: 10, left: -20, bottom: 20 }}
            >
              <defs>
                <linearGradient id="recharts-area-grad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#10b981" stopOpacity={0.2} />
                  <stop offset="100%" stopColor="#10b981" stopOpacity={0.0} />
                </linearGradient>
              </defs>
              <CartesianGrid strokeDasharray="3 3" vertical={false} className="stroke-muted/20" />
              <XAxis
                dataKey="name"
                tickLine={false}
                axisLine={false}
                tick={{ fill: "var(--muted-foreground)", fontSize: 11, fontWeight: 900 }}
                interval={0}
                dy={12}
              />
              <YAxis
                tickLine={false}
                axisLine={false}
                tickFormatter={(val) => `${val > 0 ? "+" : ""}${val.toFixed(2)}%`}
                tick={{ fill: "var(--muted-foreground)", fontSize: 9, fontFamily: "monospace", fontWeight: 700 }}
                domain={[-0.50, 1.50]}
                ticks={[-0.50, 0.00, 0.50, 1.00, 1.50]}
              />
              <Tooltip content={<CustomTooltip />} />
              <ReferenceLine y={0} stroke="var(--border)" strokeWidth={1.5} />
              <Area
                type="monotone"
                dataKey="value"
                stroke="#10b981"
                strokeWidth={2.5}
                fill="url(#recharts-area-grad)"
                activeDot={{ r: 5, strokeWidth: 0 }}
              />
            </AreaChart>
          )}
        </ResponsiveContainer>
      </div>
    );
  };

  return (
    <div className="bg-card border border-border rounded-2xl p-5 shadow-sm space-y-6">

      {/* Error / empty state — never fabricate sector data */}
      {loadError && (
        <div role="alert" className="flex items-center gap-2 text-[11px] font-bold text-rose-600 dark:text-rose-400 bg-rose-50 dark:bg-rose-950/30 border border-rose-200 dark:border-rose-900/40 rounded-xl px-3 py-2.5">
          <svg className="w-4 h-4 shrink-0" fill="currentColor" viewBox="0 0 20 20"><path fillRule="evenodd" d="M8.257 3.099c.765-1.36 2.722-1.36 3.486 0l5.58 9.92c.75 1.334-.213 2.98-1.742 2.98H4.42c-1.53 0-2.493-1.646-1.743-2.98l5.58-9.92zM11 13a1 1 0 11-2 0 1 1 0 012 0zm-1-8a1 1 0 00-1 1v3a1 1 0 002 0V6a1 1 0 00-1-1z" clipRule="evenodd"/></svg>
          Couldn&apos;t load sector performance: {loadError}
        </div>
      )}
      {!loadError && !loading && processedSectors.length === 0 && (
        <div className="py-10 text-center text-xs font-bold text-muted-foreground">
          No sector performance data available yet.
        </div>
      )}

      {/* 1. Header Section */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 border-b border-border/40 pb-4">
        <div>
          <div className="flex items-center gap-2.5">
            <div className="h-8 w-8 rounded-lg bg-indigo-600 dark:bg-indigo-500 text-white flex items-center justify-center shadow-sm">
              <svg className="w-5 h-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                <path strokeLinecap="round" strokeLinejoin="round" d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 002 2h2a2 2 0 002-2z" />
              </svg>
            </div>
            <div>
              <h2 className="text-sm font-black uppercase tracking-wider text-foreground">Sector Performance</h2>
              <p className="text-[11px] font-bold text-muted-foreground uppercase tracking-widest mt-0.5">
                NSE India • Intraday {viewMode === "table" ? "Performance" : "Sector Movement"}
              </p>
            </div>
          </div>
        </div>

        {/* Action Controls */}
        <div className="flex items-center gap-3 self-end sm:self-auto">
          {/* Sort Dropdown */}
          <div className="flex items-center gap-2">
            <span className="text-[10px] font-black uppercase tracking-wider text-muted-foreground">Sort By:</span>
            <select
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value)}
              className="bg-secondary text-[11px] font-extrabold uppercase tracking-wider px-3 py-1.5 rounded-lg border border-border outline-none focus:ring-1 focus:ring-primary cursor-pointer hover:bg-secondary/80 transition-colors"
            >
              <option value="default">Performance</option>
              <option value="desc">Highest Change</option>
              <option value="asc">Lowest Change</option>
            </select>
          </div>

          {/* View Mode Toggle Buttons */}
          <div className="flex items-center bg-secondary rounded-lg p-0.5 border border-border">
            <button
              onClick={() => setViewMode("table")}
              className={cn(
                "p-1.5 rounded-md transition-all duration-200 cursor-pointer",
                viewMode === "table"
                  ? "bg-card text-indigo-600 dark:text-indigo-400 shadow-xs"
                  : "text-muted-foreground hover:text-foreground"
              )}
              title="Table View"
            >
              <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                <path strokeLinecap="round" strokeLinejoin="round" d="M4 6h16M4 12h16M4 18h16" />
              </svg>
            </button>
            <button
              onClick={() => setViewMode("grid")}
              className={cn(
                "p-1.5 rounded-md transition-all duration-200 cursor-pointer",
                viewMode === "grid"
                  ? "bg-card text-indigo-600 dark:text-indigo-400 shadow-xs"
                  : "text-muted-foreground hover:text-foreground"
              )}
              title="Card Grid View"
            >
              <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                <path strokeLinecap="round" strokeLinejoin="round" d="M4 6a2 2 0 012-2h2a2 2 0 012 2v4a2 2 0 01-2 2H6a2 2 0 01-2-2V6zM14 6a2 2 0 012-2h2a2 2 0 012 2v4a2 2 0 01-2 2h-2a2 2 0 01-2-2V6zM4 16a2 2 0 012-2h2a2 2 0 012 2v4a2 2 0 01-2 2H6a2 2 0 01-2-2v-4zM14 16a2 2 0 012-2h2a2 2 0 012 2v4a2 2 0 01-2 2h-2a2 2 0 01-2-2v-4z" />
              </svg>
            </button>
          </div>
        </div>
      </div>

      {/* 3. Summary Cards Row */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {/* Advancing Card */}
        <div className="bg-card border border-border/80 rounded-xl p-4 shadow-3xs hover:shadow-2xs transition-all duration-300 flex items-center justify-between">
          <div className="space-y-1">
            <span className="text-[10px] font-black uppercase tracking-wider text-muted-foreground">Advancing Sectors</span>
            <div className="flex items-baseline gap-1.5">
              <span className="text-2xl font-black text-emerald-600 dark:text-emerald-400 tracking-tight">{advancingCount}</span>
              <span className="text-[10px] font-bold text-muted-foreground">of {processedSectors.length} sectors</span>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <div className="flex flex-col items-end">
              <span className="text-xs font-black text-emerald-600 dark:text-emerald-400 font-mono">{advancingPercent}%</span>
              <span className="text-[8px] font-black text-muted-foreground uppercase tracking-widest">Strength</span>
            </div>
            <ProgressRing percent={advancingPercent} colorClass="text-emerald-500" />
          </div>
        </div>

        {/* Declining Card */}
        <div className="bg-card border border-border/80 rounded-xl p-4 shadow-3xs hover:shadow-2xs transition-all duration-300 flex items-center justify-between">
          <div className="space-y-1">
            <span className="text-[10px] font-black uppercase tracking-wider text-muted-foreground">Declining Sectors</span>
            <div className="flex items-baseline gap-1.5">
              <span className="text-2xl font-black text-rose-600 dark:text-rose-400 tracking-tight">{decliningCount}</span>
              <span className="text-[10px] font-bold text-muted-foreground">of {processedSectors.length} sectors</span>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <div className="flex flex-col items-end">
              <span className="text-xs font-black text-rose-600 dark:text-rose-400 font-mono">{decliningPercent}%</span>
              <span className="text-[8px] font-black text-muted-foreground uppercase tracking-widest">Weakness</span>
            </div>
            <ProgressRing percent={decliningPercent} colorClass="text-rose-500" />
          </div>
        </div>

        {/* Best Performing Card */}
        <div className="bg-card border border-border/80 rounded-xl p-4 shadow-3xs hover:shadow-2xs transition-all duration-300 flex items-center justify-between">
          <div className="space-y-1">
            <span className="text-[10px] font-black uppercase tracking-wider text-muted-foreground">Best Performing</span>
            <div className="space-y-0.5">
              <span className="text-base font-black text-foreground block truncate max-w-[120px]">{bestPerforming.name}</span>
              <span className="text-xs font-black text-emerald-600 dark:text-emerald-400 font-mono">
                +{bestPerforming.currentVal.toFixed(2)}%
              </span>
            </div>
          </div>
          <div className={cn("p-3 rounded-full flex items-center justify-center shadow-3xs shrink-0", getSectorIconStyles(bestPerforming.id))}>
            <SectorIcon type={bestPerforming.icon} className="w-5 h-5" />
          </div>
        </div>

        {/* Average Change Card */}
        <div className="bg-card border border-border/80 rounded-xl p-4 shadow-3xs hover:shadow-2xs transition-all duration-300 flex items-center justify-between">
          <div className="space-y-1">
            <span className="text-[10px] font-black uppercase tracking-wider text-muted-foreground">Average Change</span>
            <div className="space-y-0.5">
              <span className={cn(
                "text-base font-black font-mono block",
                averageChange >= 0 ? "text-emerald-600 dark:text-emerald-400" : "text-rose-600 dark:text-rose-400"
              )}>
                {averageChange >= 0 ? "+" : ""}{averageChange.toFixed(2)}%
              </span>
              <span className="text-[10px] font-bold text-muted-foreground uppercase tracking-wider block">across all sectors</span>
            </div>
          </div>
          <div className="w-20 h-8 self-end pb-1 opacity-80">
            <SectorSparkline
              points={processedSectors.map(s => s.currentVal)}
              color={averageChange >= 0 ? "green" : "red"}
            />
          </div>
        </div>
      </div>

      {/* 2. Timeline Range Slider Section */}
      <div className="bg-gradient-to-br from-slate-50 to-white dark:from-slate-900/60 dark:to-card border border-slate-100 dark:border-slate-800/80 rounded-2xl p-5 space-y-4 shadow-sm relative overflow-hidden">
        {/* Subtle decorative background gradient */}
        <div className="absolute top-0 right-0 w-64 h-64 bg-emerald-500/5 dark:bg-emerald-500/2 rounded-full filter blur-3xl pointer-events-none -mr-20 -mt-20" />
        
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 relative z-10">
          <div className="space-y-1">
            <span className="text-[10px] font-black text-muted-foreground/80 uppercase tracking-widest block">Intraday Timeline</span>
            <div className="flex items-center gap-2.5">
              <span className="text-lg font-black text-foreground tracking-tight font-mono bg-slate-100 dark:bg-slate-800/50 px-3 py-1 rounded-lg border border-slate-200/50 dark:border-slate-700/30">
                {formatTimeRange()}
              </span>
              {/* Play/Pause Button */}
              <button
                onClick={() => setIsLive(!isLive)}
                className={cn(
                  "flex items-center gap-1.5 px-3 py-1 rounded-full text-[10px] font-black uppercase tracking-wider transition-all duration-300 border cursor-pointer select-none",
                  isLive
                    ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/25 shadow-[0_0_10px_rgba(16,185,129,0.15)] animate-pulse"
                    : "bg-slate-100 dark:bg-slate-800 text-slate-500 border-slate-200 dark:border-slate-700 hover:text-foreground"
                )}
              >
                <span className={cn(
                  "w-2 h-2 rounded-full shrink-0", 
                  isLive ? "bg-emerald-500" : "bg-slate-400 dark:bg-slate-500"
                )} />
                <span>{isLive ? "Live Ticking" : "Paused"}</span>
              </button>
            </div>
          </div>

          {/* Custom Date Badge */}
          <div className="flex items-center gap-1.5 bg-white dark:bg-slate-800 border border-slate-200/60 dark:border-slate-700/50 rounded-xl px-3.5 py-2 text-[10px] font-extrabold uppercase tracking-wider text-foreground hover:bg-slate-50 dark:hover:bg-slate-700/75 cursor-pointer transition-colors shadow-3xs">
            <svg className="w-4 h-4 text-muted-foreground/80" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
              <path strokeLinecap="round" strokeLinejoin="round" d="M8 7V3m8 4V3m-9 8h10M5 21h14a2 2 0 002-2V7a2 2 0 00-2-2H5a2 2 0 00-2 2v12a2 2 0 002 2z" />
            </svg>
            <span>Custom Date</span>
            <svg className="w-3.5 h-3.5 text-muted-foreground/80" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
              <path strokeLinecap="round" strokeLinejoin="round" d="M19 9l-7 7-7-7" />
            </svg>
          </div>
        </div>

        {/* Timeline Slider Control */}
        <div className="space-y-3 relative z-10 pt-2">
          {/* The Drag Bar Container */}
          <div className="relative h-6 flex items-center">
            <input
              type="range"
              min="0"
              max={timesteps.length - 1}
              value={sliderIndex}
              onChange={(e) => {
                setSliderIndex(parseInt(e.target.value));
                setIsLive(false); // pause play simulation on manual drag
              }}
              className="absolute w-full h-4 bg-transparent appearance-none cursor-pointer z-30 outline-none"
              style={{
                WebkitAppearance: "none",
              }}
            />
            {/* Custom Track Background */}
            <div className="absolute left-0 right-0 h-2 bg-slate-200 dark:bg-slate-850 rounded-full z-10 overflow-hidden">
              <div
                className="h-full bg-gradient-to-r from-emerald-400 to-emerald-600 rounded-full transition-all duration-300"
                style={{ width: `${(sliderIndex / (timesteps.length - 1)) * 100}%` }}
              />
            </div>

            {/* Custom Thumb indicator shadow */}
            <div
              className={cn(
                "absolute h-6 w-6 bg-white dark:bg-slate-900 border-[3.5px] border-emerald-500 rounded-full shadow-[0_2px_10px_rgba(16,185,129,0.45)] z-20 pointer-events-none transform -translate-x-1/2 flex items-center justify-center hover:scale-110",
                isLive ? "transition-all duration-300" : "" // Only transition position when auto-ticking
              )}
              style={{ left: `${(sliderIndex / (timesteps.length - 1)) * 100}%` }}
            >
              <div className="h-2.5 w-2.5 bg-emerald-500 rounded-full animate-ping absolute opacity-40" />
              <div className="h-2 w-2 bg-emerald-500 rounded-full relative z-10" />
            </div>
          </div>

          {/* Timeline labels / click targets */}
          <div className="flex justify-between select-none font-mono text-[9px] font-bold text-muted-foreground/80 pt-1">
            {timesteps.map((time, idx) => {
              const isActive = idx === sliderIndex;
              return (
                <div
                  key={time}
                  onClick={() => {
                    setSliderIndex(idx);
                    setIsLive(false);
                  }}
                  className={cn(
                    "cursor-pointer transition-all duration-200 flex flex-col items-center gap-2 w-10 text-center relative group",
                    isActive ? "text-emerald-600 dark:text-emerald-400 font-extrabold scale-110" : "hover:text-foreground"
                  )}
                >
                  {/* Subtle tick indicator line */}
                  <span className={cn(
                    "w-1 h-1.5 rounded-full transition-all",
                    isActive 
                      ? "h-2.5 bg-emerald-500" 
                      : "bg-slate-350 dark:bg-slate-700 group-hover:bg-slate-400 dark:group-hover:bg-slate-600 group-hover:h-2"
                  )} />
                  <span className={cn(
                    "transition-colors",
                    isActive ? "text-emerald-600 dark:text-emerald-400" : "text-slate-400 dark:text-slate-500 group-hover:text-slate-600 dark:group-hover:text-slate-450"
                  )}>
                    {time}
                  </span>
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {/* 4. MAIN DATA SECTION */}
      {viewMode === "table" ? (
        /* ================== LIST / TABLE VIEW ================== */
        <div className="space-y-5">
          <div className="overflow-x-auto rounded-xl border border-border">
            <table className="w-full border-collapse text-left text-xs font-sans">
              <thead>
                <tr className="bg-secondary/60 text-muted-foreground uppercase text-[10px] font-black tracking-widest border-b border-border/40 select-none">
                  <th className="py-3.5 px-4 text-left w-12">No</th>
                  <th className="py-3.5 px-3 text-left w-36">Sector</th>
                  {tableColumns.map(({ time, globalIdx }) => {
                    const isSelectedCol = globalIdx === sliderIndex;
                    return (
                      <th
                        key={time}
                        className={cn(
                          "py-3.5 px-2 text-center font-mono w-24 transition-colors duration-200",
                          isSelectedCol ? "bg-slate-500/5 text-foreground font-black border-x border-border/20" : "opacity-60"
                        )}
                      >
                        {time}
                      </th>
                    );
                  })}
                  <th className="py-3.5 px-3 text-center w-28">Trend</th>
                  <th className="py-3.5 px-3 text-left w-40">Strength</th>
                  <th className="py-3.5 px-4 text-right w-24">Change</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/20">
                {sortedSectors.map((sector, idx) => {
                  const isPositive = sector.currentVal >= 0;
                  return (
                    <tr
                      key={sector.id}
                      onClick={() => onSelectSector && onSelectSector(sector.id === selectedSector ? null : sector.id)}
                      className={cn(
                        "hover:bg-secondary/15 transition-colors duration-150 group cursor-pointer",
                        selectedSector === sector.id ? "bg-indigo-500/[0.04] dark:bg-indigo-950/10 border border-indigo-500/20" : ""
                      )}
                    >

                      {/* Index Circle */}
                      <td className="py-3 px-4 font-semibold text-muted-foreground/80 font-mono">
                        <div className="h-5 w-5 rounded-full bg-secondary/80 flex items-center justify-center text-[10px] font-bold">
                          {idx + 1}
                        </div>
                      </td>

                      {/* Sector Name + Icon */}
                      <td className="py-3 px-3 font-bold text-foreground">
                        <div className="flex items-center gap-2">
                          <div className={cn("p-1.5 rounded-lg flex items-center justify-center shrink-0 shadow-3xs", getSectorIconStyles(sector.id))}>
                            <SectorIcon type={sector.icon} className="w-3.5 h-3.5" />
                          </div>
                          <span className="truncate tracking-tight uppercase text-[11px] font-extrabold">{sector.name}</span>
                        </div>
                      </td>

                      {/* Timestamps columns */}
                      {tableColumns.map(({ time, globalIdx }) => {
                        const val = sector.values[globalIdx];
                        const isValPositive = val >= 0;
                        const isSelectedCol = globalIdx === sliderIndex;

                        return (
                          <td
                            key={time}
                            className={cn(
                              "py-3 px-2 text-center font-mono font-bold transition-all duration-200 border-border/10",
                              isSelectedCol ? "bg-slate-500/[0.02] border-x border-border/20" : "",
                              isValPositive
                                ? "text-emerald-600 dark:text-emerald-400 bg-emerald-500/[0.02] dark:bg-emerald-950/2"
                                : "text-rose-600 dark:text-rose-400 bg-rose-500/[0.02] dark:bg-rose-950/2"
                            )}
                          >
                            {isValPositive ? "+" : ""}{val.toFixed(2)}%
                          </td>
                        );
                      })}

                      {/* Sparkline Trend */}
                      <td className="py-3 px-3">
                        <div className="w-24 h-7 mx-auto opacity-90 transition-transform duration-200 group-hover:scale-102">
                          <SectorSparkline points={sector.history} color={isPositive ? "green" : "red"} />
                        </div>
                      </td>

                      {/* Strength Progress */}
                      <td className="py-3 px-3">
                        <div className="flex items-center gap-2">
                          <div className="flex-1 h-1.5 bg-secondary rounded-full overflow-hidden border border-border/5">
                            <div
                              className={cn(
                                "h-full rounded-full transition-all duration-500 ease-out",
                                isPositive ? "bg-emerald-500" : "bg-rose-500"
                              )}
                              style={{ width: `${sector.computedStrength}%` }}
                            />
                          </div>
                          <span className="text-[10px] font-black font-mono text-muted-foreground w-7 text-right">
                            {sector.computedStrength}%
                          </span>
                        </div>
                      </td>

                      {/* Change Badge */}
                      <td className="py-3 px-4 text-right">
                        <span className={cn(
                          "inline-flex items-center px-2 py-0.5 rounded text-[11px] font-black font-mono border",
                          isPositive
                            ? "bg-emerald-500/10 text-emerald-600 border-emerald-500/20"
                            : "bg-rose-500/10 text-rose-600 border-rose-500/20"
                        )}>
                          {isPositive ? "+" : ""}{sector.currentVal.toFixed(2)}%
                        </span>
                      </td>

                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {/* Bottom Chart View */}
          <div className="bg-card border border-border rounded-xl p-4 shadow-3xs space-y-4">
            <div className="flex items-center justify-between border-b border-border/40 pb-3">
              <h3 className="text-xs font-black tracking-wider uppercase text-foreground">Sector Performance Overview</h3>
              {/* Chart Format Selector */}
              <div className="flex items-center bg-secondary rounded-lg p-0.5 border border-border">
                {["bar", "area"].map((type) => (
                  <button
                    key={type}
                    onClick={() => setChartType(type)}
                    className={cn(
                      "px-3 py-1 rounded-md text-[10px] font-black uppercase tracking-wider transition-all duration-200 cursor-pointer",
                      chartType === type
                        ? "bg-card text-indigo-600 dark:text-indigo-400 shadow-3xs"
                        : "text-muted-foreground hover:text-foreground"
                    )}
                  >
                    {type}
                  </button>
                ))}
              </div>
            </div>

            {/* Responsive Chart Container */}
            <div className="w-full py-2">
              {renderOverviewChart()}
            </div>
          </div>
        </div>
      ) : (
        /* ================== GRID / CARD VIEW ================== */
        <div className="space-y-4">
          <div className="flex items-center justify-between select-none">
            <h3 className="text-xs font-black tracking-wider uppercase text-foreground flex items-center gap-1.5">
              <span>Sector Movement Overview</span>
              <svg className="w-3.5 h-3.5 text-muted-foreground/60" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                <path strokeLinecap="round" strokeLinejoin="round" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
              </svg>
            </h3>
            {/* Color Map Legend */}
            <div className="flex items-center gap-3 text-[9px] font-black uppercase tracking-wider text-muted-foreground">
              <div className="flex items-center gap-1">
                <span className="w-2 h-2 rounded-full bg-emerald-500 shrink-0" />
                <span>Positive</span>
              </div>
              <div className="flex items-center gap-1">
                <span className="w-2 h-2 rounded-full bg-rose-500 shrink-0" />
                <span>Negative</span>
              </div>
              <div className="flex items-center gap-1">
                <span className="w-2 h-2 rounded-full bg-slate-400 shrink-0" />
                <span>Neutral</span>
              </div>
            </div>
          </div>

          {/* Cards Grid */}
          <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-4">
            {sortedSectors.map((sector, idx) => {
              const isPositive = sector.currentVal >= 0;
              const isSelectedCard = selectedSector === sector.id;
              return (
                <div
                  key={sector.id}
                  onClick={() => onSelectSector && onSelectSector(sector.id === selectedSector ? null : sector.id)}
                  className={cn(
                    "bg-card border rounded-xl p-4 shadow-3xs hover:shadow-xs transition-all duration-300 flex flex-col justify-between min-h-[140px] relative overflow-hidden group cursor-pointer",
                    isSelectedCard
                      ? "border-indigo-500 bg-indigo-500/[0.04] dark:bg-indigo-950/10 ring-1 ring-indigo-500/20"
                      : "border-border hover:bg-secondary/20"
                  )}
                >
                  {/* Floating Rank circle */}
                  <span className="absolute top-2 left-2 text-[9px] font-black text-muted-foreground/40 bg-secondary/80 rounded-full h-4 w-4 flex items-center justify-center font-mono">
                    {idx + 1}
                  </span>

                  {/* Top: Icon + Name + Value */}
                  <div className="flex items-center justify-between w-full pt-1">
                    <div className="flex items-center gap-2">
                      <div className={cn("p-2 rounded-full shrink-0 flex items-center justify-center shadow-3xs", getSectorIconStyles(sector.id))}>
                        <SectorIcon type={sector.icon} className="w-4 h-4" />
                      </div>
                      <div className="space-y-0.5">
                        <span className="text-[11px] font-black text-foreground tracking-tight uppercase block leading-none">{sector.name}</span>
                        <span className={cn(
                          "text-[10px] font-black font-mono leading-none block",
                          isPositive ? "text-emerald-600 dark:text-emerald-400" : "text-rose-600 dark:text-rose-400"
                        )}>
                          {isPositive ? "+" : ""}{sector.currentVal.toFixed(2)}%
                        </span>
                      </div>
                    </div>
                  </div>

                  {/* Middle: Sparkline Plot */}
                  <div className="w-full my-3.5 opacity-95 transition-transform duration-200 group-hover:scale-102">
                    <SectorSparkline points={sector.history} color={isPositive ? "green" : "red"} />
                  </div>

                  {/* Bottom: Progress bar */}
                  <div className="space-y-1 mt-auto">
                    <div className="flex items-center justify-between text-[8px] font-black uppercase tracking-wider text-muted-foreground font-mono">
                      <span>Strength</span>
                      <span>{sector.computedStrength}%</span>
                    </div>
                    <div className="w-full h-1.5 bg-secondary rounded-full overflow-hidden border border-border/5">
                      <div
                        className={cn(
                          "h-full rounded-full transition-all duration-500 ease-out",
                          isPositive ? "bg-emerald-500" : "bg-rose-500"
                        )}
                        style={{ width: `${sector.computedStrength}%` }}
                      />
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* 5. Footer Message Section */}
      <div className="border-t border-border/40 pt-4 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 text-[10px] font-black text-muted-foreground uppercase tracking-wider select-none">
        <div className="flex items-center gap-1.5">
          <svg className="w-4 h-4 text-indigo-600 dark:text-indigo-400 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
            <path strokeLinecap="round" strokeLinejoin="round" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
          </svg>
          <span>
            Data shown for 9 sectors from 09:15 AM to {selectedTime} {selectedTime.startsWith("09") || selectedTime.startsWith("10") || selectedTime.startsWith("11") ? "AM" : "PM"}
            {viewMode === "grid" && ". All percentage values represent change in %."}
          </span>
        </div>

        <div className="flex items-center gap-4 self-end sm:self-auto">
          <div className="flex items-center gap-1">
            <span>Last updated: {selectedTime}</span>
          </div>
          <div className="flex items-center gap-1.5">
            <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse" />
            <span className="text-emerald-600 dark:text-emerald-500">Live</span>
          </div>

          {/* Refresh Action Trigger */}
          <button
            onClick={() => {
              setIsLive(false);
              setSliderIndex(4); // Reset to 11:15 AM
            }}
            className="p-1 rounded hover:bg-secondary hover:text-foreground transition-all duration-200 cursor-pointer"
            title="Reset slider to 11:15 AM"
          >
            <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
              <path strokeLinecap="round" strokeLinejoin="round" d="M4 4v5h.582m15.356 2A8.001 8.001 0 1121.21 8H18" />
            </svg>
          </button>
        </div>
      </div>

    </div>
  );
}
