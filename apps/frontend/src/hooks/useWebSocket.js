"use client";

import { useState, useEffect, useRef, useCallback, useMemo } from "react";

/**
 * Build the WebSocket URL for an endpoint, resolving NEXT_PUBLIC_API_BASE_URL
 * and upgrading to wss when the page or the configured base is https.
 * Extracted so useFullStateWebSocket (a shared module-level connection) and
 * useWebSocket resolve the exact same URL.
 */
export function buildWebSocketUrl(endpoint = "/ws") {
  if (typeof window === "undefined") return "";

  // Base protocol derived from page protocol
  let protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  let host = window.location.host;
  let path = endpoint.startsWith("/") ? endpoint : `/${endpoint}`;

  // Full URL parsing
  if (/^(wss?|https?):\/\//i.test(endpoint)) {
    try {
      const urlObj = new URL(endpoint);
      if (urlObj.protocol === "https:" || urlObj.protocol === "wss:" || window.location.protocol === "https:") {
        protocol = "wss:";
      } else {
        protocol = "ws:";
      }
      return `${protocol}//${urlObj.host}${urlObj.pathname}${urlObj.search}`;
    } catch (e) {
      const targetProto = (endpoint.startsWith("https") || endpoint.startsWith("wss") || window.location.protocol === "https:") ? "wss:" : "ws:";
      return endpoint.replace(/^(wss?|https?):/i, targetProto);
    }
  }

  // NEXT_PUBLIC_API_BASE_URL resolution
  const apiBaseUrl = process.env.NEXT_PUBLIC_API_BASE_URL || "";
  if (apiBaseUrl) {
    try {
      if (apiBaseUrl.startsWith("http://") || apiBaseUrl.startsWith("https://")) {
        const urlObj = new URL(apiBaseUrl);
        host = urlObj.host;
        if (urlObj.protocol === "https:" || window.location.protocol === "https:") {
          protocol = "wss:";
        }
      } else {
        host = apiBaseUrl;
      }
    } catch (e) {
      // Fallback
    }
  }

  return `${protocol}//${host}${path}`;
}

/**
 * Runs `sleep` once the tab has been hidden for a minute, and `wake` when it is shown again.
 * A hidden tab shows nothing, but its socket kept receiving every frame. Flipping between
 * tabs stays inside the minute and keeps the connection. Returns the cleanup.
 */
export function onLongHidden(sleep, wake) {
  let timer = null;
  let asleep = false;
  const check = () => {
    clearTimeout(timer);
    if (document.hidden) {
      timer = setTimeout(() => {
        asleep = true;
        sleep();
      }, 60000);
    } else if (asleep) {
      asleep = false;
      wake();
    }
  };
  document.addEventListener("visibilitychange", check);
  check();
  return () => {
    clearTimeout(timer);
    document.removeEventListener("visibilitychange", check);
  };
}

/**
 * A generic and reusable React hook for managing WebSocket connections.
 * Automatically handles protocol safety, StrictMode double-rendering cleanups,
 * and resilient reconnect backoffs.
 *
 * @param {string} endpoint - The path or full URL of the WebSocket endpoint.
 * @param {Object} options - Callback event handlers and configuration.
 * @returns {Object} { connected: boolean, sendMessage: function }
 */
export function useWebSocket(endpoint = "/ws", options = {}) {
  const { onMessage, onOpen, onClose, onError, reconnectLimit = 15000 } = options;
  const [connected, setConnected] = useState(false);

  const socketRef = useRef(null);
  const reconnectTimeoutRef = useRef(null);
  const backoffDelayRef = useRef(1000);

  // Keep references to latest callbacks to avoid re-triggering the connection effect
  const onMessageRef = useRef(onMessage);
  const onOpenRef = useRef(onOpen);
  const onCloseRef = useRef(onClose);
  const onErrorRef = useRef(onError);

  useEffect(() => {
    onMessageRef.current = onMessage;
    onOpenRef.current = onOpen;
    onCloseRef.current = onClose;
    onErrorRef.current = onError;
  }, [onMessage, onOpen, onClose, onError]);

  // Protocol safety URL builder
  const wsUrl = useMemo(() => buildWebSocketUrl(endpoint), [endpoint]);

  // Method to push messages to the server safely
  const sendMessage = useCallback((data) => {
    if (socketRef.current && socketRef.current.readyState === WebSocket.OPEN) {
      socketRef.current.send(typeof data === "string" ? data : JSON.stringify(data));
      return true;
    }
    return false;
  }, []);

  // WebSocket initialization and lifecycle manager
  useEffect(() => {
    if (!wsUrl) return;

    const connect = () => {
      // Clear any prior socket listeners and close cleanly
      if (socketRef.current) {
        socketRef.current.onclose = null;
        socketRef.current.onerror = null;
        socketRef.current.close();
      }

      console.log(`[useWebSocket] Connecting to: ${wsUrl}`);
      const ws = new WebSocket(wsUrl);
      socketRef.current = ws;

      ws.onopen = (event) => {
        console.log(`[useWebSocket] Connected successfully`);
        setConnected(true);
        backoffDelayRef.current = 1000; // Reset reconnect timer on success
        if (onOpenRef.current) onOpenRef.current(event);
      };

      ws.onmessage = (event) => {
        if (onMessageRef.current) onMessageRef.current(event);
      };

      ws.onerror = (error) => {
        if (onErrorRef.current) onErrorRef.current(error);
      };

      ws.onclose = (event) => {
        setConnected(false);
        if (onCloseRef.current) onCloseRef.current(event);

        const delay = backoffDelayRef.current;
        backoffDelayRef.current = Math.min(delay * 2, reconnectLimit);

        console.log(`[useWebSocket] Connection closed. Code: ${event.code}. Reason: ${event.reason}`);
        console.log(`[useWebSocket] Scheduling reconnect in ${delay}ms`);
        reconnectTimeoutRef.current = setTimeout(() => {
          connect();
        }, delay);
      };
    };

    const disconnect = () => {
      if (socketRef.current) {
        socketRef.current.onclose = null;
        socketRef.current.onerror = null;
        socketRef.current.close();
      }
      if (reconnectTimeoutRef.current) {
        clearTimeout(reconnectTimeoutRef.current);
      }
    };

    connect();
    const stopWatching = onLongHidden(() => {
      disconnect();
      setConnected(false);
    }, connect);

    // Clean up lifecycle - detach events and close socket on unmount
    return () => {
      console.log(`[useWebSocket] Cleaning up WebSocket connection`);
      stopWatching();
      disconnect();
    };
  }, [wsUrl, reconnectLimit]);

  return { connected, sendMessage };
}
