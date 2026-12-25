"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  CandlestickSeries,
  ColorType,
  createChart,
  CrosshairMode,
  HistogramSeries,
  LineSeries,
  LineStyle,
} from "lightweight-charts";

import { apiGet } from "@/lib/api";
import {
  applyLiveCandle,
  candleDateStr,
  ema,
  macd,
  rsi,
  sma,
  toLineData,
  vwap,
} from "@/lib/indicators";
import { useTheme } from "@/lib/ThemeContext";
import { cn } from "@/lib/utils";
import { useChartSocketConnected, useLiveCandles } from "@/hooks/useCandleSeries";

const TIMEFRAMES = [
  { label: "1m", minutes: 1 },
  { label: "3m", minutes: 3 },
  { label: "5m", minutes: 5 },
  { label: "15m", minutes: 15 },
  { label: "30m", minutes: 30 },
  { label: "1H", minutes: 60 },
];

const TF_MINUTES = Object.fromEntries(TIMEFRAMES.map((t) => [t.label, t.minutes]));

const PALETTES = {
  dark: {
    background: "#131722",
    text: "#d1d4dc",
    grid: "rgba(42, 46, 57, 0.35)",
    up: "#26a69a",
    down: "#ef5350",
    volUp: "rgba(38, 166, 154, 0.45)",
    volDown: "rgba(239, 83, 80, 0.45)",
  },
  light: {
    background: "#ffffff",
    text: "#131722",
    grid: "rgba(42, 46, 57, 0.08)",
    up: "#089981",
    down: "#f23645",
    volUp: "rgba(8, 153, 129, 0.4)",
    volDown: "rgba(242, 54, 69, 0.4)",
  },
};

const LINE_COLORS = {
  vwap: "#f7931a",
  sma20: "#42a5f5",
  sma50: "#ab47bc",
  ema20: "#ffb300",
  ema50: "#ec407a",
  rsi: "#7e57c2",
  macdLine: "#2962ff",
  macdSignal: "#ff6d00",
};

const INDICATOR_DEFS = [
  { id: "vwap", label: "VWAP", pane: 0, default: true },
  { id: "sma", label: "SMA 20/50", pane: 0, default: true },
  { id: "ema", label: "EMA 20/50", pane: 0, default: false },
  { id: "rsi", label: "RSI", pane: 2, default: true },
  { id: "macd", label: "MACD", pane: 3, default: true },
];

