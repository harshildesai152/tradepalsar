# WebSocket Integration Guide (Beginner-Friendly)

This guide teaches you how to connect the DOGE Trading Dashboard's **live price
WebSocket** to a frontend. It assumes you have **never worked with WebSockets
before**. Read it top to bottom; by the end you'll have live prices ticking on
screen.

---

## 1. What is a WebSocket, in one minute?

A normal API call (REST) is like sending a **letter**: you ask a question, you get
one answer, the connection closes. If you want fresh data, you send another letter.

A **WebSocket** is like a **phone call that stays open**: you dial once, and then the
server can talk to you *whenever it wants*, as many times as it wants, without you
asking again. Perfect for **live prices** that change every couple of seconds.

Key differences:

| | REST (`fetch`) | WebSocket |
|---|---|---|
| URL scheme | `http://` / `https://` | `ws://` / `wss://` |
| Direction | You ask → server answers once | Server pushes to you continuously |
| Stays open? | No | Yes, until someone hangs up |
| Good for | Login, loading a page once | Live prices, live updates |

**Our WebSocket only pushes.** You connect, and the server starts sending you price
updates. You do **not** need to send anything to get data (there's no "subscribe"
message). You just listen.

---

## 2. The connection details (memorize these)

| Thing | Value |
|---|---|
| **URL (local dev)** | `ws://localhost:8000/ws` |
| **URL (production)** | `wss://YOUR-API-HOST/ws` |
| **Auth required?** | **No.** No token, no header. Just connect. |
| **Do I send a subscribe message?** | **No.** Server pushes automatically. |
| **Message format** | JSON (text frames) |
| **How often?** | Prices roughly **every 2 seconds** (see §5) |

> ### ⚠️ The #1 beginner mistake: `ws://` vs `wss://`
> If your website is served over **HTTPS**, the browser **forbids** connecting to an
> insecure `ws://`. You **must** use `wss://` (WebSocket Secure). Rule of thumb:
> **`https:` page → `wss:` socket**, **`http:` page → `ws:` socket.**
> The code in §6 derives this automatically so you never get it wrong.

---

## 3. What messages will I receive?

Every message is a **JSON object** with an `"event"` field telling you what kind it
is. There are two kinds you care about.

### 3a. `price_update` — the main event (this is what you render)

Sent about every 2 seconds while the market is active. Example:

```json
{
  "event": "price_update",
  "ts": "2026-07-03 10:18:00+05:30",
  "feed_source": "websocket",
  "indices": [
    {
      "name": "NIFTY 50",
      "ltp": 24812.35,
      "pct_change": 0.62,
      "change": 152.4,
      "high": 24850.0,
      "low": 24610.1,
      "open": 24660.0,
      "sector": "INDEX"
    }
  ],
  "prices": [
    { "symbol": "RELIANCE", "sector": "Energy",  "ltp": 2934.5, "pct_change": 1.24 },
    { "symbol": "TCS",      "sector": "IT",       "ltp": 3890.0, "pct_change": -0.35 }
  ]
}
```

**Field-by-field:**

| Field | Meaning |
|---|---|
| `event` | Always `"price_update"` for this message type |
| `ts` | Timestamp of the latest candle, IST (string). Use for a "last updated" label |
| `feed_source` | `"websocket"` (live exchange feed) or `"rest_fallback"` (feed stalled; prices still valid but coming from a backup poll). You can show a small "delayed/backup" badge when this is `rest_fallback` |
| `indices` | Array of index tickers (NIFTY 50, BANK NIFTY, sector indices, etc.) |
| `prices` | Array of per-stock prices — **this is your main table/grid data** |

**Inside each `prices` item:**

| Field | Meaning |
|---|---|
| `symbol` | Stock symbol, e.g. `"RELIANCE"` — **use this as the unique key** in your UI list |
| `sector` | Sector name, for grouping/coloring |
| `ltp` | **Last Traded Price** — the current price in rupees (₹). This is *the* price to display |
| `pct_change` | Percent change vs the day's open (e.g. `1.24` means +1.24%). Positive = green, negative = red |

> **Which price do I show?** → `ltp` (Last Traded Price). It's the live price of the
> stock right now. `pct_change` is how much it's up/down today, in percent.

