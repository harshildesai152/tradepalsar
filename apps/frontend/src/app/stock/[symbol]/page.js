import { StockChartPage } from "@/components/pages/StockChartPage";

export async function generateMetadata({ params }) {
  const { symbol } = await params;
  return {
    title: `${decodeURIComponent(symbol)} Chart | Trade Pulsar`,
    description: "Real-time analytical stock chart powered by the platform's own intraday data.",
  };
}

export default async function StockChartRoute({ params }) {
  const { symbol } = await params;
  return <StockChartPage symbol={symbol} />;
}
