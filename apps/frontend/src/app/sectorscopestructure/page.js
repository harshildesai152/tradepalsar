import { SectorScopeStructureDashboard } from "@/components/pages/SectorScopeStructureDashboard";

export const metadata = {
  title: "Sector Scope & Stocks | Trade Pulsar",
  description: "Live NSE sector performance, the Sector Flux board and Sector Scope with every stock, on one replayable timeline.",
};

export default function SectorScopeStructurePage() {
  return <SectorScopeStructureDashboard />;
}
