// Session clock and time ranges shared by the two halves of the Stock OI page
// (Sectorial OI and Stock OI), so their timelines always behave the same.
// Minutes are minutes of the day in IST, whatever the viewer's time zone is.

export const OPEN_MIN = 9 * 60 + 15;
// Stock futures and options trade until 15:45 since 7 Dec 2026 (the shares themselves stop at 15:30).
// The same minute as CLOSE_MINUTE in the backend (services/stock_oi_ingest.py).
export const CLOSE_MIN = 15 * 60 + 45;
export const FINAL_BY_MIN = 17 * 60 + 15; // the backend's closing pass (from 16:00) has stored the final OI by then

export const PRESETS = [
  [5, "Last 5 mins"], [10, "Last 10 mins"], [15, "Last 15 mins"], [30, "Last 30 mins"],
  [60, "Last 1 Hr"], [120, "Last 2 Hrs"], [180, "Last 3 Hrs"],
];

export const toMin = (t) => { const [h, m] = t.split(":").map(Number); return h * 60 + m; };
export const hhmm = (m) => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
export const t12 = (m) => `${Math.floor(m / 60) % 12 || 12}:${String(m % 60).padStart(2, "0")} ${m >= 720 ? "PM" : "AM"}`;

const IST_TIME = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const IST_DATE = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" });
export const istMinutes = (at = new Date()) => toMin(IST_TIME.format(at));
export const istISO = (at = new Date()) => IST_DATE.format(at);
// "2026-12-29T10:50:00+05:30" -> 650; null when there is no snapshot
export const minuteOf = (iso) => (iso ? istMinutes(new Date(iso)) : null);

/* What the user picked on the timeline:
     { preset: "full" }            the whole session so far
     { preset: 30 }                the last 30 minutes
     { from, to }                  a window; to = null means "up to the newest snapshot"
   Everything but a fixed `to` moves forward by itself as new snapshots arrive. */
export const FULL = { preset: "full" };

export const followsEnd = (sel) => Boolean(sel.preset) || sel.to == null;

/* The right end of the timeline. Today: the newest snapshot stored that DAY (dataEnd), else the
   current minute; never a future time. Past days: the close. dataEnd must not depend on the
   chosen range, or a range moved back could never be moved forward again. */
export function sessionEnd(live, dataEnd) {
  if (!live) return CLOSE_MIN;
  const clock = Math.min(CLOSE_MIN, istMinutes());
  return Math.max(OPEN_MIN, dataEnd != null ? Math.min(clock, dataEnd) : clock);
}

export function resolveRange(sel, live, dataEnd) {
  const end = sessionEnd(live, dataEnd);
  if (sel.preset === "full") return { from: OPEN_MIN, to: end };
  if (sel.preset) {
    const to = Math.max(end, Math.min(CLOSE_MIN, OPEN_MIN + sel.preset));
    return { from: Math.max(OPEN_MIN, to - sel.preset), to };
  }
  const from = Math.max(OPEN_MIN, Math.min(sel.from, end - 1));
  return { from, to: Math.max(from + 1, sel.to == null ? end : Math.min(sel.to, end)) };
}

// The price at the newest reading (k: "price" or "fut"). A minute without a trade has none, as after 15:30 when the
// shares have stopped but their options go on: then the last price stands, at most 20 minutes old.
export function newestPrice(rows, k) {
  const last = rows?.[rows.length - 1];
  return last ? last[k] ?? rows.findLast((r) => r[k] != null && last.m - r.m <= 20)?.[k] ?? null : null;
}
