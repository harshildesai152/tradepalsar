"use client";

import { useState, useEffect, useRef, useMemo, useCallback } from "react";
import { useWebSocket } from "./useWebSocket";

/**
 * Custom React hook to connect to a live indices WebSocket stream.
 * Replaces legacy REST endpoint GET /api/indices.
 *
 * @param {string} endpoint - The WebSocket endpoint path or full URL. Defaults to "/ws".
 * @param {Array|Object} initialData - Optional initial data to seed the state.
 * @param {Function} onUpdate - Optional callback triggered on incoming messages.
 * @returns {Object} { indices: Array, connected: boolean, feedSource: string|null, lastUpdated: Date|null }
 */
export function useIndicesWebSocket(endpoint = "/ws", initialData = [], onUpdate = null) {
  // 1. Core States
  const [indicesMap, setIndicesMap] = useState({});
  const [feedSource, setFeedSource] = useState(null);
  const [lastUpdated, setLastUpdated] = useState(null);
  // Server-computed freshness (the authority — not socket-connected state).
  const [stale, setStale] = useState(false);
  const [ageSeconds, setAgeSeconds] = useState(null);

  // Keep references to the latest callback to avoid re-triggering hooks
  const onUpdateRef = useRef(onUpdate);
  useEffect(() => {
    onUpdateRef.current = onUpdate;
  }, [onUpdate]);

  // 2. Adjust state during render to avoid useEffect set-state cascading renders
  const [prevInitialDataStr, setPrevInitialDataStr] = useState("");
  const initialDataStr = initialData ? JSON.stringify(initialData) : "";

  if (initialDataStr !== prevInitialDataStr) {
    setPrevInitialDataStr(initialDataStr);

    if (initialData) {
      setIndicesMap((prevMap) => {
        const nextMap = { ...prevMap };
        if (Array.isArray(initialData)) {
          initialData.forEach((item) => {
            if (item && item.name) {
              nextMap[item.name] = { ...nextMap[item.name], ...item };
            }
          });
        } else if (typeof initialData === "object") {
          Object.keys(initialData).forEach((key) => {
            const item = initialData[key];
            const name = item.name || key;
            nextMap[name] = { name, ...nextMap[name], ...item };
          });
        }
        return nextMap;
      });
    }
  }

  // 3. Connect to the stream using our generic useWebSocket hook
  const handleMessage = useCallback((event) => {
    try {
      const data = JSON.parse(event.data);

      // Filter messages: Only process frames where event === "price_update"
      if (data && data.event === "price_update") {
        const newIndices = data.indices;
        if (Array.isArray(newIndices)) {
          const now = new Date();

          // Merge State by Unique Key (name) to prevent flickering and maintain omitted tickers
          setIndicesMap((prevMap) => {
            const nextMap = { ...prevMap };
            newIndices.forEach((item) => {
              if (item && item.name) {
                nextMap[item.name] = {
                  ...nextMap[item.name],
                  ...item,
                };
              }
            });
            return nextMap;
          });

          if (data.feed_source) {
            setFeedSource(data.feed_source);
          }
          if (typeof data.indices_stale === "boolean") {
            setStale(data.indices_stale);
          }
          if (data.indices_age_seconds != null) {
            setAgeSeconds(data.indices_age_seconds);
          }
          setLastUpdated(now);

          // Asynchronously execute callback to avoid React render cycle warnings
          if (typeof onUpdateRef.current === "function") {
            onUpdateRef.current(newIndices, data.feed_source, now);
          }
        }
      }
    } catch (err) {
      console.error("[useIndicesWebSocket] Failed to parse WebSocket frame:", err);
    }
  }, []);

  const { connected } = useWebSocket(`${endpoint}?events=price_update`, {
    onMessage: handleMessage,
  });

  // 4. Return alphabetically sorted array
  const sortedIndices = useMemo(() => {
    return Object.values(indicesMap).sort((a, b) => {
      if (!a.name) return 1;
      if (!b.name) return -1;
      return a.name.localeCompare(b.name);
    });
  }, [indicesMap]);

  return {
    indices: sortedIndices,
    connected,
    feedSource,
    lastUpdated,
    stale,
    ageSeconds,
  };
}
