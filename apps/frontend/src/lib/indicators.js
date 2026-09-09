"use client";

/**
 * Pure indicator math + live candle folding for the stock chart.
 *
 * All functions are stateless: given an ordered candle array they return arrays
 * aligned to it (leading `null`s where an indicator has no value yet), so a
 * chart can map them straight onto the candle time axis.
 *
 * Times are UNIX epoch seconds of the IST wall-clock bucket start (exactly what
 * GET /api/candles/{symbol} returns), so bucket arithmetic below is done in IST
 * (UTC+05:30, no DST) using UTC components + 330 minutes.
 */

export const MARKET_OPEN_IST_MIN = 9 * 60 + 15; // 09:15

/**
 * "YYYY-MM-DD" trading-date of a candle epoch, matching the backend's IST
 * `trade_date`. Market hours (09:15-15:30 IST = 03:45-10:00 UTC) never cross the
 * UTC date boundary, so UTC components equal the IST calendar date here.
 */
export function candleDateStr(epochSec) {
  const d = new Date(epochSec * 1000);
  const m = String(d.getUTCMonth() + 1).padStart(2, "0");
  const day = String(d.getUTCDate()).padStart(2, "0");
  return `${d.getUTCFullYear()}-${m}-${day}`;
}

/**
 * Bucket-start epoch (UNIX seconds) for a 1-minute candle given a timeframe in
 * minutes, anchored at 09:15 IST. E.g. 09:17 with tf 5m -> 09:15. IST is a
 * fixed UTC+05:30 offset (no DST), so the math is done on UTC components.
 */
export function bucketTimeOfMinute(epochSec, tfMinutes) {
  const d = new Date(epochSec * 1000);
  const dayStart = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate()) / 1000;
  const istMin = d.getUTCHours() * 60 + d.getUTCMinutes() + 330;
  const idx = Math.max(0, Math.floor((istMin - MARKET_OPEN_IST_MIN) / tfMinutes));
  const bucketIstMin = MARKET_OPEN_IST_MIN + idx * tfMinutes;
  return dayStart + (bucketIstMin - 330) * 60;
}

/**
 * Fold a closed 1-minute candle into an aggregated candle array for `tfMinutes`.
 * Returns a NEW array (or the same reference when the update is stale/older
 * than the last bar). The incoming minute is merged into the last bucket when
 * they share a bucket start, otherwise appended as a fresh bar.
 */
export function applyLiveCandle(candles, live, tfMinutes) {
  if (!live) return candles;
  const bucketTime = bucketTimeOfMinute(live.time, tfMinutes);
  if (!candles.length) {
    // Seed an empty chart from the first live minute (history was empty or 404'd,
    // e.g. the first minute after 09:15 before anything is persisted).
    return [
      {
        time: bucketTime,
        open: live.open,
        high: live.high,
        low: live.low,
        close: live.close,
        volume: live.volume,
      },
    ];
  }
  const last = candles[candles.length - 1];
  if (bucketTime < last.time) return candles; // stale / out of order
  const merged = candles.slice();
  if (bucketTime === last.time) {
    merged[merged.length - 1] = {
      time: last.time,
      open: last.open,
      high: Math.max(last.high, live.high),
      low: Math.min(last.low, live.low),
      close: live.close,
      volume: last.volume + live.volume,
    };
  } else {
    merged.push({
      time: bucketTime,
      open: live.open,
      high: live.high,
      low: live.low,
      close: live.close,
      volume: live.volume,
    });
  }
  return merged;
}

function fill(values, count) {
  const out = new Array(count).fill(null);
  for (let i = 0; i < values.length; i += 1) out[i] = values[i];
  return out;
}

/** Simple moving average. Returns `null` until `period` closes are seen. */
export function sma(values, period) {
  const out = new Array(values.length).fill(null);
  if (period <= 0 || values.length < period) return out;
  let sum = 0;
  for (let i = 0; i < values.length; i += 1) {
    sum += values[i];
    if (i >= period) sum -= values[i - period];
    if (i >= period - 1) out[i] = sum / period;
  }
  return out;
}

/** Exponential moving average (smoothed from the first close). */
export function ema(values, period) {
  const out = new Array(values.length).fill(null);
  if (period <= 0 || values.length === 0) return out;
  const k = 2 / (period + 1);
  let prev = values[0];
  out[0] = prev;
  for (let i = 1; i < values.length; i += 1) {
    prev = values[i] * k + prev * (1 - k);
    out[i] = prev;
  }
  return out;
}

/** RSI (Wilder's smoothing). Returns `null` until `period` deltas exist. */
export function rsi(closes, period = 14) {
  const out = new Array(closes.length).fill(null);
  if (closes.length <= period) return out;
  let gain = 0;
  let loss = 0;
  for (let i = 1; i <= period; i += 1) {
    const diff = closes[i] - closes[i - 1];
    if (diff >= 0) gain += diff;
    else loss -= diff;
  }
  let avgGain = gain / period;
  let avgLoss = loss / period;
  out[period] = avgLoss === 0 ? 100 : 100 - 100 / (1 + avgGain / avgLoss);
  for (let i = period + 1; i < closes.length; i += 1) {
    const diff = closes[i] - closes[i - 1];
    gain = Math.max(diff, 0);
    loss = Math.max(-diff, 0);
    avgGain = (avgGain * (period - 1) + gain) / period;
    avgLoss = (avgLoss * (period - 1) + loss) / period;
    out[i] = avgLoss === 0 ? 100 : 100 - 100 / (1 + avgGain / avgLoss);
  }
  return out;
}

/** MACD(12,26,9) -> { line, signal, histogram }. */
export function macd(closes, fast = 12, slow = 26, signalPeriod = 9) {
  const line = new Array(closes.length).fill(null);
  const signal = new Array(closes.length).fill(null);
  const histogram = new Array(closes.length).fill(null);
  if (closes.length < slow) return { line, signal, histogram };
  const emaFast = ema(closes, fast);
  const emaSlow = ema(closes, slow);
  for (let i = 0; i < closes.length; i += 1) {
    if (emaFast[i] != null && emaSlow[i] != null) line[i] = emaFast[i] - emaSlow[i];
  }
  const firstLine = line.findIndex((v) => v != null);
  if (firstLine >= 0) {
    let prev = line[firstLine];
    signal[firstLine] = prev;
    const k = 2 / (signalPeriod + 1);
    for (let i = firstLine + 1; i < closes.length; i += 1) {
      if (line[i] == null) continue;
      prev = line[i] * k + prev * (1 - k);
      signal[i] = prev;
    }
    for (let i = 0; i < closes.length; i += 1) {
      if (line[i] != null && signal[i] != null) histogram[i] = line[i] - signal[i];
    }
  }
  return { line, signal, histogram };
}

/** Cumulative session VWAP over the candle array. */
export function vwap(candles) {
  const out = new Array(candles.length).fill(null);
  let cumPv = 0;
  let cumV = 0;
  for (let i = 0; i < candles.length; i += 1) {
    const c = candles[i];
    const typical = (c.high + c.low + c.close) / 3;
    const vol = c.volume || 0;
    cumPv += typical * vol;
    cumV += vol;
    out[i] = cumV > 0 ? cumPv / cumV : null;
  }
  return out;
}

/** Map a values array aligned to candles into { time, value } series data. */
export function toLineData(candles, values) {
  const out = [];
  for (let i = 0; i < candles.length; i += 1) {
    if (values[i] != null) out.push({ time: candles[i].time, value: values[i] });
  }
  return out;
}