function fmtPrice(v) {
  if (v == null || Number.isNaN(v)) return "—";
  return Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function fmtVol(v) {
  if (v == null) return "—";
  if (v >= 1e7) return `${(v / 1e7).toFixed(2)} Cr`;
  if (v >= 1e5) return `${(v / 1e5).toFixed(2)} L`;
  if (v >= 1e3) return `${(v / 1e3).toFixed(1)} K`;
  return String(Math.round(v));
}

function fmtTime(epochSec) {
  if (epochSec == null) return "—";
  const d = new Date(epochSec * 1000);
  return d.toLocaleTimeString("en-IN", {
    hour: "2-digit",
    minute: "2-digit",
    timeZone: "UTC",
  });
}

export function StockChart({ symbol, timeframe = "5m", onTimeframeChange }) {
  const { theme } = useTheme();
  const palette = theme === "dark" ? PALETTES.dark : PALETTES.light;

  const containerRef = useRef(null);
  const legendRef = useRef(null);
  const chartRef = useRef(null);
  const candleSeriesRef = useRef(null);
  const volumeSeriesRef = useRef(null);
  const rsiSeriesRef = useRef(null);
  const macdSeriesRef = useRef(null);
  const macdSignalRef = useRef(null);
  const macdHistRef = useRef(null);
  const indSeriesRef = useRef({}); // id -> LineSeries (vwap/sma/ema)
  const priceLineRef = useRef([]);
  const shouldFitRef = useRef(true);
  // Highest 1-minute epoch already folded in. Live merges are idempotent per
  // minute: the feed re-emits corrected/backfilled minutes, and the first push
  // after a fetch can overlap history's last bucket -- both would otherwise
  // double-count volume. ponytail: monotonic guard; drops legit late OHLC
  // corrections too, acceptable for a chart. Seeded from history on load.
  const lastMinuteRef = useRef(0);
  // Trading date currently on screen (backend `trade_date`). May be a previous
  // session until today's feed produces its first candle; when a live candle
  // dated after this arrives, we drop the stale session and start today fresh.
  const shownDateRef = useRef(null);

  const [candles, setCandles] = useState([]);
  const [meta, setMeta] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [indicatorsOn, setIndicatorsOn] = useState(() =>
    Object.fromEntries(INDICATOR_DEFS.map((d) => [d.id, d.default]))
  );

  const candlesRef = useRef(candles);
  const metaRef = useRef(meta);
  const indicatorsOnRef = useRef(indicatorsOn);

  useEffect(() => {
    candlesRef.current = candles;
    metaRef.current = meta;
    indicatorsOnRef.current = indicatorsOn;
  });

  const tfMinutes = TF_MINUTES[timeframe] || 5;
  const connected = useChartSocketConnected();

  // ---- load history on symbol / timeframe change ---------------------------
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError("");
    setCandles([]);
    setMeta(null);
    shouldFitRef.current = true;

    apiGet(`/api/candles/${encodeURIComponent(symbol)}?tf=${timeframe}`)
      .then((data) => {
        if (cancelled) return;
        const arr = Array.isArray(data.candles) ? data.candles : [];
        setMeta(data);
        setCandles(arr);
        shownDateRef.current = data.trade_date || null;
        // Reject live minutes already counted in this (possibly re-aggregated)
        // history; the last bucket start is a safe lower bound.
        lastMinuteRef.current = arr.length ? arr[arr.length - 1].time : 0;
      })
      .catch((err) => {
        if (cancelled) return;
        setError(err?.message || "Could not load candles for this stock.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [symbol, timeframe]);

  // ---- fold live 1-minute closes into the current timeframe ---------------
  const handleLiveCandle = (live) => {
    if (!live) return;
    const liveDate = candleDateStr(live.time);
    const shown = shownDateRef.current;
    // A candle dated before what's on screen is stale; ignore it.
    if (shown && liveDate < shown) return;
    // First candle of a newer session (we were showing the previous trading
    // day): flip to today, discarding the stale bars and their markers.
    const flipped = shown != null && liveDate > shown;
    if (flipped) {
      shownDateRef.current = liveDate;
      lastMinuteRef.current = 0;
      setMeta((m) => ({
        ...(m || {}),
        trade_date: liveDate,
        is_previous_session: false,
        prev_day: null,
        opening_range: null,
      }));
    }
    if (live.time <= lastMinuteRef.current) return; // already folded in
    lastMinuteRef.current = live.time;
    const wasEmpty = candlesRef.current.length === 0;
    setCandles((prev) => {
      const base = flipped ? [] : prev;
      const next = applyLiveCandle(base, live, tfMinutes);
      return next === prev ? prev : next;
    });
    if (wasEmpty || flipped) setError(""); // live feed seeded/replaced the chart
  };
  useLiveCandles(symbol, handleLiveCandle);

  // ---- build the chart once -------------------------------------------------
  useEffect(() => {
    const container = containerRef.current;
    if (!container) return undefined;

    const chart = createChart(container, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: palette.background },
        textColor: palette.text,
        fontSize: 11,
      },
      grid: {
        vertLines: { color: palette.grid },
        horzLines: { color: palette.grid },
      },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: palette.grid, scaleMargins: { top: 0.08, bottom: 0.08 } },
      timeScale: {
        borderColor: palette.grid,
        timeVisible: true,
        secondsVisible: false,
        rightOffset: 8,
        barSpacing: 7,
      },
      localization: {
        priceFormatter: (p) => fmtPrice(p),
      },
    });
    chartRef.current = chart;

    // panes: 0 = price, 1 = volume, 2 = RSI, 3 = MACD
    chart.addPane();
    chart.addPane();
    chart.addPane();
    chart.panes()[0].setStretchFactor(1.0);
    chart.panes()[1].setStretchFactor(0.3);
    chart.panes()[2].setStretchFactor(0.24);
    chart.panes()[3].setStretchFactor(0.3);

    const candleSeries = chart.addSeries(
      CandlestickSeries,
      {
        upColor: palette.up,
        downColor: palette.down,
        borderUpColor: palette.up,
        borderDownColor: palette.down,
        wickUpColor: palette.up,
        wickDownColor: palette.down,
      },
      0
    );
    candleSeriesRef.current = candleSeries;

    const volumeSeries = chart.addSeries(
      HistogramSeries,
      { priceFormat: { type: "volume" }, priceScaleId: "volume", lastValueVisible: false },
      1
    );
    chart.panes()[1].priceScale("volume").applyOptions({ scaleMargins: { top: 0.05, bottom: 0 } });
    volumeSeriesRef.current = volumeSeries;

    const rsiSeries = chart.addSeries(
      LineSeries,
      {
        color: LINE_COLORS.rsi,
        lineWidth: 2,
        lastValueVisible: true,
        priceLineVisible: false,
        autoscaleInfoProvider: () => ({ priceRange: { minValue: 0, maxValue: 100 } }),
      },
      2
    );
    rsiSeriesRef.current = rsiSeries;
    rsiSeries.createPriceLine({ price: 70, color: "rgba(239,83,80,0.4)", lineWidth: 1, lineStyle: LineStyle.Dotted, title: "OB", axisLabelVisible: false });
    rsiSeries.createPriceLine({ price: 30, color: "rgba(38,166,154,0.4)", lineWidth: 1, lineStyle: LineStyle.Dotted, title: "OS", axisLabelVisible: false });
    rsiSeries.createPriceLine({ price: 50, color: "rgba(128,128,128,0.25)", lineWidth: 1, lineStyle: LineStyle.Dashed, title: "", axisLabelVisible: false });

    const macdHist = chart.addSeries(HistogramSeries, { priceScaleId: "macd", lastValueVisible: false }, 3);
    const macdLine = chart.addSeries(LineSeries, { color: LINE_COLORS.macdLine, lineWidth: 1.5, priceScaleId: "macd" }, 3);
    const macdSignal = chart.addSeries(LineSeries, { color: LINE_COLORS.macdSignal, lineWidth: 1.5, priceScaleId: "macd" }, 3);
    macdHistRef.current = macdHist;
    macdSeriesRef.current = macdLine;
    macdSignalRef.current = macdSignal;

    INDICATOR_DEFS.filter((d) => d.pane === 0).forEach((d) => {
      if (d.id === "vwap") {
        indSeriesRef.current.vwap = chart.addSeries(
          LineSeries,
          { color: LINE_COLORS.vwap, lineWidth: 2, priceLineVisible: false },
          0
        );
      } else if (d.id === "sma") {
        indSeriesRef.current.sma20 = chart.addSeries(LineSeries, { color: LINE_COLORS.sma20, lineWidth: 1.5, priceLineVisible: false }, 0);
        indSeriesRef.current.sma50 = chart.addSeries(LineSeries, { color: LINE_COLORS.sma50, lineWidth: 1.5, priceLineVisible: false }, 0);
      } else if (d.id === "ema") {
        indSeriesRef.current.ema20 = chart.addSeries(LineSeries, { color: LINE_COLORS.ema20, lineWidth: 1.5, priceLineVisible: false }, 0);
        indSeriesRef.current.ema50 = chart.addSeries(LineSeries, { color: LINE_COLORS.ema50, lineWidth: 1.5, priceLineVisible: false }, 0);
      }
    });

    // Crosshair legend
    chart.subscribeCrosshairMove((param) => {
      const legend = legendRef.current;
      if (!legend) return;
      const candleData = param && param.seriesData ? param.seriesData.get(candleSeries) : undefined;
      const time = param && param.time != null ? param.time : undefined;
      const rsiVal = param && param.seriesData ? param.seriesData.get(rsiSeries)?.value : undefined;
      const macdVal = param && param.seriesData ? param.seriesData.get(macdLine)?.value : undefined;
      const sigVal = param && param.seriesData ? param.seriesData.get(macdSignal)?.value : undefined;
      legend.innerHTML = renderLegend(candleData, time, rsiVal, macdVal, sigVal);
    });

    renderAll();

    return () => {
      chart.remove();
      chartRef.current = null;
      candleSeriesRef.current = null;
      volumeSeriesRef.current = null;
      rsiSeriesRef.current = null;
      macdSeriesRef.current = null;
      macdSignalRef.current = null;
      macdHistRef.current = null;
      indSeriesRef.current = {};
      priceLineRef.current = [];
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ---- theme + series color sync --------------------------------------------
  useEffect(() => {
    const chart = chartRef.current;
    const candleSeries = candleSeriesRef.current;
    const volumeSeries = volumeSeriesRef.current;
    if (!chart || !candleSeries) return;
    chart.applyOptions({
      layout: {
        background: { type: ColorType.Solid, color: palette.background },
        textColor: palette.text,
      },
      grid: {
        vertLines: { color: palette.grid },
        horzLines: { color: palette.grid },
      },
      rightPriceScale: { borderColor: palette.grid },
      timeScale: { borderColor: palette.grid },
    });
    candleSeries.applyOptions({
      upColor: palette.up,
      downColor: palette.down,
      borderUpColor: palette.up,
      borderDownColor: palette.down,
      wickUpColor: palette.up,
      wickDownColor: palette.down,
    });
    if (volumeSeries) {
      volumeSeries.applyOptions({
        color: palette.up,
      });
    }
    renderAll();
  }, [theme]); // eslint-disable-line react-hooks/exhaustive-deps

  // ---- data render (candles + indicators + price lines) ---------------------
  function renderAll() {
    const chart = chartRef.current;
    const candleSeries = candleSeriesRef.current;
    const volumeSeries = volumeSeriesRef.current;
    if (!chart || !candleSeries) return;

    const cur = candlesRef.current;
    const curMeta = metaRef.current;
    const toggles = indicatorsOnRef.current;

    if (cur.length === 0) {
      candleSeries.setData([]);
      if (volumeSeries) volumeSeries.setData([]);
      return;
    }

    candleSeries.setData(cur.map((c) => ({
      time: c.time,
      open: c.open,
      high: c.high,
      low: c.low,
      close: c.close,
    })));

    if (volumeSeries) {
      volumeSeries.setData(
        cur.map((c) => ({
          time: c.time,
          value: c.volume,
          color: c.close >= c.open ? palette.volUp : palette.volDown,
        }))
      );
    }

    // Price lines: prev-day high/low + opening range
    for (const line of priceLineRef.current) {
      try {
        line.applyOptions({ visible: false });
        candleSeries.removePriceLine(line);
      } catch (err) {
        /* already removed */
      }
    }
    priceLineRef.current = [];
    if (curMeta) {
      const addLine = (price, color, title, style) => {
        if (price == null || Number.isNaN(price)) return;
        priceLineRef.current.push(
          candleSeries.createPriceLine({
            price,
            color,
            lineWidth: 1,
            lineStyle: style || LineStyle.Dashed,
            axisLabelVisible: true,
            title: title || "",
          })
        );
      };
      if (curMeta.prev_day) {
        addLine(curMeta.prev_day.high, "rgba(242,54,69,0.75)", "Prev High", LineStyle.Dashed);
        addLine(curMeta.prev_day.low, "rgba(38,166,154,0.75)", "Prev Low", LineStyle.Dashed);
      }
      if (curMeta.opening_range) {
        addLine(curMeta.opening_range.high, "rgba(244,143,177,0.8)", "OR High", LineStyle.Dotted);
        addLine(curMeta.opening_range.low, "rgba(128,222,234,0.8)", "OR Low", LineStyle.Dotted);
      }
    }

    // Indicators
    const closes = cur.map((c) => c.close);
    if (toggles.vwap && indSeriesRef.current.vwap) {
      indSeriesRef.current.vwap.setData(toLineData(cur, vwap(cur)));
    } else if (indSeriesRef.current.vwap) {
      indSeriesRef.current.vwap.setData([]);
    }
    if (toggles.sma && indSeriesRef.current.sma20) {
      indSeriesRef.current.sma20.setData(toLineData(cur, sma(closes, 20)));
      indSeriesRef.current.sma50.setData(toLineData(cur, sma(closes, 50)));
    } else if (indSeriesRef.current.sma20) {
      indSeriesRef.current.sma20.setData([]);
      indSeriesRef.current.sma50.setData([]);
    }
    if (toggles.ema && indSeriesRef.current.ema20) {
      indSeriesRef.current.ema20.setData(toLineData(cur, ema(closes, 20)));
      indSeriesRef.current.ema50.setData(toLineData(cur, ema(closes, 50)));
    } else if (indSeriesRef.current.ema20) {
      indSeriesRef.current.ema20.setData([]);
      indSeriesRef.current.ema50.setData([]);
    }

    const rsiSeries = rsiSeriesRef.current;
    if (rsiSeries) {
      if (toggles.rsi) {
        rsiSeries.setData(toLineData(cur, rsi(closes, 14)));
        chart.panes()[2].priceScale("right").applyOptions({ visible: true });
      } else {
        rsiSeries.setData([]);
        chart.panes()[2].priceScale("right").applyOptions({ visible: false });
      }
    }

    if (macdHistRef.current && macdSeriesRef.current && macdSignalRef.current) {
      if (toggles.macd) {
        const m = macd(closes);
        macdSeriesRef.current.setData(toLineData(cur, m.line));
        macdSignalRef.current.setData(toLineData(cur, m.signal));
        const histData = [];
        for (let i = 0; i < cur.length; i += 1) {
          if (m.histogram[i] != null) {
            histData.push({
              time: cur[i].time,
              value: m.histogram[i],
              color: m.histogram[i] >= 0 ? palette.volUp : palette.volDown,
            });
          }
        }
        macdHistRef.current.setData(histData);
        chart.panes()[3].priceScale("right").applyOptions({ visible: true });
      } else {
        macdSeriesRef.current.setData([]);
        macdSignalRef.current.setData([]);
        macdHistRef.current.setData([]);
        chart.panes()[3].priceScale("right").applyOptions({ visible: false });
      }
    }

    if (shouldFitRef.current) {
      chart.timeScale().fitContent();
      shouldFitRef.current = false;
    }
  };

  useEffect(() => {
    renderAll();
  }, [candles]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    renderAll();
  }, [indicatorsOn]); // eslint-disable-line react-hooks/exhaustive-deps

  // ---- derived header values -------------------------------------------------
  const lastClose = candles.length ? candles[candles.length - 1].close : null;
  const changePct = useMemo(() => {
    if (!candles.length) return null;
    const base = meta?.opening_range?.open ?? candles[0]?.open;
    if (base == null || base === 0) return null;
    return ((lastClose - base) / base) * 100;
  }, [candles, meta, lastClose]);

  const toggleIndicator = (id) => {
    setIndicatorsOn((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const dayHigh = candles.length ? Math.max(...candles.map((c) => c.high)) : null;
  const dayLow = candles.length ? Math.min(...candles.map((c) => c.low)) : null;

  return (
    <div className="flex flex-col gap-2 min-w-0">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center gap-2 rounded-xl border border-border bg-card p-2 shadow-sm">
        <div className="flex bg-secondary p-0.5 rounded-lg border border-border select-none shrink-0">
          {TIMEFRAMES.map((t) => (
            <button
              key={t.label}
              type="button"
              onClick={() => onTimeframeChange && onTimeframeChange(t.label)}
              className={cn(
                "px-2.5 py-1 text-[10px] font-extrabold rounded-md cursor-pointer transition-all duration-200",
                timeframe === t.label
                  ? "bg-primary text-primary-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground"
              )}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {INDICATOR_DEFS.map((d) => (
            <button
              key={d.id}
              type="button"
              onClick={() => toggleIndicator(d.id)}
              className={cn(
                "px-2 py-1 text-[9px] font-black uppercase tracking-wider rounded-md border cursor-pointer transition-all duration-200",
                indicatorsOn[d.id]
                  ? "bg-indigo-500/10 text-indigo-600 dark:text-indigo-400 border-indigo-500/30"
                  : "bg-secondary/40 text-muted-foreground border-border hover:text-foreground"
              )}
            >
              {d.label}
            </button>
          ))}
        </div>

        <div className="ml-auto flex items-center gap-2">
          {meta?.is_previous_session && (
            <span
              className="text-[9px] font-black uppercase tracking-wider rounded-full px-2 py-1 border bg-amber-500/10 text-amber-600 dark:text-amber-400 border-amber-500/25"
              title={`Showing the last session (${meta.trade_date}) until the next one opens`}
            >
              Prev · {meta.trade_date}
            </span>
          )}
          <span
            className={cn(
              "flex items-center gap-1.5 text-[9px] font-black uppercase tracking-wider rounded-full px-2 py-1 border",
              connected
                ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/25"
                : "bg-rose-500/10 text-rose-600 dark:text-rose-400 border-rose-500/25"
            )}
          >
            <span className={cn("h-1.5 w-1.5 rounded-full", connected ? "bg-emerald-500 animate-pulse" : "bg-rose-500")} />
            {connected ? "Live · 1m" : "Offline"}
          </span>
        </div>
      </div>

      {/* Chart card */}
      <div className="rounded-xl border border-border bg-card shadow-sm p-2 relative">
        {/* Crosshair legend */}
        <div
          ref={legendRef}
          className="mb-1 flex flex-wrap items-center gap-x-3 gap-y-1 px-1.5 py-1 text-[10px] font-mono text-muted-foreground min-h-[22px]"
        >
          <span className="font-black text-foreground uppercase tracking-wider">{symbol}</span>
          <span className="text-foreground font-bold">
            {fmtPrice(lastClose)}
          </span>
          {changePct != null && (
            <span className={cn("font-bold", changePct >= 0 ? "text-emerald-600 dark:text-emerald-400" : "text-rose-600 dark:text-rose-400")}>
              {changePct >= 0 ? "+" : ""}
              {changePct.toFixed(2)}%
            </span>
          )}
          {meta?.prev_day && (
            <span>
              Prev <b>{fmtPrice(meta.prev_day.high)}</b> / <b>{fmtPrice(meta.prev_day.low)}</b>
            </span>
          )}
          <span className="ml-auto">
            H <b className="text-emerald-600 dark:text-emerald-400">{fmtPrice(dayHigh)}</b>{" "}
            L <b className="text-rose-600 dark:text-rose-400">{fmtPrice(dayLow)}</b>
          </span>
        </div>

        <div ref={containerRef} className="w-full h-[520px] md:h-[560px] rounded-lg overflow-hidden relative" />

        {loading && (
          <div className="absolute inset-0 flex items-center justify-center bg-background/60 backdrop-blur-[1px] z-10">
            <div className="flex flex-col items-center gap-2">
              <div className="animate-spin rounded-full h-8 w-8 border-2 border-primary border-t-transparent" />
              <span className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground">
                Loading {symbol} {timeframe}…
              </span>
            </div>
          </div>
        )}

        {!loading && error && (
          <div className="absolute inset-0 flex items-center justify-center z-10">
            <div className="text-center max-w-sm px-4">
              <p className="text-sm font-bold text-rose-600 dark:text-rose-400">No chart data</p>
              <p className="mt-1 text-xs text-muted-foreground">{error}</p>
              <p className="mt-1 text-[10px] text-muted-foreground/70">
                Charts are available during market hours (09:15–15:30 IST) for the current trading day.
              </p>
            </div>
          </div>
        )}

        {!loading && !error && candles.length === 0 && (
          <div className="absolute inset-0 flex items-center justify-center z-10">
            <p className="text-xs font-bold text-muted-foreground">No candles yet for today.</p>
          </div>
        )}
      </div>
    </div>
  );
}

function renderLegend(candleData, time, rsiVal, macdVal, sigVal) {
  if (!candleData || time == null) {
    return `<span class="text-muted-foreground/50">Hover the chart for OHLC details</span>`;
  }
  const up = candleData.close >= candleData.open;
  const col = up ? "text-emerald-600 dark:text-emerald-400" : "text-rose-600 dark:text-rose-400";
  const parts = [
    `<span>${fmtTime(time)}</span>`,
    `<span>O <b>${fmtPrice(candleData.open)}</b></span>`,
    `<span>H <b class="${col}">${fmtPrice(candleData.high)}</b></span>`,
    `<span>L <b class="${col}">${fmtPrice(candleData.low)}</b></span>`,
    `<span>C <b class="${col}">${fmtPrice(candleData.close)}</b></span>`,
    `<span>Vol <b>${fmtVol(candleData.volume)}</b></span>`,
  ];
  if (rsiVal != null) parts.push(`<span>RSI <b class="${rsiVal >= 70 ? "text-rose-500" : rsiVal <= 30 ? "text-emerald-500" : ""}">${rsiVal.toFixed(2)}</b></span>`);
  if (macdVal != null) parts.push(`<span>MACD <b>${macdVal.toFixed(2)}</b></span>`);
  if (sigVal != null) parts.push(`<span>Sig <b>${sigVal.toFixed(2)}</b></span>`);
  return parts.join("");
}
