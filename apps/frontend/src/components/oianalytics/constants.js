// Initial Index details as seen in the image - Removed static mockup data

export const INDEX_STRIKES = {
  "NIFTY 50": [22600, 22700, 22800, 22900, 23000, 23100, 23200],
  "BANK NIFTY": [49400, 49500, 49600, 49700, 49800, 49900, 50000],
  "SENSEX": [75200, 75300, 75400, 75500, 75600, 75700, 75800],
  "INDIA VIX": [12, 13, 14, 15, 16, 17, 18],
  "FINNIFTY": [22400, 22500, 22600, 22700, 22800, 22900, 23000]
};

const generate3MinIntervals = () => {
  const times = [];
  let h = 9;
  let m = 15;
  while (h < 15 || (h === 15 && m <= 36)) {
    times.push(`${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`);
    m += 3;
    if (m >= 60) {
      m = 0;
      h += 1;
    }
  }
  // Final selectable bucket at 15:40 (after 15:36, skip 15:39 per spec)
  times.push("15:40");
  return times;
};

export const INTRADAY_TIMES = generate3MinIntervals();

// Index (on the `times` axis) of the closest bucket at or before `minutes`
// before the bucket at `endIdx`. Used to resolve the "Last X mins" presets.
const getStartIndexForMinutesBefore = (times, endIdx, minutes) => {
  const endTimeStr = times[endIdx];
  if (!endTimeStr) return 0;
  const [endH, endM] = endTimeStr.split(":").map(Number);
  const endMinutes = endH * 60 + endM;
  const targetMinutes = endMinutes - minutes;

  let bestIdx = 0;
  let minDiff = Infinity;
  for (let i = 0; i <= endIdx; i++) {
    const [h, m] = times[i].split(":").map(Number);
    const mins = h * 60 + m;
    const diff = Math.abs(mins - targetMinutes);
    if (diff < minDiff) {
      minDiff = diff;
      bestIdx = i;
    }
  }
  return bestIdx;
};

// The intraday preset windows ("Last 5 mins" … "Full Day") resolved against the
// full session axis, returned as { start, end } clock labels. Both the slider
// (positioning thumbs to the REQUESTED window) and the preset buttons (highlight
// / selection) share this so there is a single source of truth for what a preset
// actually spans.
import { get3MinMarketTo } from "@/lib/market";

export const computePresetRanges = (times, currentTo) => {
  if (!times || times.length === 0) return {};

  const activeTo = currentTo || get3MinMarketTo();
  const maxIdx = times.indexOf(activeTo);
  const endIdx = maxIdx !== -1 ? maxIdx : times.length - 1;
  const endTime = times[endIdx];

  return {
    "Last 5 mins": { start: times[getStartIndexForMinutesBefore(times, endIdx, 5)], end: endTime },
    "Last 10 mins": { start: times[getStartIndexForMinutesBefore(times, endIdx, 10)], end: endTime },
    "Last 15 mins": { start: times[getStartIndexForMinutesBefore(times, endIdx, 15)], end: endTime },
    "Last 30 mins": { start: times[getStartIndexForMinutesBefore(times, endIdx, 30)], end: endTime },
    "Last 1 Hr": { start: times[getStartIndexForMinutesBefore(times, endIdx, 60)], end: endTime },
    "Last 2 Hrs": { start: times[getStartIndexForMinutesBefore(times, endIdx, 120)], end: endTime },
    "Last 3 Hrs": { start: times[getStartIndexForMinutesBefore(times, endIdx, 180)], end: endTime },
    "Full Day": { start: "09:15", end: endTime }
  };
};

/**
 * A picked range as indices on the `times` axis: { start, end, now }.
 * `range` is { preset } or { start, end }; `end: null` (every preset) means "now"
 * and follows `slot`, the newest 3-min slot, which nothing can go past.
 */
export const resolveWindow = (times, range, slot) => {
  const i = times.indexOf(slot);
  const now = Math.max(1, i === -1 ? times.length - 1 : i);
  const end = range.end == null ? now : Math.max(1, Math.min(range.end, now));
  const start = range.preset
    ? times.indexOf(computePresetRanges(times, times[now])[range.preset].start)
    : range.start;
  return { start: Math.max(0, Math.min(start, end - 1)), end, now };
};

// Helper to format values in Lakhs or Crores
export const formatLakhs = (val) => {
  return `${val.toFixed(1)}L`;
};
