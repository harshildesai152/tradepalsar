"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { apiGet } from "@/lib/api";
import { isMarketOpenIST } from "@/lib/market";
import { INTRADAY_TIMES, resolveWindow } from "../constants";
import { isSettlingIST } from "./session";

const LIVE_MS = 15000;        // the range reaches "now": the backend answers with the live chain
const PAST_MS = 60000;        // the range ended earlier, or the final chain is being stored
const IDLE_MS = 5 * 60000;    // market closed: refreshed only when the tab is opened again
const DEBOUNCE_MS = 120;      // slider drags
const RETRY_MS = [4000, 8000, 15000, 30000, 60000];
const REFRESH_TIMEOUT_MS = 20000; // the first load may wait longer, for a sleeping server
const KEPT = 24;              // answers kept in memory for instant switching

const pollMs = (atNow) => {
  if (isMarketOpenIST()) return atNow ? LIVE_MS : PAST_MS;
  return isSettlingIST() ? PAST_MS : 0;
};

// Remember the answer for one selection. An unchanged answer keeps the old
// object, so nothing on the page is drawn again.
function remember(prev, slug, sel, data) {
  const old = prev.bySel.get(sel);
  const same = old && JSON.stringify(old) === JSON.stringify(data);
  if (same && prev.latest[slug] === sel && prev.day === data.trade_date) return prev;
  const bySel = new Map(prev.bySel);
  bySel.delete(sel);
  bySel.set(sel, same ? old : data);
  while (bySel.size > KEPT) bySel.delete(bySel.keys().next().value);
  return { bySel, latest: { ...prev.latest, [slug]: sel }, day: data.trade_date };
}

/**
 * GET /api/oi/index/{slug}/dashboard for the user's selection, kept current.
 *
 * `range` is { preset } or { start, end } on the 3-min axis (`end: null` = now).
 * A new selection shows its kept answer at once, else the previous numbers
 * (`current: false`) until it is loaded. The 3-minute steps of a range that ends
 * "now", and the refreshes in between, are silent. One request at a time; paused
 * while the tab is hidden; a failed refresh keeps the numbers and is retried.
 */
export function useOiDashboard({ slug, expiry, strikes, range, clock }) {
  const [store, setStore] = useState({ bySel: new Map(), latest: {}, day: null });
  const [failure, setFailure] = useState(null); // { sel, count, message }
  const [asked, setAsked] = useState(0);        // presses of the refresh button ..
  const [answered, setAnswered] = useState(0);  // .. and the last one that is done
  const last = useRef({ sel: null, at: 0 });    // last successful load

  // Until today's first reading arrives (or on a holiday) the numbers are from an
  // earlier session. That one is over: its "now" is the close, not the clock.
  const slot = store.day && store.day !== clock.today ? "15:40" : clock.slot;
  const win = resolveWindow(INTRADAY_TIMES, range, slot);
  const atNow = win.end === win.now;
  const sel = [slug, expiry, strikes, range.preset || `${range.start}-${range.end ?? "now"}`].join("|");
  const query = new URLSearchParams({
    expiries: expiry,
    to: INTRADAY_TIMES[win.end],
    // At the open the backend measures from the day's first reading; a later
    // start gives the change between the two times (Sensibull-style).
    ...(win.start > 0 ? { from: INTRADAY_TIMES[win.start] } : {}),
    strikes: strikes === "Show All" ? "all" : String(strikes),
  }).toString();

  useEffect(() => {
    if (!slug || !clock.ready) return undefined; // the time isn't known before the page is mounted
    const ctl = new AbortController();
    let timer = null, running = false, fails = 0;
    const seen = () => last.current.sel === sel;

    const later = (ms) => {
      clearTimeout(timer);
      timer = setTimeout(load, ms);
    };
    async function load() {
      if (running || (document.hidden && seen())) return; // `resume` picks it up again
      running = true;
      try {
        const data = await apiGet(`/api/oi/index/${slug}/dashboard?${query}`,
          { signal: ctl.signal, ...(seen() ? { timeout: REFRESH_TIMEOUT_MS } : {}) });
        if (ctl.signal.aborted) return;
        last.current = { sel, at: Date.now() };
        fails = 0;
        setStore((prev) => remember(prev, slug, sel, data));
        setFailure(null);
        const next = pollMs(atNow);
        if (next) later(next);
      } catch (err) {
        if (ctl.signal.aborted) return; // superseded by a newer selection
        fails += 1;
        setFailure({ sel, count: fails, message: err?.status ? err.message : "The server did not answer in time." });
        later(RETRY_MS[Math.min(fails, RETRY_MS.length) - 1]);
      } finally {
        running = false;
        if (!ctl.signal.aborted) setAnswered(asked);
      }
    }
    const resume = () => {
      if (document.hidden || running) return;
      const due = seen() ? last.current.at + (pollMs(atNow) || IDLE_MS) : 0;
      later(Math.max(0, due - Date.now()));
    };

    later(DEBOUNCE_MS);
    document.addEventListener("visibilitychange", resume);
    window.addEventListener("online", resume);
    return () => {
      clearTimeout(timer);
      ctl.abort();
      document.removeEventListener("visibilitychange", resume);
      window.removeEventListener("online", resume);
    };
    // `clock.open`: ask again right when the session starts and when it ends.
  }, [slug, sel, query, atNow, clock.ready, clock.open, asked]);

  const own = store.bySel.get(sel);
  return {
    window: win,
    data: own || store.bySel.get(store.latest[slug]) || null,
    current: Boolean(own),
    failure: failure?.sel === sel ? failure : null,
    refreshing: asked !== answered,
    refresh: useCallback(() => setAsked((n) => n + 1), []),
  };
}
