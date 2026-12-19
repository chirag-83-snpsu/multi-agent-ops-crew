"use client";

import React, { useState } from "react";
import { ArrowUpRight } from "lucide-react";

interface CrewNodeSpec {
  index: string;
  title: string;
  tags: string[];
  allowedTools: string[];
  guardrails: string[];
  contract: string;
}

const CREW_NODES: CrewNodeSpec[] = [
  {
    index: "01",
    title: "PLANNER AGENT",
    tags: ["READ-ONLY TOOLS", "JSON PLAN", "STEP BUDGET"],
    allowedTools: ["fetch_incident_logs", "get_service_metrics"],
    guardrails: [
      "Strictly read-only; write tools raise ToolPolicyError",
      "Max 6 tasks per ExecutionPlan",
      "Pre-call max_steps & max_cost_usd check enforced",
    ],
    contract: `ExecutionPlan { incident_summary: str, tasks: list[PlanTask(min=1, max=6)], rationale: str, extra="forbid" }`,
  },
  {
    index: "02",
    title: "EXECUTOR NODE",
    tags: ["TYPED GATEWAY", "IDEMPOTENCY", "DRY-RUN SWITCH"],
    allowedTools: ["fetch_incident_logs", "get_service_metrics", "fetch_external_reference", "post_slack_alert (staged)", "create_jira_ticket (staged)"],
    guardrails: [
      "SSRF guard blocks 169.254.169.254, 127.0.0.1, RFC1918 & unapproved domains",
      "Dry-Run returns deterministic simulation receipts without external I/O",
      "Live write actions staged behind HITL gate; never mutated unapproved",
    ],
    contract: `CrewRunState.execution_results + pending_writes (validated via Pydantic v2)`,
  },
  {
    index: "03",
    title: "VERIFIER CRITIC",
    tags: ["PYDANTIC V2", "3X BACKOFF", "POLICY CHECK"],
    allowedTools: ["fetch_incident_logs", "get_service_metrics", "check_policy_rules"],
    guardrails: [
      "Audits outputs against schema & prompt-injection signatures",
      "Bounded retry routing (max_retries=3) back to Executor",
      "Automatic LiteLLM fallback on 429/5xx outages",
    ],
    contract: `VerificationVerdict { verdict: "PASS" | "RETRY" | "ESCALATE", feedback: str, policy_violations: list[str] }`,
  },
  {
    index: "04",
    title: "HITL APPROVAL",
    tags: ["WAITING_APPROVAL", "SHA-256 TOCTOU", "60M SLA TIMER"],
    allowedTools: ["interrupt_before(notifier)", "ARQ expire_approval_job"],
    guardrails: [
      "Computes canonical SHA-256 payload_hash prior to pause",
      "Aborts execution if payload mutates after human approval (TOCTOU)",
      "Configurable SLA watchdog (default 60m) transitions expired runs to CANCELLED",
    ],
    contract: `Approval { target_system, proposed_payload, payload_hash, risk_level, expires_at }`,
  },
  {
    index: "05",
    title: "NOTIFIER & TRACE",
    tags: ["LANGFUSE", "PII SCRUBBER", "AUDIT EVENTS"],
    allowedTools: ["post_slack_alert", "create_jira_ticket"],
    guardrails: [
      "Redis SETNX idempotency key (run_id:step_id:tool_name, 24h TTL)",
      "Pre-persistence redaction strips keys, Bearer tokens, emails & SSNs",
      "Append-only PostgreSQL audit_events (INSERT/SELECT only)",
    ],
    contract: `NotifierSummary { headline, root_cause, recommended_actions, deliveries }`,
  },
];

export function CrewDrawerList() {
  const [openIndex, setOpenIndex] = useState<string | null>("01");

  return (
    <section className="bg-black text-white border-b-2 border-black max-w-full overflow-x-hidden">
      <div className="px-6 md:px-10 py-6 border-b border-white/20 flex flex-wrap items-center justify-between gap-3">
        <h2 className="font-brutal-display text-3xl md:text-5xl text-white">
          THE BRIGADE ARCHITECTURE
        </h2>
        <span className="font-brutal-mono text-[11px] sm:text-xs text-[#FF4D00] uppercase pr-2">
          [ CLICK ROW TO INSPECT GUARDRAILS &amp; CONTRACT ]
        </span>
      </div>

      <div>
        {CREW_NODES.map((node) => {
          const isOpen = openIndex === node.index;
          return (
            <div key={node.index} className="border-b border-white/20">
              <button
                type="button"
                onClick={() => setOpenIndex(isOpen ? null : node.index)}
                className="service-row w-full text-left px-6 md:px-10 py-7 flex flex-col md:flex-row md:items-center justify-between gap-4"
              >
                <div className="flex items-center gap-6">
                  <span className="font-brutal-mono text-2xl md:text-3xl font-bold text-[#FF4D00]">
                    {node.index}
                  </span>
                  <span className="service-title font-brutal-display text-3xl md:text-5xl text-white">
                    {node.title}
                  </span>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {node.tags.map((tag) => (
                    <span
                      key={tag}
                      className="font-brutal-mono text-[11px] uppercase px-3 py-1 rounded-full border border-white/40 text-white"
                    >
                      {tag}
                    </span>
                  ))}
                  <ArrowUpRight
                    className={`service-arrow w-7 h-7 text-[#FF4D00] ml-2 ${
                      isOpen ? "opacity-100 rotate-45" : ""
                    }`}
                  />
                </div>
              </button>

              {isOpen && (
                <div className="mx-6 md:mx-10 mb-6 p-6 border-2 border-[#FF4D00] bg-black grid grid-cols-1 lg:grid-cols-3 gap-6 font-brutal-mono text-xs">
                  <div>
                    <div className="text-[#FF4D00] font-bold uppercase mb-2">
                      SCOPED TOOL ALLOW-LIST
                    </div>
                    <ul className="space-y-1 text-white/90">
                      {node.allowedTools.map((t) => (
                        <li key={t}>• {t}</li>
                      ))}
                    </ul>
                  </div>
                  <div>
                    <div className="text-[#FF4D00] font-bold uppercase mb-2">
                      DETERMINISTIC GUARDRAILS
                    </div>
                    <ul className="space-y-1 text-white/90">
                      {node.guardrails.map((g) => (
                        <li key={g}>• {g}</li>
                      ))}
                    </ul>
                  </div>
                  <div>
                    <div className="text-[#FF4D00] font-bold uppercase mb-2">
                      PYDANTIC V2 DATA CONTRACT
                    </div>
                    <pre className="p-3 border border-white/30 bg-black text-[#FF4D00] whitespace-pre-wrap break-words">
                      {node.contract}
                    </pre>
                  </div>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
}