**Important:** `prices` only contains stocks that currently have a price (`ltp > 0`).
Early in the day or for an untraded stock, a symbol may be **absent** from the array.
So don't assume every stock appears in every message — **merge** updates into your
existing state keyed by `symbol` (see §7), don't replace blindly.

### 3b. Lightweight "something recalculated" events (optional to use)

You'll also receive small messages like:

```json
{ "event": "sector_scope", "updated_at": "2026-07-03 10:18:00+05:30" }
```

The `event` can be `sector_scope`, `breakout_filter`, `cz`, `sp_5m`, `sp_1h_final`,
and similar. These are **notifications** that a server-side calculation refreshed —
they carry **no data**, just a name and a time. When you see one, if you have a panel
that shows that data, you can re-fetch it from its REST endpoint. **If you're just
building a live price grid, you can ignore these entirely.**

> **Golden rule:** Always branch on `msg.event`. Handle `price_update`; ignore any
> event you don't recognize. This makes your code future-proof if new events are added.

---

## 4. The whole flow (what happens, start to finish)

```
1. Page loads.
2. Your JS opens a WebSocket to wss://host/ws.
3. Server accepts the connection (no login needed).
4. Server immediately starts pushing "price_update" messages (~every 2s).
5. Your onmessage handler parses each JSON message.
6. For "price_update", you update your UI state → React/DOM re-renders → prices tick.
7. If the connection drops (wifi blip, server restart, laptop sleep),
   your onclose handler fires → you wait a moment → you reconnect (§8).
8. When the user leaves the page, you close the socket.
```

That's it. Connect → listen → update UI → reconnect if dropped.

---

## 5. How often do prices update, and why "~2 seconds"?

- The server runs a loop that **broadcasts a `price_update` every 2 seconds**.
- It only sends if there is at least one stock with a live price. Outside market
  hours (Indian market: **09:15–15:30 IST, Mon–Fri**) prices don't change, so you may
  see repeated/identical values or fewer updates.
- The underlying prices come from the exchange feed, aggregated into 1-minute candles,
  but the **`ltp` you receive is the latest tick-level price** — so it can move within
  those 2-second pushes.
- `feed_source: "rest_fallback"` means the live socket to the exchange stalled and the
  server switched to polling; prices are still correct, just refreshed a bit less
  granularly. Show a subtle indicator if you like, but you don't have to.

**Practical takeaway:** expect a new snapshot about **every 2 seconds** during market
hours. Don't build anything assuming sub-second updates.

---

## 6. Minimal working example (plain JavaScript, no framework)

Start here to prove it works. Paste into an HTML file's `<script>` and open it.

```html
<!doctype html>
<html>
<body>
  <h3>Live Prices <span id="status">connecting…</span></h3>
  <table border="1" cellpadding="6">
    <thead><tr><th>Symbol</th><th>Sector</th><th>LTP (₹)</th><th>% Change</th></tr></thead>
    <tbody id="rows"></tbody>
  </table>

<script>
  // 1) Build the correct URL. https page -> wss, http page -> ws.
  //    For local dev against a backend on port 8000, hardcode if needed:
  //    const WS_URL = "ws://localhost:8000/ws";
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const WS_URL = `${proto}//${location.host}/ws`;  // same host as the page
  // If your API is on a DIFFERENT host than your frontend, set it explicitly:
  // const WS_URL = "wss://your-api-host.onrender.com/ws";

  const statusEl = document.getElementById("status");
  const rowsEl = document.getElementById("rows");

  // We keep prices in a Map keyed by symbol so updates MERGE, not overwrite.
  const bySymbol = new Map();

  function connect() {
    const ws = new WebSocket(WS_URL);

    ws.onopen = () => { statusEl.textContent = "🟢 connected"; };

    ws.onmessage = (event) => {
      const msg = JSON.parse(event.data);          // frames arrive as JSON strings
      if (msg.event !== "price_update") return;    // ignore everything else

      for (const p of msg.prices) {
        bySymbol.set(p.symbol, p);                 // merge/update by symbol
      }
      render();
    };

    ws.onclose = () => {
      statusEl.textContent = "🔴 disconnected — reconnecting…";
      setTimeout(connect, 2000);                   // simple reconnect (see §8 for better)
    };

    ws.onerror = () => ws.close();                 // force onclose -> triggers reconnect
  }

  function render() {
    const rows = [...bySymbol.values()].sort((a, b) => a.symbol.localeCompare(b.symbol));
    rowsEl.innerHTML = rows.map(p => `
      <tr>
        <td>${p.symbol}</td>
        <td>${p.sector}</td>
        <td>${p.ltp.toFixed(2)}</td>
        <td style="color:${p.pct_change >= 0 ? 'green' : 'red'}">
          ${p.pct_change >= 0 ? '+' : ''}${p.pct_change.toFixed(2)}%
        </td>
      </tr>`).join("");
  }

  connect();
