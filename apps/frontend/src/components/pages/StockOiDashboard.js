"use client";

import React, { useState } from "react";
import { Sidebar } from "@/components/ui/Sidebar";
import { Header } from "@/components/sectorscope/Header";
import { MobileBottomNav } from "@/components/ui/MobileBottomNav";
import { useISTClock } from "@/hooks/useISTClock";
import SectorialOI from "@/components/oianalytics/SectorialOIComponent";
import StockOI from "@/components/oianalytics/StockOIComponent";

export function StockOiDashboard() {
  const [isCollapsed, setIsCollapsed] = useState(false);
  const currentTime = useISTClock();

  return (
    <div className="flex h-screen w-full overflow-hidden bg-background text-foreground">
      <Sidebar
        currentPage="stock-oi"
        activeSidebarTab="OI Analytics"
        setActiveSidebarTab={() => {}}
        isCollapsed={isCollapsed}
        setIsCollapsed={setIsCollapsed}
      />
      <main className="flex min-w-0 flex-1 flex-col overflow-y-auto pb-16 md:pb-0">
        <Header
          currentTime={currentTime}
          isCollapsed={isCollapsed}
          setIsCollapsed={setIsCollapsed}
          title="Stock OI & Sectorial OI"
          subtitle="Sectorial OI and individual stock OI analytics"
          showTimeframe={false}
          indicatorText="OI"
          showNotifications={true}
        />
        <div className="space-y-6 p-4 sm:p-6 bg-background min-h-full">
          <SectorialOI />
          <div className="h-8" />
          <StockOI />
        </div>
        <MobileBottomNav activeId="OI Analytics" />
      </main>
    </div>
  );
}
