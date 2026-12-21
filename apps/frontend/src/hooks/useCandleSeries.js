"use client";

import { useEffect, useRef, useSyncExternalStore } from "react";

import { buildWebSocketUrl, sendWsAuth } from "./useWebSocket";

/**
 * Shared per-symbol live candle feed for `/ws/chart`.
 *
 * One module-level socket is opened on first subscriber and closed when the last
 * one leaves. Subscriptions are per-symbol, so the server only pushes candles
 * for the stocks actually being viewed. On a reconnect every subscribed symbol
 * is re-registered so the stream resumes without a page reload.
 *
 * Server frame:
 *   { "type": "candle", "symbol": "RELIANCE",
 *     "candle": { time, open, high, low, close, volume } }
 */

let socket = null;
let connected = false;
let reconnectTimer = null;
let backoff = 1000;
const RECONNECT_LIMIT = 15000;

const listeners = new Map(); // symbol -> Set<cb(candle)>
const subscribedSymbols = new Set();
const connectionListeners = new Set();

function emitConnection() {
  connectionListeners.forEach((cb) => cb());
}

function dispatch(symbol, candle) {
  const cbs = listeners.get(symbol);
  if (cbs) cbs.forEach((cb) => cb(candle));
}

function sendSubscriptions() {
  if (socket && socket.readyState === WebSocket.OPEN && subscribedSymbols.size) {
    socket.send(JSON.stringify({ action: "subscribe", symbols: [...subscribedSymbols] }));
  }
}

function sendUnsubscribe(symbol) {
  if (socket && socket.readyState === WebSocket.OPEN) {
    socket.send(JSON.stringify({ action: "unsubscribe", symbols: [symbol] }));
  }
}

function handleMessage(event) {
  let data;
  try {
    data = JSON.parse(event.data);
  } catch (err) {
    return;
  }
  if (data && data.type === "candle" && data.symbol && data.candle) {
    dispatch(data.symbol, data.candle);
  }
}

function ensureConnected() {
  if (typeof window === "undefined") return;
  if (socket && (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)) return;
  if (reconnectTimer) return;

  const url = buildWebSocketUrl("/ws/chart");
  if (!url) return;

  socket = new WebSocket(url);
  socket.onopen = () => {
    sendWsAuth(socket);
    backoff = 1000;
    connected = true;
    sendSubscriptions();
    emitConnection();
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
    connected = false;
    emitConnection();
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

function subscribeToSymbol(symbol, cb) {
  let set = listeners.get(symbol);
  if (!set) {
    set = new Set();
    listeners.set(symbol, set);
  }
  set.add(cb);
  subscribedSymbols.add(symbol);
  ensureConnected();
  sendSubscriptions();
  return () => {
    set.delete(cb);
    if (set.size === 0) {
      listeners.delete(symbol);
      subscribedSymbols.delete(symbol);
      sendUnsubscribe(symbol);
    }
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
    }
  };
}

function subscribeConnection(cb) {
  connectionListeners.add(cb);
  ensureConnected();
  return () => {
    connectionListeners.delete(cb);
  };
}

function getConnSnapshot() {
  return connected;
}

/** True while the shared `/ws/chart` socket is open. */
export function useChartSocketConnected() {
  return useSyncExternalStore(subscribeConnection, getConnSnapshot, () => false);
}

/**
 * Subscribe to live 1-minute candle closes for `symbol`. `onCandle` is kept in
 * a ref so a changing handler does not resubscribe.
 */
export function useLiveCandles(symbol, onCandle) {
  const cbRef = useRef(onCandle);
  useEffect(() => {
    cbRef.current = onCandle;
  }, [onCandle]);

  useEffect(() => {
    if (!symbol) return undefined;
    const cb = (candle) => cbRef.current(candle);
    return subscribeToSymbol(symbol, cb);
  }, [symbol]);
}
