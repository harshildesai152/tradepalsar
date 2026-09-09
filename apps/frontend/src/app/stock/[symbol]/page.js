import { StockChartPage } from "@/components/pages/StockChartPage";

export const metadata = {
  title: "Orbit — Live Stock Chart",
  description: "Real-time analytical stock chart powered by the platform's own intraday data.",
};

export default async function StockChartRoute({ params }) {
  const { symbol } = await params;
  return <StockChartPage symbol={symbol} />;
}
