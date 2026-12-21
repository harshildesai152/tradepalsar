"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Sidebar } from "@/components/ui/Sidebar";
import { Header } from "@/components/sectorscope/Header";
import { apiClient } from "@/lib/api";
import { useAuthStore } from "@/store/useAuthStore";
import { cn } from "@/lib/utils";
import { useISTClock } from "@/hooks/useISTClock";

/* ---------------------------------------------------------------- helpers */

const fmtDate = (iso) =>
  iso
    ? new Date(iso).toLocaleDateString("en-IN", {
        year: "numeric",
        month: "long",
        day: "numeric",
      })
    : "—";

function CheckIcon({ className }) {
  return (
    <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="3">
      <path strokeLinecap="round" strokeLinejoin="round" d="M5 13l4 4L19 7" />
    </svg>
  );
}

function CrossIcon({ className }) {
  return (
    <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="3">
      <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
    </svg>
  );
}

function Card({ title, subtitle, right, children, className }) {
  return (
    <section className={cn("rounded-2xl border border-border bg-card shadow-sm overflow-hidden", className)}>
      {(title || right) && (
        <div className="px-5 sm:px-6 py-4 border-b border-border/50 flex flex-wrap items-center justify-between gap-2">
          <div className="min-w-0">
            {title && (
              <h3 className="text-sm font-semibold text-foreground uppercase tracking-wider">{title}</h3>
            )}
            {subtitle && <p className="text-xs text-muted-foreground mt-0.5">{subtitle}</p>}
          </div>
          {right}
        </div>
      )}
      {children}
    </section>
  );
}

function Skeleton({ className }) {
  return <div className={cn("animate-pulse rounded-lg bg-muted", className)} />;
}

/* -------------------------------------------------------------- plan card */

