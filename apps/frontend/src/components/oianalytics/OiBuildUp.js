import React from "react";
import { cn } from "@/lib/utils";
import { INDEX_STRIKES } from "./constants";
import { TableContainer, Table, TableHeader, TableBody, TableRow, TableCell } from "@/components/ui/Table";

// Helper to draw mini sparkline line inside table cell
function renderMiniSparkline(history, colorClass = "stroke-rose-500") {
  const width = 50;
  const height = 14;
  const min = Math.min(...history);
  const max = Math.max(...history);
  const range = max - min || 1;

  const points = history.map((val, idx) => {
    const x = (idx / (history.length - 1)) * width;
    const y = height - ((val - min) / range) * height;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });

  return (
    <svg className="w-12 h-4 overflow-visible" viewBox={`0 0 ${width} ${height}`}>
      <path
        d={`M ${points.join(" L ")}`}
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
        className={colorClass}
      />
    </svg>
  );
}

// Helper to identify center strike index
function strikeToHighlight(strikes, currentStrike, centerIdx) {
  return strikes[centerIdx] === currentStrike;
}

export function OiBuildUp({
  selectedIndex,
  viewByBuildUp,
  setViewByBuildUp,
  tableRows,
  loading
}) {
  return (
    <div className="space-y-2 pt-3 border-t border-border">

      {/* Build Up Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <div className="flex items-center gap-1.5">
          <h3 className="text-xs font-bold tracking-wider uppercase text-foreground">
            OI Build-Up (Intraday)
          </h3>
          <button className="text-muted-foreground hover:text-foreground shrink-0 cursor-help" title="Intraday OI build-up matrix">
            <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
              <path strokeLinecap="round" strokeLinejoin="round" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
            </svg>
          </button>
        </div>

        <div className="flex items-center gap-2">
          <span className="text-[10px] font-bold text-muted-foreground uppercase tracking-wide">
            View by
          </span>
          {/* View selectors */}
          <div className="flex bg-secondary p-0.5 rounded-lg border border-border">
            {["Strike Wise", "Index Wise"].map((mode) => (
              <button
                key={mode}
                onClick={() => setViewByBuildUp(mode)}
                className={cn(
                  "px-2 py-0.5 text-[10px] font-extrabold rounded-md cursor-pointer transition-all",
                  viewByBuildUp === mode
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

      {/* Custom Intraday Table using compound Table components */}
      <TableContainer>
        <Table>
          <TableHeader>
            {/* First Header Row */}
            <tr>
              <TableCell isHeader rowSpan={2} className="align-middle border-r border-border border-b-2 py-1 px-1.5 text-[9px]">
                Strike Price
              </TableCell>
              <TableCell isHeader colSpan={8} align="center" className="border-r border-border font-bold py-1 px-1.5 text-[9px]">
                Call OI
              </TableCell>
              <TableCell isHeader colSpan={8} align="center" className="border-r border-border font-bold py-1 px-1.5 text-[9px]">
                Put OI
              </TableCell>
              <TableCell isHeader rowSpan={2} align="right" className="align-middle border-b-2 py-1 px-1.5 text-[9px]">
                PCR (OI)
              </TableCell>
            </tr>
            {/* Second Sub-Header Row */}
            <tr>
              {/* Call columns */}
              <TableCell isHeader align="right" className="py-1 px-1 text-[8.5px]">09:15</TableCell>
              <TableCell isHeader align="right" className="py-1 px-1 text-[8.5px]">10:00</TableCell>
              <TableCell isHeader align="right" className="py-1 px-1 text-[8.5px]">11:00</TableCell>
              <TableCell isHeader align="right" className="py-1 px-1 text-[8.5px]">12:00</TableCell>
              <TableCell isHeader align="right" className="py-1 px-1 text-[8.5px]">13:00</TableCell>
              <TableCell isHeader align="right" className="py-1 px-1 text-[8.5px]">14:00</TableCell>
              <TableCell isHeader align="right" className="py-1 px-1 text-[8.5px]">15:00</TableCell>
              <TableCell isHeader align="right" className="border-r border-border font-bold py-1 px-1 text-[8.5px]">Change</TableCell>

              {/* Put columns */}
              <TableCell isHeader align="right" className="py-1 px-1 text-[8.5px]">09:15</TableCell>
              <TableCell isHeader align="right" className="py-1 px-1 text-[8.5px]">10:00</TableCell>
              <TableCell isHeader align="right" className="py-1 px-1 text-[8.5px]">11:00</TableCell>
              <TableCell isHeader align="right" className="py-1 px-1 text-[8.5px]">12:00</TableCell>
              <TableCell isHeader align="right" className="py-1 px-1 text-[8.5px]">13:00</TableCell>
              <TableCell isHeader align="right" className="py-1 px-1 text-[8.5px]">14:00</TableCell>
              <TableCell isHeader align="right" className="py-1 px-1 text-[8.5px]">15:00</TableCell>
              <TableCell isHeader align="right" className="border-r border-border font-bold py-1 px-1 text-[8.5px]">Change</TableCell>
            </tr>
          </TableHeader>

          <TableBody>
            {loading ? (
              Array.from({ length: 5 }).map((_, idx) => (
                <TableRow key={idx}>
                  <TableCell className="py-1 px-1.5"><div className="h-3.5 w-12 bg-muted rounded animate-pulse"></div></TableCell>
                  {Array.from({ length: 16 }).map((_, cIdx) => (
                    <TableCell key={cIdx} className="py-1 px-1"><div className="h-3.5 w-8 bg-muted rounded animate-pulse ml-auto"></div></TableCell>
                  ))}
                  <TableCell className="py-1 px-1"><div className="h-3.5 w-8 bg-muted rounded animate-pulse ml-auto"></div></TableCell>
                </TableRow>
              ))
            ) : (
              tableRows.map((row, index) => {
                const strikes = INDEX_STRIKES[selectedIndex] || INDEX_STRIKES["NIFTY 50"];
                const centerIdx = Math.floor(strikes.length / 2);
                const isHighlightedStrike = strikeToHighlight(strikes, row.strike, centerIdx);

                return (
                  <TableRow key={row.strike} isHighlighted={isHighlightedStrike}>

                  {/* Strike Price column */}
                  <TableCell className={cn(
                    "font-bold font-mono border-r border-border/60 py-1 px-1.5 text-[10px]",
                    isHighlightedStrike ? "text-primary text-[11px]" : "text-foreground"
                  )}>
                    {row.strike.toLocaleString("en-IN")}
                  </TableCell>

                  {/* Call Timepoints */}
                  {row.callTimes.map((val, tIdx) => (
                    <TableCell key={tIdx} align="right" className="font-mono text-[10px] text-rose-600 dark:text-rose-400 font-medium py-1 px-1">
                      {val.toFixed(1)}L
                    </TableCell>
                  ))}

                  {/* Call Change */}
                  <TableCell align="right" className="font-mono text-[10px] font-bold text-rose-600 dark:text-rose-400 border-r border-border/60 py-1 px-1">
                    +{row.callChange.toFixed(1)}L (+{row.callChangePct}%)
                  </TableCell>

                  {/* Put Timepoints */}
                  {row.putTimes.map((val, tIdx) => (
                    <TableCell key={tIdx} align="right" className="font-mono text-[10px] text-emerald-600 dark:text-emerald-400 font-medium py-1 px-1">
                      {val.toFixed(1)}L
                    </TableCell>
                  ))}

                  {/* Put Change */}
                  <TableCell align="right" className="font-mono text-[10px] font-bold text-emerald-600 dark:text-emerald-400 border-r border-border/60 py-1 px-1">
                    +{row.putChange.toFixed(1)}L (+{row.putChangePct}%)
                  </TableCell>

                  {/* PCR Ratio */}
                  <TableCell align="right" className="font-mono text-[10px] font-bold text-primary py-1 px-1">
                    {row.pcr.toFixed(2)}
                  </TableCell>
                </TableRow>
              );
            }) )}
          </TableBody>
        </Table>
      </TableContainer>

      {/* Table Footer details */}
      <div className="flex flex-col sm:flex-row items-center justify-between text-[10px] font-bold text-muted-foreground uppercase pt-1 gap-2">
        <div className="flex items-center gap-1">
          <svg className="w-3.5 h-3.5 text-muted-foreground" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
            <path strokeLinecap="round" strokeLinejoin="round" d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" />
          </svg>
          <span>OI data is delayed by 15 mins</span>
        </div>
        <div className="font-mono tracking-wider">
          All values in INR | Lakhs
        </div>
      </div>
    </div>
  );
}