</script>
</body>
</html>
```

If you see rows appear and prices change during market hours, **the connection works.**
Everything else is polish.

---

## 7. Why you MUST merge by `symbol` (a common bug)

Beginners often do `setState(msg.prices)` — replacing the whole list every message.
That breaks because:

- Not every stock is in every message (untraded stocks are omitted).
- If message #5 has only 3 stocks, your table would flicker down to 3 rows.

**Correct pattern:** keep a dictionary/Map keyed by `symbol` and update entries:

```js
for (const p of msg.prices) {
  bySymbol.set(p.symbol, p);   // add or overwrite just this symbol
}
```

Now a stock that stops appearing simply keeps its last known price instead of vanishing.

---

## 8. Reconnection (the part that makes it production-ready)

Connections *will* drop — server redeploys, wifi hiccups, laptop sleep, phones
backgrounding the tab. A real app must reconnect automatically. Use **exponential
backoff** (wait a bit longer each failed try, up to a cap) so you don't hammer a
server that's down.

```js
let backoff = 1000;                    // start at 1s
const MAX_BACKOFF = 15000;             // cap at 15s

function connect() {
  const ws = new WebSocket(WS_URL);

  ws.onopen = () => {
    backoff = 1000;                    // reset backoff once connected
    console.log("connected");
  };

  ws.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    if (msg.event === "price_update") handlePrices(msg);
  };

  ws.onclose = () => {
    console.log(`disconnected — retrying in ${backoff}ms`);
    setTimeout(connect, backoff);
    backoff = Math.min(backoff * 2, MAX_BACKOFF);  // 1s, 2s, 4s, 8s, 15s, 15s…
  };

  ws.onerror = () => ws.close();       // errors don't auto-close; force it
}
```

**Also handle the browser tab lifecycle** — reconnect promptly when the user returns:

```js
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && (!ws || ws.readyState === WebSocket.CLOSED)) {
    connect();
  }
});
```

---

## 9. React example (hook you can drop in)

If you're using React, wrap all of the above in a custom hook so components just get
live prices.

```jsx
import { useEffect, useRef, useState, useCallback } from "react";

function useLivePrices() {
  const [prices, setPrices] = useState({});   // { RELIANCE: {...}, TCS: {...} }
  const [indices, setIndices] = useState([]);
  const [connected, setConnected] = useState(false);
  const [feedSource, setFeedSource] = useState("websocket");
  const wsRef = useRef(null);
  const backoffRef = useRef(1000);

  const connect = useCallback(() => {
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    // Point this at your API host. For same-origin dev via a proxy, `${location.host}` works.
    const url = `${proto}//${location.host}/ws`;
    const ws = new WebSocket(url);
    wsRef.current = ws;

    ws.onopen = () => { setConnected(true); backoffRef.current = 1000; };

    ws.onmessage = (event) => {
      const msg = JSON.parse(event.data);
      if (msg.event !== "price_update") return;   // ignore recalculation events
      setFeedSource(msg.feed_source);
      setIndices(msg.indices || []);
      setPrices(prev => {
        const next = { ...prev };
        for (const p of msg.prices) next[p.symbol] = p;   // MERGE by symbol
        return next;
      });
    };

    ws.onclose = () => {
      setConnected(false);
      const wait = backoffRef.current;
      backoffRef.current = Math.min(wait * 2, 15000);
      setTimeout(connect, wait);
    };

    ws.onerror = () => ws.close();
  }, []);

  useEffect(() => {
    connect();
    return () => wsRef.current?.close();   // clean up on unmount
  }, [connect]);

  return { prices, indices, connected, feedSource };
}

