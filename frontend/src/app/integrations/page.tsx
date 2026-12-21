"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import type {
  ConnectorCatalogEntry,
  ConnectorTestResult,
  TenantConnectorInstance,
} from "@/lib/types";

const CATEGORY_LABELS: Record<number, string> = {
  1: "01 // CRM & Sales",
  2: "02 // Comms & HITL",
  3: "03 // Support & Helpdesk",
  4: "04 // DevOps & CI/CD",
  5: "05 // Observability",
  6: "06 // PM & Knowledge",
  7: "07 // Finance & Billing",
  8: "08 // E-Commerce & Ops",
  9: "09 // Data, SQL & BI",
  10: "10 // Contracts, HR & Intel",
};

const CATEGORY_DEFAULT_WORKFLOW: Record<number, string> = {
  1: "crm_lead_ops",
  2: "incident_triage",
  3: "support_triage",
  4: "incident_triage",
  5: "incident_triage",
  6: "incident_triage",
  7: "finance_ops",
  8: "ecommerce_refund_ops",
  9: "data_ops",
  10: "onboarding_ops",
};

const WORKFLOW_OPTIONS = [
  { id: "crm_lead_ops", label: "CRM Lead Enrichment & Routing (Cat 01)" },
  { id: "support_triage", label: "Customer Support & Helpdesk Triage (Cat 03)" },
  { id: "incident_triage", label: "Incident Triage & Ops Alerts (Cat 02/04/05/06)" },
  { id: "finance_ops", label: "Finance & Invoice Reconciliation (Cat 07)" },
  { id: "ecommerce_refund_ops", label: "E-Commerce Order & Refund Ops (Cat 08)" },
  { id: "data_ops", label: "Data, SQL & BI Analytics Ops (Cat 09)" },
  { id: "onboarding_ops", label: "Contracts, Scheduling & Onboarding (Cat 10)" },
];

