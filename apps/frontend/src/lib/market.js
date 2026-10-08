// Shared Indian-market session helpers. IST = Asia/Kolkata, session 09:15-15:30
// on weekdays. Used to drive auto-refresh cadence and market-status badges.

export const MARKET_OPEN_MIN = 9 * 60 + 15; // 09:15 IST
export const MARKET_CLOSE_MIN = 15 * 60 + 40; // 15:40 IST

// Auto-refresh cadence: traders want sub-10s prices while the market is live;
// polling hard outside hours would just burn requests against a static feed.
export const POLL_LIVE_MS = 30000;
export const POLL_CLOSED_MS = 60000;

// IST is UTC+5:30 year-round (India does not observe DST).
const IST_OFFSET_MS = (5 * 60 + 30) * 60 * 1000;

// Return a Date whose wall-clock fields (getHours/getMinutes/...) read as the
// current time in Asia/Kolkata. The previous implementation parsed a localized
// IST *string* with the local-time parser, so on non-IST machines the resulting
// Date pointed at a wrong absolute instant (e.g. nowIST().getHours() was wrong).
export function nowIST() {
  return new Date(Date.now() + IST_OFFSET_MS);
}

export function isMarketOpenIST(date = new Date()) {
  try {
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone: "Asia/Kolkata",
      weekday: "short",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).formatToParts(date);

    const get = (type) => parts.find((p) => p.type === type)?.value;
    const weekday = get("weekday");
    // Some Intl engines emit "24" for midnight in hour12:false mode.
    const hour = Number(get("hour")) % 24;
    const minute = Number(get("minute"));

    if (weekday === "Sat" || weekday === "Sun") return false;
    const mins = hour * 60 + minute;
    return mins >= MARKET_OPEN_MIN && mins < MARKET_CLOSE_MIN;
  } catch {
    // Never block the screen on a clock failure -- assume open so live refresh.
    return true;
  }
}

export function pollInterval() {
  return isMarketOpenIST() ? POLL_LIVE_MS : POLL_CLOSED_MS;
}

export function formatISTTime(date, withSeconds = false) {
  const options = {
    timeZone: "Asia/Kolkata",
    hour: "2-digit",
    minute: "2-digit",
    ...(withSeconds ? { second: "2-digit" } : {}),
    hour12: true,
  };
  return new Intl.DateTimeFormat("en-US", options).format(date);
}

export function get3MinMarketTo(date = new Date()) {
  try {
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone: "Asia/Kolkata",
      weekday: "short",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
    }).formatToParts(date);

    const get = (type) => parts.find((p) => p.type === type)?.value;
    const weekday = get("weekday");
    if (weekday === "Sat" || weekday === "Sun") return "15:40";

    const hour = Number(get("hour")) % 24;
    const minute = Number(get("minute"));
    const second = Number(get("second"));
    const totalMin = hour * 60 + minute + (second >= 30 ? 1 : 0);

    // Outside market hours (before 09:15 IST or after 15:40 IST), show full market session 15:40
    if (totalMin < 555 || totalMin >= 940) return "15:40";

    // Between 09:15 (555) and 15:30 (930)
    const floored = Math.floor((totalMin - 555) / 3) * 3 + 555;
    const hh = Math.floor(floored / 60);
    const mm = floored % 60;
    return `${String(hh).padStart(2, "0")}:${String(mm).padStart(2, "0")}`;
  } catch {
    return "15:40";
  }
}