// --- Usage in a component ---
function PriceTable() {
  const { prices, connected, feedSource } = useLivePrices();
  const rows = Object.values(prices).sort((a, b) => a.symbol.localeCompare(b.symbol));

  return (
    <div>
      <div>{connected ? "🟢 Live" : "🔴 Reconnecting…"}
           {feedSource === "rest_fallback" && " (backup feed)"}</div>
      <table>
        <thead><tr><th>Symbol</th><th>Sector</th><th>LTP</th><th>%</th></tr></thead>
        <tbody>
          {rows.map(p => (
            <tr key={p.symbol}>
              <td>{p.symbol}</td>
              <td>{p.sector}</td>
              <td>{p.ltp.toFixed(2)}</td>
              <td style={{ color: p.pct_change >= 0 ? "green" : "red" }}>
                {p.pct_change >= 0 ? "+" : ""}{p.pct_change.toFixed(2)}%
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
```

---

## 10. Keeping the connection alive (heartbeat)

Some proxies/load balancers close a socket that's been "quiet" for a while. The
server here treats any text you send as a harmless keepalive (it reads and ignores
it). So you *may* send a ping every ~30s to keep intermediaries happy:

```js
// after ws.onopen
const heartbeat = setInterval(() => {
  if (ws.readyState === WebSocket.OPEN) ws.send("ping");   // content ignored by server
}, 30000);
// clear it in onclose: clearInterval(heartbeat);
```

This is optional — try without it first. Add it only if you observe connections
dropping after periods of inactivity. Since the server pushes every ~2s during market
hours, idle drops are mainly a concern **outside** trading hours.

---

## 11. Local development setup

Your frontend (e.g. Vite on `localhost:5173`) and the API (`localhost:8000`) run on
**different ports = different origins**. Two options:

**Option A — point directly at the API (simplest):**
```js
const WS_URL = "ws://localhost:8000/ws";
```

**Option B — proxy through your dev server** (so you can use `${location.host}`).
For **Vite**, in `vite.config.js`:
```js
export default {
  server: {
    proxy: {
      "/ws": { target: "ws://localhost:8000", ws: true },   // note: ws:true is required
    },
  },
};
```
Then `const WS_URL = \`${proto}//${location.host}/ws\``; works in dev and prod.

> WebSockets do **not** use CORS the way REST does, so you won't hit CORS errors on the
> socket itself. But mixed content still applies (`https` page cannot open `ws://`).

---

## 12. Debugging checklist (when it "doesn't work")

Open browser **DevTools → Network → filter "WS"** — click the socket to see frames.

| Symptom | Likely cause | Fix |
|---|---|---|
| Connection fails immediately on an HTTPS site | Used `ws://` on an `https://` page | Use `wss://` |
| `onopen` never fires, no error detail | Wrong host/port, or API not running | Verify the API is up; hit `GET /api/health` in a browser |
| Connects, but no messages | Outside market hours, or no stock has a price yet | Test during 09:15–15:30 IST; the server skips empty broadcasts |
| Messages arrive but UI shows nothing | Not branching on `msg.event`, or replacing state instead of merging | See §3b and §7 |
| Table flickers / rows disappear | Replacing the whole list each message | Merge by `symbol` (§7) |
| Drops after a minute of inactivity | Proxy idle timeout | Add the heartbeat (§10) |
| Works locally, fails in prod | `ws://` hardcoded, or wrong prod host | Derive scheme from `location.protocol`; set prod host explicitly |
| `JSON.parse` throws | Assuming every frame is JSON you expect | Wrap parse in try/catch; ignore unknown shapes |

---

## 13. Summary — the 6 things to remember

1. Connect to **`wss://host/ws`** (or `ws://` on http). **No auth, no subscribe** — just listen.
2. Every message is JSON with an **`event`** field. Handle **`price_update`**, ignore the rest.
3. The price to display is **`ltp`** (₹). The day change is **`pct_change`** (%).
4. Updates arrive **~every 2 seconds** during market hours (09:15–15:30 IST, Mon–Fri).
5. **Merge** updates into state **keyed by `symbol`** — don't replace the whole list.
6. Always **reconnect with backoff** on `onclose`; clean up the socket on unmount.
```
