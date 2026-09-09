"use client";

import React, { useState } from "react";
import { Sidebar } from "@/components/ui/Sidebar";
import { Header } from "@/components/sectorscope/Header";
import { DmpeScanner } from "@/components/dmpe/DmpeScanner";
import { TipChat } from "@/components/ui/TipChat";
import { NewsSectionDashboard } from "@/components/NewsSectionDashboard";

export function DmpeDashboard() {
  const [activeSidebarTab, setActiveSidebarTab] = useState("DMPE");
  const [isCollapsed, setIsCollapsed] = useState(false);

  return (
    <div className="flex h-screen w-full bg-background">
      <Sidebar
        currentPage="dmpe"
        activeSidebarTab={activeSidebarTab}
        setActiveSidebarTab={setActiveSidebarTab}
        isCollapsed={isCollapsed}
        setIsCollapsed={setIsCollapsed}
      />

      <main className="flex-1 flex flex-col min-w-0 bg-background overflow-hidden">
        <Header
          title="DMPE Scanner"
          subtitle="Directional Movement Potential Engine"
          showTimeframe={false}
          isCollapsed={isCollapsed}
          setIsCollapsed={setIsCollapsed}
        />

        <div className="flex-1 overflow-y-auto p-4 xl:p-5 no-scrollbar">
          {activeSidebarTab === "Tip Chat" ? (
            <TipChat />
          ) : activeSidebarTab === "News" ? (
            <NewsSectionDashboard />
          ) : (
            <DmpeScanner />
          )}
        </div>
      </main>
    </div>
  );
}
