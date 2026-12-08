"use client";

import { useEffect, useState } from "react";
import { useAuthStore } from "@/store/useAuthStore";
import { useWatchlistStore } from "@/store/useWatchlistStore";
import { apiClient, setCookie, deleteCookie, getCookie } from "@/lib/api";
import { usePathname, useRouter } from "next/navigation";

export function AuthInitializer({ children }) {
  const setAccessToken = useAuthStore((state) => state.setAccessToken);
  const clearAuth = useAuthStore((state) => state.clearAuth);
  const accessToken = useAuthStore((state) => state.accessToken);
  const [loading, setLoading] = useState(true);
  const pathname = usePathname();
  const router = useRouter();

  useEffect(() => {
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
      const explicitLogout = typeof window !== "undefined" && localStorage.getItem("explicit_logout") === "true";

      // If the user has explicitly logged out, skip auto-refreshing the session
      if (explicitLogout) {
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
        const response = await apiClient.post("/api/auth/refresh");
        const data = response.data;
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
        clearAuth();
        deleteCookie("logged_in");
        if (isProtectedPath) {
          router.replace("/login");
        }
      } finally {
        setLoading(false);
      }
    }

    if (!accessToken) {
      initializeAuth();
    } else {
      // If already authenticated and visiting login page, redirect to dashboard
      if (pathname.startsWith("/login")) {
        router.replace("/oianalytics");
      }
      setLoading(false);
    }
  }, [pathname, accessToken, setAccessToken, clearAuth, router]);

  if (loading) {
    return (
      <div className="min-h-screen w-full flex items-center justify-center bg-white text-black dark:bg-neutral-950 dark:text-white">
        <div className="flex flex-col items-center gap-3">
          <div className="animate-spin rounded-full h-8 w-8 border-t-2 border-primary"></div>
          <span className="text-[10px] font-bold uppercase tracking-wider text-neutral-400">Loading Orbit Workspace...</span>
        </div>
      </div>
    );
  }

  return children;
}
