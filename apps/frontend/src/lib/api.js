import axios from "axios";
import { useAuthStore } from "@/store/useAuthStore";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL !== undefined 
  ? process.env.NEXT_PUBLIC_API_BASE_URL 
  : "http://127.0.0.1:8000";

export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  withCredentials: true, // Sends cookies automatically
  // Render's free tier spins the instance down after ~15 min idle; the first
  // request then pays a 30-60s cold start. A 15s timeout killed those requests
  // (and the subsequent Render proxy 502s) on the CZ / sector pages. 60s stays
  // bounded -- a truly hung server still can't hold the UI forever -- while
  // letting a waking instance actually answer.
  timeout: 60000,
});

// A cold Render free instance either hangs (until our 60s timeout fires ->
// ECONNABORTED) or the connection drops (no response). ONE retry with backoff +
// jitter lets the now-woken instance answer. We deliberately do NOT retry
// 502/503/504: those are the server telling us it's overloaded, and the CZ /
// dashboard pages fan out ~15 GETs at once -- retrying each on overload turns
// one struggling request into a retry storm that guarantees more 502s. Never
// retries POSTs, cancelled requests, or the auth endpoints.
const GET_RETRIES = 1;
const RETRY_BASE_MS = 1500;

// POST /api/auth/login is the ONE POST we retry, and only when the request died
// with no response at all (connection reset / client timeout) -- never on a real
// HTTP answer, so a 401 still fails instantly as "wrong password".
//
// Why: the Render free instance is restarted regularly (OOM at its 512Mi limit,
// and health checks that time out while the schedulers block the event loop).
// A restart drops every in-flight connection, so a login that the user just
// submitted comes back to axios as a bare ERR_NETWORK -> the login screen showed
// "Network Error" and the user had to guess when to try again. The instance is
// back in roughly 30s, so we re-send the login across that window instead.
//
// Re-sending is safe: login creates no resource -- same email+password in, same
// tokens out. Worst case it spends attempts from the backend's per-IP+email
// limiter (10 per 60s), and 1 + 3 attempts stays well inside that.
const LOGIN_URL = "/api/auth/login";
// A free-tier instance that has been idle ~15 min needs 30-60s to come back, so
// the window has to cover that: 3+8+15+25 = ~51s of waiting plus the attempts
// themselves. 1 + 4 attempts still sits inside the backend's 10-per-60s limiter.
const LOGIN_RETRY_DELAYS_MS = [3000, 8000, 15000, 25000];
// While an instance is starting, Render's edge proxy answers for it with a
// 502/503/504 instead of letting the request hang. That IS a cold start, but it
// arrives as a real HTTP response, so the "no response at all" test below missed
// it and login failed on the spot with "could not reach the server" - the exact
// dead end the retry was added to remove. Safe to re-send here because this is a
// single login request, not the dashboards' fan-out of GETs.
const LOGIN_WAKE_STATUSES = new Set([502, 503, 504]);

// Render's edge proxy answers 429 (before our app sees the request) when the
// dashboards' pollers burst together. One shared cooldown makes EVERY caller
// back off instead of each poller hammering the proxy and extending the block.
// Auth 429s are per-email app limits (OTP cooldown / lockout), so they never
// set the global cooldown.
const RATE_LIMIT_DEFAULT_MS = 5000;
const RATE_LIMIT_MAX_MS = 60000;
let rateLimitedUntil = 0;
const isAuthUrl = (url) => (url || "").startsWith("/api/auth/");

function rateLimitCooldownMs(response) {
  const retryAfter = Number(response?.headers?.["retry-after"]);
  const ms = Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter * 1000 : RATE_LIMIT_DEFAULT_MS;
  return Math.min(ms, RATE_LIMIT_MAX_MS);
}

// Request interceptor: wait out an active 429 cooldown, then attach the token
apiClient.interceptors.request.use(
  async (config) => {
    // Through this site, so that the login cookie is its own: Safari and Incognito refuse
    // another site's cookie, and Sign Out has to reach it to end the session on the server.
    if (isAuthUrl(config.url)) config.baseURL = "";
    const wait = rateLimitedUntil - Date.now();
    if (wait > 0 && !isAuthUrl(config.url)) {
      // Jitter so the queued requests don't all fire on the same tick.
      await new Promise((resolve) => setTimeout(resolve, wait + Math.floor(Math.random() * 1000)));
    }
    const token = useAuthStore.getState().accessToken;
    if (token) {
      config.headers["Authorization"] = `Bearer ${token}`;
    }
    return config;
  },
  (error) => Promise.reject(error)
);

// Response interceptor to handle token refresh
let isRefreshing = false;
let failedQueue = [];

const processQueue = (error, token = null) => {
  failedQueue.forEach((prom) => {
    if (error) {
      prom.reject(error);
    } else {
      prom.resolve(token);
    }
  });
  failedQueue = [];
};

