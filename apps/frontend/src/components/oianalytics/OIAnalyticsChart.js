import React, { useMemo, useState } from "react";
import {
  ComposedChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ReferenceLine,
  ResponsiveContainer,
} from "recharts";

// ---------------------------------------------------------------------------
// INSTRUMENT CONFIGURATION
// ---------------------------------------------------------------------------
// Each instrument has its own strike interval (bar step), spot price, and —
// critically — its own per-range LABEL step. Bar step and label step are
// always independent: the range selector only changes how many actual
// strikes are plotted; the labelStepPoints only changes how many of those
// bars get an x-axis label. Nothing here is shared/generic between
// instruments on purpose, per the requirement that NIFTY and BANKNIFTY each
// get their own explicit configuration rather than one formula.
// ---------------------------------------------------------------------------
// `rangeConfig` is the single source of truth for how many strike-steps each
// range spans, relative to the instrument's ATM:
//   5   = ATM - 5  strike steps ... ATM + 5  strike steps  -> 11 bars
//   10  = ATM - 10 strike steps ... ATM + 10 strike steps  -> 21 bars
//   15  = ATM - 15 strike steps ... ATM + 15 strike steps  -> 31 bars
//   ALL = the instrument's complete configured half-width  -> 2*half + 1 bars
// Every instrument defines its OWN config; nothing is shared across them.
// ---------------------------------------------------------------------------
const INSTRUMENTS = {
  // `rangeConfig` is the single source of truth for every (instrument, range)
  // combination. It is wholly condition-based — nothing is shared or computed
  // across instruments:
  //   * `half`            → how many strike-steps to plot on EACH side of ATM
  //                         (left = ATM - half … ATM + half = right). This
  //                         drives which bars are drawn.
  //   * `labelStepPoints` → the point interval between X-axis LABELS only. It
  //                         never controls which bars are drawn.
  //   * `strikeStep`      → the point gap between two neighbouring strikes,
  //                         per instrument, so the "difference between two
  //                         strike ranges" is always this instrument's own gap.
  NIFTY: {
    label: "NIFTY",
    strikeStep: 50,
    spot: 24107.5,
    maxHalfWidth: 10, // widest window "Show All" needs = ALL.half
    rangeConfig: {
      5:   { half: 5,  labelStepPoints: 50 },
      10:  { half: 10, labelStepPoints: 50 },
      15:  { half: 7,  labelStepPoints: 100 },
      ALL: { half: 10, labelStepPoints: 250 },
    },
  },
  BANKNIFTY: {
    label: "BANKNIFTY",
    strikeStep: 100,
    spot: 56042.35,
    maxHalfWidth: 10, // widest window "Show All" needs = ALL.half
    rangeConfig: {
      5:   { half: 5,  labelStepPoints: 100 },
      10:  { half: 10, labelStepPoints: 100 },
      15:  { half: 7,  labelStepPoints: 200 },
      ALL: { half: 7,  labelStepPoints: 700 },
    },
  },
  SENSEX: {
    label: "SENSEX",
    strikeStep: 100,
    spot: 81624.2,
    maxHalfWidth: 10, // widest window "Show All" needs = ALL.half
    rangeConfig: {
      5:   { half: 5,  labelStepPoints: 100 },
      10:  { half: 10, labelStepPoints: 100 },
      15:  { half: 7,  labelStepPoints: 200 },
      ALL: { half: 8,  labelStepPoints: 600 },
    },
  },
  FINNIFTY: {
    label: "FINNIFTY",
    strikeStep: 50,
    spot: 23318.75,
    maxHalfWidth: 10, // widest window "Show All" needs = ALL.half
    rangeConfig: {
      5:   { half: 5,  labelStepPoints: 50 },
      10:  { half: 10, labelStepPoints: 50 },
      15:  { half: 7,  labelStepPoints: 100 },
      ALL: { half: 10, labelStepPoints: 250 },
    },
  },
};

// The range selector supports exactly these options.
const RANGE_OPTIONS = ["ALL", 5, 10, 15];

// ---------------------------------------------------------------------------
// Synthetic option-chain OI dataset generator, every strike at the
// instrument's real interval. In production this is replaced by the live
// option-chain feed (callOi / putOi / callOiChange / putOiChange per strike).
// Every `row.index` is the strike's offset from that instrument's ATM, in
// units of its own strikeStep. Bars are ALWAYS plotted by `index`, never by an
// absolute strike price, so no instrument shares another's strike values.
// ---------------------------------------------------------------------------
const SEEDS = { NIFTY: 42, BANKNIFTY: 137, SENSEX: 271, FINNIFTY: 811 };

