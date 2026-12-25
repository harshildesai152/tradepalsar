"use client";

import { useEffect, useState } from "react";
import { useAuthStore } from "@/store/useAuthStore";
import { useWatchlistStore } from "@/store/useWatchlistStore";
import { apiClient, setCookie, deleteCookie, getCookie } from "@/lib/api";
import { usePathname, useRouter } from "next/navigation";

// A server restart takes about half a minute (22-34 s on Render's free plan, Dec 2026) and ends
// nobody's session. So while there is no answer, keep asking this long before going to the login page.
const KEEP_ASKING_MS = 60000;
const RETRY_DELAYS_MS = [2000, 4000, 6000, 8000]; // the last one repeats

// Only the server can say that a session is over (401). No answer, a 5xx from the proxy in front
// of a restarting server, or a 429 says nothing about it.
const isNoAnswer = (status) => !status || status === 429 || status >= 500;

const hasLoggedOut = () => localStorage.getItem("explicit_logout") === "true"; // here or in another tab

export function AuthInitializer({ children }) {
  const setAccessToken = useAuthStore((state) => state.setAccessToken);
  const clearAuth = useAuthStore((state) => state.clearAuth);
  const accessToken = useAuthStore((state) => state.accessToken);
  const [loading, setLoading] = useState(true);
  const [reconnecting, setReconnecting] = useState(false); // a page that needs a session waits for the server
  const pathname = usePathname();
  const router = useRouter();

  useEffect(() => {
    let stopped = false; // another page was opened, or the session is there: the next run takes over

    // Resolves with the server's answer, or with null once stopped.
    async function refreshSession(keepAsking) {
      let giveUpAt = null;
      for (let attempt = 0; ; attempt++) {
        try {
          // The first request has the client's full 60 s, because a cold start can take that long.
          const options = giveUpAt ? { timeout: Math.max(giveUpAt - Date.now(), 20000) } : undefined;
          return await apiClient.post("/api/auth/refresh", undefined, options);
        } catch (err) {
          if (stopped) return null;
          if (!keepAsking || !isNoAnswer(err.status)) throw err;
          giveUpAt = giveUpAt ?? Date.now() + KEEP_ASKING_MS;
          const delay = RETRY_DELAYS_MS[Math.min(attempt, RETRY_DELAYS_MS.length - 1)] + Math.random() * 1000;
          if (Date.now() + delay > giveUpAt) throw err;
          setReconnecting(true);
          await new Promise((resolve) => setTimeout(resolve, delay));
          if (stopped) return null;
          if (hasLoggedOut()) throw err;
        }
      }
    }

    async function initializeAuth() {
      const isAuthPath = pathname.startsWith("/login");
      const isProtectedPath =
        pathname.startsWith("/oianalytics") ||
        pathname.startsWith("/buildup") ||
        pathname.startsWith("/stock-oi") ||
        pathname.startsWith("/sectorscope") ||
        pathname.startsWith("/cz") ||
        pathname.startsWith("/signals") ||
        pathname.startsWith("/journal") ||
        pathname.startsWith("/ops") ||
        pathname.startsWith("/watchlist") ||
        pathname.startsWith("/dmpe") ||
        pathname.startsWith("/stock") ||
        pathname.startsWith("/account");
      const loggedInCookie = getCookie("logged_in") === "true";

      // If the user has explicitly logged out, skip auto-refreshing the session
      if (hasLoggedOut()) {
        clearAuth();
        deleteCookie("logged_in");
        if (isProtectedPath) {
          router.replace("/login");
        } else {
          setLoading(false);
        }
        return;
      }

      // Do not attempt background refresh if visiting login page without logged_in status
      if (isAuthPath && !loggedInCookie) {
        setLoading(false);
        return;
      }

      try {
        const response = await refreshSession(isProtectedPath);
        if (stopped) return;
        const data = hasLoggedOut() ? {} : response.data;
        const token = data.token || data.accessToken || data.access_token || data.data?.token || data.data?.accessToken;
        
        if (token) {
          setAccessToken(token);
          setCookie("logged_in", "true", 30);
          useWatchlistStore.getState().load();
          if (isAuthPath) {
            router.replace("/oianalytics");
          }
        } else {
          clearAuth();
          deleteCookie("logged_in");
          if (isProtectedPath) {
            router.replace("/login");
          }
        }
      } catch (err) {
        if (stopped) return;
        clearAuth();
        // All tabs share this cookie, and without it each of them ends up on the login page. A public
        // page needs no session, so no answer there is no reason to remove it.
        if (isProtectedPath || !isNoAnswer(err.status)) {
          deleteCookie("logged_in");
        }
        if (isProtectedPath) {
          router.replace("/login");
        }
      } finally {
        if (!stopped) {
          setReconnecting(false);
          setLoading(false);
        }
      }
    }

    if (!accessToken) {
      initializeAuth();
    } else {
      // If already authenticated and visiting login page, redirect to dashboard
      if (pathname.startsWith("/login")) {
        router.replace("/oianalytics");
      }
      setReconnecting(false);
      setLoading(false);
    }

    return () => {
      stopped = true;
    };
  }, [pathname, accessToken, setAccessToken, clearAuth, router]);

  if (loading || reconnecting) {
    return (
      <div className="min-h-screen w-full flex items-center justify-center bg-white text-black dark:bg-neutral-950 dark:text-white">
        <div className="flex flex-col items-center gap-3">
          <div className="animate-spin rounded-full h-8 w-8 border-t-2 border-primary"></div>
          <span className="text-[10px] font-bold uppercase tracking-wider text-neutral-400" role="status">
            {reconnecting ? "The server is starting up. Reconnecting..." : "Loading Orbit Workspace..."}
          </span>
        </div>
      </div>
    );
  }

  return children;
}
