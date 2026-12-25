"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useIndicesWebSocket } from "@/hooks/useIndicesWebSocket";
import { apiGet } from "@/lib/api";
import { isMarketOpenIST } from "@/lib/market";
import { INDEX_ORDER } from "./IndexCards";

const CHECK_MS = 15000;
const QUIET_MS = 12000; // no price from the socket for this long in market hours: ask over REST

const normalizeName = (raw) => {
  const s = String(raw ?? "").toUpperCase().replace(/[-_]/g, " ").trim();
  if (/^NIFTY\s*50$|^NIFTY$|^NSE:?NIFTY/.test(s)) return "NIFTY 50";
  if (/^BANK\s*NIFTY$|^NIFTY\s*BANK$|^BANKNIFTY/.test(s)) return "BANK NIFTY";
  if (/^FIN\s*NIFTY$|^FINNIFTY$|^NIFTY\s*FIN/.test(s)) return "FINNIFTY";
  if (/^SENSEX$|^BSE\s*SENSEX$|^BSE:?SENSEX/.test(s)) return "SENSEX";
  return s;
};

const num = (v) => (Number.isFinite(Number(v)) ? Number(v) : 0);

// Merge one quote into a card, keeping the last good values. The backend sends 0
// for what it does not know: the day range and the change then stay unknown
// (shown as "—"), they are never filled in from the price. A quote that has a
// day range is a full one, so its 0 change is a real "unchanged".
function mergeQuote(prev = {}, q) {
  const price = num(q.ltp ?? q.last_price ?? q.spot ?? q.price);
  const change = num(q.change), pct = num(q.pct_change ?? q.pct);
  const high = num(q.high), low = num(q.low);
  const known = high > 0 || change !== 0 || pct !== 0;
  return {
    price: price > 0 ? price : prev.price ?? 0,
    change: known ? change : prev.change ?? null,
    pct: known ? pct : prev.pct ?? null,
    high: high > 0 ? high : prev.high ?? null,
    low: low > 0 ? low : prev.low ?? null,
  };
}

/**
 * Index cards: prices from /api/indices, then live from /ws. When the socket is
 * down or silent in market hours, /api/indices fills in until it is back.
 */
export function useIndexQuotes() {
  const [quotes, setQuotes] = useState({});
  const [error, setError] = useState(null);
  const lastAt = useRef(0);

  const merge = useCallback((list) => {
    const rows = (Array.isArray(list) ? list : [])
      .map((q) => [normalizeName(q?.name ?? q?.symbol), q])
      .filter(([key]) => INDEX_ORDER.includes(key));
    if (!rows.length) return;
    lastAt.current = Date.now();
    setError(null);
    setQuotes((prev) => {
      const next = { ...prev };
      rows.forEach(([key, q]) => { next[key] = mergeQuote(prev[key], q); });
      return next;
    });
  }, []);

  const { connected, feedSource, lastUpdated, stale } = useIndicesWebSocket("/ws", null, merge);

  useEffect(() => {
    let stopped = false, timer = null;
    const check = async (shown = false) => {
      clearTimeout(timer);
      const quiet = Date.now() - lastAt.current > QUIET_MS && (shown || isMarketOpenIST());
      if (!document.hidden && (!lastAt.current || quiet)) {
        try {
          const res = await apiGet("/api/indices");
          if (!stopped) merge(Array.isArray(res) ? res : res?.indices);
        } catch {
          if (!stopped && !lastAt.current) setError("Couldn't load live index prices.");
        }
      }
      clearTimeout(timer);
      if (!stopped) timer = setTimeout(check, CHECK_MS);
    };
    // Back on this tab: after hours too, the closing prices may have come while it was hidden.
    const onShow = () => {
      if (!document.hidden) check(true);
    };
    check();
    document.addEventListener("visibilitychange", onShow);
    return () => {
      stopped = true;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onShow);
    };
  }, [merge]);

  return { quotes, error, feed: { connected, source: feedSource, at: lastUpdated, stale } };
}