function buildChain(instrumentKey) {
  const { strikeStep, spot, maxHalfWidth } = INSTRUMENTS[instrumentKey];
  // ATM = nearest available strike to spot, never hard-coded.
  const atm = Math.round(spot / strikeStep) * strikeStep;
  const rows = [];
  let seed = SEEDS[instrumentKey] || 7;
  const rand = () => {
    seed = (seed * 9301 + 49297) % 233280;
    return seed / 233280;
  };
  for (let i = -maxHalfWidth; i <= maxHalfWidth; i++) {
    const strike = atm + i * strikeStep;
    const dist = Math.abs(i);
    const decay = Math.exp(-dist / 9);
    rows.push({
      strike,
      index: i, // strike offset from ATM, in units of strikeStep — drives the label math
      callOi: Math.round(8e5 * decay + rand() * 2e5),
      putOi: Math.round(8e5 * decay + rand() * 2e5),
      isAtm: strike === atm,
    });
  }
  // Bars only ever show magnitude — real OI-change can be negative
  // (unwinding), but the chart never dips below zero.
  rows.forEach((r, i) => {
    const raw = ((i * 37 + 11) % 97) / 97; // deterministic pseudo-variation
    r.callOiChange = Math.round((0.15 + raw * 0.9) * r.callOi * (r.strike >= atm ? 1 : 0.35));
    r.putOiChange = Math.round((0.15 + (1 - raw) * 0.9) * r.putOi * (r.strike <= atm ? 1 : 0.35));
  });
  return { rows, atm };
}

// Build one chain per instrument. ATM is derived per instrument from its own
// spot + strikeStep, so each chain's rows are anchored to its own ATM.
const CHAINS = Object.fromEntries(Object.keys(INSTRUMENTS).map((key) => [key, buildChain(key)]));

function formatOi(v) {
  const abs = Math.abs(v);
  const sign = v < 0 ? "-" : "";
  if (abs >= 1e7) return `${sign}${(abs / 1e7).toFixed(abs % 1e7 === 0 ? 0 : 2)}Cr`;
  if (abs >= 1e5) return `${sign}${(abs / 1e5).toFixed(abs % 1e5 === 0 ? 0 : 2)}L`;
  if (abs >= 1e3) return `${sign}${(abs / 1e3).toFixed(1)}K`;
  return `${sign}${abs}`;
}

// Build the exact set of *labeled* indices for a given range config.
// This never touches which bars are plotted — it only decides which
// x-axis ticks get text underneath them. `targetLabels` is only used to pad
// out to an exact count where the instrument spec calls for one (NIFTY);
// when it's null, the naturally-spaced set is used as-is (BANKNIFTY 15 / ALL /
// SENSEX 15 / ALL).
function computeLabelIndices({ half, labelStepPoints, targetLabels }, strikeStep) {
  const stepIdx = Math.max(1, Math.round(labelStepPoints / strikeStep));
  const set = new Set([0]); // ATM is always labeled
  for (let i = stepIdx; i <= half; i += stepIdx) {
    set.add(i);
    set.add(-i);
  }
  if (targetLabels == null) return set;

  let side = 1;
  while (set.size < targetLabels) {
    const candidate = side * half;
    if (!set.has(candidate)) set.add(candidate);
    else if (!set.has(-candidate)) set.add(-candidate);
    side = -side;
    if (Math.abs(side) > half + 1) break;
  }
  if (set.size > targetLabels) {
    const sorted = [...set].sort((a, b) => Math.abs(a) - Math.abs(b));
    return new Set(sorted.slice(0, targetLabels));
  }
  return set;
}

function CustomTick({ x, y, payload, visibleIndices, atm, strikeStep }) {
  const row = payload.value; // XAxis dataKey is `index`
  if (!visibleIndices.has(row)) return null;
  const strike = atm + row * strikeStep;
  const isAtm = row === 0;
  return (
    <g transform={`translate(${x},${y}) rotate(-35)`}>
      <text
        dy={4}
        dx={-4}
        textAnchor="end"
        fontFamily="ui-sans-serif, system-ui, sans-serif"
        fontSize={11.5}
        fontWeight={isAtm ? 700 : 400}
        fill={isAtm ? "#1F2430" : "#5B6472"}
      >
        {strike.toLocaleString("en-IN")}
      </text>
    </g>
  );
}

function SpotBadge({ viewBox, text }) {
  if (!viewBox) return null;
  const { x, y } = viewBox;
  const w = Math.max(84, text.length * 7 + 22);
  return (
    <g>
      <rect x={x - w / 2} y={y - 30} width={w} height={24} rx={5} fill="#F2F3F5" stroke="#DADDE3" />
      <text x={x} y={y - 13} textAnchor="middle" fontSize={12.5} fontWeight={600} fill="#2A2F3A">
        {text}
      </text>
    </g>
  );
}

