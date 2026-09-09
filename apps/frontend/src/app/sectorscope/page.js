import { SectorScopeDashboard } from "@/components/pages/SectorScopeDashboard";

export const metadata = {
  title: "Orbit — Sector Scope & Stocks",
  description: "Live Nifty Sector Scope dashboard displaying trends, sector cards, up/down stocks counts, and detailed tables.",
};

export default function SectorScopePage() {
  return <SectorScopeDashboard />;
}
