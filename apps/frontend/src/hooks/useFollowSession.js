"use client";

import { useEffect, useRef } from "react";
import { latestTradingDate } from "@/lib/market";

/**
 * Keeps a page on the newest session: calls `show(date)` when a session opens (09:15 IST),
 * or when the holiday list arrives after the first paint. A day the user picked is left alone.
 */
export function useFollowSession(date, show) {
  const page = useRef({ date, show });
  useEffect(() => { page.current = { date, show }; });

  const newest = useRef(date);
  useEffect(() => {
    const timer = setInterval(() => {
      const next = latestTradingDate();
      if (next === newest.current) return;
      if (page.current.date === newest.current) page.current.show(next);
      newest.current = next;
    }, 2000);
    return () => clearInterval(timer);
  }, []);
}
