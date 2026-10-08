"use client";

import React, { useEffect, useState } from "react";
import { Sidebar } from "@/components/ui/Sidebar";
import { Header } from "@/components/sectorscope/Header";
import { apiClient } from "@/lib/api";
import { useAuthStore } from "@/store/useAuthStore";
import { cn } from "@/lib/utils";
import { useISTClock } from "@/hooks/useISTClock";

export function AccountPage() {
  const accessToken = useAuthStore((state) => state.accessToken);
  const [loading, setLoading] = useState(true);
  const [user, setUser] = useState(null);
  const [error, setError] = useState(null);
  const [activeSidebarTab, setActiveSidebarTab] = useState("Account");
  const [isCollapsed, setIsCollapsed] = useState(false);
  const currentTime = useISTClock();

  const [updateAllExpiries, setUpdateAllExpiries] = useState(false);
  const [savingSettings, setSavingSettings] = useState(false);
  const [settingsLoaded, setSettingsLoaded] = useState(false);

  // Static account type for now — will be replaced with backend data later
  const accountType = "Standard";

  useEffect(() => {
    async function fetchAccountData() {
      try {
        setLoading(true);
        const [meRes, settingsRes] = await Promise.allSettled([
          apiClient.get("/api/auth/me"),
          apiClient.get("/api/account/settings"),
        ]);
        if (meRes.status === "fulfilled") {
          setUser(meRes.value.data.user);
        }
        if (settingsRes.status === "fulfilled" && settingsRes.value.data) {
          setUpdateAllExpiries(Boolean(settingsRes.value.data.update_all_expiries));
          setSettingsLoaded(true);
        }
      } catch (err) {
        console.error("Failed to fetch account info:", err);
        setError("Failed to load account information. Please try again.");
      } finally {
        setLoading(false);
      }
    }

    fetchAccountData();
  }, []);

  const handleToggleExpiries = async () => {
    const nextVal = !updateAllExpiries;
    setUpdateAllExpiries(nextVal);
    setSavingSettings(true);
    try {
      const res = await apiClient.post("/api/account/settings", {
        update_all_expiries: nextVal,
      });
      if (res.data && typeof res.data.update_all_expiries === "boolean") {
        setUpdateAllExpiries(res.data.update_all_expiries);
      }
    } catch (err) {
      console.error("Failed to update account setting:", err);
      setUpdateAllExpiries(!nextVal);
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
          subtitle="Manage your profile and preferences"
          showTimeframe={false}
          isCollapsed={isCollapsed}
          setIsCollapsed={setIsCollapsed}
          currentTime={currentTime}
          showNotifications={true}
        />

        <div className="flex-1 overflow-y-auto p-4 xl:p-6 no-scrollbar">
          <div className="max-w-3xl mx-auto space-y-6">
            {/* Profile Header Card */}
            <div className="rounded-2xl border border-border bg-card p-6 shadow-sm transition-all duration-300 hover:shadow-md">
              <div className="flex items-center gap-4">
                {/* Avatar */}
                <div className="relative shrink-0">
                  <div className="w-20 h-20 rounded-2xl bg-gradient-to-br from-primary/20 to-primary/5 flex items-center justify-center border border-primary/10">
                    <span className="text-3xl font-bold text-primary tracking-tight">
                      {(user?.name || user?.email || "U").charAt(0).toUpperCase()}
                    </span>
                  </div>
                  {/* Verified badge */}
                  <div className="absolute -bottom-1 -right-1 w-6 h-6 rounded-full bg-emerald-500 flex items-center justify-center border-2 border-card shadow-lg">
                    <svg className="w-3.5 h-3.5 text-white" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="3">
                      <path strokeLinecap="round" strokeLinejoin="round" d="M5 13l4 4L19 7" />
                    </svg>
                  </div>
                </div>

                {/* User Info */}
                <div className="flex-1 min-w-0">
                  <h2 className="text-xl font-bold tracking-tight text-foreground truncate">
                    {user?.name || "—"}
                  </h2>
                  <p className="text-sm text-muted-foreground truncate mt-0.5">
                    {user?.email || "—"}
                  </p>
                  <div className="flex items-center gap-2 mt-3">
                    <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium bg-primary/10 text-primary border border-primary/20">
                      <span className="relative flex h-1.5 w-1.5">
                        <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-primary opacity-75"></span>
                        <span className="relative inline-flex rounded-full h-1.5 w-1.5 bg-primary"></span>
                      </span>
                      Active Session
                    </span>
                    <span className="text-xs text-muted-foreground">
                      ID: {user?.id ?? "—"}
                    </span>
                  </div>
                </div>
              </div>
            </div>

            {/* Account Details Section */}
            <div className="rounded-2xl border border-border bg-card shadow-sm overflow-hidden">
              <div className="px-6 py-4 border-b border-border/50">
                <h3 className="text-sm font-semibold text-foreground uppercase tracking-wider">
                  Account Details
                </h3>
              </div>

              <div className="divide-y divide-border/50">
                {/* Email Row */}
                <div className="px-6 py-4 flex items-center justify-between hover:bg-muted/30 transition-colors duration-150">
                  <div className="flex items-center gap-3">
                    <div className="w-9 h-9 rounded-xl bg-blue-500/10 flex items-center justify-center">
                      <svg className="w-4.5 h-4.5 text-blue-500" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M3 8l7.89 5.26a2 2 0 002.22 0L21 8M5 19h14a2 2 0 002-2V7a2 2 0 00-2-2H5a2 2 0 00-2 2v10a2 2 0 002 2z" />
                      </svg>
                    </div>
                    <div>
                      <p className="text-xs font-medium text-muted-foreground uppercase tracking-wider">Email Address</p>
                      <p className="text-sm font-medium text-foreground truncate max-w-xs">
                        {user?.email || "—"}
                      </p>
                    </div>
                  </div>
                  <button
                    className="px-3 py-1.5 rounded-lg text-xs font-semibold text-primary bg-primary/10 hover:bg-primary/20 transition-colors whitespace-nowrap"
                    disabled={!user?.email}
                  >
                    Copy
                  </button>
                </div>

                {/* Account Type Row */}
                <div className="px-6 py-4 flex items-center justify-between hover:bg-muted/30 transition-colors duration-150">
                  <div className="flex items-center gap-3">
                    <div className="w-9 h-9 rounded-xl bg-purple-500/10 flex items-center justify-center">
                      <svg className="w-4.5 h-4.5 text-purple-500" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M12 4.354a4 4 0 110 5.292M15 21H3v-1a6 6 0 0112 0v1zm0 0h6v-1a6 6 0 00-9-5.197M13 7a4 4 0 11-8 0 4 4 0 018 0z" />
                      </svg>
                    </div>
                    <div>
                      <p className="text-xs font-medium text-muted-foreground uppercase tracking-wider">Account Type</p>
                      <p className="text-sm font-medium text-foreground">{accountType}</p>
                    </div>
                  </div>
                  <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-medium bg-purple-500/10 text-purple-500 border border-purple-500/20">
                    Current Plan
                  </span>
                </div>

                {/* User ID Row */}
                <div className="px-6 py-4 flex items-center justify-between hover:bg-muted/30 transition-colors duration-150">
                  <div className="flex items-center gap-3">
                    <div className="w-9 h-9 rounded-xl bg-amber-500/10 flex items-center justify-center">
                      <svg className="w-4.5 h-4.5 text-amber-500" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M16 7a4 4 0 11-8 0 4 4 0 018 0zM12 14a7 7 0 00-7 7h14a7 7 0 00-7-7z" />
                      </svg>
                    </div>
                    <div>
                      <p className="text-xs font-medium text-muted-foreground uppercase tracking-wider">User ID</p>
                      <p className="text-sm font-mono text-foreground bg-muted px-2 py-0.5 rounded">
                        {user?.id ?? "—"}
                      </p>
                    </div>
                  </div>
                </div>

                {/* Member Since Row */}
                <div className="px-6 py-4 flex items-center justify-between hover:bg-muted/30 transition-colors duration-150">
                  <div className="flex items-center gap-3">
                    <div className="w-9 h-9 rounded-xl bg-emerald-500/10 flex items-center justify-center">
                      <svg className="w-4.5 h-4.5 text-emerald-500" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M8 7V3m8 4V3m-9 8h10M5 21h14a2 2 0 002-2V7a2 2 0 00-2-2H5a2 2 0 00-2 2v12a2 2 0 002 2z" />
                      </svg>
                    </div>
                    <div>
                      <p className="text-xs font-medium text-muted-foreground uppercase tracking-wider">Member Since</p>
                      <p className="text-sm font-medium text-foreground">
                        {user?.created_at ? new Date(user.created_at).toLocaleDateString("en-IN", {
                          year: "numeric",
                          month: "long",
                          day: "numeric"
                        }) : "—"}
                      </p>
                    </div>
                  </div>
                </div>
              </div>
            </div>

            {/* Account Type Info Card */}
            <div className="rounded-2xl border border-border bg-gradient-to-r from-primary/5 to-purple-500/5 p-5 shadow-sm">
              <div className="flex items-start gap-3">
                <div className="w-10 h-10 rounded-xl bg-primary/10 flex items-center justify-center shrink-0">
                  <svg className="w-5 h-5 text-primary" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                    <path strokeLinecap="round" strokeLinejoin="round" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
                  </svg>
                </div>
                <div className="flex-1">
                  <h4 className="text-sm font-semibold text-foreground">About Your Plan</h4>
                  <p className="text-sm text-muted-foreground mt-1 leading-relaxed">
                    You are currently on the <strong className="text-foreground">{accountType}</strong> plan.
                    This plan provides access to all core dashboard features including OI Analytics,
                    Sector Scanners, CZ Scanner, and Trade Signals.
                  </p>
                  <div className="mt-3 flex flex-wrap gap-2">
                    <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-medium bg-primary/10 text-primary border border-primary/20">
                      Full Dashboard Access
                    </span>
                    <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-medium bg-emerald/10 text-emerald-500 border border-emerald-500/20">
                      Real-time Data
                    </span>
                    <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-medium bg-purple/10 text-purple-500 border border-purple-500/20">
                      All Scanners
                    </span>
                  </div>
                </div>
                <button className="shrink-0 px-4 py-2 rounded-xl text-sm font-semibold text-white bg-primary hover:bg-primary/90 transition-colors">
                  Upgrade
                </button>
              </div>
            </div>

            {/* Data Ingestion & API Settings Section */}
            <div className="rounded-2xl border border-border bg-card shadow-sm overflow-hidden">
              <div className="px-6 py-4 border-b border-border/50 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-sm font-semibold text-foreground uppercase tracking-wider">
                    Data Ingestion & Expiry Settings
                  </h3>
                  <p className="text-xs text-muted-foreground mt-0.5">
                    Control option-chain ingestion range to optimize Angel One REST API rate-limit usage
                  </p>
                </div>
                <span className={cn(
                  "inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-semibold border transition-colors",
                  updateAllExpiries
                    ? "bg-amber-500/10 text-amber-500 border-amber-500/20"
                    : "bg-emerald-500/10 text-emerald-500 border-emerald-500/20"
                )}>
                  <span className={cn(
                    "w-2 h-2 rounded-full",
                    updateAllExpiries ? "bg-amber-500 animate-pulse" : "bg-emerald-500"
                  )} />
                  {updateAllExpiries ? "Full Ingestion (Last 2 Months)" : "Nearest Expiry Only (Rate Saver)"}
                </span>
              </div>

              <div className="divide-y divide-border/50">
                <div className="px-6 py-5 flex items-center justify-between gap-4 hover:bg-muted/30 transition-colors duration-150">
                  <div className="flex items-start gap-3.5 max-w-xl">
                    <div className="w-10 h-10 rounded-xl bg-primary/10 flex items-center justify-center shrink-0 mt-0.5 border border-primary/20">
                      <svg className="w-5 h-5 text-primary" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M13 10V3L4 14h7v7l9-11h-7z" />
                      </svg>
                    </div>
                    <div>
                      <div className="flex items-center gap-2">
                        <p className="text-sm font-semibold text-foreground">
                          Update All Expiries (Last 2 Months)
                        </p>
                        {savingSettings && (
                          <span className="text-xs text-primary font-medium animate-pulse">Saving...</span>
                        )}
                      </div>
                      <p className="text-xs text-muted-foreground mt-1 leading-relaxed">
                        {updateAllExpiries
                          ? "ON: Engine actively fetches and persists option-chain OI data for all expiries covering the last 2 months across NIFTY 50, BANK NIFTY, SENSEX, FIN NIFTY, and MIDCPNIFTY."
                          : "OFF (Recommended): Ingestion fetches ONLY the nearest upcoming valid expiry per index. Significantly reduces Angel One REST calls and prevents AB1021 rate-limit errors."}
                      </p>
                    </div>
                  </div>

                  {/* Switch / Toggle */}
                  <button
                    type="button"
                    role="switch"
                    aria-checked={updateAllExpiries}
                    disabled={savingSettings}
                    onClick={handleToggleExpiries}
                    className={cn(
                      "relative inline-flex h-7 w-14 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none focus:ring-2 focus:ring-primary focus:ring-offset-2 disabled:opacity-50",
                      updateAllExpiries ? "bg-primary" : "bg-muted-foreground/30"
                    )}
                  >
                    <span className="sr-only">Update All Expiries (Last 2 Months)</span>
                    <span
                      aria-hidden="true"
                      className={cn(
                        "pointer-events-none inline-block h-6 w-6 transform rounded-full bg-white shadow-md ring-0 transition duration-200 ease-in-out",
                        updateAllExpiries ? "translate-x-7" : "translate-x-0"
                      )}
                    />
                  </button>
                </div>
              </div>
            </div>

            {/* Security & Preferences Section */}
            <div className="rounded-2xl border border-border bg-card shadow-sm overflow-hidden">
              <div className="px-6 py-4 border-b border-border/50">
                <h3 className="text-sm font-semibold text-foreground uppercase tracking-wider">
                  Security & Preferences
                </h3>
              </div>

              <div className="divide-y divide-border/50">
                <div className="px-6 py-4 flex items-center justify-between hover:bg-muted/30 transition-colors duration-150">
                  <div className="flex items-center gap-3">
                    <div className="w-9 h-9 rounded-xl bg-rose-500/10 flex items-center justify-center">
                      <svg className="w-4.5 h-4.5 text-rose-500" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M12 15v2m-6 4h12a2 2 0 002-2v-6a2 2 0 00-2-2H6a2 2 0 00-2 2v6a2 2 0 002 2zm10-10V7a4 4 0 00-8 0v4h8z" />
                      </svg>
                    </div>
                    <div>
                      <p className="text-sm font-medium text-foreground">Change Password</p>
                      <p className="text-xs text-muted-foreground">Update your account password</p>
                    </div>
                  </div>
                  <button className="px-3 py-1.5 rounded-lg text-xs font-semibold text-muted-foreground hover:text-foreground hover:bg-muted transition-colors">
                    Change
                  </button>
                </div>

                <div className="px-6 py-4 flex items-center justify-between hover:bg-muted/30 transition-colors duration-150">
                  <div className="flex items-center gap-3">
                    <div className="w-9 h-9 rounded-xl bg-cyan-500/10 flex items-center justify-center">
                      <svg className="w-4.5 h-4.5 text-cyan-500" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M10.325 4.317c.426-1.756 2.924-1.756 3.35 0a1.724 1.724 0 002.573 1.066c1.543-.94 3.31.826 2.37 2.37a1.724 1.724 0 001.065 2.572c1.756.426 1.756 2.924 0 3.35a1.724 1.724 0 00-1.066 2.573c.94 1.543-.826 3.31-2.37 2.37a1.724 1.724 0 00-2.572 1.065c-.426 1.756-2.924 1.756-3.35 0a1.724 1.724 0 00-2.573-1.066c-1.543.94-3.31-.826-2.37-2.37a1.724 1.724 0 00-1.065-2.572c-1.756-.426-1.756-2.924 0-3.35a1.724 1.724 0 001.066-2.573c-.94-1.543.826-3.31 2.37-2.37.996.608 2.296.07 2.572-1.065z" />
                        <path strokeLinecap="round" strokeLinejoin="round" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
                      </svg>
                    </div>
                    <div>
                      <p className="text-sm font-medium text-foreground">Two-Factor Authentication</p>
                      <p className="text-xs text-muted-foreground">Add an extra layer of security</p>
                    </div>
                  </div>
                  <button className="px-3 py-1.5 rounded-lg text-xs font-semibold text-muted-foreground hover:text-foreground hover:bg-muted transition-colors">
                    Enable
                  </button>
                </div>

                <div className="px-6 py-4 flex items-center justify-between hover:bg-muted/30 transition-colors duration-150">
                  <div className="flex items-center gap-3">
                    <div className="w-9 h-9 rounded-xl bg-indigo-500/10 flex items-center justify-center">
                      <svg className="w-4.5 h-4.5 text-indigo-500" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
                        <path strokeLinecap="round" strokeLinejoin="round" d="M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.057-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z" />
                      </svg>
                    </div>
                    <div>
                      <p className="text-sm font-medium text-foreground">Active Sessions</p>
                      <p className="text-xs text-muted-foreground">View and manage logged in devices</p>
                    </div>
                  </div>
                  <button className="px-3 py-1.5 rounded-lg text-xs font-semibold text-muted-foreground hover:text-foreground hover:bg-muted transition-colors">
                    View
                  </button>
                </div>
              </div>
            </div>

            {/* Danger Zone */}
            <div className="rounded-2xl border border-rose-500/20 bg-rose-500/5 p-5 shadow-sm">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-3">
                  <div className="w-10 h-10 rounded-xl bg-rose-500/10 flex items-center justify-center shrink-0">
                    <svg className="w-5 h-5 text-rose-500" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                      <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
                    </svg>
                  </div>
                  <div>
                    <h4 className="text-sm font-semibold text-rose-600 dark:text-rose-400">Danger Zone</h4>
                    <p className="text-xs text-muted-foreground mt-0.5">Irreversible actions</p>
                  </div>
                </div>
                <button className="shrink-0 px-4 py-2 rounded-xl text-sm font-semibold text-rose-600 dark:text-rose-400 bg-rose-500/10 hover:bg-rose-500/20 border border-rose-500/20 transition-colors">
                  Delete Account
                </button>
              </div>
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}