import { WatchlistDashboard } from "@/components/pages/WatchlistDashboard";

export const metadata = {
  title: "Orbit — Stock Watchlist",
  description: "Monitor real-time momentum scores, breakouts, breakdowns, and sector distribution for your watched stocks.",
};

export default function WatchlistPage() {
  return <WatchlistDashboard />;
}
