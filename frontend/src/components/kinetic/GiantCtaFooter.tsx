"use client";

import React from "react";
import Link from "next/link";

export function GiantCtaFooter() {
  return (
    <footer className="bg-[#FF4D00] text-black">
      <div className="px-6 md:px-10 py-20 text-center flex flex-col items-center justify-center gap-8">
        <h2 className="font-brutal-display text-[14vw] leading-[0.85] tracking-[-0.04em] select-none">
          RUN THE CREW
        </h2>
        <Link
          href="/runs/new"
          className="px-8 py-4 rounded-full bg-black text-white font-brutal-mono text-sm uppercase font-bold hover:scale-110 transition-transform"
        >
          START LIVE SIMULATION -&gt;
        </Link>
      </div>

      <div className="border-t-2 border-black px-6 md:px-10 py-6 flex flex-col sm:flex-row items-center justify-between gap-4 font-brutal-mono text-[12px] uppercase">
        <div>MULTI AGENT OPS CREW // V1.1 // © 2026</div>
        <div className="flex flex-wrap items-center gap-5 font-bold">
          <Link href="/docs" className="hover:underline">
            DOCS
          </Link>
          <Link href="/docs#architecture" className="hover:underline">
            TRD
          </Link>
          <Link href="/docs#security" className="hover:underline">
            SECURITY
          </Link>
          <Link href="/approvals" className="hover:underline">
            APPROVALS
          </Link>
          <Link href="/#console" className="hover:underline">
            STATUS
          </Link>
        </div>
      </div>
    </footer>
  );
}
