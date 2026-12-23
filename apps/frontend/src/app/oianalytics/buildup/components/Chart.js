"use client";

import React, { memo, useEffect, useRef } from 'react';
import { lineChart } from '../utils/svgHelpers';

/**
 * One line chart. `o` = {h, series, ...} (see lineChart) must be memoised by the
 * parent: the chart is redrawn when it, the data or the viewed time changes, and
 * when the box gets another width (window resize, sidebar).
 */
export const Chart = memo(function Chart({ o, D, t, showTip, hideTip }) {
  const box = useRef(null);
  const draw = useRef(() => {});

  useEffect(() => {
    draw.current = () => lineChart(box.current, o, D, t, showTip, hideTip);
    draw.current();
  }, [o, D, t, showTip, hideTip]);

  useEffect(() => {
    const el = box.current;
    if (!el || typeof ResizeObserver === 'undefined') return undefined;
    let width = el.clientWidth;
    const ro = new ResizeObserver(() => {
      if (Math.abs(el.clientWidth - width) < 2) return;
      width = el.clientWidth;
      draw.current();
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  return <div className="chart" ref={box}></div>;
});
