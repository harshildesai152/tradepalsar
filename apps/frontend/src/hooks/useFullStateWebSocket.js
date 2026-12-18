"use client";

import { useSyncExternalStore } from "react";

import { buildWebSocketUrl, sendWsAuth } from "./useWebSocket";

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
 *
 * Frames only fire when the engine state actually changes, so a flat market
 * sends nothing and consumers keep their last good values. The store is shared
 * at module level: every component that calls this hook consumes ONE socket and
 * one set of snapshots. The connection opens on first subscriber and closes
 * when the last one unmounts.
 *
 * Returns:
 *   { connected, indices, indicesStale, feedSource, stocks, stocksUpdatedAt,
 *     cz, sp, oi, oiUpdatedAt, lastUpdated }
 */
const EMPTY = Object.freeze({
  connected: false,
  indices: null,
  indicesStale: false,
  feedSource: null,
  stocks: null,
  stocksUpdatedAt: null,
  spFinalized: false,
  activeTimeframe: "1H", // from stocks_update or sp_update frames
  cz: null,
  sp: null,
  oi: null,
  oiUpdatedAt: null,
  lastUpdated: null,
});

let snapshot = { ...EMPTY };
const listeners = new Set();

let socket = null;
let reconnectTimer = null;
let backoff = 1000;
const RECONNECT_LIMIT = 15000;

function emit() {
  snapshot = { ...snapshot }; // new reference so useSyncExternalStore re-renders
  listeners.forEach((cb) => cb());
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
        if (typeof data.sp_finalized === "boolean") snapshot.spFinalized = data.sp_finalized;
        if (typeof data.active_timeframe === "string") snapshot.activeTimeframe = data.active_timeframe;
        snapshot.lastUpdated = now;
        emit();
      }
      break;
    case "cz_update":
      if (Array.isArray(data.cz)) {
        snapshot.cz = data.cz;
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
    default:
      break;
  }
}

function ensureConnected() {
  if (typeof window === "undefined") return;
  if (socket && (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)) return;
  if (reconnectTimer) return; // a reconnect is already scheduled

  const url = buildWebSocketUrl("/ws");
  if (!url) return;

  socket = new WebSocket(url);
  socket.onopen = () => {
    sendWsAuth(socket);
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

function subscribe(cb) {
  listeners.add(cb);
  ensureConnected();
  return () => {
    listeners.delete(cb);
    if (listeners.size === 0) {
      if (reconnectTimer) {
        clearTimeout(reconnectTimer);
        reconnectTimer = null;
      }
      if (socket) {
        try {
          socket.close();
        } catch (err) {
          /* noop */
        }
        socket = null;
      }
      snapshot = { ...EMPTY };
    }
  };
}

export function useFullStateWebSocket() {
  return useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);
}
