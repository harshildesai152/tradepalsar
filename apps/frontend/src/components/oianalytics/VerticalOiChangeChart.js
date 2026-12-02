import React from "react";
import { cn } from "@/lib/utils";
import {
  ResponsiveContainer,
  ComposedChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip as RechartsTooltip,
  ReferenceLine,
} from "recharts";

function CustomChangeStrikeTick({ x, y, payload, atmStrike }) {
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

function CustomChangeTooltip({ active, payload }) {
  if (!active || !payload || !payload.length) return null;
  const item = payload[0].payload;
  const cChg = item.callChange ?? 0;
  const pChg = item.putChange ?? 0;
  return (
    <div className="bg-popover/95 backdrop-blur-md border border-border/80 px-3 py-2 rounded-xl text-[10px] font-medium text-popover-foreground shadow-xl pointer-events-none space-y-1 font-mono">
      <div className="font-extrabold text-[11px] text-foreground text-center border-b border-border/40 pb-0.5 mb-1 font-sans">
        Strike: {item.strike?.toLocaleString("en-IN")}
      </div>
      <div className="flex items-center justify-between gap-6 text-red-500 dark:text-red-400 font-bold">
        <span>Call OI:</span>
        <span>{item.callOi?.toFixed(1)}L</span>
      </div>
      <div className="flex items-center justify-between gap-6 text-red-400 dark:text-red-300 text-[9px] pl-2">
        <span>Change:</span>
        <span>{cChg >= 0 ? "+" : ""}{cChg.toFixed(1)}L</span>
      </div>
      <div className="flex items-center justify-between gap-6 text-emerald-500 dark:text-emerald-400 font-bold">
        <span>Put OI:</span>
        <span>{item.putOi?.toFixed(1)}L</span>
      </div>
      <div className="flex items-center justify-between gap-6 text-emerald-400 dark:text-emerald-300 text-[9px] pl-2">
        <span>Change:</span>
        <span>{pChg >= 0 ? "+" : ""}{pChg.toFixed(1)}L</span>
      </div>
    </div>
  );
}

function ChangeSpotPriceBadge({ viewBox, indexName, spotPrice }) {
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

export function VerticalOiChangeChart({ selectedIndex, selectedTime, indicesData, distributionData, loading }) {
  if (loading) {
    return (
      <div className="relative border border-border rounded-2xl p-4 bg-secondary/30 mt-3 h-[240px] flex items-center justify-center animate-pulse">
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
  const hasRealData = Array.isArray(distributionData) && distributionData.length > 0;
  const allChangesZero = hasRealData && distributionData.every(d => d.call === 0 && d.put === 0);

  const chartData = hasRealData
    ? distributionData.map(item => ({
        strike: item.strike,
        putOi: parseFloat((item.put).toFixed(1)),
        putChange: parseFloat((item.putChg ?? 0).toFixed(1)),
        callOi: parseFloat((item.call).toFixed(1)),
        callChange: parseFloat((item.callChg ?? 0).toFixed(1)),
      }))
    : [];

  const closestStrikeObj = chartData && chartData.length
    ? chartData.reduce((best, d) =>
        Math.abs(d.strike - spotPrice) < Math.abs(best.strike - spotPrice) ? d : best, chartData[0])
    : null;
  const closestStrike = closestStrikeObj ? closestStrikeObj.strike : null;

  const formatYLabel = (val) => {
    if (val === 0) return "0";
    if (val >= 100) {
      return `${(val / 100).toFixed(1)}Cr`.replace(".0", "");
    }
    return `${Math.round(val)}L`;
  };

  return (
    <div className="space-y-4 relative">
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

      {/* Main Chart Container with Recharts */}
      <div className="relative border border-border rounded-2xl p-4 bg-gradient-to-b from-secondary/30 to-card mt-3 pt-6 pb-2">
        <div className="w-full h-[280px]">
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart
              data={chartData}
              margin={{ top: 28, right: 16, left: 4, bottom: 25 }}
              barGap={3}
              barCategoryGap={chartData.length > 20 ? "15%" : "25%"}
            >
              <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="rgba(148, 163, 184, 0.2)" />
              <XAxis
                dataKey="strike"
                tickLine={false}
                axisLine={{ stroke: "rgba(148, 163, 184, 0.4)" }}
                interval={0}
                tick={<CustomChangeStrikeTick atmStrike={closestStrike} />}
                height={45}
              />
              <YAxis
                tickFormatter={formatYLabel}
                tick={{ fill: "rgba(148, 163, 184, 0.8)", fontSize: 10, fontFamily: "monospace" }}
                tickLine={false}
                axisLine={false}
                width={48}
              />
              <RechartsTooltip content={<CustomChangeTooltip />} cursor={{ fill: "rgba(59, 130, 246, 0.06)" }} />
              {closestStrike != null && (
                <ReferenceLine
                  x={closestStrike}
                  stroke="rgba(148, 163, 184, 0.7)"
                  strokeDasharray="3 3"
                  strokeWidth={1.5}
                  label={<ChangeSpotPriceBadge indexName={selectedIndex} spotPrice={spotPrice} />}
                />
              )}
              <Bar
                dataKey="putOi"
                name="Put OI"
                fill="#10B981"
                radius={[2, 2, 0, 0]}
                maxBarSize={18}
                isAnimationActive={false}
              />
              <Bar
                dataKey="callOi"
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

      {/* Legends matching reference mockup */}
      <div className="flex flex-wrap items-center justify-center gap-x-6 gap-y-2 text-[10px] font-extrabold text-muted-foreground uppercase pt-1 select-none">
        <div className="flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full bg-emerald-500 shadow-sm" />
          <span>Put OI</span>
        </div>
        <div className="flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full bg-red-500 shadow-sm" />
          <span>Call OI</span>
        </div>
      </div>
    </div>
  );
}
