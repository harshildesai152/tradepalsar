"use client";

import React from "react";
import { StockLogo } from "@/components/ui/StockLogo";

export function SignalsBroadcastRegistry({
  signals,
  stocks,
  onViewModal,
  onDeleteSignal
}) {
  const getStatusBadge = (status) => {
    switch (status) {
      case "PENDING":
        return (
          <span className="inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[10px] font-extrabold bg-amber-50 text-amber-600 dark:bg-amber-500/10 dark:text-amber-500 border border-amber-200 dark:border-amber-500/20">
            <span className="h-1.5 w-1.5 rounded-full bg-amber-500 animate-pulse" />
            PENDING
          </span>
        );
      case "EXECUTED":
        return (
          <span className="inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[10px] font-extrabold bg-emerald-50 text-emerald-600 dark:bg-emerald-500/10 dark:text-emerald-500 border border-emerald-200 dark:border-emerald-500/20">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-500 animate-ping" />
            EXECUTED
          </span>
        );
      case "SL_HIT":
        return (
          <span className="inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[10px] font-extrabold bg-rose-50 text-rose-600 dark:bg-rose-500/10 dark:text-rose-500 border border-rose-200 dark:border-rose-500/20">
            STOP LOSS HIT
          </span>
        );
      case "TP_HIT":
        return (
          <span className="inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[10px] font-extrabold bg-blue-50 text-blue-600 dark:bg-blue-500/10 dark:text-blue-500 border border-blue-200 dark:border-blue-500/20">
            TAKE PROFIT HIT
          </span>
        );
      default:
        return status;
    }
  };

  return (
    <div className="bg-card/90 backdrop-blur-md rounded-2xl border border-border shadow-xl overflow-hidden flex flex-col min-h-[580px] text-left">
      {/* Header and Summary stats */}
      <div className="p-6 border-b border-border flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h3 className="text-lg font-extrabold text-foreground flex items-center gap-2">
            <svg className="h-5 w-5 text-primary" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.2">
              <path strokeLinecap="round" strokeLinejoin="round" d="M3 10h18M3 14h18m-9-4v8m-7 0h14a2 2 0 002-2V8a2 2 0 00-2-2H5a2 2 0 00-2 2v8a2 2 0 002 2z" />
            </svg>
            Signals Broadcast Registry
          </h3>
          <p className="text-xs text-muted-foreground font-semibold mt-0.5">List of live, pending and closed trade trigger dispatches</p>
        </div>

        {/* Counts */}
        <div className="flex gap-2">
          <span className="px-2.5 py-1 rounded-lg bg-amber-500/10 text-amber-600 text-xs font-black flex items-center gap-1 border border-amber-500/20">
            {signals.filter(s => s.status === "PENDING").length} Pending
          </span>
          <span className="px-2.5 py-1 rounded-lg bg-emerald-500/10 text-emerald-600 text-xs font-black flex items-center gap-1 border border-emerald-500/20">
            {signals.filter(s => s.status === "EXECUTED").length} Active
          </span>
        </div>
      </div>

      {/* Table Area */}
      <div className="flex-1 overflow-x-auto">
        {signals.length === 0 ? (
          <div className="h-[400px] flex flex-col items-center justify-center text-muted-foreground gap-3">
            <svg className="h-10 w-10 text-slate-350" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.5">
              <path strokeLinecap="round" strokeLinejoin="round" d="M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2" />
            </svg>
            <span className="text-sm font-bold">No Signals Broadcasted Yet</span>
            <p className="text-xs max-w-xs text-center">Use the form on the left to set up a new buying target, stop-loss and profit target signal.</p>
          </div>
        ) : (
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="border-b border-border bg-slate-50/50 dark:bg-slate-800/10 text-[10px] uppercase font-bold text-muted-foreground tracking-wider">
                <th className="py-3 px-4">Date & Time</th>
                <th className="py-3 px-4">Asset Setup</th>
                <th className="py-3 px-4">Target Levels</th>
                <th className="py-3 px-4">Status</th>
                <th className="py-3 px-4">User Views</th>
                <th className="py-3 px-4 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/60">
              {signals.map((sig) => {
                const currentPrice = stocks[sig.stock]?.price || 0;

                return (
                  <tr key={sig.id} className="hover:bg-slate-50/40 dark:hover:bg-slate-800/10 transition-colors">
                    {/* Date and Time */}
                    <td className="py-4 px-4 font-semibold text-xs leading-normal">
                      <div className="text-foreground">{sig.date}</div>
                      <div className="text-[10px] text-muted-foreground">{sig.time}</div>
                    </td>

                    {/* Asset Info */}
                    <td className="py-4 px-4 font-semibold text-xs leading-normal">
                      <div className="flex items-center gap-2">
                        <StockLogo symbol={sig.stock} size="md" />
                        <div>
                          <div className="text-foreground font-black text-sm">{sig.stock}</div>
                          <div className="text-[10px] text-muted-foreground font-mono mt-0.5">
                            Live: ₹{currentPrice.toFixed(2)}
                          </div>
                        </div>
                      </div>
                    </td>

                    {/* Target levels */}
                    <td className="py-4 px-4 font-semibold text-xs leading-normal font-mono">
                      <div className="text-foreground flex items-center gap-1.5">
                        <span className="text-[10px] text-muted-foreground font-semibold">Buying Value:</span>
                        <span className="font-bold text-slate-800 dark:text-slate-100">₹{Number(sig.buyingValue ?? 0).toFixed(2)}</span>
                      </div>
                      <div className="flex items-center gap-3 text-[10px] mt-0.5">
                        <span className="text-rose-500 font-semibold">SL: ₹{Number(sig.sl ?? 0).toFixed(2)}</span>
                        <span className="text-emerald-500 font-semibold">TP: ₹{Number(sig.tp ?? 0).toFixed(2)}</span>
                      </div>
                      {sig.executionPrice && (
                        <div className="text-[9px] text-muted-foreground font-semibold mt-1">
                          Executed at: ₹{Number(sig.executionPrice ?? 0).toFixed(2)} ({sig.executionTime})
                        </div>
                      )}
                    </td>

                    {/* Status */}
                    <td className="py-4 px-4 text-xs font-semibold">
                      {getStatusBadge(sig.status)}
                    </td>

                    {/* User Views */}
                    <td className="py-4 px-4 text-xs font-semibold">
                      <div className="flex items-center gap-2">
                        {/* Avatar group */}
                        <button
                          type="button"
                          aria-label={`View ${(sig.views ?? []).length} ${(sig.views ?? []).length === 1 ? "reader" : "readers"} of ${sig.stock} signal`}
                          className="flex -space-x-2 overflow-hidden cursor-pointer rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50"
                          onClick={() => onViewModal(sig)}
                        >
                          {(sig.views ?? []).slice(0, 3).map((v, i) => (
                            <div
                              key={i}
                              title={`${v.name} (${v.email})`}
                              className={`inline-block h-6.5 w-6.5 rounded-full text-white text-[9px] font-black border-2 border-card flex items-center justify-center ${v.color}`}
                            >
                              {v.avatar}
                            </div>
                          ))}
                          {(sig.views ?? []).length > 3 && (
                            <div
                              title="View all details"
                              className="inline-block h-6.5 w-6.5 rounded-full bg-slate-100 border-2 border-card flex items-center justify-center text-[8px] font-bold text-slate-650 dark:bg-slate-800 dark:text-slate-400"
                            >
                              +{(sig.views ?? []).length - 3}
                            </div>
                          )}
                        </button>

                        {/* Badge triggers views modal */}
                        <button
                          onClick={() => onViewModal(sig)}
                          className="text-[10px] text-primary hover:underline font-bold cursor-pointer border-none bg-transparent p-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50 rounded"
                        >
                          {(sig.views ?? []).length} {(sig.views ?? []).length === 1 ? "view" : "views"}
                        </button>
                      </div>
                    </td>

                    {/* Action Buttons */}
                    <td className="py-4 px-4 text-right">
                      <div className="flex items-center justify-end gap-1.5">
                        {/* View Reader Logs Button */}
                        <button
                          onClick={() => onViewModal(sig)}
                          title="View Reader Log"
                          aria-label={`View reader log for ${sig.stock} signal`}
                          className="p-1.5 rounded-lg border border-border bg-slate-50 dark:bg-slate-800 hover:bg-slate-100 dark:hover:bg-slate-700 text-slate-500 hover:text-foreground cursor-pointer transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50"
                        >
                          <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5">
                            <path strokeLinecap="round" strokeLinejoin="round" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
                            <path strokeLinecap="round" strokeLinejoin="round" d="M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.057-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z" />
                          </svg>
                        </button>

                        {/* Delete Signal Button */}
                        <button
                          onClick={() => onDeleteSignal(sig.id)}
                          title="Delete Signal"
                          aria-label={`Delete ${sig.stock} signal`}
                          className="p-1.5 rounded-lg border border-border bg-slate-50 dark:bg-slate-800 hover:bg-rose-50 dark:hover:bg-rose-950/20 text-slate-400 hover:text-rose-600 cursor-pointer transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-500/50"
                        >
                          <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                            <path strokeLinecap="round" strokeLinejoin="round" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" />
                          </svg>
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
