"use client";

import { useLayoutEffect, useRef } from "react";
import gsap from "gsap";
import { DeviceMockup } from "@/components/DeviceMockup";

const SLIDES = [
  { variant: "browser", src: "/macbook_analytics.png", alt: "SaaS analytics MacBook dashboard mockup", bg: "#c7ddff" },

  { variant: "phone", src: "/iphone_finance.png", alt: "Personal finance iPhone mockup", bg: "#ffd3d3" },
  { variant: "browser", src: "/trading_dashboard_4k.png", alt: "Business reports MacBook mockup", bg: "#e1d3ff" },

];

/**
 * Circular, infinitely looping device carousel.
 *
 * The path mirrors the brief:
 *   center  ->  curves up & off the top-right edge (fades out)
 *           ->  instantly re-staged off-screen at the bottom (hidden)
 *           ->  rises from the bottom back into center.
 *
 * Everything past the viewport edge is clipped by the parent's overflow-hidden,
 * so the right-hand staging area is never visible.
 */
export function OrbitCarousel({ sectionRef }) {
  const stageRef = useRef(null);
  const cardRefs = useRef([]);

  useLayoutEffect(() => {
    const cards = cardRefs.current.filter(Boolean);
    if (cards.length === 0) return;

    const ctx = gsap.context(() => {
      const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

      const center = { x: 0, y: 0, scale: 1, opacity: 1, rotateY: 0, rotateX: 0, zIndex: 30 };
      const exit = { x: "78vw", y: "-46vh", scale: 0.62, opacity: 0, rotateY: -28, rotateX: 6, zIndex: 20 };
      const stageBottom = { x: 0, y: "62vh", scale: 0.62, opacity: 0, rotateY: 0, rotateX: -6, zIndex: 20 };

      // Initial layout: first card centered, the rest staged at the bottom.
      cards.forEach((card, i) => {
        gsap.set(card, i === 0 ? center : stageBottom);
      });

      // Find the main element wrapping the sections
      const mainEl = stageRef.current?.closest("main");

      if (mainEl) {
        gsap.set(mainEl, { backgroundColor: SLIDES[0].bg });
      }

      if (reduce) return;

      const MOVE = 1.7; // exit + enter duration
      const HOLD = 1.9; // dwell time in the center
      const cycleTime = MOVE + HOLD;

      let currentIndex = 0;
      let delayCall;

      const transitionToNext = () => {
        const activeIndex = currentIndex;
        const nextIndex = (currentIndex + 1) % cards.length;

        const active = cards[activeIndex];
        const next = cards[nextIndex];
        const nextBg = SLIDES[nextIndex].bg;

        // 1. Animate outgoing card up and off the top-right edge
        gsap.to(active, {
          ...exit,
          duration: MOVE,
          ease: "power2.inOut",
          onComplete: () => {
            // Once fully exited, instantly move back to bottom stage
            gsap.set(active, stageBottom);
          }
        });

        // 2. Animate incoming card from stageBottom to center
        gsap.fromTo(
          next,
          { ...stageBottom },
          {
            ...center,
            duration: MOVE,
            ease: "power2.inOut"
          }
        );

        // 3. Animate main background color to match active slide
        if (mainEl) {
          gsap.to(mainEl, {
            backgroundColor: nextBg,
            duration: MOVE,
            ease: "power2.inOut"
          });
        }

        currentIndex = nextIndex;
      };

      const scheduleNext = () => {
        delayCall = gsap.delayedCall(cycleTime, () => {
          transitionToNext();
          scheduleNext();
        });
      };

      scheduleNext();

      return () => {
        if (delayCall) delayCall.kill();
      };
    }, stageRef);

    return () => ctx.revert();
  }, [sectionRef]);

  return (
    <div
      ref={stageRef}
      className="relative h-[440px] w-full sm:h-[520px] lg:h-[600px]"
      style={{ perspective: "1400px" }}
      aria-label="Product showcase, animated"
    >
      <div className="absolute inset-0 flex items-center justify-center" style={{ transformStyle: "preserve-3d" }}>
        {SLIDES.map((slide, i) => (
          <div
            key={i}
            ref={(el) => {
              if (el) cardRefs.current[i] = el;
            }}
            className="absolute"
            style={{ transformStyle: "preserve-3d" }}
          >
            <DeviceMockup {...slide} />
          </div>
        ))}
      </div>
    </div>
  );
}