function CustomTooltip({ active, payload }) {
  if (!active || !payload || !payload.length) return null;
  const row = payload[0].payload;
  return (
    <div
      style={{
        background: "#FFFFFF",
        border: "1px solid #E3E5EA",
        borderRadius: 8,
        padding: "10px 13px",
        fontFamily: "ui-sans-serif, system-ui, sans-serif",
        fontSize: 12.5,
        color: "#2A2F3A",
        boxShadow: "0 4px 14px rgba(20,24,33,0.08)",
        minWidth: 160,
      }}
    >
      <div style={{ marginBottom: 6, color: "#8A93A3", fontWeight: 600 }}>
        {row.strike.toLocaleString("en-IN")}
        {row.isAtm ? " · ATM" : ""}
      </div>
      <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 3 }}>
        <span style={{ color: "#2FBF71" }}>Put OI chg</span>
        <span style={{ fontWeight: 600 }}>{formatOi(row.putOiChange)}</span>
      </div>
      <div style={{ display: "flex", justifyContent: "space-between" }}>
        <span style={{ color: "#EF6A5F" }}>Call OI chg</span>
        <span style={{ fontWeight: 600 }}>{formatOi(row.callOiChange)}</span>
      </div>
    </div>
  );
}

export default function OIAnalyticsChart() {
  const [instrumentKey, setInstrumentKey] = useState("NIFTY");
  const [range, setRange] = useState(5);

  // -------------------------------------------------------------------
  // CONDITION-BASED INSTRUMENT CONFIG: EVERYTHING flows from the currently
  // selected instrument + range. Switching instrument automatically picks up
  // the NEW instrument's strikeStep, ATM, and rangeConfig — the previous
  // instrument's strike values are never reused.
  // -------------------------------------------------------------------
  const instrument = INSTRUMENTS[instrumentKey];
  const chain = CHAINS[instrumentKey];
  const { atm } = chain;
  const config = instrument.rangeConfig[range];

  // -------------------------------------------------------------------
  // DATA (bars): every actual strike in the range, by the ATM-relative `index`
  // against this instrument's config.half. Nothing is filtered by absolute
  // strike price, nothing is aggregated, and no bar is dropped because its
  // x-axis label happens to be hidden.
  //
  //   data = allRows.filter(row => row.index >= -config.half
  //                          && row.index <=  config.half)
  // -------------------------------------------------------------------
  const data = useMemo(() => {
    const allRows = chain.rows;
    return allRows.filter((row) => row.index >= -config.half && row.index <= config.half);
  }, [chain, config]);

  // -------------------------------------------------------------------
  // LABELS (x-axis): computed per this instrument's own label-step config
  // — count and spacing never affect which bars are drawn.
  // -------------------------------------------------------------------
  const visibleIndices = useMemo(
    () => computeLabelIndices(config, instrument.strikeStep),
    [config, instrument.strikeStep]
  );

  // Label count per range, derived from the instrument's own config — used only
  // for the footer readout. `targetLabels` was removed from the config, so the
  // count is always the naturally-spaced set of label indices.
  const labelCountFor = (r) => computeLabelIndices(instrument.rangeConfig[r], instrument.strikeStep).size;

  const barCount = data.length;
  const barCategoryGapPct = barCount > 30 ? 20 : barCount > 15 ? 28 : 38;

  return (
    <div
      style={{
        background: "#FFFFFF",
        minHeight: "100%",
        padding: "22px 24px 20px",
        fontFamily: "ui-sans-serif, system-ui, sans-serif",
        color: "#2A2F3A",
        borderRadius: 12,
        border: "1px solid #EDEEF1",
      }}
    >
      {/* Header */}
      <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", marginBottom: 2, flexWrap: "wrap", gap: 12 }}>
        <div>
          <div style={{ fontSize: 15, fontWeight: 600, color: "#1F2430" }}>Call / Put OI Change</div>
          <div style={{ fontSize: 11.5, color: "#8A93A3", marginTop: 3 }}>
            {instrument.label} spot {instrument.spot.toLocaleString("en-IN")} · ATM {atm.toLocaleString("en-IN")} ·
            strike step {instrument.strikeStep}
          </div>
        </div>

        {/* Instrument switcher */}
        <div style={{ display: "flex", gap: 4, background: "#F2F3F5", borderRadius: 8, padding: 3 }}>
          {Object.keys(INSTRUMENTS).map((key) => {
            const active = instrumentKey === key;
            return (
              <button
                key={key}
                onClick={() => setInstrumentKey(key)}
                style={{
                  fontSize: 12,
                  fontWeight: 600,
                  padding: "6px 12px",
                  borderRadius: 6,
                  border: "none",
                  background: active ? "#FFFFFF" : "transparent",
                  color: active ? "#1F2430" : "#8A93A3",
                  boxShadow: active ? "0 1px 3px rgba(20,24,33,0.12)" : "none",
                  cursor: "pointer",
                }}
              >
                {INSTRUMENTS[key].label}
              </button>
            );
          })}
        </div>
      </div>

      {/* Strike range selector — exactly 4 options */}
      <div style={{ display: "flex", gap: 6, margin: "16px 0 6px" }}>
        {RANGE_OPTIONS.map((opt) => {
          const active = range === opt;
          return (
            <button
              key={opt}
              onClick={() => setRange(opt)}
              style={{
                fontFamily: "ui-sans-serif, system-ui, sans-serif",
                fontSize: 12,
                fontWeight: 600,
                padding: "6px 14px",
                borderRadius: 16,
                border: active ? "1px solid #3B6EF6" : "1px solid #DFE2E8",
                background: active ? "#3B6EF6" : "#FFFFFF",
                color: active ? "#FFFFFF" : "#5B6472",
                cursor: "pointer",
                transition: "all 0.15s ease",
              }}
            >
              {opt === "ALL" ? "Show All" : opt}
            </button>
          );
        })}
      </div>

      {/* Chart */}
      <div style={{ width: "100%", height: 460 }}>
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart
            data={data}
            margin={{ top: 34, right: 16, left: 4, bottom: 24 }}
            barGap={2}
            barCategoryGap={`${barCategoryGapPct}%`}
          >
            <CartesianGrid stroke="#EEF0F3" vertical={false} />
            <XAxis
              dataKey="index"
              tickLine={false}
              axisLine={{ stroke: "#E3E5EA" }}
              interval={0}
              tick={<CustomTick visibleIndices={visibleIndices} atm={atm} strikeStep={instrument.strikeStep} />}
              height={54}
            />
            <YAxis
              tickFormatter={formatOi}
              tick={{ fill: "#8A93A3", fontSize: 11 }}
              tickLine={false}
              axisLine={false}
              width={52}
              label={{ value: "Call / Put OI Change", angle: -90, position: "insideLeft", fill: "#8A93A3", fontSize: 11.5, dx: -6 }}
            />
            <Tooltip content={<CustomTooltip />} cursor={{ fill: "rgba(59,110,246,0.05)" }} />
            <ReferenceLine
              x={0}
              stroke="#1F2430"
              strokeDasharray="3 3"
              strokeWidth={1.3}
              label={<SpotBadge text={`${instrument.label} ${instrument.spot.toLocaleString("en-IN")}`} />}
            />
            <Bar dataKey="putOiChange" name="Put OI chg" fill="#48C97C" radius={[2, 2, 0, 0]} isAnimationActive={false} />
            <Bar dataKey="callOiChange" name="Call OI chg" fill="#EF6A5F" radius={[2, 2, 0, 0]} isAnimationActive={false} />
          </ComposedChart>
        </ResponsiveContainer>
      </div>

      {/* Legend */}
      <div style={{ display: "flex", justifyContent: "center", gap: 22, fontSize: 12.5, marginTop: 4 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <span style={{ width: 10, height: 10, borderRadius: "50%", background: "#48C97C", display: "inline-block" }} />
          <span style={{ color: "#5B6472" }}>Put OI chg</span>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <span style={{ width: 10, height: 10, borderRadius: "50%", background: "#EF6A5F", display: "inline-block" }} />
          <span style={{ color: "#5B6472" }}>Call OI chg</span>
        </div>
      </div>

      <div style={{ marginTop: 10, fontSize: 10.5, color: "#A6ADB8", lineHeight: 1.6 }}>
        {instrument.label}: 5 → {2 * instrument.rangeConfig[5].half + 1} bars / {labelCountFor(5)} labels (~
        {instrument.rangeConfig[5].labelStepPoints}pt) · 10 → {2 * instrument.rangeConfig[10].half + 1} bars /{" "}
        {labelCountFor(10)} labels (~{instrument.rangeConfig[10].labelStepPoints}pt) · 15 →{" "}
        {2 * instrument.rangeConfig[15].half + 1} bars / {labelCountFor(15)} labels (~
        {instrument.rangeConfig[15].labelStepPoints}pt) · Show All → {2 * instrument.rangeConfig.ALL.half + 1} bars (~
        {labelCountFor("ALL")} labels, {instrument.rangeConfig.ALL.labelStepPoints}pt). Hiding a label never removes, merges, or modifies its OI bar.
      </div>
    </div>
  );
}