apiClient.interceptors.response.use(
  (response) => response,
  async (error) => {
    const originalRequest = error.config;

    // Transparent retry for idempotent GETs that died before the server could
    // answer: our client-side timeout (ECONNABORTED) or a network drop with no
    // response -- i.e. a cold instance that hadn't woken yet. NOT for 5xx
    // responses (see GET_RETRIES note: retrying overload amplifies it).
    // Cancelled requests (ERR_CANCELED from an aborted/superseded call) must
    // never be resurrected.
    const method = (originalRequest?.method || "").toLowerCase();

    if (error.response?.status === 429 && originalRequest && !isAuthUrl(originalRequest.url)) {
      rateLimitedUntil = Math.max(rateLimitedUntil, Date.now() + rateLimitCooldownMs(error.response));
      // One retry for GETs; the request interceptor holds it until the cooldown ends.
      if (method === "get" && !originalRequest._rateLimitRetried) {
        originalRequest._rateLimitRetried = true;
        return apiClient(originalRequest);
      }
    }

    const isColdStart =
      error.code !== "ERR_CANCELED" &&
      (error.code === "ECONNABORTED" || !error.response);
    // Login: ride out a backend restart or cold start rather than surfacing it
    // as a dead end - either the request died outright, or the edge proxy
    // answered for an instance that is still booting.
    const isLoginWake = isColdStart || LOGIN_WAKE_STATUSES.has(error.response?.status);
    if (originalRequest && isLoginWake && originalRequest.url === LOGIN_URL) {
      const loginTries = originalRequest._loginRetries || 0;
      if (loginTries < LOGIN_RETRY_DELAYS_MS.length) {
        originalRequest._loginRetries = loginTries + 1;
        const wait = LOGIN_RETRY_DELAYS_MS[loginTries] + Math.floor(Math.random() * 500);
        await new Promise((resolve) => setTimeout(resolve, wait));
        return apiClient(originalRequest);
      }
    }

    const retried = originalRequest?._transientRetries || 0;
    if (
      originalRequest &&
      method === "get" &&
      isColdStart &&
      retried < GET_RETRIES &&
      originalRequest.url !== "/api/auth/refresh"
    ) {
      originalRequest._transientRetries = retried + 1;
      // Backoff with jitter so a fan-out of GETs that all timed out together
      // don't retry in lockstep and re-stampede the waking instance.
      const delay = RETRY_BASE_MS * (retried + 1) + Math.floor(Math.random() * 500);
      await new Promise((resolve) => setTimeout(resolve, delay));
      return apiClient(originalRequest);
    }

    // Handle 401 errors for authenticated requests (exempt public auth endpoints)
    const isPublicAuthEndpoint =
      originalRequest?.url === "/api/auth/login" ||
      originalRequest?.url === "/api/auth/register" ||
      originalRequest?.url === "/api/auth/send-otp" ||
      originalRequest?.url === "/api/auth/forget" ||
      originalRequest?.url === "/api/auth/refresh";

    if (error.response?.status === 401 && !originalRequest._retry && !isPublicAuthEndpoint) {
      if (isRefreshing) {
        return new Promise((resolve, reject) => {
          failedQueue.push({ resolve, reject });
        })
          .then((token) => {
            // Mark the retry here too. Without it, a queued request whose
            // refreshed token is still rejected starts its OWN refresh cycle --
            // N concurrent 401s produced N refresh POSTs and clearAuth() never
            // ran, leaving the user on a dead page instead of the login screen.
            originalRequest._retry = true;
            originalRequest.headers["Authorization"] = `Bearer ${token}`;
            return apiClient(originalRequest);
          })
          .catch((err) => Promise.reject(err));
      }

      originalRequest._retry = true;
      isRefreshing = true;

      try {
        const response = await apiClient.post("/api/auth/refresh");
        const data = response.data;
        const newToken = data.token || data.accessToken || data.access_token || data.data?.token || data.data?.accessToken;

        if (newToken) {
          useAuthStore.getState().setAccessToken(newToken);
          processQueue(null, newToken);
          originalRequest.headers["Authorization"] = `Bearer ${newToken}`;
          return apiClient(originalRequest);
        } else {
          throw new Error("No token returned from refresh API");
        }
      } catch (refreshError) {
        processQueue(refreshError, null);
        useAuthStore.getState().clearAuth();
        // Redirect to login if window is available
        if (typeof window !== "undefined" && !window.location.pathname.startsWith("/login")) {
          window.location.href = "/login";
        }
        return Promise.reject(refreshError);
      } finally {
        isRefreshing = false;
      }
    }

    // The refresh endpoint itself returning 401 means the session is genuinely
    // dead. The guard above deliberately skips the recovery block for this URL,
    // so clear auth and redirect here or the user keeps a stale token and sits
    // on a page that can never load.
    if (error.response?.status === 401 && originalRequest?.url === "/api/auth/refresh") {
      useAuthStore.getState().clearAuth();
      if (typeof window !== "undefined" && !window.location.pathname.startsWith("/login")) {
        window.location.href = "/login";
      }
    }

    // Standardize error message formatting matching our previous apiRequest function
    let errorMsg = "An error occurred.";
    if (LOGIN_WAKE_STATUSES.has(error.response?.status) && isAuthUrl(originalRequest?.url)) {
      // Every wake-up attempt is spent. The proxy's own 502 body says nothing
      // useful, so say what actually happened and that waiting is the fix.
      errorMsg =
        "The server is starting up and did not answer in time. Please try again in about a minute.";
    } else if (error.response?.data) {
      const data = error.response.data;
      if (Array.isArray(data.detail)) {
        errorMsg = data.detail.map((d) => d.msg || d.message || (typeof d === "string" ? d : JSON.stringify(d))).join(", ");
      } else {
        errorMsg = data.detail || data.message || data.msg || data.error || data.err || (typeof data === "string" ? data : errorMsg);
      }
    } else if (isColdStart && isAuthUrl(originalRequest?.url)) {
      // Raw axios text ("Network Error" / "timeout of 60000ms exceeded") told the
      // user nothing and looked like their credentials were wrong. Say what it
      // actually is: the request never reached a running server.
      errorMsg =
        "Could not reach the server - it may be restarting. Please wait a moment and try again.";
    } else if (error.message) {
      errorMsg = error.message;
    }
    
    // Keep the status and body on the error: rejecting with a bare Error threw
    // away the only way a caller could tell 404 from 500 from a network drop.
    const wrapped = new Error(errorMsg);
    wrapped.status = error.response?.status;
    wrapped.data = error.response?.data;
    return Promise.reject(wrapped);
  }
);

