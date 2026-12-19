"use client";

import React from "react";
import { ScrollIndicator144 } from "./ScrollIndicator144";

export function HeroSection() {
  return (
    <section
      id="crew"
      className="min-h-screen bg-[#FF4D00] text-black flex flex-col justify-between pt-24 pb-8 px-6 md:px-10 border-b-2 border-black"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 font-brutal-mono text-xs uppercase border-b-2 border-black pb-3">
        <span>[ DETERMINISTIC MULTI-AGENT ORCHESTRATION // V1.1 ]</span>
        <span className="font-bold">ZERO RUNAWAY LOOPS // HITL LOCKED</span>
      </div>

      <div className="my-auto py-8 text-center select-none">
        <p className="font-brutal-display text-[8vw] md:text-[6vw] leading-[0.86] tracking-[-0.04em]">
          MULTI AGENT
        </p>
        <h1 className="font-brutal-display text-[17vw] md:text-[16vw] leading-[0.85] tracking-[-0.04em]">
          OPS CREW
        </h1>
      </div>

      <div className="border-t-2 border-black pt-6 grid grid-cols-1 md:grid-cols-3 items-center gap-6 font-brutal-mono text-xs uppercase">
        <div className="text-left space-y-1">
          <div className="font-bold">BASED IN BENGALURU, IN</div>
          <div>LANGGRAPH • FASTAPI • POSTGRES</div>
        </div>

        <div className="flex justify-center">
          <ScrollIndicator144 />
        </div>

        <div className="text-left md:text-right space-y-1">
          <div className="font-bold">BOUNDED STATE ORCHESTRATOR</div>
          <div>HITL APPROVAL GATES • ZERO SILENT FAILURES</div>
        </div>
      </div>
    </section>
  );
}
