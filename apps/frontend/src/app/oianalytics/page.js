import { MarketDashboard } from "@/components/pages/MarketDashboard";

export const metadata = {
  title: "Orbit — Market Dashboard (OI Analytics)",
  description: "Market dashboard displaying live indices, Open Interest (OI) analytics, strike distribution, and intraday build-up statistics.",
};

export default function OIAnalyticsPage() {
  return <MarketDashboard />;
}
