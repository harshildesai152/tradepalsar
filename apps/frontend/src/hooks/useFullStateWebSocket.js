"use client";

import { useCallback, useSyncExternalStore } from "react";

import { buildWebSocketUrl, onLongHidden } from "./useWebSocket";

/**
 * Live full-state WebSocket hook.
 *
 * The backend /ws pushes the same payloads the REST endpoints serve (built by
 * the same code), tagged with an `event` name:
 *   price_update  -> indices (as before)
 *   stocks_update -> the /api/stocks universe array
 *   cz_update     -> the /api/cz event array
 *   sp_update     -> SP headline {finalized, active_timeframe, updated_at}
 *   oi_update     -> the /api/oi stocks array
 *   board_prices  -> newest prices of the stocks on the Sector Scope board,
 *                    every few seconds; read with useBoardPrices() so that
 *                    pages without that board do not re-render for it
 *
 * Frames only fire when the engine state actually changes, so a flat market
 * sends nothing and consumers keep their last good values. The store is shared
 * at module level: every component that calls this hook consumes ONE socket and
 * one set of snapshots. The connection opens on first subscriber and closes
 * when the last one unmounts, and while the tab stays hidden.
 *
 * `events`: the events above that the page shows, comma separated. The server
 * sends only those; the fields of the others stay null.
 *
 * Returns:
 *   { connected, indices, indicesStale, feedSource, stocks, stocksUpdatedAt,
 *     cz, czUpdatedAt, czStatus, czReceivedAt, sp, oi, oiUpdatedAt, lastUpdated }
 */
const EMPTY = Object.freeze({
  connected: false,
  indices: null,
  indicesStale: false,
  feedSource: null,
  stocks: null,
  stocksUpdatedAt: null,
  stocksBoard: null, // how fresh / complete the breakout board is (see /api/stocks "board")
  stocksReceivedAt: 0, // Date.now() of the last stocks_update
  spFinalized: false,
  activeTimeframe: "1H", // from stocks_update or sp_update frames
  cz: null,
  czUpdatedAt: null,
  czStatus: null, // how live the zones are (see /api/cz "status")
  czReceivedAt: 0, // Date.now() of the last cz_update
  sp: null,
  oi: null,
  oiUpdatedAt: null,
  lastUpdated: null,
});

let snapshot = { ...EMPTY };
const listeners = new Map(); // callback -> the events its page shows
let stopWatching = null;

let socket = null;
let socketEvents = []; // what the open socket was asked for
let reconnectTimer = null;
let backoff = 1000;
const RECONNECT_LIMIT = 15000;

function emit() {
  snapshot = { ...snapshot }; // new reference so useSyncExternalStore re-renders
  listeners.forEach((events, cb) => cb());
}

function getSnapshot() {
  return snapshot;
}

function getServerSnapshot() {
  return EMPTY;
}

