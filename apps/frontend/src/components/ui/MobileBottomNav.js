"use client";

import { cn } from "@/lib/utils";
import { useMenuNavigation } from "@/hooks/useMenuNavigation";

// The mobile bottom tab bar used by the main dashboards. The active tab is
// supplied by the caller; all three tabs navigate via the router. Pages that
// can show Trade Chat / News inside themselves pass `onReselect` to return to
// their main view when their own tab is tapped.
const ITEMS = [
  {
    id: "Dashboard",
    label: "Dashboard",
    href: "/",
    icon: (active) => (
      <svg className={cn("w-5.5 h-5.5", active ? "text-primary" : "text-muted-foreground/80")} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.8">
        <path strokeLinecap="round" strokeLinejoin="round" d="M4 6a2 2 0 012-2h2a2 2 0 012 2v4a2 2 0 01-2 2H6a2 2 0 01-2-2V6zM14 6a2 2 0 012-2h2a2 2 0 012 2v4a2 2 0 01-2 2h-2a2 2 0 01-2-2V6zM4 16a2 2 0 012-2h2a2 2 0 012 2v4a2 2 0 01-2 2H6a2 2 0 01-2-2v-4zM14 16a2 2 0 012-2h2a2 2 0 012 2v4a2 2 0 01-2 2h-2a2 2 0 01-2-2v-4z" />
      </svg>
    ),
  },
  {
    id: "OI Analytics",
    label: "OI Analytics",
    href: "/oianalytics",
    icon: (active) => (
      <svg className={cn("w-5.5 h-5.5", active ? "text-primary" : "text-muted-foreground/80")} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.8">
        <path strokeLinecap="round" strokeLinejoin="round" d="M11 3.055A9.003 9.003 0 1020.945 13H11V3.055z" />
        <path strokeLinecap="round" strokeLinejoin="round" d="M20.488 9H15V3.512A9.025 9.025 0 0120.488 9z" />
      </svg>
    ),
  },
  {
    id: "Scanners",
    label: "Scanners",
    href: "/sectorscope",
    icon: (active) => (
      <svg className={cn("w-5.5 h-5.5", active ? "text-primary" : "text-muted-foreground/80")} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.8">
        <path strokeLinecap="round" strokeLinejoin="round" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
      </svg>
    ),
  },
];

export function MobileBottomNav({ activeId, onReselect }) {
  // Instant tap feedback + background prefetch (same as the sidebar).
  const { go, pendingHref } = useMenuNavigation();
  return (
    <nav className="md:hidden fixed bottom-0 left-0 right-0 z-40 h-16 bg-card border-t border-border flex items-center justify-around px-2 shadow-[0_-4px_12px_rgba(0,0,0,0.05)] select-none">
      {ITEMS.map((item) => {
        const isLoading = pendingHref === item.href;
        const isActive = item.id === activeId || isLoading;
        return (
          <button
            key={item.id}
            type="button"
            onClick={() => go(item.href, onReselect)}
            aria-busy={isLoading || undefined}
            className={cn(
              "flex flex-col items-center justify-center gap-0.5 py-1 text-[10px] font-extrabold cursor-pointer transition-all duration-150 flex-1 active:scale-95",
              isLoading && "animate-pulse",
              isActive ? "text-primary border-t-2 border-primary -mt-[2px]" : "text-muted-foreground/80 hover:text-foreground"
            )}
          >
            <span className="shrink-0">{item.icon(isActive)}</span>
            <span className="text-[9px] tracking-tight truncate leading-none mt-0.5">{item.label}</span>
          </button>
        );
      })}
    </nav>
  );
}
