"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { AlertTriangle, Play, ShieldAlert, Terminal } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { useRunStream } from "@/lib/use-run-stream";
import type {
  ApprovalResponse,
  AuditEventResponse,
  RunDetailResponse,
  RunStatus,
  UserRole,
} from "@/lib/types";

interface IncidentPreset {
  incident_id: string;
  service: string;
  severity: "sev1" | "sev2" | "sev3";
  title: string;
  summary: string;
}

const INCIDENT_PRESETS: IncidentPreset[] = [
  {
    incident_id: "INC-402",
    service: "payments-api",
    severity: "sev1",
    title: "503 surge on checkout authorization",
    summary: "Upstream DB connection pool saturation observed after v2.14.8 rollout",
  },
  {
    incident_id: "INC-819",
    service: "auth-gateway",
    severity: "sev2",
    title: "JWT verification p99 spike",
    summary: "Redis session cache miss storm causing downstream timeout alarms",
  },
  {
    incident_id: "INC-905",
    service: "ledger-worker",
    severity: "sev3",
    title: "Dead-letter queue buildup",
    summary: "Partner settlement webhook 502 responses triggering retry queue depth alert",
  },
];

function formatCountdown(expiresAtIso: string | undefined, nowMs: number): string {
  if (!expiresAtIso) return "60:00";
  const normalized =
    expiresAtIso.endsWith("Z") || /[+-]\d{2}:\d{2}$/.test(expiresAtIso)
      ? expiresAtIso
      : `${expiresAtIso}Z`;
  const diffSec = Math.max(0, Math.floor((new Date(normalized).getTime() - nowMs) / 1000));
  const mins = String(Math.floor(diffSec / 60)).padStart(2, "0");
  const secs = String(diffSec % 60).padStart(2, "0");
  return `${mins}:${secs}`;
}