export const AUTH_MESSAGES = {
  validation: {
    emailRequired: "Please enter your Email first.",
    otpRequired: "Please enter the 6-Digit OTP.",
  },
  otp: {
    success: "OTP sent successfully to your email!",
    error: "Failed to send OTP. Please try again.",
  },
  register: {
    success: "Registration successful! You can now sign in.",
    error: "Registration failed. Please try again.",
  },
  login: {
    success: "Logged in successfully! Redirecting...",
    error: "Failed to sign in. Please verify your credentials.",
  }
};

// Cookie helper functions
export function setCookie(name, value, days = 7) {
  if (typeof document === "undefined") return;
  const expires = new Date(Date.now() + days * 864e5).toUTCString();
  document.cookie = `${name}=${encodeURIComponent(value)}; expires=${expires}; path=/; SameSite=Lax; Secure`;
}

export function getCookie(name) {
  if (typeof document === "undefined") return "";
  return document.cookie.split("; ").reduce((r, v) => {
    const parts = v.split("=");
    return parts[0] === name ? decodeURIComponent(parts[1] || "") : r;
  }, "");
}

export function deleteCookie(name) {
  if (typeof document === "undefined") return;
  document.cookie = `${name}=; expires=Thu, 01 Jan 1970 00:00:00 UTC; path=/; SameSite=Lax; Secure`;
}

/**
 * Generic API helper for HTTP requests matching original interface.
 *
 * Concurrent identical GETs are coalesced: several dashboards poll /api/stocks
 * (and /api/indices) on overlapping ticks, and each used to open its own HTTP
 * request against the same URL. Keying an in-flight promise by method+url means
 * they now share one round-trip and one token-refresh cycle. Coalesced callers
 * get the same resolved payload, so no consumer's cadence or semantics change.
 */
const inFlightGets = new Map();

export async function apiRequest(endpoint, { method = "GET", body, headers, ...customOptions } = {}) {
  const config = {
    method,
    url: endpoint,
    headers,
    ...customOptions,
  };

  if (body) {
    config.data = body;
  }

  if (method === "GET") {
    const key = `GET ${endpoint} ${JSON.stringify(customOptions?.params ?? null)}`;
    const pending = inFlightGets.get(key);
    if (pending) return pending;
    const request = apiClient(config)
      .then((response) => response.data)
      .finally(() => inFlightGets.delete(key));
    inFlightGets.set(key, request);
    return request;
  }

  const response = await apiClient(config);
  return response.data;
}

/**
 * Helper to make a POST request.
 */
export function apiPost(endpoint, body, options = {}) {
  return apiRequest(endpoint, { ...options, method: "POST", body });
}

/**
 * Helper to make a GET request.
 */
export function apiGet(endpoint, options = {}) {
  return apiRequest(endpoint, { ...options, method: "GET" });
}

/**
 * GET /api/stocks returns { count, stocks: [...] }; unwrap to the array.
 * Tolerates a bare array too, so callers never re-check the shape.
 */
export function unwrapStocks(res) {
  if (Array.isArray(res)) return res;
  if (Array.isArray(res?.stocks)) return res.stocks;
  return [];
}
