import { StockOiDashboard } from "@/components/pages/StockOiDashboard";

export const metadata = {
  title: "Stock OI — Intraday Call/Put Open Interest",
  description:
    "Total Call and Put open interest per F&O stock through the trading day, at fixed and event times, versus the previous day's close.",
};

export default function StockOiPage() {
  return <StockOiDashboard />;
}