function PlanCard({ plan }) {
  const paid = plan.is_paid;
  const expired = plan.status === "expired";

  const statusTone = expired
    ? "bg-rose-500/10 text-rose-500 border-rose-500/20"
    : paid
    ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/20"
    : "bg-slate-500/10 text-slate-600 dark:text-slate-300 border-slate-500/20";

  const statusLabel = expired
    ? "Expired"
    : plan.is_lifetime
    ? "Active · No end date"
    : "Active";

  const pct =
    plan.total_days && plan.elapsed_days != null
      ? Math.min(100, Math.max(0, Math.round((plan.elapsed_days / plan.total_days) * 100)))
      : null;

  const expiringSoon = plan.days_remaining != null && plan.days_remaining <= 7;

  return (
    <section
      className={cn(
        "rounded-2xl border shadow-sm overflow-hidden",
        paid
          ? "border-primary/30 bg-gradient-to-br from-primary/10 via-card to-purple-500/5"
          : "border-border bg-card"
      )}
    >
      <div className="p-5 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <p className="text-xs font-medium text-muted-foreground uppercase tracking-wider">
              Your Plan
            </p>
            <div className="flex items-center gap-2.5 mt-1.5 flex-wrap">
              <h2 className="text-2xl font-bold tracking-tight text-foreground">
                {plan.plan_label}
              </h2>
              <span
                className={cn(
                  "inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold border",
                  statusTone
                )}
              >
                <span
                  className={cn(
                    "w-1.5 h-1.5 rounded-full",
                    expired ? "bg-rose-500" : paid ? "bg-emerald-500" : "bg-slate-400"
                  )}
                />
                {statusLabel}
              </span>
            </div>
            <p className="text-sm text-muted-foreground mt-1.5">{plan.tagline}</p>
          </div>

          {plan.can_upgrade && (
            <div className="text-right shrink-0">
              <button
                type="button"
                title={plan.upgrade_note}
                className="px-4 py-2 rounded-xl text-sm font-semibold text-white bg-primary hover:bg-primary/90 transition-colors"
                onClick={() => {
                  window.location.href = "mailto:support@tradepulsar.in?subject=Premium%20upgrade%20request";
                }}
              >
                Upgrade to Premium
              </button>
              <p className="text-[11px] text-muted-foreground mt-1.5 max-w-[14rem]">
                {plan.upgrade_note}
              </p>
            </div>
          )}
        </div>

        {/* Validity — only when the plan actually has dates */}
        {(plan.started_at || plan.expires_at) && (
          <div className="mt-5 grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div className="rounded-xl border border-border/60 bg-background/60 px-3.5 py-2.5">
              <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wider">
                Started On
              </p>
              <p className="text-sm font-semibold text-foreground mt-0.5">
                {fmtDate(plan.started_at)}
              </p>
            </div>
            <div className="rounded-xl border border-border/60 bg-background/60 px-3.5 py-2.5">
              <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wider">
                {expired ? "Expired On" : "Valid Till"}
              </p>
              <p className="text-sm font-semibold text-foreground mt-0.5">
                {plan.expires_at ? fmtDate(plan.expires_at) : "No end date"}
              </p>
            </div>
            <div className="rounded-xl border border-border/60 bg-background/60 px-3.5 py-2.5">
              <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wider">
                Days Remaining
              </p>
              <p
                className={cn(
                  "text-sm font-semibold mt-0.5",
                  expiringSoon ? "text-amber-500" : "text-foreground"
                )}
              >
                {plan.days_remaining != null ? `${plan.days_remaining} days` : "—"}
              </p>
            </div>
          </div>
        )}

        {pct != null && (
          <div className="mt-4">
            <div className="h-2 w-full rounded-full bg-muted overflow-hidden">
              <div
                className={cn(
                  "h-full rounded-full transition-all duration-500",
                  expiringSoon ? "bg-amber-500" : "bg-primary"
                )}
                style={{ width: `${pct}%` }}
              />
            </div>
            <p className="text-[11px] text-muted-foreground mt-1.5">
              {plan.elapsed_days} of {plan.total_days} days used
            </p>
          </div>
        )}

        {expired && (
          <div className="mt-4 rounded-xl border border-rose-500/20 bg-rose-500/5 px-4 py-3">
            <p className="text-sm text-rose-600 dark:text-rose-400 font-medium">
              Your Premium plan has ended. The account has moved back to Free access.
            </p>
          </div>
        )}
      </div>

      {/* What this plan includes */}
      <div className="border-t border-border/50 px-5 sm:px-6 py-4">
        <p className="text-xs font-semibold text-foreground uppercase tracking-wider mb-3">
          Included In Your Plan
        </p>
        <ul className="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-2">
          {plan.features.map((f) => (
            <li key={f.key} className="flex items-center gap-2.5">
              <span
                className={cn(
                  "w-[18px] h-[18px] rounded-full flex items-center justify-center shrink-0",
                  f.included ? "bg-emerald-500/15" : "bg-muted"
                )}
              >
                {f.included ? (
                  <CheckIcon className="w-2.5 h-2.5 text-emerald-500" />
                ) : (
                  <CrossIcon className="w-2.5 h-2.5 text-muted-foreground" />
                )}
              </span>
              <span
                className={cn(
                  "text-sm",
                  f.included ? "text-foreground" : "text-muted-foreground line-through decoration-muted-foreground/40"
                )}
              >
                {f.label}
              </span>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}

/* --------------------------------------------------------- plan compare */

function PlanCompare({ plans, currentPlan }) {
  if (!plans?.length) return null;
  const rows = plans[0].features;

  return (
    <Card title="Compare Plans" subtitle="What each plan carries">
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border/50">
              <th className="text-left font-medium text-muted-foreground px-5 sm:px-6 py-3">
                Feature
              </th>
              {plans.map((p) => (
                <th key={p.id} className="px-4 py-3 text-center">
                  <span
                    className={cn(
                      "inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold border",
                      p.id === currentPlan
                        ? "bg-primary/10 text-primary border-primary/20"
                        : "bg-muted text-muted-foreground border-transparent"
                    )}
                  >
                    {p.label}
                    {p.id === currentPlan && " · Current"}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-border/50">
            {rows.map((row, i) => (
              <tr key={row.key} className="hover:bg-muted/30 transition-colors">
                <td className="px-5 sm:px-6 py-2.5 text-foreground">{row.label}</td>
                {plans.map((p) => {
                  const has = p.features[i]?.included;
                  return (
                    <td key={p.id} className="px-4 py-2.5 text-center">
                      {has ? (
                        <CheckIcon className="w-3.5 h-3.5 text-emerald-500 inline-block" />
                      ) : (
                        <CrossIcon className="w-3.5 h-3.5 text-muted-foreground/50 inline-block" />
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

/* ------------------------------------------------ change password modal */

function ChangePasswordModal({ open, onClose }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const [ok, setOk] = useState(false);

  useEffect(() => {
    if (open) {
      setCurrent(""); setNext(""); setConfirm("");
      setErr(null); setOk(false); setBusy(false);
    }
  }, [open]);

  if (!open) return null;

  const submit = async (e) => {
    e.preventDefault();
    setErr(null);
    if (next.length < 8) return setErr("New password must be at least 8 characters.");
    if (next !== confirm) return setErr("New password and confirmation do not match.");

    setBusy(true);
    try {
      const res = await apiClient.post("/api/account/change-password", {
        current_password: current,
        new_password: next,
      });
      // Changing the password signs out every other session; keep this one
      // going with the fresh token the server returned.
      if (res?.data?.access_token) useAuthStore.getState().setAccessToken(res.data.access_token);
      setOk(true);
      setTimeout(onClose, 1400);
    } catch (e2) {
      setErr(e2?.response?.data?.detail || "Could not update the password. Please try again.");
    } finally {
      setBusy(false);
    }
  };

  const field =
    "w-full rounded-xl border border-border bg-background px-3.5 py-2.5 text-sm text-foreground outline-none focus:border-primary/60 focus:ring-2 focus:ring-primary/20 transition";

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/50 backdrop-blur-sm">
      <div className="w-full max-w-md rounded-2xl border border-border bg-card shadow-xl">
        <div className="px-5 py-4 border-b border-border/50 flex items-center justify-between">
          <h3 className="text-sm font-semibold text-foreground uppercase tracking-wider">
            Change Password
          </h3>
          <button
            onClick={onClose}
            className="text-muted-foreground hover:text-foreground transition-colors"
            aria-label="Close"
          >
            <CrossIcon className="w-4 h-4" />
          </button>
        </div>

        {ok ? (
          <div className="p-6 text-center">
            <div className="w-12 h-12 rounded-full bg-emerald-500/10 flex items-center justify-center mx-auto">
              <CheckIcon className="w-5 h-5 text-emerald-500" />
            </div>
            <p className="text-sm font-medium text-foreground mt-3">Password updated.</p>
          </div>
        ) : (
          <form onSubmit={submit} className="p-5 space-y-3.5">
            <div>
              <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider">
                Current Password
              </label>
              <input type="password" autoComplete="current-password" className={cn(field, "mt-1.5")}
                value={current} onChange={(e) => setCurrent(e.target.value)} required />
            </div>
            <div>
              <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider">
                New Password
              </label>
              <input type="password" autoComplete="new-password" minLength={8} className={cn(field, "mt-1.5")}
                value={next} onChange={(e) => setNext(e.target.value)} required />
              <p className="text-[11px] text-muted-foreground mt-1">Minimum 8 characters.</p>
            </div>
            <div>
              <label className="text-xs font-medium text-muted-foreground uppercase tracking-wider">
                Confirm New Password
              </label>
              <input type="password" autoComplete="new-password" className={cn(field, "mt-1.5")}
                value={confirm} onChange={(e) => setConfirm(e.target.value)} required />
            </div>

            {err && (
              <p className="text-xs text-rose-500 bg-rose-500/10 border border-rose-500/20 rounded-lg px-3 py-2">
                {err}
              </p>
            )}

            <div className="flex justify-end gap-2 pt-1">
              <button type="button" onClick={onClose}
                className="px-4 py-2 rounded-xl text-sm font-semibold text-muted-foreground hover:bg-muted transition-colors">
                Cancel
              </button>
              <button type="submit" disabled={busy}
                className="px-4 py-2 rounded-xl text-sm font-semibold text-white bg-primary hover:bg-primary/90 disabled:opacity-50 transition-colors">
                {busy ? "Updating…" : "Update Password"}
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ page */

export function AccountPage() {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [profile, setProfile] = useState(null);
  const [plans, setPlans] = useState([]);
  const [activeSidebarTab, setActiveSidebarTab] = useState("Account");
  const [isCollapsed, setIsCollapsed] = useState(false);
  const currentTime = useISTClock();

  const [copied, setCopied] = useState(false);
  const [pwOpen, setPwOpen] = useState(false);

  // Admin-only system switch
  const [settings, setSettings] = useState(null);
  const [savingSettings, setSavingSettings] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [profRes, plansRes, setRes] = await Promise.allSettled([
        apiClient.get("/api/account/profile"),
        apiClient.get("/api/account/plans"),
        apiClient.get("/api/account/settings"),
      ]);

      if (profRes.status !== "fulfilled") {
        throw profRes.reason || new Error("profile failed");
      }
      setProfile(profRes.value.data);
      if (plansRes.status === "fulfilled") setPlans(plansRes.value.data?.plans || []);
      if (setRes.status === "fulfilled") setSettings(setRes.value.data || null);
    } catch (err) {
      console.error("Failed to load account:", err);
      setError(
        err?.response?.status === 401
          ? "Your session has expired. Please sign in again."
          : "Could not load your account details. Please try again."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const user = profile?.user;
  const plan = profile?.plan;
  const canEditSettings = Boolean(settings?.can_edit);

  const initial = useMemo(
    () => (user?.name || user?.email || "U").charAt(0).toUpperCase(),
    [user]
  );

  const copyEmail = async () => {
    if (!user?.email) return;
    try {
      await navigator.clipboard.writeText(user.email);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      /* clipboard blocked — ignore */
    }
  };

  const toggleExpiries = async () => {
    if (!canEditSettings) return;
    const nextVal = !settings.update_all_expiries;
    setSettings((s) => ({ ...s, update_all_expiries: nextVal }));
    setSavingSettings(true);
    try {
      const res = await apiClient.post("/api/account/settings", {
        update_all_expiries: nextVal,
      });
      setSettings((s) => ({ ...s, ...res.data }));
    } catch (err) {
      console.error("Failed to update ingestion setting:", err);
      setSettings((s) => ({ ...s, update_all_expiries: !nextVal }));
    } finally {
      setSavingSettings(false);
    }
  };

  return (
    <div className="flex h-screen w-full bg-background">
      <Sidebar
        currentPage="account"
        activeSidebarTab={activeSidebarTab}
        setActiveSidebarTab={setActiveSidebarTab}
        isCollapsed={isCollapsed}
        setIsCollapsed={setIsCollapsed}
      />

      <main className="flex-1 flex flex-col min-w-0 bg-background overflow-hidden">
        <Header
          title="Account Information"
          subtitle="Your profile, plan and security"
          showTimeframe={false}
          isCollapsed={isCollapsed}
          setIsCollapsed={setIsCollapsed}
          currentTime={currentTime}
          showNotifications={true}
        />

        <div className="flex-1 overflow-y-auto p-4 xl:p-6 no-scrollbar">
          <div className="max-w-3xl mx-auto space-y-5 pb-10">
            {loading && (
              <>
                <Skeleton className="h-28 rounded-2xl" />
                <Skeleton className="h-64 rounded-2xl" />
                <Skeleton className="h-48 rounded-2xl" />
              </>
            )}

            {!loading && error && (
              <div className="rounded-2xl border border-rose-500/20 bg-rose-500/5 p-6 text-center">
                <p className="text-sm font-medium text-rose-600 dark:text-rose-400">{error}</p>
                <button
                  onClick={load}
                  className="mt-3 px-4 py-2 rounded-xl text-sm font-semibold text-white bg-primary hover:bg-primary/90 transition-colors"
                >
                  Retry
                </button>
              </div>
            )}

            {!loading && !error && user && (
              <>
                {/* Identity */}
                <section className="rounded-2xl border border-border bg-card p-5 sm:p-6 shadow-sm">
                  <div className="flex items-center gap-4">
                    <div className="relative shrink-0">
                      <div className="w-16 h-16 sm:w-20 sm:h-20 rounded-2xl bg-gradient-to-br from-primary/20 to-primary/5 flex items-center justify-center border border-primary/10">
                        <span className="text-2xl sm:text-3xl font-bold text-primary tracking-tight">
                          {initial}
                        </span>
                      </div>
                      {user.is_active && (
                        <div className="absolute -bottom-1 -right-1 w-6 h-6 rounded-full bg-emerald-500 flex items-center justify-center border-2 border-card shadow-lg">
                          <CheckIcon className="w-3 h-3 text-white" />
                        </div>
                      )}
                    </div>

                    <div className="flex-1 min-w-0">
                      <h2 className="text-lg sm:text-xl font-bold tracking-tight text-foreground truncate">
                        {user.name || "—"}
                      </h2>
                      <p className="text-sm text-muted-foreground truncate mt-0.5">{user.email}</p>
                      <div className="flex items-center gap-2 mt-2.5 flex-wrap">
                        <span
                          className={cn(
                            "inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium border",
                            user.is_active
                              ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/20"
                              : "bg-rose-500/10 text-rose-500 border-rose-500/20"
                          )}
                        >
                          <span
                            className={cn(
                              "w-1.5 h-1.5 rounded-full",
                              user.is_active ? "bg-emerald-500" : "bg-rose-500"
                            )}
                          />
                          {user.is_active ? "Active" : "Inactive"}
                        </span>
                        <span
                          className={cn(
                            "inline-flex items-center px-2.5 py-1 rounded-full text-xs font-medium border",
                            plan?.is_paid
                              ? "bg-primary/10 text-primary border-primary/20"
                              : "bg-muted text-muted-foreground border-transparent"
                          )}
                        >
                          {plan?.plan_label} plan
                        </span>
                        {user.is_admin && (
                          <span className="inline-flex items-center px-2.5 py-1 rounded-full text-xs font-medium bg-amber-500/10 text-amber-600 dark:text-amber-400 border border-amber-500/20">
                            Administrator
                          </span>
                        )}
                      </div>
                    </div>
                  </div>
                </section>

                {/* Plan — the centre of this page */}
                {plan && <PlanCard plan={plan} />}

                {plans.length > 1 && (
                  <PlanCompare plans={plans} currentPlan={plan?.plan} />
                )}

                {/* Account details */}
                <Card title="Account Details">
                  <div className="divide-y divide-border/50">
                    <div className="px-5 sm:px-6 py-3.5 flex items-center justify-between gap-3 hover:bg-muted/30 transition-colors">
                      <div className="min-w-0">
                        <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wider">
                          Email Address
                        </p>
                        <p className="text-sm font-medium text-foreground truncate">{user.email}</p>
                      </div>
                      <button
                        onClick={copyEmail}
                        className="px-3 py-1.5 rounded-lg text-xs font-semibold text-primary bg-primary/10 hover:bg-primary/20 transition-colors whitespace-nowrap shrink-0"
                      >
                        {copied ? "Copied" : "Copy"}
                      </button>
                    </div>

                    <div className="px-5 sm:px-6 py-3.5 hover:bg-muted/30 transition-colors">
                      <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wider">
                        User ID
                      </p>
                      <p className="text-sm font-mono text-foreground bg-muted px-2 py-0.5 rounded inline-block mt-0.5">
                        {user.id}
                      </p>
                    </div>

                    <div className="px-5 sm:px-6 py-3.5 hover:bg-muted/30 transition-colors">
                      <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wider">
                        Member Since
                      </p>
                      <p className="text-sm font-medium text-foreground mt-0.5">
                        {fmtDate(user.created_at)}
                      </p>
                    </div>
                  </div>
                </Card>

                {/* Security */}
                <Card title="Security">
                  <div className="px-5 sm:px-6 py-3.5 flex items-center justify-between gap-3 hover:bg-muted/30 transition-colors">
                    <div>
                      <p className="text-sm font-medium text-foreground">Password</p>
                      <p className="text-xs text-muted-foreground">
                        Change the password used to sign in
                      </p>
                    </div>
                    <button
                      onClick={() => setPwOpen(true)}
                      className="px-3 py-1.5 rounded-lg text-xs font-semibold text-foreground bg-muted hover:bg-muted/70 transition-colors shrink-0"
                    >
                      Change
                    </button>
                  </div>
                </Card>

                {/* Admin-only: system-wide ingestion switch */}
                {canEditSettings && settings && (
                  <Card
                    title="Data Ingestion & Expiry Settings"
                    subtitle="System-wide — affects Angel One ingestion for every user"
                    right={
                      <span
                        className={cn(
                          "inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-semibold border",
                          settings.update_all_expiries
                            ? "bg-amber-500/10 text-amber-500 border-amber-500/20"
                            : "bg-emerald-500/10 text-emerald-500 border-emerald-500/20"
                        )}
                      >
                        <span
                          className={cn(
                            "w-2 h-2 rounded-full",
                            settings.update_all_expiries ? "bg-amber-500 animate-pulse" : "bg-emerald-500"
                          )}
                        />
                        {settings.update_all_expiries
                          ? "Full Ingestion (Last 2 Months)"
                          : "Nearest Expiry Only (Rate Saver)"}
                      </span>
                    }
                  >
                    <div className="px-5 sm:px-6 py-4 flex items-start justify-between gap-4">
                      <div className="max-w-xl">
                        <div className="flex items-center gap-2">
                          <p className="text-sm font-semibold text-foreground">
                            Update All Expiries (Last 2 Months)
                          </p>
                          {savingSettings && (
                            <span className="text-xs text-primary font-medium animate-pulse">
                              Saving…
                            </span>
                          )}
                        </div>
                        <p className="text-xs text-muted-foreground mt-1 leading-relaxed">
                          {settings.update_all_expiries
                            ? "ON: ingestion fetches and persists option-chain OI for every expiry in the last 2 months across NIFTY 50, BANK NIFTY, SENSEX, FIN NIFTY and MIDCPNIFTY."
                            : "OFF (recommended): ingestion fetches only the nearest upcoming valid expiry per index. Far fewer Angel One REST calls and no AB1021 rate-limit errors."}
                        </p>
                      </div>

                      <button
                        type="button"
                        role="switch"
                        aria-checked={settings.update_all_expiries}
                        disabled={savingSettings}
                        onClick={toggleExpiries}
                        className={cn(
                          "relative inline-flex h-7 w-14 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 focus:outline-none focus:ring-2 focus:ring-primary focus:ring-offset-2 disabled:opacity-50",
                          settings.update_all_expiries ? "bg-primary" : "bg-muted-foreground/30"
                        )}
                      >
                        <span className="sr-only">Update All Expiries (Last 2 Months)</span>
                        <span
                          aria-hidden="true"
                          className={cn(
                            "pointer-events-none inline-block h-6 w-6 transform rounded-full bg-white shadow-md transition duration-200",
                            settings.update_all_expiries ? "translate-x-7" : "translate-x-0"
                          )}
                        />
                      </button>
                    </div>
                  </Card>
                )}
              </>
            )}
          </div>
        </div>
      </main>

      <ChangePasswordModal open={pwOpen} onClose={() => setPwOpen(false)} />
    </div>
  );
}
