"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import type { OverviewMetricsResponse, RunResponse } from "@/lib/types";

const STATUS_FILTERS = [
  "ALL",
  "PENDING",
  "RUNNING",
  "WAITING_APPROVAL",
  "COMPLETED",
  "FAILED",
  "CANCELLED",
] as const;

export function KpiAndRunsSection() {
  const { user, canActAs, refreshSessionStats } = useAuth();
  const [metrics, setMetrics] = useState<OverviewMetricsResponse | null>(null);
  const [runs, setRuns] = useState<RunResponse[]>([]);
  const [statusFilter, setStatusFilter] = useState<string>("ALL");
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [dateWindow, setDateWindow] = useState<"all" | "today" | "7d">("all");
  const [busyId, setBusyId] = useState<string | null>(null);

  const loadOverview = useCallback(async () => {
    if (!user) return;
    try {
      let date_from: string | undefined;
      if (dateWindow === "today") {
        const d = new Date();
        d.setHours(0, 0, 0, 0);
        date_from = d.toISOString();
      } else if (dateWindow === "7d") {
        date_from = new Date(Date.now() - 7 * 86400 * 1000).toISOString();
      }

      const [ov, runList] = await Promise.all([
        api.overview(),
        api.listRuns({
          status: statusFilter === "ALL" ? undefined : statusFilter,
          q: searchQuery.trim() || undefined,
          date_from,
          page: 1,
          page_size: 20,
        }),
      ]);
      setMetrics(ov);
      setRuns(runList.items);
    } catch {
      // ignore if signed out
    }
  }, [user, statusFilter, searchQuery, dateWindow]);

  useEffect(() => {
    loadOverview();
  }, [loadOverview]);

  const handleReplay = async (runId: string) => {
    setBusyId(runId);
    try {
      await api.replayRun(runId);
      await Promise.all([loadOverview(), refreshSessionStats()]);
    } finally {
      setBusyId(null);
    }
  };

  const handleCancel = async (runId: string) => {
    setBusyId(runId);
    try {
      await api.cancelRun(runId, "Cancelled from Run Ledger");
      await Promise.all([loadOverview(), refreshSessionStats()]);
    } finally {
      setBusyId(null);
    }
  };

  return (
    <section className="bg-[#FF4D00] text-black border-b-2 border-black">
      <div className="px-6 md:px-10 py-8 border-b-2 border-black flex flex-wrap items-center justify-between gap-4">
        <div>
          <span className="font-brutal-mono text-xs uppercase font-bold">
            [ COMMAND OVERVIEW // TELEMETRY ]
          </span>
          <h2 className="font-brutal-display text-3xl md:text-5xl mt-1">
            OPERATIONAL KPI &amp; RUN LEDGER
          </h2>
        </div>

        {canActAs("operator") && (
          <Link
            href="/runs/new"
            className="px-6 py-3 rounded-full bg-black text-white font-brutal-mono text-xs uppercase font-bold hover:scale-110 transition-transform"
          >
            NEW RUN LAUNCHER -&gt;
          </Link>
        )}
      </div>

      {/* 4-Card KPI Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 border-b-2 border-black">
        {[
          { label: "ACTIVE RUNS", value: metrics ? String(metrics.active_runs) : "—" },
          { label: "PENDING APPROVALS", value: metrics ? String(metrics.pending_approvals) : "—" },
          { label: "7D SUCCESS RATE", value: metrics ? `${metrics.success_rate_7d}%` : "—" },
          {
            label: metrics?.anomaly_detected ? "TOKEN SPEND (ANOMALY!)" : "TOKEN SPEND TODAY",
            value: metrics ? `$${metrics.token_spend_today_usd.toFixed(4)}` : "—",
          },
        ].map((kpi) => (
          <div
            key={kpi.label}
            className="p-6 border-b-2 lg:border-b-0 sm:border-r-2 last:border-r-0 border-black bg-white text-black"
          >
            <div className="font-brutal-mono text-xs uppercase font-bold">{kpi.label}</div>
            <div className="font-brutal-display text-4xl md:text-5xl mt-2">{kpi.value}</div>
          </div>
        ))}
      </div>

      {/* Filter & Search Bar */}
      <div className="px-6 md:px-10 py-4 border-b-2 border-black flex flex-col lg:flex-row lg:items-center justify-between gap-3 bg-black text-white">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-brutal-mono text-xs uppercase text-[#FF4D00] mr-2">FILTER:</span>
          {STATUS_FILTERS.map((st) => (
            <button
              key={st}
              type="button"
              onClick={() => setStatusFilter(st)}
              className={`px-3.5 py-1 rounded-full font-brutal-mono text-[11px] uppercase border ${
                statusFilter === st
                  ? "bg-[#FF4D00] text-black border-[#FF4D00] font-bold"
                  : "bg-black text-white border-white/30 hover:border-white"
              }`}
            >
              {st}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2 font-brutal-mono text-xs">
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="SEARCH INCIDENT / SERVICE..."
            className="border border-white/50 bg-black text-white px-3 py-1.5 w-60 focus:outline-none focus:border-[#FF4D00]"
          />
          <select
            aria-label="Date window filter"
            value={dateWindow}
            onChange={(e) => setDateWindow(e.target.value as "all" | "today" | "7d")}
            className="border border-white/50 bg-black text-white px-3 py-1.5 uppercase"
          >
            <option value="all">ALL TIME</option>
            <option value="today">TODAY</option>
            <option value="7d">LAST 7D</option>
          </select>
        </div>
      </div>

      {/* Recent Runs Table */}
      <div className="overflow-x-auto bg-white text-black">
        <table className="w-full text-left border-collapse font-brutal-mono text-xs">
          <thead>
            <tr className="border-b-2 border-black bg-black text-white uppercase">
              <th className="p-4">RUN ID</th>
              <th className="p-4">WORKFLOW</th>
              <th className="p-4">INCIDENT</th>
              <th className="p-4">MODE</th>
              <th className="p-4">STATUS</th>
              <th className="p-4">STEPS</th>
              <th className="p-4">COST USD</th>
              <th className="p-4">ACTIONS</th>
            </tr>
          </thead>
          <tbody>
            {runs.length === 0 ? (
              <tr>
                <td colSpan={8} className="p-6 text-center uppercase">
                  {user ? "No runs match the current filter." : "Sign in to view run ledger."}
                </td>
              </tr>
            ) : (
              runs.map((r) => (
                <tr key={r.id} className="border-b border-black hover:bg-[#FF4D00]/15">
                  <td className="p-4 font-bold">{r.id.slice(0, 8)}</td>
                  <td className="p-4 uppercase">{r.workflow_id}</td>
                  <td className="p-4">{String(r.input_payload?.incident_id || "—")}</td>
                  <td className="p-4">
                    <span className="px-2.5 py-0.5 rounded-full border border-black bg-black text-white text-[10px] uppercase">
                      {r.dry_run ? "DRY-RUN" : "LIVE"}
                    </span>
                  </td>
                  <td className="p-4 font-bold">{r.status}</td>
                  <td className="p-4">
                    {r.step_count}/{r.max_steps}
                  </td>
                  <td className="p-4">${Number(r.cost_usd).toFixed(4)}</td>
                  <td className="p-4 flex flex-wrap items-center gap-2">
                    <Link
                      href={`/runs/${r.id}`}
                      className="px-3 py-1 rounded-full bg-black text-white hover:bg-[#FF4D00] hover:text-black transition-colors uppercase"
                    >
                      INSPECT -&gt;
                    </Link>
                    {canActAs("operator") &&
                      ["PENDING", "RUNNING", "WAITING_APPROVAL"].includes(r.status) && (
                        <button
                          type="button"
                          disabled={busyId === r.id}
                          onClick={() => handleCancel(r.id)}
                          className="px-3 py-1 rounded-full border border-black bg-white text-black hover:bg-black hover:text-white uppercase"
                        >
                          CANCEL
                        </button>
                      )}
                    {canActAs("operator") &&
                      ["COMPLETED", "FAILED", "CANCELLED"].includes(r.status) && (
                        <button
                          type="button"
                          disabled={busyId === r.id}
                          onClick={() => handleReplay(r.id)}
                          className="px-3 py-1 rounded-full border border-black bg-[#FF4D00] text-black hover:bg-black hover:text-white uppercase"
                        >
                          REPLAY
                        </button>
                      )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
