"use client";

import React, { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { zodResolver } from "@hookform/resolvers/zod";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import type { WorkflowConfigResponse } from "@/lib/types";

const CRM_APPS = [
  { id: "twenty_crm", label: "01 // Twenty CRM (GraphQL + REST)" },
  { id: "espocrm", label: "02 // EspoCRM (REST X-Api-Key)" },
  { id: "suitecrm", label: "03 // SuiteCRM (V8 REST + OAuth2)" },
  { id: "frappe_crm", label: "04 // Frappe CRM (REST Token Pair)" },
  { id: "odoo_crm", label: "05 // Odoo Community CRM (JSON-RPC)" },
  { id: "dolibarr_crm", label: "06 // Dolibarr CRM (DOLAPIKEY)" },
  { id: "krayin_crm", label: "07 // Krayin CRM (Laravel REST)" },
  { id: "civicrm", label: "08 // CiviCRM (APIv4 X-Civi-Auth)" },
  { id: "monica_crm", label: "09 // Monica CRM (REST Contacts)" },
  { id: "mautic", label: "10 // Mautic (OAuth2 + Attribution)" },
];

const runLauncherSchema = z.object({
  workflow_id: z.string().min(1),
  incident_id: z.string().max(64).default("INC-402"),
  service: z.string().max(128).default("payments-api"),
  severity: z.enum(["sev1", "sev2", "sev3", "sev4"]).default("sev1"),
  title: z.string().max(256).default("503 surge on checkout authorization"),
  summary: z.string().max(4000).default("Upstream DB connection pool saturation observed after v2.14.8 deployment."),
  channel: z.string().max(128).default("#ops-incidents"),
  jira_project: z.string().max(32).default("OPS"),
  // CRM Lead Ops fields
  crm_app: z.string().default("twenty_crm"),
  lead_email: z.string().default("alex.buyer@northstar.example"),
  full_name: z.string().default("Alex Buyer"),
  company: z.string().default("Northstar Logistics"),
  crm_stage: z.enum(["NEW", "QUALIFIED", "PROPOSAL", "NEGOTIATION", "CLOSED_WON"]).default("QUALIFIED"),
  // Support / Finance / Ecomm / Data / Onboarding shared domain fields
  subject_or_question: z.string().default("Customer onboarding & billing verification"),
  customer_email: z.string().default("customer@northstar.example"),
  amount_usd: z.coerce.number().default(120.0),
  order_or_ticket_id: z.string().default("8421"),
  sql_query: z.string().default("SELECT 1 AS kpi_ready"),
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
    watch,
    setValue,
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
      crm_app: "twenty_crm",
      lead_email: "alex.buyer@northstar.example",
      full_name: "Alex Buyer",
      company: "Northstar Logistics",
      crm_stage: "QUALIFIED",
      subject_or_question: "Customer onboarding & billing verification",
      customer_email: "customer@northstar.example",
      amount_usd: 120.0,
      order_or_ticket_id: "8421",
      sql_query: "SELECT 1 AS kpi_ready",
      dry_run: dryRunMode,
      max_steps: 12,
      max_cost_usd: 1.0,
    },
  });

  const selectedWorkflow = watch("workflow_id");

  useEffect(() => {
    if (!user) return;
    api
      .listWorkflows()
      .then(setWorkflows)
      .catch(() => {});
  }, [user]);

  const buildWorkflowInputPayload = (values: RunLauncherForm): Record<string, unknown> => {
    switch (values.workflow_id) {
      case "crm_lead_ops":
        return {
          crm_app: values.crm_app,
          lead_email: values.lead_email,
          full_name: values.full_name,
          company: values.company,
          source: "ops_console",
          stage: values.crm_stage,
        };
      case "support_triage":
        return {
          ticket_id: values.order_or_ticket_id || "TKT-101",
          conversation_id: 1,
          customer_email: values.customer_email,
          subject: values.subject_or_question,
          message: values.summary,
          channel: values.channel || "#support-triage",
        };
      case "finance_ops":
        return {
          client_id: values.company || "cli-100",
          invoice_ref: values.order_or_ticket_id || "INV-2026-001",
          amount_usd: Number(values.amount_usd) || 250,
          notes: values.subject_or_question,
        };
      case "ecommerce_refund_ops":
        return {
          order_id: Number.parseInt(values.order_or_ticket_id, 10) || 8421,
          customer_email: values.customer_email,
          amount_usd: Number(values.amount_usd) || 49.99,
          reason: values.subject_or_question,
        };
      case "data_ops":
        return {
          question: values.subject_or_question,
          sql_query: values.sql_query || "SELECT 1 AS ok",
          metabase_card_id: 1,
        };
      case "onboarding_ops":
        return {
          customer_email: values.customer_email,
          customer_name: values.full_name,
          template_id: 1,
          workspace_slug: "ops-crew",
          project_id: "proj-onboarding",
        };
      default:
        return {
          incident_id: values.incident_id,
          service: values.service,
          severity: values.severity,
          title: values.title,
          summary: values.summary,
          channel: values.channel,
          jira_project: values.jira_project,
        };
    }
  };

  const onSubmit = async (values: RunLauncherForm) => {
    setSubmitError(null);
    try {
      if (values.workflow_id === "incident_triage") {
        if (!/^[A-Za-z0-9_-]{2,64}$/.test(values.incident_id)) {
          setSubmitError("Incident ID must be 2-64 chars (alphanumeric, hyphens, underscores).");
          return;
        }
      }
      const created = await api.createRun({
        workflow_id: values.workflow_id,
        dry_run: values.dry_run,
        max_steps: values.max_steps,
        max_cost_usd: values.max_cost_usd,
        input_payload: buildWorkflowInputPayload(values),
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
                name="workflow_id"
                value={selectedWorkflow}
                onChange={(e) =>
                  setValue("workflow_id", e.target.value, {
                    shouldValidate: true,
                    shouldDirty: true,
                  })
                }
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

            {selectedWorkflow === "incident_triage" && (
              <>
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
              </>
            )}

            {selectedWorkflow === "crm_lead_ops" && (
              <>
                <div>
                  <label className="block font-bold uppercase mb-1">TARGET FREE CRM SYSTEM (CAT 01)</label>
                  <select
                    {...register("crm_app")}
                    className="w-full border-2 border-black bg-white px-3 py-2.5"
                  >
                    {CRM_APPS.map((crm) => (
                      <option key={crm.id} value={crm.id}>
                        {crm.label}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="block font-bold uppercase mb-1">LEAD EMAIL</label>
                  <input
                    type="email"
                    {...register("lead_email")}
                    className="w-full border-2 border-black px-3 py-2.5"
                  />
                </div>

                <div>
                  <label className="block font-bold uppercase mb-1">CONTACT FULL NAME</label>
                  <input {...register("full_name")} className="w-full border-2 border-black px-3 py-2.5" />
                </div>

                <div>
                  <label className="block font-bold uppercase mb-1">COMPANY NAME</label>
                  <input {...register("company")} className="w-full border-2 border-black px-3 py-2.5" />
                </div>

                <div>
                  <label className="block font-bold uppercase mb-1">PIPELINE STAGE</label>
                  <select
                    {...register("crm_stage")}
                    className="w-full border-2 border-black bg-white px-3 py-2.5"
                  >
                    <option value="NEW">NEW</option>
                    <option value="QUALIFIED">QUALIFIED</option>
                    <option value="PROPOSAL">PROPOSAL</option>
                    <option value="NEGOTIATION">NEGOTIATION</option>
                    <option value="CLOSED_WON">CLOSED_WON</option>
                  </select>
                </div>
              </>
            )}

            {selectedWorkflow !== "incident_triage" && selectedWorkflow !== "crm_lead_ops" && (
              <>
                <div>
                  <label className="block font-bold uppercase mb-1">CUSTOMER / CLIENT EMAIL</label>
                  <input {...register("customer_email")} className="w-full border-2 border-black px-3 py-2.5" />
                </div>
                <div>
                  <label className="block font-bold uppercase mb-1">REFERENCE ID (TICKET / ORDER / INVOICE)</label>
                  <input {...register("order_or_ticket_id")} className="w-full border-2 border-black px-3 py-2.5" />
                </div>
                <div>
                  <label className="block font-bold uppercase mb-1">COMPANY / CLIENT ID</label>
                  <input {...register("company")} className="w-full border-2 border-black px-3 py-2.5" />
                </div>
                <div>
                  <label className="block font-bold uppercase mb-1">AMOUNT (USD)</label>
                  <input type="number" step="0.01" {...register("amount_usd")} className="w-full border-2 border-black px-3 py-2.5" />
                </div>
                <div className="md:col-span-2">
                  <label className="block font-bold uppercase mb-1">SUBJECT / QUESTION / REASON</label>
                  <input {...register("subject_or_question")} className="w-full border-2 border-black px-3 py-2.5" />
                </div>
                {selectedWorkflow === "data_ops" && (
                  <div className="md:col-span-2">
                    <label className="block font-bold uppercase mb-1">READ-ONLY SQL QUERY</label>
                    <input {...register("sql_query")} className="w-full border-2 border-black px-3 py-2.5" />
                  </div>
                )}
              </>
            )}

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
