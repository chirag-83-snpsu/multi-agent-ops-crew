"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import type { ApprovalResponse } from "@/lib/types";

function formatSla(expiresAt: string, nowMs: number): string {
  const normalized =
    expiresAt.endsWith("Z") || /[+-]\d{2}:\d{2}$/.test(expiresAt) ? expiresAt : `${expiresAt}Z`;
  const diffSec = Math.max(0, Math.floor((new Date(normalized).getTime() - nowMs) / 1000));
  const m = String(Math.floor(diffSec / 60)).padStart(2, "0");
  const s = String(diffSec % 60).padStart(2, "0");
  return `${m}:${s}`;
}

export default function ApprovalsInboxPage() {
  const { user, canActAs, refreshSessionStats } = useAuth();
  const [approvals, setApprovals] = useState<ApprovalResponse[]>([]);
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [nowMs, setNowMs] = useState(() => Date.now());

  useEffect(() => {
    const t = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);

  const loadApprovals = useCallback(async () => {
    if (!user || !canActAs("operator")) return;
    try {
      setApprovals(await api.listApprovals("pending"));
    } catch {
      // ignore
    }
  }, [user, canActAs]);

  useEffect(() => {
    loadApprovals();
  }, [loadApprovals]);

  const handleDecide = async (approvalId: string, decision: "approved" | "rejected") => {
    setStatusMsg(null);
    try {
      await api.decideApproval(
        approvalId,
        decision,
        reasons[approvalId] || (decision === "approved" ? "Approved by Operator" : "Rejected by Operator")
      );
      setApprovals((prev) => prev.filter((a) => a.id !== approvalId));
      await refreshSessionStats();
      setStatusMsg(
        decision === "approved"
          ? `Approval ${approvalId.slice(0, 8)} approved & resumed.`
          : `Approval ${approvalId.slice(0, 8)} rejected & run cancelled.`
      );
    } catch (err) {
      setStatusMsg(`Decision failed: ${err instanceof Error ? err.message : "Unknown error"}`);
    }
  };

  if (!user || !canActAs("operator")) {
    return (
      <main className="min-h-screen bg-[#FF4D00] text-black pt-28 px-6">
        <div className="max-w-3xl mx-auto bg-black text-white p-8 border-2 border-black font-brutal-mono text-xs">
          OPERATOR OR ADMIN ROLE REQUIRED TO ACCESS THE HITL APPROVALS INBOX.
        </div>
      </main>
    );
  }

  return (
    <main className="min-h-screen bg-[#FF4D00] text-black pt-28 pb-16 px-6 md:px-10">
      <div className="max-w-5xl mx-auto space-y-6">
        <div className="bg-black text-white p-6 border-2 border-black flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="font-brutal-mono text-xs text-[#FF4D00] uppercase">
              [ OPS-16 // HUMAN-IN-THE-LOOP GATE ]
            </div>
            <h1 className="font-brutal-display text-4xl md:text-5xl mt-1">
              APPROVALS INBOX ({approvals.length})
            </h1>
          </div>
          <Link
            href="/"
            className="px-5 py-2.5 rounded-full border-2 border-white text-white font-brutal-mono text-xs uppercase hover:bg-white hover:text-black transition-colors"
          >
            &lt;- CONSOLE
          </Link>
        </div>

        {statusMsg && (
          <div className="bg-white border-2 border-black p-4 font-brutal-mono text-xs font-bold">
            &gt; {statusMsg}
          </div>
        )}

        {approvals.length === 0 ? (
          <div className="bg-white border-2 border-black p-10 text-center font-brutal-mono text-sm uppercase">
            NO PENDING WAITING_APPROVAL GATES IN QUEUE.
          </div>
        ) : (
          <div className="space-y-4">
            {approvals.map((item) => (
              <div key={item.id} className="bg-black text-white border-2 border-black p-6 space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-3 font-brutal-mono text-xs border-b border-white/20 pb-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="px-3 py-1 rounded-full bg-[#FF4D00] text-black font-bold uppercase">
                      {item.risk_level} RISK
                    </span>
                    <span className="text-[#FF4D00] font-bold">
                      SLA REMAINING: {formatSla(item.expires_at, nowMs)}
                    </span>
                    <span>TARGET: {item.target_system}</span>
                  </div>
                  <Link href={`/runs/${item.run_id}`} className="underline text-[#FF4D00]">
                    RUN {item.run_id.slice(0, 8)} -&gt;
                  </Link>
                </div>

                <div className="font-brutal-mono text-sm font-bold">{item.action_summary}</div>

                <div className="font-brutal-mono text-[11px] text-white/70 break-all">
                  SHA-256 TOCTOU HASH: {item.payload_hash}
                </div>

                <pre className="p-4 border border-white/20 bg-black text-white/90 font-brutal-mono text-xs overflow-auto max-h-60">
                  {JSON.stringify(item.proposed_payload, null, 2)}
                </pre>

                <div className="flex flex-col sm:flex-row gap-3 items-stretch sm:items-center justify-between pt-2">
                  <input
                    type="text"
                    placeholder="Decision rationale (recorded to audit_events)..."
                    value={reasons[item.id] || ""}
                    onChange={(e) => setReasons((prev) => ({ ...prev, [item.id]: e.target.value }))}
                    className="flex-1 border-2 border-white bg-black text-white px-3 py-2 font-brutal-mono text-xs"
                  />
                  <div className="flex flex-wrap gap-3">
                    <button
                      type="button"
                      onClick={() => handleDecide(item.id, "approved")}
                      className="px-5 py-2.5 rounded-full bg-[#FF4D00] text-black font-brutal-mono text-xs uppercase font-bold hover:scale-105 transition-transform"
                    >
                      APPROVE &amp; RESUME
                    </button>
                    <button
                      type="button"
                      onClick={() => handleDecide(item.id, "rejected")}
                      className="px-5 py-2.5 rounded-full bg-white text-black font-brutal-mono text-xs uppercase font-bold hover:scale-105 transition-transform"
                    >
                      REJECT &amp; STOP
                    </button>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </main>
  );
}
