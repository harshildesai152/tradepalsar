"use client";

import React, { useState } from "react";

export function PricingSection() {
  const [isAnnual, setIsAnnual] = useState(true);

  // Dynamic pricing structures (applying 20% discount if isAnnual)
  const plans = [
    {
      id: "insights",
      pill: "Analytics",
      title: "INSIGHTS",
      price: "₹0",
      originalPrice: null,
      period: "Free Forever",
      buttonText: "Start For Free",
      footnote: "No credit card needed",
      description: "Turn chargebacks into data-driven decisions with unified analytics across stores and processors.",
      features: [
        "Win-Rate Trends & Cohorts",
        "Identify Repeat Disputers",
        "Single View, All processors",
        "Win/Loss Email Notifications",
        "Processor-Level Analytics",
        "Weekly Email Summaries"
      ],
      includesInsights: false,
      // Custom background SVG: Spirograph 3D curves mesh (Rotates slowly in white)
      svgBackdrop: (
        <svg className="absolute -top-4 -right-4 w-44 h-44 opacity-40 pointer-events-none" fill="none" stroke="#ffffff" strokeWidth="0.75" viewBox="0 0 100 100">
          <g className="animate-spin-slow" style={{ transformOrigin: "75px 25px" }}>
            <ellipse cx="75" cy="25" rx="30" ry="12" transform="rotate(-40 75 25)" />
            <ellipse cx="75" cy="25" rx="35" ry="14" transform="rotate(-30 75 25)" />
            <ellipse cx="75" cy="25" rx="40" ry="16" transform="rotate(-20 75 25)" />
            <ellipse cx="75" cy="25" rx="45" ry="18" transform="rotate(-10 75 25)" />
            <ellipse cx="75" cy="25" rx="50" ry="20" transform="rotate(0 75 25)" />
            <ellipse cx="75" cy="25" rx="55" ry="22" transform="rotate(10 75 25)" />
            <ellipse cx="75" cy="25" rx="60" ry="24" transform="rotate(20 75 25)" />
            <ellipse cx="75" cy="25" rx="65" ry="26" transform="rotate(30 75 25)" />
            <ellipse cx="75" cy="25" rx="70" ry="28" transform="rotate(40 75 25)" />
            <ellipse cx="75" cy="25" rx="75" ry="30" transform="rotate(50 75 25)" />
            <ellipse cx="75" cy="25" rx="80" ry="32" transform="rotate(60 75 25)" />
          </g>
        </svg>
      )
    },
    {
      id: "prevent",
      pill: "Prevention",
      isNew: true,
      title: "PREVENT",
      price: isAnnual ? "₹5200" : "₹3500",
      originalPrice: isAnnual ? "₹6500" : "₹4375",
      period: "/ month",
      buttonText: "Start For Free",
      footnote: "First 1,000 scanned transactions are FREE",
      description: "Stop friendly fraud, block digital shoplifters, and prevent the next chargeback before it happens.",
      features: [
        "Block Friendly Fraud & Abusers",
        "Approve More Good Orders",
        "Catch Stolen Cards",
        "Up to 90% Fraud Reduction",
        "Automated Workflows",
        "Powered by 15,000+ Merchants"
      ],
      includesInsights: true,
      // Custom background SVG: Starburst network web (Floats/Sways gently in white)
      svgBackdrop: (
        <svg className="absolute -top-4 -right-4 w-44 h-44 opacity-75 pointer-events-none" fill="none" stroke="#ffffff" strokeWidth="0.75" viewBox="0 0 100 100">
          <g className="animate-float-slow" style={{ transformOrigin: "75px 25px" }}>
            <circle cx="75" cy="25" r="2.5" fill="#ffffff" />
            <line x1="75" y1="25" x2="35" y2="10" />
            <line x1="75" y1="25" x2="20" y2="35" />
            <line x1="75" y1="25" x2="25" y2="60" />
            <line x1="75" y1="25" x2="50" y2="75" />
            <line x1="75" y1="25" x2="80" y2="80" />
            <line x1="75" y1="25" x2="95" y2="65" />
            <line x1="75" y1="25" x2="98" y2="40" />
            <line x1="75" y1="25" x2="55" y2="20" />
            <circle cx="35" cy="10" r="1.5" fill="#ffffff" />
            <circle cx="20" cy="35" r="1.5" fill="#ffffff" />
            <circle cx="25" cy="60" r="1.5" fill="#ffffff" />
            <circle cx="50" cy="75" r="1.5" fill="#ffffff" />
            <circle cx="80" cy="80" r="1.5" fill="#ffffff" />
            <circle cx="95" cy="65" r="1.5" fill="#ffffff" />
            <circle cx="98" cy="40" r="1.5" fill="#ffffff" />
            <circle cx="55" cy="20" r="1.5" fill="#ffffff" />
            <line x1="35" y1="10" x2="20" y2="35" strokeWidth="0.5" strokeDasharray="1 1" />
            <line x1="20" y1="35" x2="25" y2="60" strokeWidth="0.5" strokeDasharray="1 1" />
            <line x1="25" y1="60" x2="50" y2="75" strokeWidth="0.5" strokeDasharray="1 1" />
            <line x1="50" y1="75" x2="80" y2="80" strokeWidth="0.5" strokeDasharray="1 1" />
            <line x1="80" y1="80" x2="95" y2="65" strokeWidth="0.5" strokeDasharray="1 1" />
            <line x1="95" y1="65" x2="98" y2="40" strokeWidth="0.5" strokeDasharray="1 1" />
            <line x1="35" y1="10" x2="55" y2="20" strokeWidth="0.5" />
            <line x1="55" y1="20" x2="20" y2="35" strokeWidth="0.5" />
            <line x1="20" y1="35" x2="50" y2="75" strokeWidth="0.5" />
            <line x1="25" y1="60" x2="80" y2="80" strokeWidth="0.5" />
            <line x1="50" y1="75" x2="95" y2="65" strokeWidth="0.5" />
            <line x1="80" y1="80" x2="98" y2="40" strokeWidth="0.5" />
            <circle cx="75" cy="25" r="15" strokeWidth="0.5" strokeDasharray="2 2" />
            <circle cx="75" cy="25" r="28" strokeWidth="0.5" strokeDasharray="2 2" />
            <circle cx="75" cy="25" r="42" strokeWidth="0.5" strokeDasharray="2 2" />
          </g>
        </svg>
      )
    },
    {
      id: "automation",
      pill: "Recovery",
      title: "AUTOMATION",
      price: isAnnual ? "20%" : "25%",
      originalPrice: null,
      period: "Per Recovered Chargeback",
      buttonText: "Start For Free",
      footnote: "No payment until you recover a chargeback",
      description: "End-to-end chargeback management, from data collection to AI-built evidence and submission.",
      features: [
        "Fully-Automated Recovery",
        "4x ROI Guarantee",
        "Personalized AI Evidence",
        "100+ Supported Integrations",
        "Compelling Evidence 3.0",
        "Inquiry Automation"
      ],
      includesInsights: true,
      // Custom background SVG: Orbit rings (Pulse) and radar sweeper line (Rotates in white)
      svgBackdrop: (
        <svg className="absolute -top-4 -right-4 w-44 h-44 opacity-80 pointer-events-none" fill="none" stroke="#ffffff" strokeWidth="0.75" viewBox="0 0 100 100">
          {/* Pulsing Concentric rings */}
          <g className="animate-radar-pulse" style={{ transformOrigin: "70px 30px" }}>
            <circle cx="70" cy="30" r="16" />
            <circle cx="70" cy="30" r="24" strokeDasharray="3 3" />
            <circle cx="70" cy="30" r="32" />
            <circle cx="70" cy="30" r="40" strokeDasharray="4 2" />
            <circle cx="70" cy="30" r="48" />
            <circle cx="70" cy="30" r="56" strokeDasharray="1 3" />
            <circle cx="70" cy="30" r="64" />
          </g>
          {/* Radar rotating sweep line */}
          <line x1="70" y1="30" x2="70" y2="-10" stroke="rgba(255,255,255,0.8)" strokeWidth="1.25" className="animate-radar-sweep" style={{ transformOrigin: "70px 30px" }} />
          {/* Static center node */}
          <circle cx="70" cy="30" r="8" strokeWidth="1.25" stroke="rgba(255,255,255,0.5)" />
          <polygon points="70,26 74,33 66,33" fill="rgba(255,255,255,0.4)" stroke="rgba(255,255,255,0.5)" strokeWidth="0.5" />
          <circle cx="70" cy="30" r="3" fill="rgba(255,255,255,0.8)" />
          {/* Static grid background lines */}
          <line x1="70" y1="0" x2="70" y2="70" strokeWidth="0.75" strokeDasharray="2 2" stroke="rgba(255,255,255,0.4)" />
          <line x1="40" y1="30" x2="100" y2="30" strokeWidth="0.75" strokeDasharray="2 2" stroke="rgba(255,255,255,0.4)" />
          <path d="M20,90 Q 45,70 65,85 T 100,75" strokeWidth="0.75" strokeDasharray="2 2" stroke="rgba(255,255,255,0.4)" />
        </svg>
      )
    }
  ];

  return (
    <section className="relative w-full py-24 overflow-hidden bg-white border-t border-slate-100">
      {/* Light Blue glow background from Image 1 */}
      <div className="absolute inset-0 pointer-events-none opacity-45" style={{
        backgroundImage: "radial-gradient(circle at 50% 40%, #e0f2fe 0%, #f0f9ff 50%, #ffffff 100%)",
      }} />

      {/* Dotted Grid Background from Image 1 */}
      <div className="absolute inset-0 pointer-events-none opacity-15" style={{
        backgroundImage: `
          linear-gradient(to right, #0284c7 1px, transparent 1px),
          linear-gradient(to bottom, #0284c7 1px, transparent 1px)
        `,
        backgroundSize: "48px 48px",
      }} />

      {/* Decorative side accent lines */}
      <div className="absolute left-0 top-1/4 w-32 h-[1px] bg-gradient-to-r from-blue-300/30 to-transparent pointer-events-none" />
      <div className="absolute right-0 top-2/3 w-32 h-[1px] bg-gradient-to-l from-blue-300/30 to-transparent pointer-events-none" />

      <div className="relative w-full max-w-7xl mx-auto px-4 z-10 text-center">

        {/* Subtitle */}
        <span className="text-[10px] font-black tracking-widest text-sky-600 bg-sky-50 px-3 py-1 rounded-full border border-sky-100 uppercase shadow-sm">
          Plan Details
        </span>

        {/* Section Heading */}
        <h2 className="text-3xl md:text-5xl font-black text-slate-800 tracking-tight mt-5">
          Simple, transparent pricing
        </h2>

        {/* Section Description */}
        <p className="text-slate-500 font-semibold max-w-md mx-auto text-xs md:text-sm mt-3 leading-relaxed">
          Drive smarter collaboration. No hidden fees, cancel anytime. Get started for free today.
        </p>

        {/* Monthly/Annual Toggle from Image 1 */}
        <div className="flex items-center justify-center mt-10">
          <div className="flex bg-white/80 backdrop-blur-md p-1.5 rounded-full border border-slate-200 shadow-sm relative z-25">
            <button
              onClick={() => setIsAnnual(true)}
              className={`px-6 py-2 text-xs font-black rounded-full cursor-pointer flex items-center gap-1.5 transition-all ${isAnnual
                  ? "bg-slate-900 text-white shadow-md font-bold"
                  : "text-slate-600 hover:text-slate-800"
                }`}
            >
              <span>Annual</span>
              <span className={`px-1.5 py-0.5 text-[9px] font-extrabold rounded-full ${isAnnual
                  ? "bg-red-500 text-white"
                  : "bg-red-50 text-red-500"
                }`}>
                -20%
              </span>
            </button>

            <button
              onClick={() => setIsAnnual(false)}
              className={`px-6 py-2 text-xs font-black rounded-full cursor-pointer transition-all ${!isAnnual
                  ? "bg-slate-900 text-white shadow-md font-bold"
                  : "text-slate-600 hover:text-slate-800"
                }`}
            >
              Monthly
            </button>
          </div>
        </div>

        {/* Grid Container containing 3 dark plans from Image 2 */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-8 mt-16 max-w-6xl mx-auto">
          {plans.map((p) => (
            <div
              key={p.id}
              className={`flex flex-col bg-black rounded-[2rem] border transition-all duration-300 hover:-translate-y-1.5 shadow-xl relative overflow-hidden group ${p.id === "prevent"
                  ? "border-neutral-700 hover:border-neutral-500 hover:shadow-2xl hover:shadow-neutral-800/10"
                  : "border-neutral-800 hover:border-neutral-700 hover:shadow-2xl hover:shadow-neutral-900/10"
                }`}
            >

              {/* SVG Line-art background in top right of card (similar to Image 2) */}
              {p.svgBackdrop}

              {/* CARD TOP HALF (Padding p-8) */}
              <div className="p-8 text-left flex flex-col justify-between min-h-[300px] relative z-10">
                <div>
                  {/* Category Pill with New badge if applicable */}
                  <div className="flex items-center gap-2">
                    <span className="text-[9px] font-extrabold tracking-widest text-neutral-400 bg-neutral-900 border border-neutral-800 px-3 py-1 rounded-full uppercase shadow-inner">
                      {p.pill}
                    </span>
                    {p.isNew && (
                      <span className="text-[8px] font-black text-white bg-blue-600 px-2 py-0.5 rounded uppercase tracking-wider animate-pulse">
                        NEW
                      </span>
                    )}
                  </div>

                  {/* Title (Big White) */}
                  <h3 className="text-2xl font-black text-white tracking-tight mt-5">
                    {p.title}
                  </h3>
                </div>

                {/* Price Display */}
                <div className="mt-6">
                  <div className="flex items-baseline">
                    {p.originalPrice && (
                      <span className="line-through text-neutral-500 text-lg mr-2 font-bold font-mono">
                        {p.originalPrice}
                      </span>
                    )}
                    <span className="text-5xl font-black text-white tracking-tight font-mono">
                      {p.price}
                    </span>
                  </div>
                  <span className="text-neutral-400 text-[10.5px] font-bold block mt-1">
                    {p.period}
                  </span>
                </div>

                {/* Action button with Up-Right Arrow (similar to Image 2) */}
                <div className="mt-6 w-full">
                  <button className="w-full bg-blue-600 hover:bg-blue-700 text-white font-extrabold text-[11px] uppercase tracking-wider py-3.5 px-4 rounded-xl flex items-center justify-center gap-1.5 transition-all cursor-pointer shadow-md shadow-blue-900/10 group-hover:scale-[1.02]">
                    <span>{p.buttonText}</span>
                    <svg className="w-3.5 h-3.5 font-bold transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="3">
                      <path strokeLinecap="round" strokeLinejoin="round" d="M4.5 19.5l15-15m0 0H8.25m11.25 0v11.25" />
                    </svg>
                  </button>
                  <span className="text-[10px] text-blue-400/90 font-bold text-center block mt-3.5">
                    {p.footnote}
                  </span>
                </div>
              </div>

              {/* CARD BOTTOM HALF (Slightly darker background, padding p-8) */}
              <div className="bg-[#0f0f10] p-8 rounded-b-[2rem] border-t border-neutral-900 flex-1 flex flex-col justify-between text-left relative z-10">
                <div>
                  <p className="text-neutral-400 text-[11.5px] font-semibold leading-relaxed mb-6">
                    {p.description}
                  </p>

                  {/* Features List with Square Plus prefix (similar to Image 2) */}
                  <ul className="space-y-3.5">
                    {p.features.map((f, idx) => (
                      <li key={idx} className="flex items-start gap-3">
                        <svg className="w-4 h-4 text-neutral-500 mt-0.5 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.25">
                          <rect x="3" y="3" width="18" height="18" rx="3.5" />
                          <path d="M12 8v8M8 12h8" />
                        </svg>
                        <span className="text-xs font-semibold text-neutral-300 leading-normal">
                          {f}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>

                {/* Bottom check badge if insights are included (from Image 2) */}
                {p.includesInsights && (
                  <div className="bg-[#142217] border border-emerald-950/20 text-emerald-400 text-[9px] font-black tracking-wider px-3 py-1 rounded-full uppercase flex items-center gap-1.5 self-start mt-8 shadow-sm">
                    <svg className="w-3 h-3 text-emerald-400" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="3">
                      <path strokeLinecap="round" strokeLinejoin="round" d="M5 13l4 4L19 7" />
                    </svg>
                    <span>FREE INSIGHTS INCLUDED</span>
                  </div>
                )}
              </div>

            </div>
          ))}
        </div>

      </div>

      {/* Hardware-accelerated pricing page micro-animations */}
      <style dangerouslySetInnerHTML={{
        __html: `
        @keyframes spin-slow {
          from { transform: rotate(0deg); }
          to { transform: rotate(360deg); }
        }
        @keyframes float-slow {
          0%, 100% { transform: translate(0px, 0px) rotate(0deg); }
          50% { transform: translate(-12px, 8px) rotate(12deg); }
        }
        @keyframes radar-pulse {
          0%, 100% { transform: scale(1); opacity: 0.45; }
          50% { transform: scale(1.03); opacity: 0.85; }
        }
        
        .animate-spin-slow {
          animation: spin-slow 40s linear infinite;
        }
        .animate-float-slow {
          animation: float-slow 10s ease-in-out infinite;
        }
        .animate-radar-sweep {
          animation: spin-slow 8s linear infinite;
        }
        .animate-radar-pulse {
          animation: radar-pulse 4s ease-in-out infinite;
        }
      `}} />

    </section>
  );
}