export default function IntegrationsDirectoryPage() {
  const { user } = useAuth();
  const [catalog, setCatalog] = useState<ConnectorCatalogEntry[]>([]);
  const [instances, setInstances] = useState<TenantConnectorInstance[]>([]);
  const [categoryFilter, setCategoryFilter] = useState<number | "all">("all");
  const [waveFilter, setWaveFilter] = useState<number | "all">("all");
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [selectedApp, setSelectedApp] = useState<ConnectorCatalogEntry | null>(null);
  const [manifestModalApp, setManifestModalApp] = useState<ConnectorCatalogEntry | null>(null);
  const [showGenerator, setShowGenerator] = useState(false);

  // Configure instance form state
  const [instanceSlug, setInstanceSlug] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [apiToken, setApiToken] = useState("");
  const [webhookSecret, setWebhookSecret] = useState("");
  const [allowInternal, setAllowInternal] = useState(true);
  const [dryRunDefault, setDryRunDefault] = useState(true);
  const [targetWorkflow, setTargetWorkflow] = useState("incident_triage");
  const [credUsername, setCredUsername] = useState("");
  const [credApiSecret, setCredApiSecret] = useState("");
  const [credClientId, setCredClientId] = useState("");
  const [credClientSecret, setCredClientSecret] = useState("");
  const [credExtraDb, setCredExtraDb] = useState("");

  // Manifest generator form state
  const [genId, setGenId] = useState("custom_oss_app");
  const [genName, setGenName] = useState("Custom OSS App");
  const [genCategory, setGenCategory] = useState(1);
  const [genProtocol, setGenProtocol] = useState<"rest" | "graphql" | "mcp" | "sql">("rest");
  const [generatedManifest, setGeneratedManifest] = useState<Record<string, unknown> | null>(null);

  const loadData = useCallback(async () => {
    if (!user) {
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const cat = await api.listConnectorCatalog();
      setCatalog(cat);
      if (user.role === "admin") {
        const inst = await api.listConnectorInstances();
        setInstances(inst);
      }
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Failed to load 100-app catalog");
    } finally {
      setLoading(false);
    }
  }, [user]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return catalog.filter((item) => {
      if (categoryFilter !== "all" && item.category_number !== categoryFilter) return false;
      if (waveFilter !== "all" && item.wave !== waveFilter) return false;
      if (
        q &&
        !item.name.toLowerCase().includes(q) &&
        !item.use_case.toLowerCase().includes(q) &&
        !item.replaces_saas.toLowerCase().includes(q) &&
        !item.connector_id.toLowerCase().includes(q)
      ) {
        return false;
      }
      return true;
    });
  }, [catalog, categoryFilter, waveFilter, search]);

  const openConfigureModal = (app: ConnectorCatalogEntry) => {
    setSelectedApp(app);
    setInstanceSlug(`${app.connector_id.replace(/_/g, "-")}-prod`);
    setDisplayName(`${app.name} (Self-Hosted)`);
    setBaseUrl("");
    setApiToken("");
    setWebhookSecret("");
    setAllowInternal(true);
    setDryRunDefault(true);
    setTargetWorkflow(CATEGORY_DEFAULT_WORKFLOW[app.category_number] || "incident_triage");
    setCredUsername("");
    setCredApiSecret("");
    setCredClientId("");
    setCredClientSecret("");
    setCredExtraDb("");
  };

  const handleCreateInstance = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedApp) return;
    try {
      const credentials: Record<string, string> = {};
      if (apiToken) {
        credentials.token = apiToken;
        credentials.api_key = apiToken;
      }
      if (credUsername) credentials.username = credUsername;
      if (credApiSecret) {
        credentials.api_secret = credApiSecret;
        credentials.password = credApiSecret;
      }
      if (credClientId) credentials.client_id = credClientId;
      if (credClientSecret) credentials.client_secret = credClientSecret;
      if (credExtraDb) credentials.database = credExtraDb;

      await api.createConnectorInstance({
        connector_id: selectedApp.connector_id,
        instance_slug: instanceSlug,
        display_name: displayName,
        base_url: baseUrl,
        is_enabled: true,
        dry_run_default: dryRunDefault,
        allow_internal_service: allowInternal,
        credentials,
        webhook_secret_current: webhookSecret,
        target_workflow_id: targetWorkflow,
      });
      setStatusMsg(`Connected ${selectedApp.name} as '${instanceSlug}' (encrypted in Vault).`);
      setSelectedApp(null);
      await loadData();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Failed to save connector instance");
    }
  };

  const handleTestInstance = async (inst: TenantConnectorInstance) => {
    try {
      const res: ConnectorTestResult = await api.testConnectorInstance(inst.id);
      setStatusMsg(
        `[${res.instance_slug}] ${res.ok ? "HEALTHY" : "BLOCKED"} (${res.mode}): ${res.detail}`
      );
      await loadData();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Health check failed");
    }
  };

  const handleToggleDryRun = async (inst: TenantConnectorInstance) => {
    try {
      await api.updateConnectorInstance(inst.id, { dry_run_default: !inst.dry_run_default });
      setStatusMsg(`Updated Dry-Run default for ${inst.instance_slug}.`);
      await loadData();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Failed to update instance");
    }
  };

  const handleDeleteInstance = async (inst: TenantConnectorInstance) => {
    try {
      await api.deleteConnectorInstance(inst.id);
      setStatusMsg(`Removed connector instance ${inst.instance_slug}.`);
      await loadData();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Failed to delete instance");
    }
  };

  const handleGenerateManifest = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const manifest = await api.generateConnectorManifest({
        connector_id: genId,
        name: genName,
        category_number: genCategory,
        category_name: CATEGORY_LABELS[genCategory] || "Custom Self-Hosted",
        license: "MIT (100% Free OSS)",
        protocol: genProtocol,
        auth_scheme: "bearer",
      });
      setGeneratedManifest(manifest);
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Manifest generation failed");
    }
  };

  const handleImportManifest = async () => {
    if (!generatedManifest) return;
    try {
      const imported = await api.importConnectorManifest(generatedManifest);
      setStatusMsg(`Imported & compiled '${imported.name}' into Typed Tool Gateway.`);
      setShowGenerator(false);
      setGeneratedManifest(null);
      await loadData();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Manifest import failed");
    }
  };

  if (!user) {
    return (
      <main className="min-h-screen bg-[#FF4D00] text-black pt-28 px-6 pb-20">
        <div className="max-w-3xl mx-auto bg-black text-white p-8 border-2 border-black font-brutal-mono text-xs space-y-4">
          <div>SIGN IN REQUIRED TO EXPLORE THE 100 FREE OSS INTEGRATIONS DIRECTORY.</div>
          <Link
            href="/login"
            className="inline-block bg-[#FF4D00] text-black px-5 py-2 font-bold uppercase"
          >
            GO TO LOGIN
          </Link>
        </div>
      </main>
    );
  }

  return (
    <main className="min-h-screen bg-[#FF4D00] text-black pt-28 pb-24 px-4 md:px-10">
      <div className="max-w-7xl mx-auto space-y-8">
        {/* Header */}
        <div className="flex flex-wrap items-end justify-between gap-4 border-b-4 border-black pb-6">
          <div>
            <div className="font-brutal-mono text-xs uppercase font-bold tracking-widest">
              OPS//CREW // ZERO SAAS LOCK-IN ECOSYSTEM
            </div>
            <h1 className="font-brutal-display text-4xl md:text-6xl leading-none mt-1">
              100 FREE OSS INTEGRATIONS
            </h1>
            <p className="font-brutal-mono text-xs mt-2 max-w-2xl">
              100% open-source & free-forever customer apps wired through the Typed MCP Tool Gateway
              with G-01 SSRF Policy, Redis SETNX Idempotency, Dry-Run Simulation, & SHA-256 HITL.
            </p>
          </div>
          {user.role === "admin" && (
            <button
              type="button"
              onClick={() => setShowGenerator(true)}
              className="bg-black text-white border-2 border-black px-5 py-3 font-brutal-mono text-xs uppercase font-bold hover:bg-white hover:text-black transition-colors"
            >
              + 2-MIN MANIFEST GENERATOR
            </button>
          )}
        </div>

        {/* KPI Strip */}
        <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
          {[
            { label: "CATALOG APPS", val: String(catalog.length) },
            {
              label: "WAVE 1 // CORE",
              val: String(catalog.filter((c) => c.wave === 1).length),
            },
            {
              label: "WAVE 2 // SUITE",
              val: String(catalog.filter((c) => c.wave === 2).length),
            },
            {
              label: "WAVE 3 // MANIFEST",
              val: String(catalog.filter((c) => c.wave === 3).length),
            },
            {
              label: "VAULT INSTANCES",
              val: String(instances.length),
            },
          ].map((kpi) => (
            <div key={kpi.label} className="bg-black text-white border-2 border-black p-4">
              <div className="font-brutal-mono text-[10px] text-[#FF4D00] uppercase">
                {kpi.label}
              </div>
              <div className="font-brutal-display text-3xl mt-1">{kpi.val}</div>
            </div>
          ))}
        </div>

        {statusMsg && (
          <div className="bg-black text-[#FF4D00] border-2 border-black px-4 py-3 font-brutal-mono text-xs flex items-center justify-between">
            <span>{statusMsg}</span>
            <button
              type="button"
              onClick={() => setStatusMsg(null)}
              className="text-white underline ml-4"
            >
              DISMISS
            </button>
          </div>
        )}

        {/* Admin Vault Instances */}
        {user.role === "admin" && instances.length > 0 && (
          <section className="bg-white border-2 border-black p-5 space-y-4">
            <div className="flex items-center justify-between border-b-2 border-black pb-2">
              <h2 className="font-brutal-display text-2xl">CONFIGURED VAULT INSTANCES</h2>
              <span className="font-brutal-mono text-[11px] uppercase">
                CREDENTIALS ENCRYPTED AT REST // NEVER EXPOSED TO LLM
              </span>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {instances.map((inst) => (
                <div
                  key={inst.id}
                  className="border-2 border-black p-4 bg-[#FFF5EF] flex flex-col justify-between gap-3"
                >
                  <div>
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-brutal-display text-lg">{inst.display_name}</span>
                      <span className="font-brutal-mono text-[10px] px-2 py-0.5 bg-black text-white uppercase">
                        {inst.last_health_status}
                      </span>
                    </div>
                    <div className="font-brutal-mono text-[11px] mt-1">
                      SLUG: <strong>{inst.instance_slug}</strong> · WORKFLOW:{" "}
                      <strong>{inst.target_workflow_id}</strong>
                    </div>
                    <div className="font-brutal-mono text-[11px] text-black/75 truncate">
                      URL: {inst.base_url || "(Deterministic Sandbox Mode)"}
                    </div>
                    <div className="font-brutal-mono text-[10px] mt-1">
                      WEBHOOK: <code>/api/v1/webhooks/{inst.instance_slug}</code>{" "}
                      {inst.has_webhook_secret ? "(HMAC ACTIVE)" : "(NO HMAC SECRET)"}
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      onClick={() => handleTestInstance(inst)}
                      className="px-3 py-1.5 bg-black text-white font-brutal-mono text-[11px] uppercase hover:bg-[#FF4D00] hover:text-black transition-colors"
                    >
                      TEST + SSRF CHECK
                    </button>
                    <button
                      type="button"
                      onClick={() => handleToggleDryRun(inst)}
                      className="px-3 py-1.5 border-2 border-black font-brutal-mono text-[11px] uppercase bg-white"
                    >
                      DRY-RUN: {inst.dry_run_default ? "ON" : "OFF"}
                    </button>
                    <button
                      type="button"
                      onClick={() => handleDeleteInstance(inst)}
                      className="px-3 py-1.5 border-2 border-black font-brutal-mono text-[11px] uppercase hover:bg-black hover:text-white"
                    >
                      DELETE
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </section>
        )}

        {/* Filter Bar */}
        <section className="bg-black text-white border-2 border-black p-4 flex flex-wrap items-center gap-3">
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search 100 OSS apps, replaced SaaS (e.g. Zendesk, Jira), or use case..."
            className="flex-1 min-w-[240px] bg-white text-black px-3 py-2 font-brutal-mono text-xs border-2 border-white focus:outline-none"
          />
          <select
            value={categoryFilter}
            onChange={(e) =>
              setCategoryFilter(e.target.value === "all" ? "all" : Number(e.target.value))
            }
            className="bg-white text-black px-3 py-2 font-brutal-mono text-xs"
          >
            <option value="all">ALL 10 CATEGORIES</option>
            {Object.entries(CATEGORY_LABELS).map(([k, label]) => (
              <option key={k} value={k}>
                {label}
              </option>
            ))}
          </select>
          <select
            value={waveFilter}
            onChange={(e) =>
              setWaveFilter(e.target.value === "all" ? "all" : Number(e.target.value))
            }
            className="bg-white text-black px-3 py-2 font-brutal-mono text-xs"
          >
            <option value="all">ALL WAVES (100)</option>
            <option value="1">WAVE 1 // CORE</option>
            <option value="2">WAVE 2 // BUSINESS SUITE</option>
            <option value="3">WAVE 3 // MANIFEST DIR</option>
          </select>
          <div className="font-brutal-mono text-xs text-[#FF4D00] px-2">
            SHOWING {filtered.length} APPS
          </div>
        </section>

        {/* 100-App Catalog Grid */}
        {loading ? (
          <div className="bg-black text-white p-8 font-brutal-mono text-xs">
            LOADING 100 FREE OSS INTEGRATIONS...
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {filtered.map((app) => (
              <article
                key={app.connector_id}
                className="bg-white border-2 border-black p-5 flex flex-col justify-between gap-4 shadow-[4px_4px_0px_#000]"
              >
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <span className="font-brutal-mono text-[11px] bg-black text-[#FF4D00] px-2 py-0.5 font-bold">
                      #{String(app.catalog_number).padStart(2, "0")} · WAVE {app.wave}
                    </span>
                    <span className="font-brutal-mono text-[10px] border border-black px-2 py-0.5 uppercase">
                      {app.protocol}
                    </span>
                  </div>
                  <h3 className="font-brutal-display text-2xl mt-3">{app.name}</h3>
                  <div className="font-brutal-mono text-[10px] uppercase text-black/70 mt-0.5">
                    {CATEGORY_LABELS[app.category_number]} · {app.license}
                  </div>
                  <p className="font-brutal-mono text-xs mt-3 leading-relaxed">{app.use_case}</p>
                  <div className="font-brutal-mono text-[10px] mt-3 pt-2 border-t border-black/20">
                    <div>
                      <strong>AGENTS:</strong> {app.mapped_agents.join(", ")}
                    </div>
                    <div>
                      <strong>GUARDRAILS:</strong> {app.guardrails.join(" · ")}
                    </div>
                    <div>
                      <strong>REPLACES:</strong> {app.replaces_saas}
                    </div>
                    <div>
                      <strong>AUTH:</strong>{" "}
                      {String(app.manifest_json?.auth_scheme || "bearer").toUpperCase()} ·{" "}
                      <strong>PROBE:</strong> {String(app.manifest_json?.healthcheck_path || "/health")}
                    </div>
                  </div>
                </div>

                <div className="flex items-center gap-2 pt-2">
                  {user.role === "admin" && (
                    <button
                      type="button"
                      onClick={() => openConfigureModal(app)}
                      className="flex-1 bg-black text-white px-3 py-2 font-brutal-mono text-[11px] uppercase font-bold hover:bg-[#FF4D00] hover:text-black transition-colors"
                    >
                      {app.configured_count > 0
                        ? `CONNECTED (${app.configured_count})`
                        : "CONFIGURE"}
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => setManifestModalApp(app)}
                    className="border-2 border-black px-3 py-2 font-brutal-mono text-[11px] uppercase hover:bg-black hover:text-white transition-colors"
                  >
                    MANIFEST
                  </button>
                </div>
              </article>
            ))}
          </div>
        )}
      </div>

      {/* Configure Instance Modal */}
      {selectedApp && (
        <div className="fixed inset-0 z-50 bg-black/80 flex items-center justify-center p-4">
          <form
            onSubmit={handleCreateInstance}
            className="bg-white border-4 border-black max-w-lg w-full p-6 space-y-4 max-h-[90vh] overflow-auto"
          >
            <div className="flex items-center justify-between border-b-2 border-black pb-2">
              <h2 className="font-brutal-display text-2xl">CONNECT {selectedApp.name}</h2>
              <button
                type="button"
                onClick={() => setSelectedApp(null)}
                className="font-brutal-mono text-xs underline"
              >
                CLOSE
              </button>
            </div>
            <div className="space-y-3 font-brutal-mono text-xs">
              <div>
                <label className="block font-bold mb-1">INSTANCE SLUG</label>
                <input
                  required
                  value={instanceSlug}
                  onChange={(e) => setInstanceSlug(e.target.value)}
                  className="w-full border-2 border-black px-3 py-2"
                />
              </div>
              <div>
                <label className="block font-bold mb-1">DISPLAY NAME</label>
                <input
                  required
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  className="w-full border-2 border-black px-3 py-2"
                />
              </div>
              <div>
                <label className="block font-bold mb-1">
                  BASE URL (BLANK = DETERMINISTIC SANDBOX)
                </label>
                <input
                  value={baseUrl}
                  onChange={(e) => setBaseUrl(e.target.value)}
                  placeholder="http://chatwoot:3000 or https://crm.yourdomain.com"
                  className="w-full border-2 border-black px-3 py-2"
                />
              </div>
              <div>
                <label className="block font-bold mb-1">API TOKEN / SECRET (ENCRYPTED IN VAULT)</label>
                <input
                  type="password"
                  value={apiToken}
                  onChange={(e) => setApiToken(e.target.value)}
                  placeholder="Stored encrypted; never exposed to LLM prompts"
                  className="w-full border-2 border-black px-3 py-2"
                />
              </div>
              <div>
                <label className="block font-bold mb-1">WEBHOOK HMAC SECRET (OPTIONAL)</label>
                <input
                  type="password"
                  value={webhookSecret}
                  onChange={(e) => setWebhookSecret(e.target.value)}
                  className="w-full border-2 border-black px-3 py-2"
                />
              </div>
              <div>
                <label className="block font-bold mb-1">TARGET WORKFLOW ROUTE</label>
                <select
                  aria-label="Target Workflow Route"
                  value={targetWorkflow}
                  onChange={(e) => setTargetWorkflow(e.target.value)}
                  className="w-full border-2 border-black bg-white px-3 py-2"
                >
                  {WORKFLOW_OPTIONS.map((wf) => (
                    <option key={wf.id} value={wf.id}>
                      {wf.label}
                    </option>
                  ))}
                  <option value="auto">Auto-Classify via C-01 Router</option>
                </select>
              </div>
              <details className="border-2 border-black p-3 bg-black/5">
                <summary className="font-bold cursor-pointer uppercase text-[11px]">
                  EXTRA AUTH CREDENTIALS ({String(selectedApp.manifest_json?.auth_scheme || "bearer").toUpperCase()})
                </summary>
                <div className="grid grid-cols-2 gap-2 mt-3">
                  <input
                    value={credUsername}
                    onChange={(e) => setCredUsername(e.target.value)}
                    placeholder="Username / Email (Basic/Odoo)"
                    className="border-2 border-black px-2 py-1.5 bg-white"
                  />
                  <input
                    type="password"
                    value={credApiSecret}
                    onChange={(e) => setCredApiSecret(e.target.value)}
                    placeholder="API Secret / Password (Frappe)"
                    className="border-2 border-black px-2 py-1.5 bg-white"
                  />
                  <input
                    value={credClientId}
                    onChange={(e) => setCredClientId(e.target.value)}
                    placeholder="OAuth2 Client ID"
                    className="border-2 border-black px-2 py-1.5 bg-white"
                  />
                  <input
                    type="password"
                    value={credClientSecret}
                    onChange={(e) => setCredClientSecret(e.target.value)}
                    placeholder="OAuth2 Client Secret"
                    className="border-2 border-black px-2 py-1.5 bg-white"
                  />
                  <input
                    value={credExtraDb}
                    onChange={(e) => setCredExtraDb(e.target.value)}
                    placeholder="Odoo DB Name (optional)"
                    className="col-span-2 border-2 border-black px-2 py-1.5 bg-white"
                  />
                </div>
              </details>
              <div className="flex items-center gap-4">
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={allowInternal}
                    onChange={(e) => setAllowInternal(e.target.checked)}
                  />
                  <span>TRUSTED DOCKER SERVICE (G-01)</span>
                </label>
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={dryRunDefault}
                    onChange={(e) => setDryRunDefault(e.target.checked)}
                  />
                  <span>DRY-RUN DEFAULT</span>
                </label>
              </div>
            </div>
            <button
              type="submit"
              className="w-full bg-black text-white py-3 font-brutal-mono text-xs uppercase font-bold hover:bg-[#FF4D00] hover:text-black transition-colors"
            >
              SAVE TO CONTROL PLANE VAULT
            </button>
          </form>
        </div>
      )}

      {/* Manifest Viewer Modal */}
      {manifestModalApp && (
        <div className="fixed inset-0 z-50 bg-black/80 flex items-center justify-center p-4">
          <div className="bg-white border-4 border-black max-w-2xl w-full p-6 space-y-4 max-h-[85vh] overflow-auto">
            <div className="flex items-center justify-between border-b-2 border-black pb-2">
              <h2 className="font-brutal-display text-2xl">
                {`${manifestModalApp.name} // connector.manifest.json`}
              </h2>
              <button
                type="button"
                onClick={() => setManifestModalApp(null)}
                className="font-brutal-mono text-xs underline"
              >
                CLOSE
              </button>
            </div>
            <pre className="bg-black text-[#FF4D00] p-4 font-brutal-mono text-[11px] overflow-auto">
              {JSON.stringify(manifestModalApp.manifest_json, null, 2)}
            </pre>
          </div>
        </div>
      )}

      {/* Wave 3 Manifest Generator Modal */}
      {showGenerator && (
        <div className="fixed inset-0 z-50 bg-black/80 flex items-center justify-center p-4">
          <div className="bg-white border-4 border-black max-w-2xl w-full p-6 space-y-4 max-h-[90vh] overflow-auto">
            <div className="flex items-center justify-between border-b-2 border-black pb-2">
              <h2 className="font-brutal-display text-2xl">
                DECLARATIVE CONNECTOR.MANIFEST.JSON GENERATOR
              </h2>
              <button
                type="button"
                onClick={() => setShowGenerator(false)}
                className="font-brutal-mono text-xs underline"
              >
                CLOSE
              </button>
            </div>
            <form onSubmit={handleGenerateManifest} className="grid grid-cols-2 gap-3 font-brutal-mono text-xs">
              <div>
                <label className="block font-bold mb-1">CONNECTOR ID</label>
                <input
                  required
                  value={genId}
                  onChange={(e) => setGenId(e.target.value)}
                  className="w-full border-2 border-black px-3 py-2"
                />
              </div>
              <div>
                <label className="block font-bold mb-1">DISPLAY NAME</label>
                <input
                  required
                  value={genName}
                  onChange={(e) => setGenName(e.target.value)}
                  className="w-full border-2 border-black px-3 py-2"
                />
              </div>
              <div>
                <label className="block font-bold mb-1">CATEGORY</label>
                <select
                  value={genCategory}
                  onChange={(e) => setGenCategory(Number(e.target.value))}
                  className="w-full border-2 border-black px-3 py-2"
                >
                  {Object.entries(CATEGORY_LABELS).map(([k, label]) => (
                    <option key={k} value={k}>
                      {label}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block font-bold mb-1">PROTOCOL</label>
                <select
                  value={genProtocol}
                  onChange={(e) =>
                    setGenProtocol(e.target.value as "rest" | "graphql" | "mcp" | "sql")
                  }
                  className="w-full border-2 border-black px-3 py-2"
                >
                  <option value="rest">REST / OpenAPI</option>
                  <option value="graphql">GraphQL</option>
                  <option value="mcp">Native MCP</option>
                  <option value="sql">Read-Only SQL</option>
                </select>
              </div>
              <button
                type="submit"
                className="col-span-2 bg-black text-white py-2.5 uppercase font-bold hover:bg-[#FF4D00] hover:text-black"
              >
                GENERATE STRICT MANIFEST
              </button>
            </form>
            {generatedManifest && (
              <div className="space-y-3">
                <pre className="bg-black text-[#FF4D00] p-3 font-brutal-mono text-[11px] max-h-60 overflow-auto">
                  {JSON.stringify(generatedManifest, null, 2)}
                </pre>
                <button
                  type="button"
                  onClick={handleImportManifest}
                  className="w-full bg-[#FF4D00] text-black border-2 border-black py-2.5 font-brutal-mono text-xs uppercase font-bold"
                >
                  IMPORT & REGISTER INTO TOOL GATEWAY
                </button>
              </div>
            )}
          </div>
        </div>
      )}
    </main>
  );
}