function handleMessage(event) {
  let data;
  try {
    data = JSON.parse(event.data);
  } catch (err) {
    console.error("[useFullStateWebSocket] Failed to parse frame:", err);
    return;
  }
  if (!data || typeof data !== "object") return;

  const now = new Date();
  switch (data.event) {
    case "price_update":
      snapshot.indices = Array.isArray(data.indices) ? data.indices : snapshot.indices;
      snapshot.indicesStale = typeof data.indices_stale === "boolean" ? data.indices_stale : snapshot.indicesStale;
      snapshot.feedSource = data.feed_source || snapshot.feedSource;
      snapshot.lastUpdated = now;
      emit();
      break;
    case "stocks_update":
      if (Array.isArray(data.stocks)) {
        snapshot.stocks = data.stocks;
        snapshot.stocksUpdatedAt = data.updated_at || snapshot.stocksUpdatedAt;
        snapshot.stocksBoard = data.board || null;
        snapshot.stocksReceivedAt = now.getTime();
        if (typeof data.sp_finalized === "boolean") snapshot.spFinalized = data.sp_finalized;
        if (typeof data.active_timeframe === "string") snapshot.activeTimeframe = data.active_timeframe;
        snapshot.lastUpdated = now;
        emit();
      }
      break;
    case "cz_update":
      // ready === false: the server is starting and its zones are still incomplete
      if (Array.isArray(data.cz) && data.status?.ready !== false) {
        snapshot.cz = data.cz;
        snapshot.czUpdatedAt = data.updated_at || null;
        snapshot.czStatus = data.status || null;
        snapshot.czReceivedAt = now.getTime();
        snapshot.lastUpdated = now;
        emit();
      }
      break;
    case "sp_update":
      snapshot.sp = data;
      if (typeof data.active_timeframe === "string") snapshot.activeTimeframe = data.active_timeframe;
      snapshot.lastUpdated = now;
      emit();
      break;
    case "oi_update":
      if (Array.isArray(data.stocks)) {
        snapshot.oi = data.stocks;
        snapshot.oiUpdatedAt = data.updated_at || snapshot.oiUpdatedAt;
        snapshot.lastUpdated = now;
        emit();
      }
      break;
    case "board_prices":
      boardPrices = { ...data, receivedAt: now.getTime() };
      priceListeners.forEach((cb) => cb());
      break;
    default:
      break;
  }
}

// Latest board_prices frame. Kept apart from the snapshot: it changes every few
// seconds and only the breakout board reads it. The socket itself is opened by
// useFullStateWebSocket, which that page uses as well.
let boardPrices = null;
const priceListeners = new Set();

function subscribePrices(cb) {
  priceListeners.add(cb);
  return () => priceListeners.delete(cb);
}

function closeSocket() {
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
  if (socket) {
    socket.onclose = null; // closed on purpose: no reconnect
    try {
      socket.close();
    } catch (err) {
      /* noop */
    }
    socket = null;
  }
}

function ensureConnected() {
  if (typeof window === "undefined") return;
  const events = [...new Set([...listeners.values()].flatMap((list) => list.split(",")))];
  if (socket && (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)) {
    if (events.every((event) => socketEvents.includes(event))) return;
    closeSocket(); // another page needs more than this socket was asked for
  }
  if (reconnectTimer) return; // a reconnect is already scheduled

  const url = buildWebSocketUrl(`/ws?events=${events.join(",")}`);
  if (!url) return;

  socketEvents = events;
  socket = new WebSocket(url);
  socket.onopen = () => {
    backoff = 1000;
    snapshot.connected = true;
    emit();
  };
  socket.onmessage = handleMessage;
  socket.onerror = () => {
    try {
      socket.close();
    } catch (err) {
      /* noop */
    }
  };
  socket.onclose = () => {
    socket = null;
    snapshot.connected = false;
    emit();
    if (listeners.size > 0) {
      const delay = backoff;
      backoff = Math.min(backoff * 2, RECONNECT_LIMIT);
      reconnectTimer = setTimeout(() => {
        reconnectTimer = null;
        ensureConnected();
      }, delay);
    }
  };
}

function subscribe(cb, events) {
  listeners.set(cb, events);
  ensureConnected();
  // Not connected while asleep: the page then asks over REST the moment it is shown again.
  stopWatching ??= onLongHidden(() => {
    closeSocket();
    snapshot.connected = false;
    emit();
  }, ensureConnected);
  return () => {
    listeners.delete(cb);
    if (listeners.size === 0) {
      stopWatching?.();
      stopWatching = null;
      closeSocket();
      snapshot = { ...EMPTY };
    }
  };
}

export function useFullStateWebSocket(events) {
  const subscribeToEvents = useCallback((cb) => subscribe(cb, events), [events]);
  return useSyncExternalStore(subscribeToEvents, getSnapshot, getServerSnapshot);
}

export function useBoardPrices() {
  return useSyncExternalStore(subscribePrices, () => boardPrices, () => null);
}
