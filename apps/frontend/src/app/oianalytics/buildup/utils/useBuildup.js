"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { apiGet } from "@/lib/api";
import { clamp, toDataset } from "./buildupEngine";
import { istDay, readAnswer, readExpiries, writeAnswer, writeExpiries } from "./rawCache";

const NOTHING = { key: "", D: null, fresh: false, error: null };

const messageOf = (err) => {
  if (err?.status === 401) return "Your session has expired. Please log in again.";
  const text = err?.message || "Failed to load OI build-up data from the server";
  return /[.!?]$/.test(text) ? text : `${text}.`;
};

/**
 * Live data of one index + expiry ("" = the nearest one, chosen by the server).
 *
 * The server says when to ask again (`poll_s`): every 10 s while the market is
 * open, rarely after it, and right at 09:15 on the next session, so a page left
 * open simply carries on. Nothing is asked while the tab is hidden; coming back
 * refreshes at once. A failed poll keeps what is on screen and is retried.
 *
 * Returns {D, fresh, error, loading, reload}. `fresh` is false while D is still
 * the remembered answer of an earlier visit.
 */
export function useBuildup(idx, exp) {
  const key = `${idx}|${exp || "nearest"}`;
  const [view, setView] = useState(NOTHING);
  const reloadRef = useRef(() => {});

  useEffect(() => {
    let alive = true;
    let timer = null;
    let due = 0; // when the next poll should happen; 0 = one is running
    let fails = 0;

    const plan = (seconds) => {
      clearTimeout(timer);
      due = Date.now() + seconds * 1000;
      timer = setTimeout(load, seconds * 1000);
    };

    async function load() {
      clearTimeout(timer);
      if (document.hidden && due) return; // resumed by onVisible
      due = 0;
      try {
        const query = exp ? `?expiry=${encodeURIComponent(exp)}` : "";
        const p = await apiGet(`/api/oi/index/${encodeURIComponent(idx)}/buildup${query}`);
        if (!alive) return;
        fails = 0;
        const D = toDataset(p);
        setView({ key, D, fresh: true, error: null });
        if (D) writeAnswer(key, p);
        plan(clamp(Number(p?.poll_s) || 15, 5, 900));
      } catch (err) {
        if (!alive) return;
        fails += 1;
        setView((v) => ({ key, D: v.key === key ? v.D : null, fresh: false, error: messageOf(err) }));
        plan(Math.min(60, 5 * 2 ** (fails - 1)));
      }
    }

    // Instant paint from today's last answer, replaced as soon as fresh data is in.
    readAnswer(key).then((p) => {
      const D = p && toDataset(p);
      if (alive && D) setView((v) => (v.key === key ? v : { key, D, fresh: false, error: null }));
    });
    load();

    const onVisible = () => {
      if (!document.hidden && due && Date.now() >= due - 1000) load();
    };
    const onOnline = () => due && load();
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("online", onOnline);
    reloadRef.current = () => due && load();
    return () => {
      alive = false;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("online", onOnline);
    };
  }, [idx, exp, key]);

  const reload = useCallback(() => reloadRef.current(), []);
  const now = view.key === key ? view : NOTHING;
  return { D: now.D, fresh: now.fresh, error: now.error, loading: !now.fresh && !now.error, reload };
}

/** {index: [expiry, ...]} the server collects; today's map from the last visit until the fresh one is in. */
export function useExpiries() {
  const [map, setMap] = useState(null);

  useEffect(() => {
    let alive = true;
    let timer = null;
    let day = "";
    const load = async () => {
      let next = 60;
      if (day !== istDay() && !document.hidden) {
        try {
          const res = await apiGet("/api/oi/index/expiries");
          if (!alive) return;
          if (res?.expiries && Object.keys(res.expiries).length) {
            day = istDay(); // asked again when a new day begins: expired contracts drop out
            setMap(res.expiries);
            writeExpiries(res.expiries);
          } else next = 10;
        } catch {
          next = 15; // the page works without it: the server picks the nearest expiry
        }
      }
      if (alive) timer = setTimeout(load, next * 1000);
    };
    Promise.resolve(readExpiries()).then((cached) => alive && cached && setMap((m) => m || cached));
    load();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, []);

  return map;
}
