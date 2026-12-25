import { SectorScopeDashboard } from "@/components/pages/SectorScopeDashboard";

export const metadata = {
  title: "Sector Flux | Trade Pulsar",
  description: "Live 1H SP breakout and breakdown board for NSE F&O stocks.",
};

export default function SectorScopePage() {
  return <SectorScopeDashboard />;
}
