"use client";

import React from "react";

export function SkewedMarquee() {
  const row1 = "PLANNER • EXECUTOR • VERIFIER • HITL GATE • NOTIFIER • ";
  const row2 = "LANGGRAPH • FASTAPI • REDIS ARQ • POSTGRESQL • LANGFUSE • ";

  return (
    <section
      id="pipeline"
      className="bg-[#FF4D00] py-12 overflow-hidden"
    >
      <div className="-skew-y-2 bg-black border-y-2 border-black py-8 space-y-4">
        <div className="marquee-wrapper overflow-hidden whitespace-nowrap">
          <div className="marquee-track inline-flex animate-marquee-left">
            <span className="font-brutal-display text-[10vw] leading-[0.88] text-[#FF4D00] pr-6">
              {row1}
            </span>
            <span className="font-brutal-display text-[10vw] leading-[0.88] text-[#FF4D00] pr-6">
              {row1}
            </span>
          </div>
        </div>

        <div className="marquee-wrapper overflow-hidden whitespace-nowrap border-t border-white/20 pt-4">
          <div className="marquee-track inline-flex animate-marquee-right">
            <span className="font-brutal-display text-[10vw] leading-[0.88] text-white/80 pr-6">
              {row2}
            </span>
            <span className="font-brutal-display text-[10vw] leading-[0.88] text-white/80 pr-6">
              {row2}
            </span>
          </div>
        </div>
      </div>
    </section>
  );
}
