"use client";

import React, { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import type {
  AnomalyReportResponse,
  ApiKeyResponse,
  AuditEventResponse,
  PromptVersionResponse,
  UserResponse,
  UserRole,
  WorkflowConfigResponse,
} from "@/lib/types";

interface WorkflowDraft {
  active_prompt_version: string;
  max_steps: number;
  max_cost_usd: number;
  concurrency_quota: number;
  approval_sla_minutes: number;
}

export default function AdminSettingsPage() {
  const { user, killSwitchEnabled, refreshSessionStats } = useAuth();
  const [workflows, setWorkflows] = useState<WorkflowConfigResponse[]>([]);
  const [drafts, setDrafts] = useState<Record<string, WorkflowDraft>>({});
  const [prompts, setPrompts] = useState<PromptVersionResponse[]>([]);
  const [users, setUsers] = useState<UserResponse[]>([]);
  const [audits, setAudits] = useState<AuditEventResponse[]>([]);
  const [anomalies, setAnomalies] = useState<AnomalyReportResponse | null>(null);
  const [apiKeys, setApiKeys] = useState<ApiKeyResponse[]>([]);
  const [createdRawKey, setCreatedRawKey] = useState<string | null>(null);
  const [newKeyName, setNewKeyName] = useState("ci-webhook-bot");
  const [newKeyRole, setNewKeyRole] = useState<"viewer" | "operator">("operator");
  const [msg, setMsg] = useState<string | null>(null);

  const [newPrompt, setNewPrompt] = useState({
    workflow_id: "incident_triage",
    version_tag: "v1.2.0",
    agent_role: "planner",
    primary_model: "gpt-4o",
    fallback_model: "claude-3-5-sonnet-20241022",
    system_prompt:
      "You are the Planner in Multi Agent Ops Crew. Generate a deterministic ExecutionPlan JSON with strict read-first ordering.",
  });

  const loadAdmin = useCallback(async () => {
    if (user?.role !== "admin") return;
    try {
      const [wf, pv, us, au, an, keys] = await Promise.all([
        api.listAdminWorkflows(),
        api.listPrompts(),
        api.listUsers(),
        api.listAuditEvents(50),
        api.getAnomalies(),
        api.listApiKeys(),
      ]);
      setWorkflows(wf);
      const nextDrafts: Record<string, WorkflowDraft> = {};
      for (const item of wf) {
        nextDrafts[item.workflow_id] = {
          active_prompt_version: item.active_prompt_version,
          max_steps: item.max_steps,
          max_cost_usd: Number(item.max_cost_usd),
          concurrency_quota: item.concurrency_quota,
          approval_sla_minutes: item.approval_sla_minutes,
        };
      }
      setDrafts(nextDrafts);
      setPrompts(pv);
      setUsers(us);
      setAudits(au);
      setAnomalies(an);
      setApiKeys(keys);
    } catch {
      // ignore
    }
  }, [user]);

  useEffect(() => {
    loadAdmin();
  }, [loadAdmin]);

  if (!user || user.role !== "admin") {
    return (
      <main className="min-h-screen bg-[#FF4D00] text-black pt-28 px-6">
        <div className="max-w-3xl mx-auto bg-black text-white p-8 border-2 border-black font-brutal-mono text-xs">
          403 FORBIDDEN // ADMIN ROLE REQUIRED TO ACCESS GOVERNANCE SETTINGS.
        </div>
      </main>
    );
  }

  const toggleKillSwitch = async () => {
    try {
      const next = !killSwitchEnabled;
      await api.setKillSwitch(next, "Toggled from Admin Settings console");
      await refreshSessionStats();
      await loadAdmin();
      setMsg(`Emergency Kill Switch ${next ? "ACTIVATED" : "CLEARED"}.`);
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Failed to toggle kill switch");
    }
  };

  const saveWorkflowPolicy = async (workflowId: string) => {
    const draft = drafts[workflowId];
    if (!draft) return;
    try {
      await api.updateWorkflow(workflowId, {
        active_prompt_version: draft.active_prompt_version,
        max_steps: Number(draft.max_steps),
        max_cost_usd: Number(draft.max_cost_usd),
        concurrency_quota: Number(draft.concurrency_quota),
        approval_sla_minutes: Number(draft.approval_sla_minutes),
      });
      setMsg(`Saved workflow policy for ${workflowId}.`);
      await loadAdmin();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Update failed");
    }
  };

  const handleCreatePrompt = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.createPrompt(newPrompt);
      setMsg(`Published prompt ${newPrompt.agent_role} @ ${newPrompt.version_tag}.`);
      await loadAdmin();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Prompt creation failed");
    }
  };

  const handleCreateApiKey = async (e: React.FormEvent) => {
    e.preventDefault();
    setCreatedRawKey(null);
    try {
      const res = await api.createApiKey({
        name: newKeyName,
        workflow_id: "incident_triage",
        role: newKeyRole,
      });
      setCreatedRawKey(res.raw_key);
      setMsg(`Created Service API Key ${res.key_prefix}...`);
      await loadAdmin();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Failed to create API key");
    }
  };

  const handleRevokeKey = async (keyId: string) => {
    try {
      await api.revokeApiKey(keyId);
      setMsg("Service API key revoked.");
      await loadAdmin();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Revoke failed");
    }
  };

  const changeUserRole = async (userId: string, role: UserRole) => {
    try {
      await api.updateUserRole(userId, role);
      setMsg(`Updated user role to ${role.toUpperCase()}.`);
      await loadAdmin();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Role update failed");
    }
  };

  return (
    <main className="min-h-screen bg-[#FF4D00] text-black pt-28 pb-16 px-6 md:px-10 space-y-6">
      <div className="bg-black text-white p-6 border-2 border-black flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="font-brutal-mono text-xs text-[#FF4D00] uppercase">
            [ OPS-16 // ADMIN GOVERNANCE, ANOMALIES &amp; KILL SWITCH ]
          </div>
          <h1 className="font-brutal-display text-4xl md:text-5xl mt-1">ADMIN SETTINGS</h1>
        </div>

        <button
          type="button"
          onClick={toggleKillSwitch}
          className={`px-6 py-3 rounded-full font-brutal-mono text-xs uppercase font-bold border-2 ${
            killSwitchEnabled
              ? "bg-[#FF4D00] text-black border-[#FF4D00]"
              : "bg-white text-black border-white"
          }`}
        >
          {killSwitchEnabled ? "CLEAR EMERGENCY KILL SWITCH" : "ACTIVATE EMERGENCY KILL SWITCH"}
        </button>
      </div>

      {msg && (
        <div className="bg-white border-2 border-black p-3 font-brutal-mono text-xs font-bold">
          &gt; {msg}
        </div>
      )}

      {/* Cost & Latency Anomaly Monitor (FR-15) */}
      <section className="bg-white border-2 border-black p-6 space-y-3 font-brutal-mono text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-brutal-display text-2xl">COST &amp; LATENCY ANOMALY MONITOR (2X BASELINE)</h2>
          <span
            className={`px-3 py-1 rounded-full uppercase font-bold ${
              anomalies?.has_anomaly ? "bg-[#FF4D00] text-black" : "bg-black text-white"
            }`}
          >
            {anomalies?.has_anomaly ? "SPIKE DETECTED" : "NOMINAL"}
          </span>
        </div>
        {anomalies && (
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 border-2 border-black p-4">
            <div>
              <div className="font-bold">7D BASELINE COST</div>
              <div>${anomalies.baseline_cost_usd.toFixed(5)}</div>
            </div>
            <div>
              <div className="font-bold">RECENT AVG COST</div>
              <div>
                ${anomalies.recent_avg_cost_usd.toFixed(5)} ({anomalies.cost_spike_ratio}x)
              </div>
            </div>
            <div>
              <div className="font-bold">7D BASELINE LATENCY</div>
              <div>{anomalies.baseline_latency_ms} ms</div>
            </div>
            <div>
              <div className="font-bold">RECENT AVG LATENCY</div>
              <div>
                {anomalies.recent_avg_latency_ms} ms ({anomalies.latency_spike_ratio}x)
              </div>
            </div>
          </div>
        )}
      </section>

      {/* Workflows & Tool Policies */}
      <section className="bg-white border-2 border-black p-6 space-y-4 font-brutal-mono text-xs">
        <h2 className="font-brutal-display text-2xl">WORKFLOW BUDGETS, QUOTAS &amp; TOOL ALLOW-LISTS</h2>
        {workflows.map((wf) => {
          const d = drafts[wf.workflow_id];
          return (
            <div key={wf.workflow_id} className="border-2 border-black p-4 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="font-bold text-sm uppercase">
                  {wf.name} ({wf.workflow_id})
                </div>
                <button
                  type="button"
                  onClick={() => saveWorkflowPolicy(wf.workflow_id)}
                  className="px-4 py-1.5 rounded-full bg-black text-white uppercase font-bold hover:bg-[#FF4D00] hover:text-black transition-colors"
                >
                  SAVE POLICY
                </button>
              </div>
              {d && (
                <div className="grid grid-cols-1 sm:grid-cols-5 gap-3">
                  <label className="block">
                    <span className="font-bold uppercase block mb-1">PROMPT VER</span>
                    <input
                      value={d.active_prompt_version}
                      onChange={(e) =>
                        setDrafts((prev) => ({
                          ...prev,
                          [wf.workflow_id]: { ...d, active_prompt_version: e.target.value },
                        }))
                      }
                      className="w-full border-2 border-black px-2 py-1.5"
                    />
                  </label>
                  <label className="block">
                    <span className="font-bold uppercase block mb-1">MAX STEPS</span>
                    <input
                      type="number"
                      value={d.max_steps}
                      onChange={(e) =>
                        setDrafts((prev) => ({
                          ...prev,
                          [wf.workflow_id]: { ...d, max_steps: Number(e.target.value) },
                        }))
                      }
                      className="w-full border-2 border-black px-2 py-1.5"
                    />
                  </label>
                  <label className="block">
                    <span className="font-bold uppercase block mb-1">MAX COST ($)</span>
                    <input
                      type="number"
                      step="0.1"
                      value={d.max_cost_usd}
                      onChange={(e) =>
                        setDrafts((prev) => ({
                          ...prev,
                          [wf.workflow_id]: { ...d, max_cost_usd: Number(e.target.value) },
                        }))
                      }
                      className="w-full border-2 border-black px-2 py-1.5"
                    />
                  </label>
                  <label className="block">
                    <span className="font-bold uppercase block mb-1">QUOTA</span>
                    <input
                      type="number"
                      value={d.concurrency_quota}
                      onChange={(e) =>
                        setDrafts((prev) => ({
                          ...prev,
                          [wf.workflow_id]: { ...d, concurrency_quota: Number(e.target.value) },
                        }))
                      }
                      className="w-full border-2 border-black px-2 py-1.5"
                    />
                  </label>
                  <label className="block">
                    <span className="font-bold uppercase block mb-1">SLA (MIN)</span>
                    <input
                      type="number"
                      value={d.approval_sla_minutes}
                      onChange={(e) =>
                        setDrafts((prev) => ({
                          ...prev,
                          [wf.workflow_id]: { ...d, approval_sla_minutes: Number(e.target.value) },
                        }))
                      }
                      className="w-full border-2 border-black px-2 py-1.5"
                    />
                  </label>
                </div>
              )}
              <pre className="p-3 bg-black text-white overflow-auto">
                {JSON.stringify(wf.allowed_tools, null, 2)}
              </pre>
            </div>
          );
        })}
      </section>

      {/* Service API Keys (Security §2.2) */}
      <section className="bg-white border-2 border-black p-6 space-y-4 font-brutal-mono text-xs">
        <h2 className="font-brutal-display text-2xl">SERVICE API KEYS (MAOC_LIVE_...)</h2>
        <form onSubmit={handleCreateApiKey} className="flex flex-wrap gap-3 items-center">
          <input
            value={newKeyName}
            onChange={(e) => setNewKeyName(e.target.value)}
            placeholder="Key label"
            className="border-2 border-black px-3 py-2"
          />
          <select
            value={newKeyRole}
            onChange={(e) => setNewKeyRole(e.target.value as "viewer" | "operator")}
            className="border-2 border-black bg-white px-3 py-2 uppercase"
          >
            <option value="operator">operator</option>
            <option value="viewer">viewer</option>
          </select>
          <button
            type="submit"
            className="px-5 py-2 rounded-full bg-black text-white font-bold uppercase"
          >
            ISSUE API KEY
          </button>
        </form>
        {createdRawKey && (
          <div className="p-3 bg-black text-[#FF4D00] border-2 border-black break-all">
            COPY SECRET ONCE (NOT STORED IN PLAINTEXT): {createdRawKey}
          </div>
        )}
        <div className="space-y-2">
          {apiKeys.map((k) => (
            <div
              key={k.id}
              className="border-2 border-black p-3 flex flex-wrap items-center justify-between gap-2"
            >
              <div>
                <span className="font-bold">{k.name}</span> · {k.key_prefix}... · {k.role.toUpperCase()} ·{" "}
                {k.is_active ? "ACTIVE" : "REVOKED"}
              </div>
              {k.is_active && (
                <button
                  type="button"
                  onClick={() => handleRevokeKey(k.id)}
                  className="px-3 py-1 rounded-full bg-black text-white uppercase"
                >
                  REVOKE
                </button>
              )}
            </div>
          ))}
        </div>
      </section>

      {/* Prompt Versions */}
      <section className="bg-black text-white border-2 border-black p-6 space-y-4 font-brutal-mono text-xs">
        <h2 className="font-brutal-display text-2xl text-[#FF4D00]">IMMUTABLE PROMPT VERSIONS</h2>
        <form onSubmit={handleCreatePrompt} className="border border-[#FF4D00] p-4 grid grid-cols-1 md:grid-cols-5 gap-3">
          <input
            value={newPrompt.version_tag}
            onChange={(e) => setNewPrompt((p) => ({ ...p, version_tag: e.target.value }))}
            placeholder="Version tag"
            className="border border-white bg-black text-white px-2.5 py-2"
          />
          <select
            value={newPrompt.agent_role}
            onChange={(e) => setNewPrompt((p) => ({ ...p, agent_role: e.target.value }))}
            className="border border-white bg-black text-white px-2.5 py-2 uppercase"
          >
            <option value="planner">planner</option>
            <option value="executor">executor</option>
            <option value="verifier">verifier</option>
            <option value="notifier">notifier</option>
          </select>
          <input
            value={newPrompt.primary_model}
            onChange={(e) => setNewPrompt((p) => ({ ...p, primary_model: e.target.value }))}
            placeholder="Primary model"
            className="border border-white bg-black text-white px-2.5 py-2"
          />
          <input
            value={newPrompt.fallback_model}
            onChange={(e) => setNewPrompt((p) => ({ ...p, fallback_model: e.target.value }))}
            placeholder="Fallback model"
            className="border border-white bg-black text-white px-2.5 py-2"
          />
          <button
            type="submit"
            className="px-4 py-2 rounded-full bg-[#FF4D00] text-black font-bold uppercase"
          >
            PUBLISH PROMPT
          </button>
          <textarea
            rows={2}
            value={newPrompt.system_prompt}
            onChange={(e) => setNewPrompt((p) => ({ ...p, system_prompt: e.target.value }))}
            className="md:col-span-5 border border-white bg-black text-white px-2.5 py-2"
          />
        </form>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {prompts.map((pv) => (
            <div key={pv.id} className="border border-white/30 p-4 space-y-1">
              <div className="text-[#FF4D00] font-bold uppercase">
                {pv.agent_role} · {pv.version_tag}
              </div>
              <div>
                PRIMARY: {pv.primary_model} | FALLBACK: {pv.fallback_model}
              </div>
              <div className="text-white/70">SCHEMA HASH: {pv.tool_schema_hash}</div>
              <p className="text-white/90 pt-1">{pv.system_prompt}</p>
            </div>
          ))}
        </div>
      </section>

      {/* RBAC Users */}
      <section className="bg-white border-2 border-black p-6 space-y-3 font-brutal-mono text-xs">
        <h2 className="font-brutal-display text-2xl">USER RBAC ASSIGNMENTS</h2>
        <div className="space-y-2">
          {users.map((u) => (
            <div
              key={u.id}
              className="border-2 border-black p-3 flex flex-wrap items-center justify-between gap-3"
            >
              <div>
                <span className="font-bold">{u.email}</span>{" "}
                <span className="uppercase text-[11px]">({u.role})</span>
              </div>
              <div className="flex gap-2">
                {(["viewer", "operator", "admin"] as UserRole[]).map((role) => (
                  <button
                    key={role}
                    type="button"
                    onClick={() => changeUserRole(u.id, role)}
                    className={`px-3 py-1 rounded-full border border-black uppercase ${
                      u.role === role ? "bg-black text-[#FF4D00] font-bold" : "bg-white text-black"
                    }`}
                  >
                    {role}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Immutable Audit Trail + Export */}
      <section className="bg-black text-white border-2 border-black p-6 space-y-3 font-brutal-mono text-xs">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="font-brutal-display text-2xl text-[#FF4D00]">
            APPEND-ONLY AUDIT EVENTS (LATEST 50)
          </h2>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => api.downloadAuditExport("csv")}
              className="px-4 py-1.5 rounded-full bg-[#FF4D00] text-black font-bold uppercase"
            >
              EXPORT CSV
            </button>
            <button
              type="button"
              onClick={() => api.downloadAuditExport("json")}
              className="px-4 py-1.5 rounded-full bg-white text-black font-bold uppercase"
            >
              EXPORT JSON
            </button>
          </div>
        </div>
        <pre className="max-h-80 overflow-auto p-3 border border-white/20">
          {JSON.stringify(audits, null, 2)}
        </pre>
      </section>
    </main>
  );
}
