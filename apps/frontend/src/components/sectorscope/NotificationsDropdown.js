"use client";

import React, { useState, useEffect } from "react";
import { apiGet } from "@/lib/api";
import { StockLogo } from "@/components/ui/StockLogo";

// Notifications are driven by the real active-signal feed. No fabricated
// tips, hardcoded CMPs, or fake "LIVE" badges: if the API has no signals the
// dropdown shows an honest empty state.
export function NotificationsDropdown({ onClose }) {
  const [activeFilter, setActiveFilter] = useState("All"); // All, Unread
  const [notifList, setNotifList] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    apiGet("/api/signals?status=active")
      .then((res) => {
        if (cancelled) return;
        const signals = Array.isArray(res) ? res : res?.signals;
        if (!Array.isArray(signals)) {
          setNotifList([]);
          return;
        }
        setNotifList(
          signals.map((sig) => ({
            id: sig.id,
            title: `${sig.signal_type} ${sig.symbol}`,
            sender: sig.created_by || "System Broadcast",
            role: "Analyst",
            avatar: "SB",
            color: "bg-slate-700",
            img: null,
            time: sig.created_at ? new Date(sig.created_at).toLocaleString("en-IN") : "",
            isUnread: true,
            type: "tip",
            tip: {
              stock: sig.symbol,
              action: sig.signal_type,
              target: sig.tp,
              sl: sig.sl,
              timeframe: sig.timeframe || "Intraday",
              cmp: sig.entry,
              change: null,
              executedPrice: sig.entry,
            },
          }))
        );
      })
      .catch(() => {
        if (!cancelled) setNotifList([]);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const visible = notifList.filter((n) => activeFilter === "All" || n.isUnread);

  return (
    <div className="absolute right-0 top-11 w-[380px] bg-card border border-border shadow-2xl rounded-2xl z-50 flex flex-col p-4 text-left animate-in fade-in slide-in-from-top-3 duration-250 select-none">
      
      {/* Popover Header */}
      <div className="flex items-center justify-between pb-3 border-b border-border">
        <span className="text-sm font-black text-foreground">Notifications</span>
        <div className="flex items-center gap-1.5 bg-secondary/50 p-0.5 rounded-lg border border-border/60">
          {["All", "Unread"].map((tab) => (
            <button
              key={tab}
              onClick={() => setActiveFilter(tab)}
              className={`px-2.5 py-0.5 text-[9px] font-black rounded-md transition-all cursor-pointer border-0 ${
                activeFilter === tab
                  ? "bg-card text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              {tab}
            </button>
          ))}
        </div>
      </div>

      {/* Popover Notifications List */}
      <div className="max-h-[380px] overflow-y-auto py-2 space-y-3.5 scrollbar-thin scrollbar-thumb-secondary pr-1">
        {loading ? (
          <div className="py-8 text-center text-xs text-muted-foreground font-semibold">
            Loading notifications…
          </div>
        ) : visible.length === 0 ? (
          <div className="py-8 text-center text-xs text-muted-foreground font-semibold">
            No active notifications recorded.
          </div>
        ) : (
          visible.map((notif) => (
            <div key={notif.id} className="flex gap-3 items-start relative pb-3.5 border-b border-border/40 last:border-b-0 last:pb-0">
              
              {/* Sender Avatar */}
              <div className="shrink-0 relative">
                {notif.img ? (
                  <img
                    src={notif.img}
                    alt={notif.sender}
                    className="h-8.5 w-8.5 rounded-full object-cover border border-border shadow-sm"
                  />
                ) : (
                  <div className={`h-8.5 w-8.5 rounded-full text-white text-[10px] font-black flex items-center justify-center shadow-sm ${notif.color}`}>
                    {notif.avatar}
                  </div>
                )}
              </div>

              {/* Notification details */}
              <div className="flex-1 min-w-0">
                <div className="flex justify-between items-baseline mb-0.5">
                  <span className="text-[11px] font-extrabold text-foreground">
                    {notif.sender}{" "}
                    <span className="text-[8px] font-black px-1 py-0.2 rounded bg-indigo-50 dark:bg-indigo-950/40 text-indigo-700 dark:text-indigo-300 uppercase ml-1">
                      {notif.role}
                    </span>
                  </span>
                  <span className="text-[9px] text-muted-foreground font-mono font-bold">{notif.time}</span>
                </div>
                <p className="text-[11px] font-semibold text-muted-foreground leading-normal mt-0.5">
                  {notif.type === "tip" ? (
                    <>New {notif.tip.action} target setup for <span className="font-extrabold text-foreground">{notif.tip.stock}</span>.</>
                  ) : (
                    notif.message
                  )}
                </p>

                {/* High-fidelity tip card inside the dropdown item */}
                {notif.type === "tip" && (
                  <div className="mt-2.5 bg-card border border-border text-foreground rounded-xl shadow-md p-3 font-sans text-left transition-all border-l-4 border-l-emerald-500 text-xs">
                    
                    {/* New Tip Header Badge */}
                    <div className="flex items-center gap-1 text-rose-500 dark:text-rose-400 font-black text-[8px] tracking-wider uppercase">
                      <svg className="h-3 w-3 text-rose-500 shrink-0" fill="currentColor" viewBox="0 0 20 20">
                        <path fillRule="evenodd" d="M10 2a1 1 0 011 1v1.323l3.945 1.185a1 1 0 01.636 1.34l-2.223 5.556a1 1 0 01-.636.635L8 14.225V18a1 1 0 11-2 0v-4.17l-3.328-1.11a1 1 0 01-.636-.635l-2.223-5.556a1 1 0 01.636-1.34L6 4.323V3a1 1 0 011-1h3zm-2 4.417V9.75a1 1 0 102 0V6.417l-2-.6z" clipRule="evenodd" />
                      </svg>
                      NEW TIP
                    </div>

                    {/* Title Action Stock */}
                    <div className="flex items-center gap-1.5 text-emerald-600 dark:text-emerald-400 font-extrabold text-xs mt-1 tracking-tight">
                      {notif.tip.action}
                      <StockLogo symbol={notif.tip.stock} size="xs" />
                      {notif.tip.stock}
                    </div>

                    {/* Entry / target levels list (no fabricated LIVE badge) */}
                    <div className="mt-2 space-y-0.5 text-[10px] text-muted-foreground font-semibold">
                      <div className="flex justify-between">
                        <span>Entry:</span>
                        <span className="font-extrabold text-foreground">₹{Number(notif.tip.cmp).toFixed(2)}</span>
                      </div>
                      <div className="flex justify-between">
                        <span>Target Price:</span>
                        <span className="font-extrabold text-foreground">₹{Number(notif.tip.target).toFixed(2)}</span>
                      </div>
                      <div className="flex justify-between">
                        <span>Stop Loss:</span>
                        <span className="font-extrabold text-foreground">₹{Number(notif.tip.sl).toFixed(2)}</span>
                      </div>
                      <div className="flex justify-between">
                        <span>Timeframe:</span>
                        <span className="font-extrabold text-foreground">{notif.tip.timeframe}</span>
                      </div>
                    </div>
                  </div>
                )}
              </div>

              {/* Unread circle indicator on right */}
              {notif.isUnread && (
                <span className="h-2 w-2 rounded-full bg-emerald-500 shrink-0 self-center" />
              )}

            </div>
          ))
        )}
      </div>

      {/* Popover Footer */}
      <div className="pt-2.5 border-t border-border mt-1 flex justify-between items-center text-[10px]">
        <button
          onClick={() => setNotifList((prev) => prev.map((n) => ({ ...n, isUnread: false })))}
          className="text-indigo-650 hover:text-indigo-700 dark:text-indigo-400 dark:hover:text-indigo-300 font-extrabold border-0 bg-transparent cursor-pointer"
        >
          Mark all as read
        </button>
        <span className="text-muted-foreground font-bold">{notifList.filter((n) => n.isUnread).length} unread</span>
      </div>

    </div>
  );
}
