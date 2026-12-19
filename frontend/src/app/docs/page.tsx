import React from "react";
import Link from "next/link";

export default function DocsPage() {
  return (
    <main className="min-h-screen bg-[#FF4D00] text-black pt-28 pb-16 px-6 md:px-10 space-y-8">
      <div className="bg-black text-white p-8 border-2 border-black flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="font-brutal-mono text-xs text-[#FF4D00] uppercase">
            [ SYSTEM DOCUMENTATION // PRD V1.1 · TRD V1.0 · SECURITY V1.1 ]
          </div>
          <h1 className="font-brutal-display text-4xl md:text-6xl mt-1">
            ARCHITECTURE &amp; OPS RUNBOOKS
          </h1>
        </div>
        <Link
          href="/"
          className="px-5 py-2.5 rounded-full bg-[#FF4D00] text-black font-brutal-mono text-xs uppercase font-bold"
        >
          &lt;- BACK TO CONSOLE
        </Link>
      </div>

      <section id="architecture" className="bg-white border-2 border-black p-6 md:p-8 space-y-4 font-brutal-mono text-xs">
        <h2 className="font-brutal-display text-3xl">6-LAYER DETERMINISTIC CONTROL STACK</h2>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {[
            { layer: "01 // TRIGGERS", detail: "Next.js Ops Console, Signed Webhooks (HMAC-SHA256), ARQ Cron" },
            { layer: "02 // CONTROL PLANE", detail: "FastAPI, Pydantic v2 (extra=forbid), PyJWT + Argon2id RBAC, SSE Tickets" },
            { layer: "03 // QUEUE & WORKERS", detail: "Redis 7 + ARQ worker pool, concurrency quotas, 60m SLA watchdog" },
            { layer: "04 // ORCHESTRATOR", detail: "LangGraph 4-node graph (Planner -> Executor -> Verifier -> HITL -> Notifier)" },
            { layer: "05 // SAFETY GATEWAYS", detail: "Typed ToolGateway (SSRF block, SETNX idempotency, Dry-Run) + LiteLLM router" },
            { layer: "06 // PERSISTENCE", detail: "PostgreSQL 16 checkpoints, append-only audit_events, Langfuse/OTel" },
          ].map((item) => (
            <div key={item.layer} className="border-2 border-black p-4">
              <div className="font-bold text-[#FF4D00] bg-black px-2 py-1 inline-block mb-2">
                {item.layer}
              </div>
              <p>{item.detail}</p>
            </div>
          ))}
        </div>
      </section>

      <section id="security" className="bg-black text-white border-2 border-black p-6 md:p-8 space-y-4 font-brutal-mono text-xs">
        <h2 className="font-brutal-display text-3xl text-[#FF4D00]">
          SIGNED WEBHOOKS &amp; SECURITY GUARANTEES
        </h2>
        <p>
          External triggers to <code className="text-[#FF4D00]">POST /api/v1/webhooks/&#123;provider&#125;</code>{" "}
          (<code>pagerduty</code>, <code>github</code>, <code>slack</code>) require:
        </p>
        <ul className="space-y-1 text-white/90">
          <li>• <code>X-Timestamp</code>: Unix epoch seconds within ±300 seconds</li>
          <li>• <code>X-Signature-256</code>: <code>sha256=&lt;hex&gt;</code> HMAC over <code>&quot;&#123;timestamp&#125;.&#123;raw_body&#125;&quot;</code></li>
          <li>• Payload size strictly ≤ 256 KB (413 otherwise)</li>
          <li>• Every live write action pauses at <code>WAITING_APPROVAL</code> with SHA-256 TOCTOU <code>payload_hash</code> verification</li>
        </ul>
        <pre className="p-4 border border-white/30 text-[#FF4D00] overflow-auto">
{`# Python example to sign and trigger a PagerDuty incident webhook
import hashlib, hmac, time, httpx

body = b'{"incident_id":"INC-402","service":"payments-api","severity":"sev1","title":"503 storm","summary":"DB pool saturated"}'
ts = str(int(time.time()))
sig = hmac.new(b"CHANGE_ME_PAGERDUTY_SECRET", f"{ts}.".encode() + body, hashlib.sha256).hexdigest()

httpx.post(
    "http://localhost:8000/api/v1/webhooks/pagerduty",
    content=body,
    headers={"X-Timestamp": ts, "X-Signature-256": f"sha256={sig}", "Content-Type": "application/json"},
)`}
        </pre>
      </section>
    </main>
  );
}
