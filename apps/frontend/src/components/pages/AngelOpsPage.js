"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Sidebar } from "@/components/ui/Sidebar";
import { Header } from "@/components/sectorscope/Header";
import { apiGet } from "@/lib/api";
import { useISTClock } from "@/hooks/useISTClock";

const REFRESH_MS = 30000;
const ENDPOINTS = ["quote", "candle", "other"];

function Card({ title, children }) {
  return (
    <section className="rounded-2xl border border-border bg-card p-4 shadow-sm">
      <h3 className="text-sm font-semibold text-foreground mb-3">{title}</h3>
      {children}
    </section>
  );
}

function Cell({ children, warn }) {
  return (
    <td className={`px-2 py-1.5 text-xs tabular-nums ${warn ? "text-red-500 font-semibold" : "text-foreground"}`}>
      {children}
    </td>
  );
}

function fmtAge(s) {
  if (s === null || s === undefined) return "—";
  if (s < 90) return `${Math.round(s)} s`;
  return `${Math.round(s / 60)} min`;
}

export function AngelOpsPage() {
  const [activeSidebarTab, setActiveSidebarTab] = useState("Ops");
  const [isCollapsed, setIsCollapsed] = useState(false);
  const currentTime = useISTClock();
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [updated, setUpdated] = useState(null);

  const load = useCallback(async () => {
    try {
      const res = await apiGet("/api/ops/angel");
      setData(res);
      setError(null);
      setUpdated(new Date());
    } catch (e) {
      setError("Could not load Angel data health. It refreshes every 30 s.");
    }
  }, []);

  useEffect(() => {
    load();
    const id = setInterval(load, REFRESH_MS);
    return () => clearInterval(id);
  }, [load]);

  const accounts = data?.router?.accounts || [];
  const ws = data?.websocket;
  const buckets = data?.buckets;
  const fresh = data?.freshness_s || {};
  const queue = data?.recovery_queue || {};

  return (
    <div className="flex h-screen w-full bg-background">
      <Sidebar
        currentPage="ops"
        activeSidebarTab={activeSidebarTab}
        setActiveSidebarTab={setActiveSidebarTab}
        isCollapsed={isCollapsed}
        setIsCollapsed={setIsCollapsed}
      />
      <main className="flex-1 flex flex-col min-w-0 bg-background overflow-hidden">
        <Header
          title="Angel data health"
          subtitle={updated ? `Updated ${updated.toLocaleTimeString("en-IN")}` : "Loading…"}
          showTimeframe={false}
          isCollapsed={isCollapsed}
          setIsCollapsed={setIsCollapsed}
          currentTime={currentTime}
          showNotifications={true}
        />
        <div className="flex-1 overflow-y-auto p-4 xl:p-6 no-scrollbar">
          <div className="max-w-6xl mx-auto space-y-4">
            {error && <p className="text-sm text-red-500">{error}</p>}

            <Card title={`REST router${data?.router?.router_enabled === false ? " (split pools — rollback mode)" : ""}`}>
              <div className="overflow-x-auto">
                <table className="w-full text-left">
                  <thead>
                    <tr className="text-[11px] text-muted-foreground">
                      <th className="px-2 py-1">Account</th>
                      <th className="px-2 py-1">Logged in</th>
                      <th className="px-2 py-1">Endpoint</th>
                      <th className="px-2 py-1">Calls / min</th>
                      <th className="px-2 py-1">Calls / hour</th>
                      <th className="px-2 py-1">Budget left</th>
                      <th className="px-2 py-1">OK</th>
                      <th className="px-2 py-1">Throttled</th>
                      <th className="px-2 py-1">Access denied</th>
                      <th className="px-2 py-1">Errors</th>
                      <th className="px-2 py-1">Cooling</th>
                    </tr>
                  </thead>
                  <tbody>
                    {accounts.flatMap((a) =>
                      ENDPOINTS.filter((ep) => a.endpoints?.[ep]).map((ep, i) => {
                        const e = a.endpoints[ep];
                        return (
                          <tr key={`${a.account}-${ep}`} className="border-t border-border">
                            <Cell>{i === 0 ? `${a.account} (${a.client})` : ""}</Cell>
                            <Cell warn={i === 0 && !a.logged_in}>{i === 0 ? (a.logged_in ? "yes" : "no") : ""}</Cell>
                            <Cell>{ep}</Cell>
                            <Cell>{e.last_minute ?? 0}</Cell>
                            <Cell>{e.last_hour ?? 0}</Cell>
                            <Cell warn={(e.headroom_pct ?? 100) < 20}>{e.headroom_pct ?? "—"}%</Cell>
                            <Cell>{e.ok ?? 0}</Cell>
                            <Cell warn={(e.throttled ?? 0) > 0}>{e.throttled ?? 0}</Cell>
                            <Cell warn={(e.denied ?? 0) > 0}>{e.denied ?? 0}</Cell>
                            <Cell warn={(e.error ?? 0) > 0}>{e.error ?? 0}</Cell>
                            <Cell warn={(e.cooling_s ?? 0) > 0}>
                              {(e.cooling_s ?? 0) > 0 ? `${e.cooling_s} s` : e.reduced ? "half speed" : "—"}
                            </Cell>
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                </table>
                {!accounts.length && <p className="text-xs text-muted-foreground">No Angel accounts configured.</p>}
              </div>
            </Card>

            <div className="grid gap-4 md:grid-cols-3">
              <Card title="WebSocket feed">
                {ws ? (
                  <ul className="text-xs space-y-1 text-foreground">
                    <li>Sockets open: {ws.sockets_open} / {ws.slots_total}</li>
                    <li className={ws.refused_slots?.length ? "text-red-500" : ""}>
                      Refused slots: {ws.refused_slots?.length ? ws.refused_slots.join(", ") : "none"}
                    </li>
                    <li>Tokens live: {ws.tokens_planned ?? "—"}</li>
                    <li>Last price tick: {fmtAge(ws.last_price_tick_age_s)} ago</li>
                    <li>Gaps waiting recovery: {ws.gaps_waiting_recovery}</li>
                  </ul>
                ) : <p className="text-xs text-muted-foreground">—</p>}
              </Card>
              <Card title="Data freshness (newest row today)">
                <ul className="text-xs space-y-1 text-foreground">
                  <li>Candles: {fmtAge(fresh.candles)}</li>
                  <li>Index OI: {fmtAge(fresh.index_oi)}</li>
                  <li>Stock OI: {fmtAge(fresh.stock_oi)}</li>
                </ul>
              </Card>
              <Card title="Recovery queue (candles)">
                <ul className="text-xs space-y-1 text-foreground">
                  <li>Pending: {queue.pending ?? 0}</li>
                  <li>Recovered: {queue.done ?? 0}</li>
                </ul>
              </Card>
            </div>

            <Card title={`Collection buckets today${buckets?.date ? ` (${buckets.date})` : ""}`}>
              <div className="overflow-x-auto">
                <table className="w-full text-left mb-3">
                  <thead>
                    <tr className="text-[11px] text-muted-foreground">
                      <th className="px-2 py-1">Job</th>
                      <th className="px-2 py-1">Complete</th>
                      <th className="px-2 py-1">Partial</th>
                      <th className="px-2 py-1">Missed</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(buckets?.jobs || {}).map(([job, c]) => (
                      <tr key={job} className="border-t border-border">
                        <Cell>{job}</Cell>
                        <Cell>{c.complete ?? 0}</Cell>
                        <Cell warn={(c.partial ?? 0) > 0}>{c.partial ?? 0}</Cell>
                        <Cell warn={(c.missed ?? 0) > 0}>{c.missed ?? 0}</Cell>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {(buckets?.gaps || []).length > 0 && (
                  <table className="w-full text-left">
                    <thead>
                      <tr className="text-[11px] text-muted-foreground">
                        <th className="px-2 py-1">Bucket</th>
                        <th className="px-2 py-1">Job</th>
                        <th className="px-2 py-1">Index / stock</th>
                        <th className="px-2 py-1">Status</th>
                        <th className="px-2 py-1">Why</th>
                      </tr>
                    </thead>
                    <tbody>
                      {buckets.gaps.map((g) => (
                        <tr key={`${g.job}-${g.key}-${g.bucket}`} className="border-t border-border">
                          <Cell>{g.bucket}</Cell>
                          <Cell>{g.job}</Cell>
                          <Cell>{g.key}</Cell>
                          <Cell warn>{g.status}</Cell>
                          <Cell>{g.note}</Cell>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            </Card>
          </div>
        </div>
      </main>
    </div>
  );
}
