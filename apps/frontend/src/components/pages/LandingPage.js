import { Hero } from "@/components/Hero";
import { Showcase } from "@/components/Showcase";
import { NewsSection } from "@/components/NewsSection";
import { StockDashboard } from "@/components/StockDashboard";
import { MultiStepAnalysisDashboard } from "@/components/MultiStepAnalysisDashboard";
import { ConsolidationZoneDashboard } from "@/components/ConsolidationZoneDashboard";
import { TradeSignalCenter } from "@/components/TradeSignalCenter";
import { PricingSection } from "@/components/PricingSection";
import { QuoteSection } from "@/components/QuoteSection";
import { Footer } from "@/components/Footer";

export function LandingPage() {
  return (
    <main className="min-h-screen bg-background relative overflow-hidden">
      {/* Unified Ambient glow + grid */}
      <div className="pointer-events-none absolute inset-x-0 top-0 h-[1200px]" style={{ background: "var(--hero-glow)", opacity: 0.8, maskImage: "linear-gradient(to bottom, black 650px, transparent 1000px)", WebkitMaskImage: "linear-gradient(to bottom, black 650px, transparent 1000px)" }} />
      <div className="pointer-events-none absolute inset-x-0 top-0 h-[1200px]" style={{ background: "var(--hero-glow-2)", opacity: 0.7, maskImage: "linear-gradient(to bottom, black 650px, transparent 1000px)", WebkitMaskImage: "linear-gradient(to bottom, black 650px, transparent 1000px)" }} />
      <div
        className="pointer-events-none absolute inset-x-0 top-0 h-[1200px] opacity-60"
        style={{
          backgroundImage:
            "linear-gradient(to right, var(--grid-line) 1px, transparent 1px), linear-gradient(to bottom, var(--grid-line) 1px, transparent 1px)",
          backgroundSize: "48px 48px",
          maskImage: "linear-gradient(to bottom, black 650px, transparent 1000px)",
          WebkitMaskImage: "linear-gradient(to bottom, black 650px, transparent 1000px)",
        }}
      />
      <Hero />
      <Showcase />

      <StockDashboard />
      <MultiStepAnalysisDashboard />
      <ConsolidationZoneDashboard />
      <TradeSignalCenter />

      <NewsSection />
      <PricingSection />
      <QuoteSection />
      <Footer />
    </main>
  );
}
