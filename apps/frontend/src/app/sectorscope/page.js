import { SectorScopeDashboard } from "@/components/pages/SectorScopeDashboard";

export const metadata = {
  title: "Orbit — Sector Scope & Stocks",
  description: "Live 1H SP breakout and breakdown board for NSE F&O stocks.",
};

export default function SectorScopePage() {
  return <SectorScopeDashboard />;
}