export function BrutalistOpsConsole() {
  const {
    user,
    viewRole,
    canActAs,
    dryRunMode,
    setDryRunMode,
    killSwitchEnabled,
    anomalyAlerts,
    refreshSessionStats,
    switchDemoRole,
  } = useAuth();

  const [selectedPreset, setSelectedPreset] = useState<string>("INC-402");
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [runDetail, setRunDetail] = useState<RunDetailResponse | null>(null);
  const [approvals, setApprovals] = useState<ApprovalResponse[]>([]);
  const [auditEvents, setAuditEvents] = useState<AuditEventResponse[]>([]);
  const [activeTab, setActiveTab] = useState<"trace" | "approvals" | "audit">("trace");
  const [piiRedactionOn, setPiiRedactionOn] = useState(true);
  const [statusNote, setStatusNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [nowMs, setNowMs] = useState(() => Date.now());

  useEffect(() => {
    const t = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);

  const loadConsoleData = useCallback(
    async (targetRunId?: string | null) => {
      if (!user) return;
      try {
        const rid = targetRunId ?? activeRunId;
        if (rid) {
          const detail = await api.getRun(rid);
          setRunDetail(detail);
        } else {
          const list = await api.listRuns({ page: 1, page_size: 1 });
          if (list.items.length > 0) {
            setActiveRunId(list.items[0].id);
            const detail = await api.getRun(list.items[0].id);
            setRunDetail(detail);
          }
        }
        if (canActAs("operator")) {
          setApprovals(await api.listApprovals("pending"));
        } else {
          setApprovals([]);
        }
        if (canActAs("admin")) {
          setAuditEvents(await api.listAuditEvents(30));
        } else {
          setAuditEvents([]);
        }
      } catch {
        // ignore transient refresh failure
      }
    },
    [user, activeRunId, canActAs]
  );

  useEffect(() => {
    loadConsoleData();
  }, [loadConsoleData]);

  const shouldStream = Boolean(
    user &&
      activeRunId &&
      runDetail &&
      ["PENDING", "RUNNING", "RETRYING", "WAITING_APPROVAL"].includes(runDetail.status)
  );

  useRunStream(
    activeRunId,
    shouldStream,
    useCallback(() => {
      loadConsoleData(activeRunId);
      refreshSessionStats();
    }, [loadConsoleData, activeRunId, refreshSessionStats])
  );

  // Poll briefly while active in case local dev runs without Redis Pub/Sub
  useEffect(() => {
    if (!shouldStream) return;
    const id = setInterval(() => {
      loadConsoleData(activeRunId);
      refreshSessionStats();
    }, 1500);
    return () => clearInterval(id);
  }, [shouldStream, activeRunId, loadConsoleData, refreshSessionStats]);

  const handleLaunchRun = useCallback(async () => {
    if (!canActAs("operator")) {
      setStatusNote("RBAC BLOCKED: Operator or Admin role required to launch runs.");
      return;
    }
    const preset = INCIDENT_PRESETS.find((p) => p.incident_id === selectedPreset) || INCIDENT_PRESETS[0];
    setBusy(true);
    setStatusNote(null);
    try {
      const created = await api.createRun({
        workflow_id: "incident_triage",
        dry_run: dryRunMode,
        input_payload: {
          ...preset,
          channel: "#ops-incidents",
          jira_project: "OPS",
        },
      });
      setActiveRunId(created.id);
      await loadConsoleData(created.id);
      await refreshSessionStats();
      setStatusNote(`Run ${created.id.slice(0, 8)} launched (${dryRunMode ? "DRY-RUN" : "LIVE HITL"}).`);
    } catch (err) {
      setStatusNote(`Launch failed: ${err instanceof Error ? err.message : "Unknown error"}`);
    } finally {
      setBusy(false);
    }
  }, [canActAs, selectedPreset, dryRunMode, loadConsoleData, refreshSessionStats]);

  const activePendingApproval = runDetail?.pending_approval || approvals[0] || null;

  const handleDecideApproval = useCallback(
    async (decision: "approved" | "rejected") => {
      if (!canActAs("operator")) {
        setStatusNote("RBAC BLOCKED: Operator or Admin role required for HITL decisions.");
        return;
      }
      if (!activePendingApproval) {
        setStatusNote("No pending WAITING_APPROVAL gate to decide.");
        return;
      }
      setBusy(true);
      try {
        await api.decideApproval(
          activePendingApproval.id,
          decision,
          decision === "approved"
            ? "Verified payload hash and approved from Ops Console"
            : "Rejected from Ops Console"
        );
        await loadConsoleData(activePendingApproval.run_id);
        await refreshSessionStats();
        setStatusNote(
          decision === "approved"
            ? "Approved & Resumed: TOCTOU hash verified."
            : "Rejected & Stopped: run transitioned to CANCELLED."
        );
      } catch (err) {
        setStatusNote(`Decision error: ${err instanceof Error ? err.message : "Unknown error"}`);
      } finally {
        setBusy(false);
      }
    },
    [canActAs, activePendingApproval, loadConsoleData, refreshSessionStats]
  );

  const handleToggleKillSwitch = useCallback(async () => {
    if (!canActAs("admin")) {
      setStatusNote("RBAC BLOCKED: Admin role required to toggle Emergency Kill Switch.");
      return;
    }
    setBusy(true);
    try {
      const next = !killSwitchEnabled;
      await api.setKillSwitch(next, next ? "Activated via Ops Console [K]" : "Cleared via Ops Console [K]");
      await refreshSessionStats();
      await loadConsoleData();
      setStatusNote(next ? "KILL SWITCH ACTIVATED — Live executions halted." : "Kill Switch cleared.");
    } catch (err) {
      setStatusNote(`Kill switch error: ${err instanceof Error ? err.message : "Unknown error"}`);
    } finally {
      setBusy(false);
    }
  }, [canActAs, killSwitchEnabled, refreshSessionStats, loadConsoleData]);

  const handleCancelActiveRun = useCallback(async () => {
    if (!runDetail || !canActAs("operator")) return;
    setBusy(true);
    try {
      await api.cancelRun(runDetail.id, "Cancelled from Ops Console");
      await loadConsoleData(runDetail.id);
      await refreshSessionStats();
      setStatusNote(`Run ${runDetail.id.slice(0, 8)} cancelled.`);
    } catch (err) {
      setStatusNote(`Cancel failed: ${err instanceof Error ? err.message : "Unknown error"}`);
    } finally {
      setBusy(false);
    }
  }, [runDetail, canActAs, loadConsoleData, refreshSessionStats]);

  const handleReplayActiveRun = useCallback(async () => {
    if (!runDetail || !canActAs("operator")) return;
    setBusy(true);
    try {
      const replayed = await api.replayRun(runDetail.id, dryRunMode);
      setActiveRunId(replayed.id);
      await loadConsoleData(replayed.id);
      await refreshSessionStats();
      setStatusNote(`Replayed ${runDetail.id.slice(0, 8)} -> ${replayed.id.slice(0, 8)}.`);
    } catch (err) {
      setStatusNote(`Replay failed: ${err instanceof Error ? err.message : "Unknown error"}`);
    } finally {
      setBusy(false);
    }
  }, [runDetail, canActAs, dryRunMode, loadConsoleData, refreshSessionStats]);

  // Global keyboard shortcuts [L] [A] [R] [D] [K]
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      const key = e.key.toUpperCase();
      if (key === "L") {
        e.preventDefault();
        handleLaunchRun();
      } else if (key === "A") {
        e.preventDefault();
        handleDecideApproval("approved");
      } else if (key === "R") {
        e.preventDefault();
        handleDecideApproval("rejected");
      } else if (key === "D") {
        e.preventDefault();
        setDryRunMode((v) => !v);
      } else if (key === "K") {
        e.preventDefault();
        handleToggleKillSwitch();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [handleLaunchRun, handleDecideApproval, setDryRunMode, handleToggleKillSwitch]);

  const nodeStatuses = useMemo(() => {
    const steps = runDetail?.steps || [];
    const runStatus: RunStatus | undefined = runDetail?.status;
    const findRole = (role: string) => steps.find((s) => s.agent_role === role);

    const planner = findRole("planner");
    const executor = findRole("executor");
    const verifier = findRole("verifier");
    const notifier = findRole("notifier");

    return [
      { idx: "01", name: "PLANNER", status: planner ? planner.status.toUpperCase() : runDetail ? "PENDING" : "IDLE" },
      { idx: "02", name: "EXECUTOR", status: executor ? executor.status.toUpperCase() : runDetail ? "PENDING" : "IDLE" },
      { idx: "03", name: "VERIFIER", status: verifier ? verifier.status.toUpperCase() : runDetail ? "PENDING" : "IDLE" },
      {
        idx: "04",
        name: "HITL GATE",
        status:
          runStatus === "WAITING_APPROVAL"
            ? "WAITING_APPROVAL"
            : runStatus === "CANCELLED"
              ? "CANCELLED"
              : notifier
                ? "APPROVED"
                : runDetail?.dry_run && runStatus === "COMPLETED"
                  ? "DRY_RUN_BYPASS"
                  : "PENDING",
      },
      {
        idx: "05",
        name: "NOTIFIER",
        status: notifier ? notifier.status.toUpperCase() : runStatus === "CANCELLED" ? "CANCELLED" : "PENDING",
      },
    ];
  }, [runDetail]);

  const totalTokens = useMemo(() => {
    if (!runDetail?.steps) return 0;
    return runDetail.steps.reduce((acc, s) => acc + s.tokens_in + s.tokens_out, 0);
  }, [runDetail]);

  return (
    <section id="console" className="bg-[#FF4D00] text-black border-b-2 border-black">
      {killSwitchEnabled && (
        <div className="bg-black text-[#FF4D00] px-6 md:px-10 py-3 border-b-2 border-black flex items-center justify-between font-brutal-mono text-xs uppercase font-bold">
          <div className="flex items-center gap-2">
            <ShieldAlert className="w-4 h-4" />
            <span>HALTED // GLOBAL EMERGENCY KILL SWITCH ACTIVE — ALL LIVE WRITES BLOCKED</span>
          </div>
          {canActAs("admin") && (
            <button
              type="button"
              onClick={handleToggleKillSwitch}
              className="px-3 py-1 rounded-full bg-[#FF4D00] text-black hover:bg-white transition-colors"
            >
              CLEAR KILL SWITCH [K]
            </button>
          )}
        </div>
      )}

      {anomalyAlerts.length > 0 && (
        <div className="bg-white text-black px-6 md:px-10 py-2.5 border-b-2 border-black flex flex-wrap items-center justify-between gap-2 font-brutal-mono text-xs uppercase font-bold">
          <span>ANOMALY ALERT // {anomalyAlerts.join(" · ")}</span>
          <Link href="/settings" className="underline">
            INSPECT BASELINE -&gt;
          </Link>
        </div>
      )}

      <div className="px-6 md:px-10 py-8 border-b-2 border-black flex flex-wrap items-end justify-between gap-4">
        <div>
          <span className="font-brutal-mono text-xs uppercase font-bold">
            [ SECTION 05 // CONTROL PLANE ]
          </span>
          <h2 className="font-brutal-display text-4xl md:text-6xl mt-1">
            BRUTALIST OPS CONSOLE
          </h2>
        </div>

        {!user && (
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-brutal-mono text-xs uppercase">DEV QUICK AUTH:</span>
            {(["viewer", "operator", "admin"] as UserRole[]).map((role) => (
              <button
                key={role}
                type="button"
                onClick={() => switchDemoRole(role)}
                className="px-4 py-1.5 rounded-full bg-black text-white font-brutal-mono text-xs uppercase hover:bg-white hover:text-black border-2 border-black transition-colors"
              >
                SIGN IN AS {role}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Top 3-Column Control Toolbar */}
      <div className="grid grid-cols-1 lg:grid-cols-3 border-b-2 border-black">
        <div className="p-5 border-b-2 lg:border-b-0 lg:border-r-2 border-black">
          <div className="font-brutal-mono text-[11px] uppercase font-bold mb-2">
            01 // RBAC ROLE CONTEXT {user ? `(${user.email})` : "(UNAUTHENTICATED)"}
          </div>
          <div className="flex flex-wrap gap-2">
            {(["viewer", "operator", "admin"] as UserRole[]).map((role) => {
              const active = viewRole === role && Boolean(user);
              return (
                <button
                  key={role}
                  type="button"
                  onClick={() => switchDemoRole(role)}
                  className={`px-4 py-1.5 rounded-full font-brutal-mono text-xs uppercase border-2 border-black transition-colors ${
                    active ? "bg-black text-[#FF4D00] font-bold" : "bg-white text-black hover:bg-black hover:text-white"
                  }`}
                >
                  {role}
                </button>
              );
            })}
          </div>
        </div>

        <div className="p-5 border-b-2 lg:border-b-0 lg:border-r-2 border-black">
          <div className="font-brutal-mono text-[11px] uppercase font-bold mb-2">
            02 // SAFETY GATEWAYS
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => setDryRunMode((v) => !v)}
              className={`px-4 py-1.5 rounded-full font-brutal-mono text-xs uppercase border-2 border-black transition-colors ${
                dryRunMode ? "bg-black text-white" : "bg-white text-black"
              }`}
            >
              DRY-RUN: {dryRunMode ? "ON" : "OFF"}
            </button>
            <button
              type="button"
              onClick={handleToggleKillSwitch}
              disabled={!canActAs("admin") || busy}
              className={`px-4 py-1.5 rounded-full font-brutal-mono text-xs uppercase border-2 border-black transition-colors disabled:opacity-40 ${
                killSwitchEnabled ? "bg-black text-[#FF4D00] font-bold" : "bg-white text-black"
              }`}
            >
              KILL SWITCH: {killSwitchEnabled ? "ON" : "OFF"}
            </button>
          </div>
        </div>

        <div className="p-5">
          <div className="font-brutal-mono text-[11px] uppercase font-bold mb-2">
            03 // KEYBOARD SHORTCUTS
          </div>
          <div className="flex flex-wrap gap-1.5 font-brutal-mono text-xs">
            {[
              { k: "L", label: "LAUNCH", fn: handleLaunchRun },
              { k: "A", label: "APPROVE", fn: () => handleDecideApproval("approved") },
              { k: "R", label: "REJECT", fn: () => handleDecideApproval("rejected") },
              { k: "D", label: "DRY-RUN", fn: () => setDryRunMode((v) => !v) },
              { k: "K", label: "KILL", fn: handleToggleKillSwitch },
            ].map((item) => (
              <button
                key={item.k}
                type="button"
                onClick={item.fn}
                title={item.label}
                className="px-2.5 py-1 bg-black text-white border-2 border-black hover:bg-white hover:text-black transition-colors"
              >
                [{item.k}] {item.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Workflow Launcher & Telemetry Strip */}
      <div className="p-6 border-b-2 border-black flex flex-col xl:flex-row xl:items-center justify-between gap-4">
        <div className="flex flex-wrap items-center gap-3">
          <select
            aria-label="Select Incident Preset"
            value={selectedPreset}
            onChange={(e) => setSelectedPreset(e.target.value)}
            className="bg-white text-black border-2 border-black px-4 py-2.5 font-brutal-mono text-xs uppercase font-bold focus:outline-none"
          >
            {INCIDENT_PRESETS.map((p) => (
              <option key={p.incident_id} value={p.incident_id}>
                {`${p.incident_id} // ${p.service.toUpperCase()} (${p.severity.toUpperCase()})`}
              </option>
            ))}
          </select>

          {canActAs("operator") ? (
            <button
              type="button"
              onClick={handleLaunchRun}
              disabled={busy}
              className="px-6 py-2.5 rounded-full bg-black text-white font-brutal-mono text-xs uppercase font-bold flex items-center gap-2 hover:scale-110 transition-transform disabled:opacity-50"
            >
              <Play className="w-3.5 h-3.5 text-[#FF4D00]" />
              <span>LAUNCH CREW RUN -&gt;</span>
            </button>
          ) : (
            <span className="px-4 py-2 border-2 border-black bg-white font-brutal-mono text-xs uppercase">
              READ-ONLY VIEWER MODE
            </span>
          )}

          {runDetail && (
            <Link
              href={`/runs/${runDetail.id}`}
              className="px-4 py-2.5 rounded-full bg-white text-black border-2 border-black font-brutal-mono text-xs uppercase font-bold hover:bg-black hover:text-white transition-colors"
            >
              OPEN TRACE GRAPH -&gt;
            </Link>
          )}

          {runDetail &&
            canActAs("operator") &&
            ["PENDING", "RUNNING", "WAITING_APPROVAL", "RETRYING"].includes(runDetail.status) && (
              <button
                type="button"
                onClick={handleCancelActiveRun}
                disabled={busy}
                className="px-4 py-2.5 rounded-full bg-white text-black border-2 border-black font-brutal-mono text-xs uppercase font-bold hover:bg-black hover:text-white transition-colors"
              >
                CANCEL RUN
              </button>
            )}

          {runDetail &&
            canActAs("operator") &&
            ["COMPLETED", "FAILED", "CANCELLED"].includes(runDetail.status) && (
              <button
                type="button"
                onClick={handleReplayActiveRun}
                disabled={busy}
                className="px-4 py-2.5 rounded-full bg-white text-black border-2 border-black font-brutal-mono text-xs uppercase font-bold hover:bg-black hover:text-white transition-colors"
              >
                REPLAY RUN
              </button>
            )}
        </div>

        {/* 6-cell monospace telemetry bar */}
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 border-2 border-black bg-black text-white font-brutal-mono text-xs">
          {[
            { label: "RUN_ID", val: runDetail ? runDetail.id.slice(0, 8) : "—" },
            { label: "STATUS", val: runDetail?.status || "IDLE" },
            { label: "STEPS", val: runDetail ? `${runDetail.step_count}/${runDetail.max_steps}` : "0/12" },
            { label: "TOKENS", val: String(totalTokens) },
            { label: "COST USD", val: `$${Number(runDetail?.cost_usd || 0).toFixed(4)}` },
            { label: "PROMPT VER", val: runDetail?.prompt_version_tag || "v1.1.0" },
          ].map((cell) => (
            <div key={cell.label} className="px-3 py-2 border border-white/20">
              <div className="text-[10px] text-[#FF4D00]">{cell.label}</div>
              <div className="font-bold truncate">{cell.val}</div>
            </div>
          ))}
        </div>
      </div>

      {statusNote && (
        <div className="px-6 py-2.5 bg-black text-white border-b-2 border-black font-brutal-mono text-xs">
          &gt; {statusNote}
        </div>
      )}

      {/* 5-Block State Machine Bar */}
      <div className="grid grid-cols-1 sm:grid-cols-5 border-b-2 border-black">
        {nodeStatuses.map((node) => {
          const isWaiting = node.status === "WAITING_APPROVAL";
          const isDone = node.status === "COMPLETED" || node.status === "APPROVED" || node.status === "DRY_RUN_BYPASS";
          const isFailed = node.status === "FAILED" || node.status === "CANCELLED";
          return (
            <div
              key={node.idx}
              className={`p-4 border-b-2 sm:border-b-0 sm:border-r-2 last:border-r-0 border-black font-brutal-mono ${
                isWaiting
                  ? "bg-black text-[#FF4D00]"
                  : isDone
                    ? "bg-white text-black"
                    : isFailed
                      ? "bg-black text-white"
                      : "bg-[#FF4D00] text-black"
              }`}
            >
              <div className="text-[11px] font-bold">
                {node.idx} {node.name}
              </div>
              <div className="text-xs uppercase mt-1 font-bold">{node.status}</div>
            </div>
          );
        })}
      </div>

      {/* HITL Approval Bar */}
      {activePendingApproval && (
        <div className="bg-black text-white p-6 border-b-2 border-black flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div className="space-y-1 font-brutal-mono text-xs">
            <div className="flex flex-wrap items-center gap-3">
              <span className="px-2.5 py-0.5 rounded-full bg-[#FF4D00] text-black font-bold uppercase">
                HITL GATE // {activePendingApproval.risk_level.toUpperCase()} RISK
              </span>
              <span className="text-[#FF4D00] font-bold">
                SLA COUNTDOWN: {formatCountdown(activePendingApproval.expires_at, nowMs)}
              </span>
              <span className="text-white/70">TARGET: {activePendingApproval.target_system}</span>
            </div>
            <div className="text-sm font-bold text-white">{activePendingApproval.action_summary}</div>
            <div className="text-[11px] text-white/70 break-all">
              SHA-256 TOCTOU HASH: {activePendingApproval.payload_hash}
            </div>
          </div>

          {canActAs("operator") ? (
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                onClick={() => handleDecideApproval("approved")}
                disabled={busy}
                className="px-5 py-2.5 rounded-full bg-[#FF4D00] text-black font-brutal-mono text-xs uppercase font-bold hover:scale-110 transition-transform"
              >
                APPROVE &amp; RESUME [A]
              </button>
              <button
                type="button"
                onClick={() => handleDecideApproval("rejected")}
                disabled={busy}
                className="px-5 py-2.5 rounded-full bg-white text-black font-brutal-mono text-xs uppercase font-bold hover:scale-110 transition-transform"
              >
                REJECT &amp; STOP [R]
              </button>
            </div>
          ) : (
            <span className="font-brutal-mono text-xs text-[#FF4D00]">
              OPERATOR ROLE REQUIRED TO APPROVE
            </span>
          )}
        </div>
      )}

      {/* Tabbed Terminal Inspector */}
      <div className="bg-black text-white">
        <div className="px-6 py-3 border-b border-white/20 flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2 font-brutal-mono text-xs">
            <Terminal className="w-4 h-4 text-[#FF4D00] mr-1" />
            {(
              [
                { id: "trace", label: "LIVE JSON TRACE" },
                { id: "approvals", label: `APPROVALS INBOX (${approvals.length})` },
                { id: "audit", label: `APPEND-ONLY AUDIT LOG (${auditEvents.length})` },
              ] as const
            ).map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveTab(tab.id)}
                className={`px-3.5 py-1.5 rounded-full uppercase border ${
                  activeTab === tab.id
                    ? "bg-[#FF4D00] text-black border-[#FF4D00] font-bold"
                    : "bg-black text-white border-white/30 hover:border-white"
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={() => setPiiRedactionOn((v) => !v)}
            className="px-3.5 py-1 rounded-full border border-white/40 font-brutal-mono text-[11px] uppercase hover:bg-white hover:text-black transition-colors"
          >
            PII REDACTION: {piiRedactionOn ? "ON" : "OFF"}
          </button>
        </div>

        <div className="p-6 max-h-[380px] overflow-auto font-brutal-mono text-xs">
          {!user ? (
            <div className="flex items-center gap-2 text-[#FF4D00]">
              <AlertTriangle className="w-4 h-4" />
              <span>SIGN IN ABOVE TO STREAM REAL BACKEND RUN TRACES, APPROVALS, AND AUDIT LOGS.</span>
            </div>
          ) : activeTab === "trace" ? (
            <pre className="whitespace-pre-wrap break-words text-white/90">
              {runDetail
                ? JSON.stringify(
                    piiRedactionOn
                      ? runDetail
                      : { note: "Backend enforces pre-persistence redaction", ...runDetail },
                    null,
                    2
                  )
                : `// No runs recorded yet. Press [L] or click LAUNCH CREW RUN ->`}
            </pre>
          ) : activeTab === "approvals" ? (
            <pre className="whitespace-pre-wrap break-words text-white/90">
              {approvals.length > 0
                ? JSON.stringify(approvals, null, 2)
                : "// Approvals Inbox empty (or Operator+ role required)."}
            </pre>
          ) : (
            <pre className="whitespace-pre-wrap break-words text-white/90">
              {auditEvents.length > 0
                ? JSON.stringify(auditEvents, null, 2)
                : "// Audit Log requires Admin role."}
            </pre>
          )}
        </div>
      </div>
    </section>
  );
}
