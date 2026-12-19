"use client";

import React from "react";
import { ArrowDown } from "lucide-react";

export function ScrollIndicator144() {
  return (
    <a
      href="#pipeline"
      aria-label="Scroll down to pipeline"
      className="relative w-[144px] h-[144px] rounded-full flex items-center justify-center mx-auto group cursor-pointer"
    >
      <svg
        viewBox="0 0 144 144"
        width="144"
        height="144"
        className="animate-brutal-spin w-full h-full"
      >
        <defs>
          <path
            id="brutalScrollCircle"
            d="M 72, 72 m -54, 0 a 54,54 0 1,1 108,0 a 54,54 0 1,1 -108,0"
          />
        </defs>
        <text
          fill="#000000"
          fontSize="9"
          fontWeight="700"
          className="font-brutal-mono uppercase"
          letterSpacing="2.2"
        >
          <textPath href="#brutalScrollCircle" startOffset="0%">
            SCROLL DOWN • SCROLL DOWN • SCROLL DOWN •
          </textPath>
        </text>
      </svg>
      <div className="absolute inset-0 flex items-center justify-center pointer-events-none">
        <ArrowDown className="w-6 h-6 text-black stroke-[2.5] group-hover:translate-y-1 transition-transform" />
      </div>
    </a>
  );
}
