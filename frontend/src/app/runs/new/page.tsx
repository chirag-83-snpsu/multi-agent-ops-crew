"use client";

import React, { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { zodResolver } from "@hookform/resolvers/zod";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import type { WorkflowConfigResponse } from "@/lib/types";

const runLauncherSchema = z.object({
  workflow_id: z.string().min(1),
  incident_id: z
    .string()
    .min(2, "Incident ID is required")
    .max(64)
    .regex(/^[A-Za-z0-9_-]+$/, "Alphanumeric, hyphens, and underscores only"),
  service: z.string().min(1, "Service name is required").max(128),
  severity: z.enum(["sev1", "sev2", "sev3", "sev4"]),
  title: z.string().min(3, "Title must be at least 3 characters").max(256),
  summary: z.string().min(3, "Summary must be at least 3 characters").max(4000),
  channel: z.string().min(1).max(128),
  jira_project: z.string().min(1).max(32),
  dry_run: z.boolean(),
  max_steps: z.coerce.number().int().min(1).max(50),
  max_cost_usd: z.coerce.number().gt(0).max(100),
});

type RunLauncherForm = z.infer<typeof runLauncherSchema>;

export default function NewRunPage() {
  const router = useRouter();
  const { user, canActAs, dryRunMode } = useAuth();
  const [workflows, setWorkflows] = useState<WorkflowConfigResponse[]>([]);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<RunLauncherForm>({
    resolver: zodResolver(runLauncherSchema),
    defaultValues: {
      workflow_id: "incident_triage",
      incident_id: "INC-402",
      service: "payments-api",
      severity: "sev1",
      title: "503 surge on checkout authorization",
      summary: "Upstream DB connection pool saturation observed after v2.14.8 deployment.",
      channel: "#ops-incidents",
      jira_project: "OPS",
      dry_run: dryRunMode,
      max_steps: 12,
      max_cost_usd: 1.0,
    },
  });

  useEffect(() => {
    if (!user) return;
    api
      .listWorkflows()
      .then(setWorkflows)
      .catch(() => {});
  }, [user]);

  const onSubmit = async (values: RunLauncherForm) => {
    setSubmitError(null);
    try {
      const created = await api.createRun({
        workflow_id: values.workflow_id,
        dry_run: values.dry_run,
        max_steps: values.max_steps,
        max_cost_usd: values.max_cost_usd,
        input_payload: {
          incident_id: values.incident_id,
          service: values.service,
          severity: values.severity,
          title: values.title,
          summary: values.summary,
          channel: values.channel,
          jira_project: values.jira_project,
        },
      });
      router.push(`/runs/${created.id}`);
    } catch (err) {
      setSubmitError(err instanceof Error ? err.message : "Failed to launch workflow run");
    }
  };

  if (!user || !canActAs("operator")) {
    return (
      <main className="min-h-screen bg-[#FF4D00] text-black pt-28 px-6">
        <div className="max-w-3xl mx-auto bg-black text-white border-2 border-black p-8 font-brutal-mono text-sm">
          <div className="text-[#FF4D00] font-bold mb-2">RBAC GUARD // OPERATOR+ REQUIRED</div>
          <p>
            {user
              ? `Signed in as ${user.role.toUpperCase()}. Launching runs requires Operator or Admin permissions.`
              : "Please sign in with an Operator or Admin account to launch workflow runs."}
          </p>
        </div>
      </main>
    );
  }

  return (
    <main className="min-h-screen bg-[#FF4D00] text-black pt-28 pb-16 px-6 md:px-10">
      <div className="max-w-4xl mx-auto bg-white border-2 border-black">
        <div className="p-6 md:p-8 border-b-2 border-black bg-black text-white">
          <div className="font-brutal-mono text-xs text-[#FF4D00] uppercase">
            [ OPS-14 // STRUCTURED RUN LAUNCHER ]
          </div>
          <h1 className="font-brutal-display text-4xl md:text-5xl mt-1">
            LAUNCH BOUNDED CREW RUN
          </h1>
        </div>

        <form onSubmit={handleSubmit(onSubmit)} className="p-6 md:p-8 space-y-6 font-brutal-mono text-xs">
          {submitError && (
            <div className="bg-black text-[#FF4D00] p-4 border-2 border-black">
              ERROR: {submitError}
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
            <div>
              <label className="block font-bold uppercase mb-1">WORKFLOW TEMPLATE</label>
              <select
                {...register("workflow_id")}
                className="w-full border-2 border-black bg-white px-3 py-2.5"
              >
                {workflows.length > 0 ? (
                  workflows.map((wf) => (
                    <option key={wf.workflow_id} value={wf.workflow_id}>
                      {wf.name} ({wf.active_prompt_version})
                    </option>
                  ))
                ) : (
                  <option value="incident_triage">Incident Triage &amp; Summary (v1.1.0)</option>
                )}
              </select>
            </div>

            <div>
              <label className="block font-bold uppercase mb-1">INCIDENT ID</label>
              <input
                {...register("incident_id")}
                className="w-full border-2 border-black px-3 py-2.5"
              />
              {errors.incident_id && (
                <p className="text-[#FF4D00] bg-black px-2 py-1 mt-1">{errors.incident_id.message}</p>
              )}
            </div>

            <div>
              <label className="block font-bold uppercase mb-1">TARGET SERVICE</label>
              <input {...register("service")} className="w-full border-2 border-black px-3 py-2.5" />
              {errors.service && (
                <p className="text-[#FF4D00] bg-black px-2 py-1 mt-1">{errors.service.message}</p>
              )}
            </div>

            <div>
              <label className="block font-bold uppercase mb-1">SEVERITY</label>
              <select
                {...register("severity")}
                className="w-full border-2 border-black bg-white px-3 py-2.5 uppercase"
              >
                <option value="sev1">SEV1 — CRITICAL</option>
                <option value="sev2">SEV2 — HIGH</option>
                <option value="sev3">SEV3 — MEDIUM</option>
                <option value="sev4">SEV4 — LOW</option>
              </select>
            </div>

            <div className="md:col-span-2">
              <label className="block font-bold uppercase mb-1">INCIDENT TITLE</label>
              <input {...register("title")} className="w-full border-2 border-black px-3 py-2.5" />
              {errors.title && (
                <p className="text-[#FF4D00] bg-black px-2 py-1 mt-1">{errors.title.message}</p>
              )}
            </div>

            <div className="md:col-span-2">
              <label className="block font-bold uppercase mb-1">TELEMETRY SUMMARY / CONTEXT</label>
              <textarea
                rows={3}
                {...register("summary")}
                className="w-full border-2 border-black px-3 py-2.5"
              />
              {errors.summary && (
                <p className="text-[#FF4D00] bg-black px-2 py-1 mt-1">{errors.summary.message}</p>
              )}
            </div>

            <div>
              <label className="block font-bold uppercase mb-1">SLACK CHANNEL</label>
              <input {...register("channel")} className="w-full border-2 border-black px-3 py-2.5" />
            </div>

            <div>
              <label className="block font-bold uppercase mb-1">JIRA PROJECT KEY</label>
              <input {...register("jira_project")} className="w-full border-2 border-black px-3 py-2.5" />
            </div>

            <div>
              <label className="block font-bold uppercase mb-1">MAX STEPS CEILING</label>
              <input
                type="number"
                {...register("max_steps")}
                className="w-full border-2 border-black px-3 py-2.5"
              />
            </div>

            <div>
              <label className="block font-bold uppercase mb-1">MAX COST CEILING (USD)</label>
              <input
                type="number"
                step="0.01"
                {...register("max_cost_usd")}
                className="w-full border-2 border-black px-3 py-2.5"
              />
            </div>
          </div>

          <div className="p-4 border-2 border-black bg-[#FF4D00] flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div>
              <div className="font-bold uppercase">DRY-RUN / SIMULATION MODE</div>
              <div className="text-[11px]">
                Read tools execute normally; write tools (Slack, Jira) are mocked without live mutations.
              </div>
            </div>
            <label className="flex items-center gap-2 cursor-pointer font-bold uppercase bg-black text-white px-4 py-2 rounded-full">
              <input type="checkbox" {...register("dry_run")} className="accent-[#FF4D00]" />
              <span>SIMULATE WRITES</span>
            </label>
          </div>

          <div className="flex justify-end">
            <button
              type="submit"
              disabled={isSubmitting}
              className="px-8 py-3.5 rounded-full bg-black text-white uppercase font-bold hover:scale-105 transition-transform disabled:opacity-50"
            >
              {isSubmitting ? "ENQUEUING RUN..." : "EXECUTE CREW RUN ->"}
            </button>
          </div>
        </form>
      </div>
    </main>
  );
}
