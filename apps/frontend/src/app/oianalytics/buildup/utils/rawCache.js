/**
 * Last API answers for the build-up page, so opening the page paints at once
 * from the previous answer while fresh data loads in the background.
 *
 * Memory first (instant when navigating inside the app), IndexedDB behind it
 * (survives a reload). Only answers from the same IST trading day are used.
 * Everything here is best-effort: any storage failure just means no instant
 * paint, never a broken page.
 */

const DB_NAME = 'oi-buildup';
const STORE = 'raw';
const EXP_KEY = 'oi-buildup-expiries';
const IDB_WRITE_EVERY_MS = 60000;

const mem = new Map(); // key -> { history, snapshot, futures, at }
const lastIdbWrite = new Map(); // key -> ms

export const istDay = (ms = Date.now()) => {
  const d = new Date(ms + (330 + new Date(ms).getTimezoneOffset()) * 60000);
  return `${d.getFullYear()}-${d.getMonth() + 1}-${d.getDate()}`;
};

let dbPromise = null;
function openDb() {
  if (typeof indexedDB === 'undefined') return Promise.resolve(null);
  if (!dbPromise) {
    dbPromise = new Promise((resolve) => {
      try {
        const req = indexedDB.open(DB_NAME, 1);
        req.onupgradeneeded = () => req.result.createObjectStore(STORE);
        req.onsuccess = () => resolve(req.result);
        req.onerror = () => resolve(null);
        req.onblocked = () => resolve(null);
      } catch {
        resolve(null);
      }
    });
  }
  return dbPromise;
}

/** Same-day cached answer for `key`, or null. */
export async function readRaw(key) {
  const today = istDay();
  const m = mem.get(key);
  if (m) return m.day === today ? m : null;
  try {
    const db = await openDb();
    if (!db) return null;
    const v = await new Promise((resolve) => {
      try {
        const r = db.transaction(STORE, 'readonly').objectStore(STORE).get(key);
        r.onsuccess = () => resolve(r.result || null);
        r.onerror = () => resolve(null);
      } catch {
        resolve(null);
      }
    });
    if (!v || v.day !== today) return null;
    if (!mem.has(key)) mem.set(key, v);
    return v;
  } catch {
    return null;
  }
}

/** Remember the latest answer; written to IndexedDB at most once a minute per key. */
export function writeRaw(key, value) {
  const v = { ...value, day: istDay(value.at) };
  mem.set(key, v);
  const now = Date.now();
  if (now - (lastIdbWrite.get(key) || 0) < IDB_WRITE_EVERY_MS) return;
  lastIdbWrite.set(key, now);
  openDb()
    .then((db) => {
      if (!db) return;
      try {
        db.transaction(STORE, 'readwrite').objectStore(STORE).put(v, key);
      } catch {
        /* quota or private mode: skip */
      }
    })
    .catch(() => {});
}

/** Expiries map from the last visit today (small: localStorage). */
export function readExpiries() {
  try {
    const v = JSON.parse(localStorage.getItem(EXP_KEY) || 'null');
    return v && v.day === istDay() && v.map ? v.map : null;
  } catch {
    return null;
  }
}

export function writeExpiries(map) {
  try {
    localStorage.setItem(EXP_KEY, JSON.stringify({ day: istDay(), map }));
  } catch {
    /* storage unavailable */
  }
}
