"use client";

import { useRef, useState, useEffect } from "react";
import { Button } from "@/components/ui/button";
import { OrbitCarousel } from "@/components/OrbitCarousel";
import { getCookie } from "@/lib/api";

const LOGOS = ["Northwind", "Lumen", "Apex", "Cobalt", "Vela"];

export function Hero() {
  const sectionRef = useRef(null);
  const [isLoggedIn, setIsLoggedIn] = useState(false);

  useEffect(() => {
    setIsLoggedIn(getCookie("logged_in") === "true");
  }, []);

  return (
    <section
      ref={sectionRef}
      className="relative overflow-hidden transition-colors duration-700 border-none border-0"
    >
      {/* Header nested here to share the dynamic background color seamlessly */}
      <header className="relative z-10 mx-auto flex max-w-7xl items-center justify-between px-6 py-1">
        <div className="flex items-center">
          <img
            src="/logo.png"
            alt="DOGE Trader OS Logo"
            className="h-20 w-auto object-contain"
          />
        </div>
        <nav className="hidden items-center gap-8 text-sm text-muted-foreground sm:flex">

          <a className="hover:text-foreground" href="#">
            Pricing
          </a>
          <a className="hover:text-foreground" href="#">
            Docs
          </a>
          {isLoggedIn ? (
            <a className="hover:text-foreground font-semibold text-primary" href="/oianalytics">
              dashboard
            </a>
          ) : (
            <a className="hover:text-foreground" href="/login">
              login
            </a>
          )}
        </nav>
      </header>

      {/* Adjusted padding top from pt-16/pt-24 to pt-2/pt-4 for nested layout balance */}
      <div className="relative mx-auto grid max-w-7xl items-center gap-10 px-6 pb-10 pt-1 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)] lg:gap-6 lg:pb-28 lg:pt-4">
        {/* Copy */}
        <div className="max-w-xl">
          <span className="inline-flex items-center gap-2 rounded-full border border-border bg-card/70 px-3 py-1 text-xs font-medium text-muted-foreground">
            <span className="h-1.5 w-1.5 rounded-full bg-accent" />
            New · Orbit 2.0 is live
          </span>

          <h1 className="mt-4 sm:mt-5 text-balance text-3xl sm:text-4xl md:text-5xl lg:text-4xl xl:text-5xl font-extrabold leading-[1.15] sm:leading-[1.1]">
            Find <span className="text-gradient">High-Probability Trades</span> Before the Crowd
          </h1>

          <p className="mt-4 sm:mt-5 text-pretty text-sm md:text-base leading-relaxed text-muted-foreground">
            DOGE Trader OS delivers institutional-grade analytics, sentiment tracking, and high-frequency data signals to retail traders. Trade with edge, not hope.
          </p>

          <div className="mt-8 flex flex-wrap items-center gap-3">
            <Button variant="hero" size="xl">
              Start for free
            </Button>
            <Button variant="heroOutline" size="xl">
              Book a demo
            </Button>
          </div>

          <div className="mt-12">
            <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
              Trusted by fast-moving teams
            </p>
            <div className="mt-4 flex flex-wrap items-center gap-x-7 gap-y-3">
              {LOGOS.map((l) => (
                <span key={l} className="font-display text-lg font-semibold text-foreground/35">
                  {l}
                </span>
              ))}
            </div>
          </div>
        </div>

        {/* Animated orbit — clipped to the viewport on the right */}
        <div className="relative">
          <OrbitCarousel sectionRef={sectionRef} />
        </div>
      </div>

      {/* Showcase Header Container (Moved inside Hero to share dynamic background and grids) */}
      <div className="relative z-10 mx-auto max-w-4xl text-center pb-1 pt-8 px-6">
        {/* Built for Professionals badge */}
        <span className="inline-flex items-center gap-2 rounded-full border border-amber-500/20 bg-amber-50/5 px-3 py-1 text-xs font-semibold uppercase tracking-wider text-amber-700 backdrop-blur-md shadow-sm">
          <span className="h-1.5 w-1.5 rounded-full bg-amber-500 animate-pulse" />
          Built for professionals
        </span>

        {/* Title */}
        <h2
          className="mt-4 text-balance text-4xl font-extrabold tracking-tight text-neutral-900 sm:text-5xl"
          style={{
            fontFamily: "var(--font-display)",
            lineHeight: "1.15"
          }}
        >
          Advanced trading tools designed for{" "}
          <span
            className="text-transparent bg-clip-text font-black"
            style={{
              backgroundImage: "linear-gradient(135deg, #d97706 0%, #b45309 50%, #78350f 100%)"
            }}
          >
            professional traders.
          </span>
        </h2>

        {/* Subtitle */}
        <p className="mt-4 text-pretty text-lg text-neutral-500 font-medium leading-relaxed max-w-2xl mx-auto">
          Experience low latency, high precision, and powerful execution capabilities.
        </p>
      </div>
    </section>
  );
}
