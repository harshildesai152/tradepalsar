"use client";

import { useCallback, useEffect, useRef, useState, useTransition } from "react";
import { usePathname, useRouter } from "next/navigation";

// Every page reachable from the sidebar / bottom nav. Prefetched in the
// background so a menu click opens the page from cache instead of waiting
// for the server.
export const MENU_ROUTES = [
  "/oianalytics",
  "/oianalytics/buildup",
  "/oianalytics/stock-oi",
  "/sectorscope",
  "/sectorscope/sp-structure",
  "/sectorscopestructure",
  "/cz",
  "/dmpe",
  "/watchlist",
  "/signals",
  "/journal",
  "/account",
  "/ops",
  "/",
];

// Sidebar and bottom nav both use this hook; warm the routes once per few
// minutes per browser tab, not once per mounted menu.
const PREFETCH_EVERY_MS = 4 * 60 * 1000;
let lastPrefetch = 0;

/**
 * Menu navigation with instant feedback.
 *
 * - `go(href)` marks the clicked item as pending right away (before the next
 *   page has loaded) and navigates inside a transition, so `pendingHref`
 *   stays set until the new page is on screen.
 * - `go(href, onSamePage)`: Trade Chat and News open inside the current page
 *   without changing its path, so a click on the page's own menu item has
 *   nowhere to navigate. `onSamePage` runs then, to switch the page back to
 *   its main view.
 * - All menu routes are prefetched once the browser is idle.
 */
export function useMenuNavigation() {
  const router = useRouter();
  const pathname = usePathname();
  const [isPending, startTransition] = useTransition();
  const [target, setTarget] = useState(null);
  const safety = useRef(null);

  useEffect(() => {
    const run = () => {
      const now = Date.now();
      if (now - lastPrefetch < PREFETCH_EVERY_MS) return;
      lastPrefetch = now;
      for (const href of MENU_ROUTES) {
        if (href !== pathname) {
          try {
            router.prefetch(href);
          } catch {
            /* prefetch is best effort */
          }
        }
      }
    };
    if (typeof window === "undefined") return undefined;
    if ("requestIdleCallback" in window) {
      const id = window.requestIdleCallback(run, { timeout: 2500 });
      return () => window.cancelIdleCallback(id);
    }
    const id = setTimeout(run, 1200);
    return () => clearTimeout(id);
    // Prefetch once per mounted page.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => () => clearTimeout(safety.current), []);

  const go = useCallback(
    (href, onSamePage) => {
      const [path, query] = href.split("?");
      if (path === pathname && !query) {
        if (!onSamePage) return;
        onSamePage();
        // Drop a leftover ?tab=... so a refresh keeps the main view.
        if (new URLSearchParams(window.location.search).has("tab")) {
          window.history.replaceState(null, "", path);
        }
        return;
      }
      setTarget(href);
      clearTimeout(safety.current);
      // Never leave an item spinning if a navigation is dropped.
      safety.current = setTimeout(() => setTarget(null), 15000);
      startTransition(() => router.push(href));
    },
    [pathname, router],
  );

  const prefetch = useCallback(
    (href) => {
      try {
        router.prefetch(href);
      } catch {
        /* best effort */
      }
    },
    [router],
  );

  // A different page unmounts this menu, so the mark lives until then. A
  // query-only move on the same page (e.g. ?tab=News) clears it as soon as
  // its transition finishes.
  const wasPending = useRef(false);
  useEffect(() => {
    if (isPending) wasPending.current = true;
    else if (wasPending.current) {
      wasPending.current = false;
      if (target && target.split("?")[0] === pathname) setTarget(null);
    }
  }, [isPending, target, pathname]);
  const pendingHref = target;

  // Busy cursor while the next page loads.
  useEffect(() => {
    if (!pendingHref) return undefined;
    const el = document.documentElement;
    el.classList.add("nav-pending");
    return () => el.classList.remove("nav-pending");
  }, [pendingHref]);

  return { go, prefetch, pendingHref };
}
