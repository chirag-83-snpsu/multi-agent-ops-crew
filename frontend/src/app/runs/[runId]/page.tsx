"use client";

import React, { useCallback, useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import Link from "next/link";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { useRunStream } from "@/lib/use-run-stream";
import { RunTraceFlow } from "@/components/runs/RunTraceFlow";
import type { RunDetailResponse } from "@/lib/types";

export default function RunDetailPage() {
  const params = useParams<{ runId: string }>();
  const router = useRouter();
  const runId = params.runId;
  const { user, canActAs, refreshSessionStats } = useAuth();

  const [run, setRun] = useState<RunDetailResponse | null>(null);
  const [selectedRole, setSelectedRole] = useState<string>("planner");
  const [overrideSummary, setOverrideSummary] = useState("");
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadRun = useCallback(async () => {
    if (!user || !runId) return;
    try {
      const data = await api.getRun(runId);
      setRun(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load run");
    }
  }, [user, runId]);

  useEffect(() => {
    loadRun();
  }, [loadRun]);

  const isLive = Boolean(
    run && ["PENDING", "RUNNING", "RETRYING", "WAITING_APPROVAL"].includes(run.status)
  );
  const { connected } = useRunStream(runId, Boolean(user && isLive), loadRun);

  useEffect(() => {
    if (!isLive) return;
    const t = setInterval(loadRun, 2000);
    return () => clearInterval(t);
  }, [isLive, loadRun]);

  const handleResume = async () => {
    if (!run) return;
    setActionMessage(null);
    try {
      const overrides = overrideSummary.trim() ? { summary: overrideSummary.trim() } : {};
      await api.resumeRun(run.id, overrides, "Operator resumed from Trace Inspector");
      setActionMessage("Checkpoint resumed. Worker processing...");
      await loadRun();
    } catch (err) {
      setActionMessage(`Resume error: ${err instanceof Error ? err.message : "Failed"}`);
    }
  };

  const handleCancel = async () => {
    if (!run) return;
    setActionMessage(null);
    try {
      await api.cancelRun(run.id, "Cancelled from Run Trace Inspector");
      setActionMessage("Run cancelled.");
      await Promise.all([loadRun(), refreshSessionStats()]);
    } catch (err) {
      setActionMessage(`Cancel error: ${err instanceof Error ? err.message : "Failed"}`);
    }
  };

  const handleReplay = async () => {
    if (!run) return;
    setActionMessage(null);
    try {
      const replayed = await api.replayRun(run.id);
      router.push(`/runs/${replayed.id}`);
    } catch (err) {
      setActionMessage(`Replay error: ${err instanceof Error ? err.message : "Failed"}`);
    }
  };

  const handleInlineApproval = async (decision: "approved" | "rejected") => {
    if (!run?.pending_approval) return;
    setActionMessage(null);
    try {
      await api.decideApproval(
        run.pending_approval.id,
        decision,
        decision === "approved"
          ? "Approved from Run Trace Inspector"
          : "Rejected from Run Trace Inspector"
      );
      setActionMessage(
        decision === "approved"
          ? "Approved & resumed! Executing Notifier..."
          : "Rejected & cancelled."
      );
      await Promise.all([loadRun(), refreshSessionStats()]);
    } catch (err) {
      setActionMessage(`Approval error: ${err instanceof Error ? err.message : "Failed"}`);
    }
  };

  if (!user) {
    return (
      <main className="min-h-screen bg-[#FF4D00] text-black pt-28 px-6">
        <div className="max-w-3xl mx-auto bg-black text-white p-8 border-2 border-black font-brutal-mono text-xs">
          Please <Link href="/login" className="text-[#FF4D00] underline">sign in</Link> to inspect run traces.
        </div>
      </main>
    );
  }

  if (error || !run) {
    return (
      <main className="min-h-screen bg-[#FF4D00] text-black pt-28 px-6">
        <div className="max-w-3xl mx-auto bg-white p-8 border-2 border-black font-brutal-mono text-xs">
          {error || "LOADING TRACE GRAPH..."}
        </div>
      </main>
    );
  }

  const selectedStep = run.steps.find((s) => s.agent_role === selectedRole) || run.steps[run.steps.length - 1];

  return (
    <main className="min-h-screen bg-[#FF4D00] text-black pt-24 pb-16 px-4 md:px-8 space-y-6">
      {/* Header Bar */}
      <div className="bg-black text-white border-2 border-black p-6 flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div>
          <div className="font-brutal-mono text-xs text-[#FF4D00] uppercase">
            RUN_ID // {run.id} · SSE: {connected ? "LIVE" : "IDLE"} · MODE: {run.dry_run ? "DRY-RUN" : "LIVE"}
          </div>
          <h1 className="font-brutal-display text-3xl md:text-4xl mt-1">
            {String(run.input_payload?.incident_id || run.workflow_id)} — {run.status}
          </h1>
        </div>

        <div className="flex flex-wrap items-center gap-3 font-brutal-mono text-xs">
          {run.status === "WAITING_APPROVAL" && run.pending_approval && canActAs("operator") && (
            <>
              <button
                type="button"
                onClick={() => handleInlineApproval("approved")}
                className="px-5 py-2.5 rounded-full bg-[#FF4D00] text-black font-bold uppercase hover:scale-105 transition-transform"
              >
                APPROVE &amp; RESUME
              </button>
              <button
                type="button"
                onClick={() => handleInlineApproval("rejected")}
                className="px-5 py-2.5 rounded-full bg-white text-black font-bold uppercase hover:scale-105 transition-transform"
              >
                REJECT &amp; STOP
              </button>
            </>
          )}
          {canActAs("operator") && ["COMPLETED", "FAILED", "CANCELLED"].includes(run.status) && (
            <button
              type="button"
              onClick={handleReplay}
              className="px-5 py-2.5 rounded-full bg-[#FF4D00] text-black font-bold uppercase hover:scale-105 transition-transform"
            >
              REPLAY AS NEW RUN -&gt;
            </button>
          )}
          {canActAs("operator") && ["PENDING", "RUNNING", "WAITING_APPROVAL"].includes(run.status) && (
            <button
              type="button"
              onClick={handleCancel}
              className="px-5 py-2.5 rounded-full bg-white text-black font-bold uppercase hover:bg-[#FF4D00] transition-colors"
            >
              CANCEL RUN
            </button>
          )}
          <Link
            href="/"
            className="px-5 py-2.5 rounded-full border-2 border-white text-white uppercase hover:bg-white hover:text-black transition-colors"
          >
            &lt;- CONSOLE
          </Link>
        </div>
      </div>

      {run.final_output && (
        <div className="bg-white border-2 border-black p-6 font-brutal-mono text-xs space-y-2">
          <div className="font-bold uppercase text-black">FINAL RUN SUMMARY</div>
          <pre className="p-3 bg-black text-white overflow-auto whitespace-pre-wrap">
            {JSON.stringify(run.final_output, null, 2)}
          </pre>
        </div>
      )}

      {actionMessage && (
        <div className="bg-white border-2 border-black p-3 font-brutal-mono text-xs font-bold">
          &gt; {actionMessage}
        </div>
      )}

      {/* Split Pane: React Flow Graph (Left) + Step Inspector (Right) */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <div className="lg:col-span-5">
          <RunTraceFlow run={run} selectedRole={selectedRole} onSelectRole={setSelectedRole} />
        </div>

        <div className="lg:col-span-7 bg-black text-white border-2 border-black flex flex-col">
          <div className="p-4 border-b border-white/20 flex flex-wrap items-center justify-between gap-2 font-brutal-mono text-xs">
            <div className="flex flex-wrap gap-2">
              {["planner", "executor", "verifier", "notifier"].map((role) => (
                <button
                  key={role}
                  type="button"
                  onClick={() => setSelectedRole(role)}
                  className={`px-3.5 py-1 rounded-full uppercase border ${
                    selectedRole === role
                      ? "bg-[#FF4D00] text-black border-[#FF4D00] font-bold"
                      : "bg-black text-white border-white/30"
                  }`}
                >
                  {role}
                </button>
              ))}
            </div>
            <span className="text-[#FF4D00]">
              PROMPT: {run.prompt_version_tag} · COST: ${Number(run.cost_usd).toFixed(4)}
            </span>
          </div>

          <div className="p-6 space-y-4 overflow-auto max-h-[540px] font-brutal-mono text-xs">
            {run.status === "FAILED" && canActAs("operator") && (
              <div className="p-4 border-2 border-[#FF4D00] bg-black space-y-3">
                <div className="text-[#FF4D00] font-bold uppercase">
                  FAILED CHECKPOINT RECOVERY // ERROR: {run.error_message}
                </div>
                <input
                  type="text"
                  placeholder="Optional summary parameter override before resuming..."
                  value={overrideSummary}
                  onChange={(e) => setOverrideSummary(e.target.value)}
                  className="w-full border border-white bg-black text-white px-3 py-2"
                />
                <button
                  type="button"
                  onClick={handleResume}
                  className="px-5 py-2 rounded-full bg-[#FF4D00] text-black font-bold uppercase hover:scale-105 transition-transform"
                >
                  RESUME FROM CHECKPOINT -&gt;
                </button>
              </div>
            )}

            {selectedStep ? (
              <>
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 border border-white/20 p-3">
                  <div>
                    <div className="text-[10px] text-[#FF4D00]">MODEL</div>
                    <div>{selectedStep.model_used || "—"}</div>
                  </div>
                  <div>
                    <div className="text-[10px] text-[#FF4D00]">LATENCY</div>
                    <div>{selectedStep.latency_ms} ms</div>
                  </div>
                  <div>
                    <div className="text-[10px] text-[#FF4D00]">TOKENS IN/OUT</div>
                    <div>
                      {selectedStep.tokens_in} / {selectedStep.tokens_out}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-[#FF4D00]">STEP COST</div>
                    <div>${Number(selectedStep.cost_usd).toFixed(5)}</div>
                  </div>
                </div>

                {selectedStep.error_detail && (
                  <div className="p-3 border-2 border-[#FF4D00] text-[#FF4D00]">
                    ERROR DETAIL: {selectedStep.error_detail}
                  </div>
                )}

                <div>
                  <div className="text-[#FF4D00] font-bold uppercase mb-1">INPUT SNAPSHOT</div>
                  <pre className="p-3 border border-white/20 overflow-auto whitespace-pre-wrap break-words">
                    {JSON.stringify(selectedStep.input_snapshot, null, 2)}
                  </pre>
                </div>

                <div>
                  <div className="text-[#FF4D00] font-bold uppercase mb-1">OUTPUT SNAPSHOT</div>
                  <pre className="p-3 border border-white/20 overflow-auto whitespace-pre-wrap break-words">
                    {JSON.stringify(selectedStep.output_snapshot, null, 2)}
                  </pre>
                </div>

                <div>
                  <div className="text-[#FF4D00] font-bold uppercase mb-1">
                    TOOL CALLS ({selectedStep.tool_calls.length})
                  </div>
                  <pre className="p-3 border border-white/20 overflow-auto whitespace-pre-wrap break-words">
                    {JSON.stringify(selectedStep.tool_calls, null, 2)}
                  </pre>
                </div>
              </>
            ) : (
              <div className="text-white/70">
                No trace recorded for {selectedRole.toUpperCase()} yet.
              </div>
            )}
          </div>
        </div>
      </div>
    </main>
  );
}
