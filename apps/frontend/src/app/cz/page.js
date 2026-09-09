import { ConsolidationZoneScannerDashboard } from "@/components/pages/ConsolidationZoneScannerDashboard";

export const metadata = {
  title: "Orbit — Consolidation Zone (CZ) Scanner",
  description: "Live consolidation zone scan overview: check sectors, breakout times, ranges, and patterns dynamically.",
};

export default function CZScannerPage() {
  return <ConsolidationZoneScannerDashboard />;
}
