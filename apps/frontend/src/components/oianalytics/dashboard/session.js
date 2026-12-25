"use client";

// The IST clock the OI Analytics page follows.
import { useMemo, useSyncExternalStore } from "react";
import { MARKET_CLOSE_MIN, get3MinMarketTo, isMarketHoliday, isMarketOpenIST } from "@/lib/market";

const everySecond = (onTick) => {
  const id = setInterval(onTick, 1000);
  return () => clearInterval(id);
};

// A Date whose UTC fields read as the current IST wall clock.
const istWall = () => new Date(Date.now() + 5.5 * 60 * 60 * 1000);

const readClock = () => `${istWall().toISOString().slice(0, 10)}|${get3MinMarketTo()}|${isMarketOpenIST() ? 1 : 0}`;
const notReady = () => ""; // the prerendered HTML can't know the time

/**
 * { ready, today, slot, open }: IST date, newest 3-min slot ("10:15"; "15:40"
 * outside market hours) and whether it is market time. Re-renders only when one
 * of them changes, and keeps running from before the open until after the close.
 */
export function useMarketClock() {
  const raw = useSyncExternalStore(everySecond, readClock, notReady);
  return useMemo(() => {
    const [today, slot, open] = raw.split("|");
    return { ready: raw !== "", today: today || null, slot: slot || "15:40", open: open === "1" };
  }, [raw]);
}

/** Epoch seconds, ticking every second (0 until mounted). */
export const useNowSeconds = () =>
  useSyncExternalStore(everySecond, () => Math.floor(Date.now() / 1000), () => 0);

/** After the close the final option chain is still being stored (until ~16:45). */
export function isSettlingIST() {
  const t = istWall();
  const mins = t.getUTCHours() * 60 + t.getUTCMinutes();
  return t.getUTCDay() >= 1 && t.getUTCDay() <= 5 && !isMarketHoliday()
    && mins >= MARKET_CLOSE_MIN && mins < MARKET_CLOSE_MIN + 70;
}

/** "2026-12-23" -> "23 Dec" */
export const dayLabel = (isoDate) =>
  new Date(`${isoDate}T00:00:00Z`).toLocaleDateString("en-IN", { timeZone: "UTC", day: "2-digit", month: "short" });
