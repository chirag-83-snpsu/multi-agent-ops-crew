from typing import Any

from app.tools.connectors.crm import register_crm_tools
from app.tools.connectors.manifest import (
    ConnectorManifest,
    ManifestFieldSpec,
    ManifestToolSpec,
    ManifestWebhookSpec,
    register_manifest,
)
from app.tools.connectors.wave1 import register_wave1_tools

CATEGORY_DEFAULT_WORKFLOW: dict[int, str] = {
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
}

# Real self-hosted API paths, healthcheck endpoints, and authentication schemes
# Tuple: (auth_scheme, healthcheck_path, read_path, write_path)
APP_RUNTIME_PROFILES: dict[str, tuple[str, str, str, str]] = {
    # Cat 01: All 10 Free CRM Apps
    "twenty_crm": ("bearer", "/healthz", "/graphql", "/rest/people"),
    "espocrm": ("api_key_header", "/api/v1/App/user", "/api/v1/Lead", "/api/v1/Lead"),
    "suitecrm": ("oauth2_client_credentials", "/Api/V8/meta/modules", "/Api/V8/module/Leads", "/Api/V8/module"),
    "frappe_crm": ("frappe_token", "/api/method/ping", "/api/resource/CRM Lead", "/api/resource/CRM Lead"),
    "odoo_crm": ("basic", "/web/health", "/jsonrpc", "/jsonrpc"),
    "dolibarr_crm": ("api_key_header", "/api/index.php/status", "/api/index.php/thirdparties", "/api/index.php/thirdparties"),
    "krayin_crm": ("bearer", "/api/v1/leads", "/api/v1/leads", "/api/v1/leads"),
    "civicrm": ("api_key_header", "/civicrm/ajax/api4/System/check", "/civicrm/ajax/api4/Contact/get", "/civicrm/ajax/api4/Contact/create"),
    "monica_crm": ("bearer", "/api/me", "/api/contacts", "/api/contacts"),
    "mautic": ("oauth2_client_credentials", "/api/contacts?limit=1", "/api/contacts", "/api/contacts/new"),
    # Cat 02-10 Core OSS Profiles
    "telegram_bot": ("none", "/getMe", "/getUpdates", "/sendMessage"),
    "mattermost": ("bearer", "/api/v4/system/ping", "/api/v4/channels", "/api/v4/posts"),
    "rocketchat": ("bearer", "/api/v1/info", "/api/v1/channels.list", "/api/v1/chat.postMessage"),
    "matrix_synapse": ("bearer", "/_matrix/client/versions", "/_matrix/client/v3/sync", "/_matrix/client/v3/rooms/{room_id}/send/m.room.message"),
    "zulip": ("basic", "/api/v1/server_settings", "/api/v1/messages", "/api/v1/messages"),
    "ntfy": ("bearer", "/v1/health", "/v1/account", "/"),
    "gotify": ("api_key_header", "/health", "/message", "/message"),
    "listmonk": ("basic", "/api/health", "/api/subscribers", "/api/tx"),
    "chatwoot": ("api_key_header", "/api", "/api/v1/accounts/1/conversations", "/api/v1/accounts/1/conversations/{conversation_id}/messages"),
    "zammad": ("bearer", "/api/v1/tickets?per_page=1", "/api/v1/tickets", "/api/v1/tickets"),
    "freescout": ("api_key_header", "/api/conversations", "/api/conversations", "/api/conversations/{id}/threads"),
    "osticket": ("api_key_header", "/api/tickets.json", "/api/tickets.json", "/api/tickets.json"),
    "discourse": ("api_key_header", "/srv/status", "/latest.json", "/posts.json"),
    "gitlab_ce": ("api_key_header", "/-/health", "/api/v4/projects", "/api/v4/projects/{project_id}/issues"),
    "gitea": ("bearer", "/api/v1/version", "/api/v1/repos/search", "/api/v1/repos/{owner}/{repo}/pulls"),
    "forgejo": ("bearer", "/api/v1/version", "/api/v1/repos/search", "/api/v1/repos/{owner}/{repo}/issues"),
    "jenkins": ("basic", "/api/json", "/api/json", "/job/{job}/build"),
    "coolify": ("bearer", "/api/v1/healthcheck", "/api/v1/applications", "/api/v1/deploy"),
    "argocd": ("bearer", "/healthz", "/api/v1/applications", "/api/v1/applications/{name}/sync"),
    "prometheus": ("none", "/-/healthy", "/api/v1/query_range", "/-/reload"),
    "grafana_oss": ("bearer", "/api/health", "/api/search", "/api/annotations"),
    "grafana_loki": ("none", "/ready", "/loki/api/v1/query_range", "/loki/api/v1/push"),
    "uptime_kuma": ("bearer", "/metrics", "/metrics", "/api/push"),
    "signoz": ("bearer", "/api/v1/health", "/api/v1/services", "/api/v1/rules"),
    "glitchtip": ("bearer", "/_health/", "/api/0/issues/", "/api/0/issues/"),
    "goalert": ("bearer", "/health", "/api/graphql", "/api/graphql"),
    "plane": ("api_key_header", "/api/v1/workspaces/", "/api/v1/workspaces/", "/api/v1/workspaces/"),
    "openproject": ("basic", "/api/v3", "/api/v3/projects", "/api/v3/work_packages"),
    "bookstack": ("api_key_header", "/api/docs", "/api/search", "/api/pages"),
    "nextcloud": ("basic", "/status.php", "/ocs/v2.php/cloud/capabilities", "/remote.php/dav"),
    "invoice_ninja": ("api_key_header", "/api/v1/ping", "/api/v1/invoices", "/api/v1/invoices"),
    "akaunting": ("basic", "/api/ping", "/api/invoices", "/api/invoices"),
    "bigcapital": ("bearer", "/api/health", "/api/sales/invoices", "/api/sales/invoices"),
    "erpnext_accounting": ("frappe_token", "/api/method/ping", "/api/resource/Sales Invoice", "/api/resource/Sales Invoice"),
    "lago": ("bearer", "/health", "/api/v1/invoices", "/api/v1/events"),
    "woocommerce": ("basic", "/wp-json/wc/v3/system_status", "/wp-json/wc/v3/orders", "/wp-json/wc/v3/orders/{order_id}/refunds"),
    "medusajs": ("bearer", "/health", "/admin/orders", "/admin/orders/{id}/refund"),
    "saleor": ("bearer", "/graphql/", "/graphql/", "/graphql/"),
    "inventree": ("bearer", "/api/", "/api/stock/", "/api/order/po/"),
    "karrio": ("api_key_header", "/health", "/v1/trackers", "/v1/shipments"),
    "metabase": ("api_key_header", "/api/health", "/api/card", "/api/card/{card_id}/query"),
    "apache_superset": ("bearer", "/health", "/api/v1/chart/", "/api/v1/chart/{id}/data/"),
    "nocodb": ("api_key_header", "/api/v1/health", "/api/v2/tables", "/api/v2/tables"),
    "baserow": ("bearer", "/api/_health/", "/api/database/rows/table/{id}/", "/api/database/rows/table/{id}/"),
    "apache_airflow": ("basic", "/health", "/api/v1/dags", "/api/v1/dags/{dag_id}/dagRuns"),
    "matomo": ("query_key", "/index.php?module=API&method=API.getMatomoVersion&format=JSON", "/index.php", "/index.php"),
    "calcom": ("bearer", "/api/health", "/api/v1/bookings", "/api/v1/bookings"),
    "docuseal": ("api_key_header", "/api/templates", "/api/templates", "/api/submissions"),
    "documenso": ("bearer", "/api/v1/documents", "/api/v1/documents", "/api/v1/documents"),
    "formbricks": ("api_key_header", "/api/v1/management/surveys", "/api/v1/management/responses", "/api/v1/management/surveys"),
    "horilla_hrms": ("bearer", "/api/v1/employee/employees/", "/api/v1/employee/employees/", "/api/v1/payroll/"),
}

CATEGORIES: dict[int, tuple[str, str]] = {
    1: ("CRM, Sales & Lead Automation", "Salesforce, HubSpot, Pipedrive"),
    2: ("Communication, Messaging & HITL Approvals", "Slack Paid, Teams, SendGrid"),
    3: ("Customer Support, Helpdesk & Live Chat", "Zendesk, Intercom, Freshdesk"),
    4: ("DevOps, Code, CI/CD & Cloud Infrastructure", "GitHub Ent., Vercel, Heroku"),
    5: ("Observability, Incident Management & Monitoring", "Datadog, PagerDuty, Sentry"),
    6: ("Project Management, Docs & Knowledge Bases", "Jira, Linear, Notion, Drive"),
    7: ("Finance, Invoicing, Expenses & Accounting", "QuickBooks, Xero, Chargebee"),
    8: ("E-Commerce, Retail, Inventory & Logistics", "Shopify, ShipStation, NetSuite"),
    9: ("Data, Databases, BI Analytics & Marketing Ops", "Snowflake, Airtable, Tableau"),
    10: ("Scheduling, Contracts, Forms, HR & Intelligence", "Calendly, DocuSign, BambooHR"),
}

# Complete 100 Free & Open-Source Integration Catalog (Cat 01..10, Apps 01..100)
# Tuple: (num, cid, cat, name, license, protocol, wave, agents, guardrails, use_case)
CATALOG_SPECS: list[tuple[int, str, int, str, str, str, int, list[str], list[str], str]] = [
    # Category 01: CRM, Sales & Lead Automation (01 - 10)
    (1, "twenty_crm", 1, "Twenty CRM", "AGPL-3.0 (100% Free OSS)", "graphql", 1, ["D-15", "D-16", "D-18", "D-19", "D-20", "D-23"], ["G-01", "G-03", "SETNX"], "Modern self-hosted CRM: lead dedup, pipeline stages, renewal tracking"),
    (2, "espocrm", 1, "EspoCRM", "GPL-3.0 (100% Free OSS)", "rest", 1, ["D-15", "D-16", "D-19"], ["G-01", "G-03", "SETNX"], "Lightweight SMB CRM enrichment, territory routing, stale-deal alerts"),
    (3, "suitecrm", 1, "SuiteCRM", "AGPL-3.0 (100% Free OSS)", "graphql", 2, ["D-15", "D-16", "D-18", "D-20", "D-23"], ["G-01", "G-03", "SETNX"], "Enterprise open-source CRM replacing Salesforce for large sales teams"),
    (4, "frappe_crm", 1, "Frappe CRM", "AGPL-3.0 (100% Free OSS)", "rest", 2, ["D-15", "D-16", "D-18"], ["G-01", "G-03", "SETNX"], "Modern lead-to-deal tracking with native SLA escalation workflows"),
    (5, "odoo_crm", 1, "Odoo Community CRM", "LGPL-3.0 (100% Free OSS)", "xmlrpc", 3, ["D-15", "D-19", "D-20"], ["G-01", "G-03", "SETNX"], "Modular sales pipeline integrated directly with open-source quoting"),
    (6, "dolibarr_crm", 1, "Dolibarr CRM", "GPL-3.0 (100% Free OSS)", "rest", 3, ["D-15", "D-20", "D-24"], ["G-01", "G-03", "SETNX"], "All-in-one SMB prospect, proposal, and customer ledger automation"),
    (7, "krayin_crm", 1, "Krayin CRM", "MIT (100% Free OSS)", "rest", 3, ["D-15", "D-16", "D-17"], ["G-01", "G-03", "SETNX"], "Clean Laravel open-source CRM for lead capture and deal stage sync"),
    (8, "civicrm", 1, "CiviCRM", "AGPL-3.0 (100% Free OSS)", "rest", 3, ["D-15", "D-17", "D-22"], ["G-01", "G-03", "SETNX"], "Relationship, donor, and membership CRM automation for orgs & NGOs"),
    (9, "monica_crm", 1, "Monica CRM", "AGPL-3.0 (100% Free OSS)", "rest", 3, ["D-18", "D-22", "D-23"], ["G-01", "G-03", "SETNX"], "Boutique client relationship tracking, reminders, and pre-call dossiers"),
    (10, "mautic", 1, "Mautic", "GPL-3.0 (100% Free OSS)", "rest", 2, ["D-16", "D-17", "G-08"], ["G-01", "G-03", "G-08", "SETNX"], "Open-source lead scoring, campaign attribution, and opt-in compliance"),
    # Category 02: Communication, Messaging & HITL Approvals (11 - 20)
    (11, "telegram_bot", 2, "Telegram Bot API", "100% Free Forever API", "rest", 1, ["C-05", "C-06", "D-11"], ["G-01", "G-07", "C-05", "SETNX"], "Zero-cost interactive Approve/Reject HITL buttons and mobile ops alerts"),
    (12, "mattermost", 2, "Mattermost Team Edition", "MIT / Apache 2.0 (OSS)", "rest", 1, ["C-05", "C-06", "D-01"], ["G-01", "G-07", "C-05", "SETNX"], "Self-hosted Slack replacement for incident threads and HITL approvals"),
    (13, "rocketchat", 2, "Rocket.Chat Community", "MIT (100% Free OSS)", "rest", 2, ["C-05", "C-06", "D-05"], ["G-01", "G-07", "C-05", "SETNX"], "Private VPC team chat, omnichannel customer handoff, and alert dispatch"),
    (14, "matrix_synapse", 2, "Matrix / Element (Synapse)", "Apache 2.0 (100% Free OSS)", "rest", 3, ["C-05", "C-06", "D-01"], ["G-01", "G-07", "C-05", "SETNX"], "End-to-end encrypted ops alerts and decentralized human approval gates"),
    (15, "zulip", 2, "Zulip", "Apache 2.0 (100% Free OSS)", "rest", 2, ["C-06", "D-01", "D-21"], ["G-01", "G-07", "SETNX"], "Topic-threaded engineering incident summaries and automated daily briefs"),
    (16, "discord_bot", 2, "Discord Webhooks & Bot", "100% Free Forever API", "rest", 3, ["C-06", "D-01", "D-05"], ["G-01", "G-07", "SETNX"], "Developer community support triage and real-time DevOps channel alerts"),
    (17, "ntfy", 2, "ntfy", "Apache 2.0 / GPL-2.0 (OSS)", "rest", 2, ["C-05", "C-06", "D-01"], ["G-01", "G-07", "SETNX"], "Instant lightweight phone/desktop push alerts when HITL gates trigger"),
    (18, "gotify", 2, "Gotify", "MIT (100% Free OSS)", "rest", 3, ["C-06", "D-01", "D-04"], ["G-01", "G-07", "SETNX"], "Self-hosted server notification hub for P1 outages and budget warnings"),
    (19, "listmonk", 2, "Listmonk", "AGPL-3.0 (100% Free OSS)", "rest", 2, ["D-17", "D-23", "G-08"], ["G-01", "G-07", "G-08", "C-05", "SETNX"], "High-throughput transactional emails and compliant follow-ups (G-08 gated)"),
    (20, "postal_smtp", 2, "Postal / SMTP & IMAP", "MIT OSS / Open Protocol", "smtp_imap", 1, ["C-01", "D-17", "D-24"], ["G-01", "G-07", "G-08", "C-05", "SETNX"], "Self-hosted mail server for inbound email triage and verified replies"),
    # Category 03: Customer Support, Helpdesk & Live Chat (21 - 30)
    (21, "chatwoot", 3, "Chatwoot", "MIT (100% Free OSS)", "mcp", 1, ["D-05", "D-06", "D-07", "D-08", "D-22"], ["G-01", "G-03", "G-07", "C-05"], "Omnichannel support inbox (Web, Email, API) with cited AI draft replies"),
    (22, "zammad", 3, "Zammad", "AGPL-3.0 (100% Free OSS)", "rest", 1, ["D-05", "D-06", "D-07", "D-08", "G-07"], ["G-01", "G-03", "G-07", "C-05"], "Enterprise helpdesk triage, SLA enforcement, and automatic G-07 freeze"),
    (23, "freescout", 3, "FreeScout", "AGPL-3.0 (100% Free OSS)", "rest", 2, ["D-05", "D-06", "D-21"], ["G-01", "G-07", "C-05"], "Self-hosted Help Scout shared inbox with policy-verified response drafts"),
    (24, "osticket", 3, "osTicket", "GPL-2.0 (100% Free OSS)", "rest", 3, ["D-05", "D-08"], ["G-01", "G-07", "SETNX"], "Automated customer & IT ticket categorization, routing, and escalation"),
    (25, "uvdesk", 3, "UVdesk", "MIT (100% Free OSS)", "rest", 3, ["D-05", "D-07", "D-08"], ["G-01", "G-07", "C-05"], "E-commerce helpdesk order lookup and policy-checked refund workflows"),
    (26, "glpi", 3, "GLPI", "GPL-2.0 (100% Free OSS)", "rest", 3, ["D-01", "D-05", "D-08"], ["G-01", "G-07"], "Internal IT Service Management (ITSM), asset lookup, and runbook triage"),
    (27, "papercups", 3, "Papercups", "MIT (100% Free OSS)", "rest", 3, ["D-05", "D-06", "D-16"], ["G-01", "G-07"], "Lightweight live website chat widget with 24/7 RAG-grounded triage"),
    (28, "chaskiq", 3, "Chaskiq", "MIT (100% Free OSS)", "graphql", 3, ["D-05", "D-06", "D-22"], ["G-01", "G-07"], "Open-source Intercom alternative for in-app support and churn capture"),
    (29, "discourse", 3, "Discourse", "GPL-2.0 (100% Free OSS)", "rest", 2, ["D-05", "D-06", "G-03"], ["G-01", "G-03", "G-07"], "Community forum Q&A auto-drafting and knowledge base indexing (pgvector)"),
    (30, "faveo_helpdesk", 3, "Faveo Helpdesk CE", "100% Free OSS Edition", "rest", 3, ["D-05", "D-06", "D-08"], ["G-01", "G-07"], "SMB support ticketing with automated SLA breach escalation alerts"),
    # Category 04: DevOps, Code, CI/CD & Cloud Infrastructure (31 - 40)
    (31, "gitlab_ce", 4, "GitLab Community Edition", "MIT (100% Free OSS)", "mcp", 1, ["D-02", "D-03", "D-08"], ["G-01", "C-05", "SETNX"], "Self-hosted Git commit/MR correlation, CI failure diagnosis, bug issues"),
    (32, "gitea", 4, "Gitea", "MIT (100% Free OSS)", "rest", 1, ["D-02", "D-03", "D-08"], ["G-01", "C-05", "SETNX"], "Lightweight Git hosting, PR diff analysis, and gated rollback PRs (C-05)"),
    (33, "forgejo", 4, "Forgejo", "GPL-3.0 (100% Free OSS)", "rest", 3, ["D-02", "D-03", "D-08"], ["G-01", "C-05", "SETNX"], "Community-governed Git forge and CI Actions failure triage"),
    (34, "jenkins", 4, "Jenkins", "MIT (100% Free OSS)", "rest", 3, ["D-01", "D-02", "D-03"], ["G-01", "C-05", "SETNX"], "Automated build/deploy log parsing and HITL-approved pipeline reruns"),
    (35, "kubernetes", 4, "Kubernetes (K8s / K3s)", "Apache 2.0 (100% Free OSS)", "mcp", 2, ["D-01", "D-03", "D-04"], ["G-01", "C-05", "SETNX"], "Pod crash-loop diagnostics, idle node audits, and HITL-gated rollouts"),
    (36, "docker_portainer", 4, "Docker & Portainer CE", "Apache 2.0 / Zlib (OSS)", "rest", 3, ["D-01", "D-03", "D-04"], ["G-01", "C-05", "SETNX"], "Container log extraction, OOM alerts, and HITL-approved restarts"),
    (37, "coolify", 4, "Coolify", "Apache 2.0 (100% Free OSS)", "rest", 2, ["D-01", "D-02", "D-03"], ["G-01", "C-05", "SETNX"], "Self-hosted Vercel/Heroku alternative: failed deploy triage & rollbacks"),
    (38, "argocd", 4, "Argo CD", "Apache 2.0 (100% Free OSS)", "rest", 2, ["D-01", "D-02", "D-03"], ["G-01", "C-05", "SETNX"], "GitOps sync-drift detection and HITL-approved cluster state recovery"),
    (39, "opentofu_ansible", 4, "OpenTofu & Ansible", "MPL-2.0 / GPL-3.0 (OSS)", "cli", 3, ["D-03", "D-04"], ["G-01", "C-05", "SETNX"], "Read-only infra drift plans (plan/--check) and HITL-gated applies"),
    (40, "traefik_caddy", 4, "Traefik / Caddy", "MIT / Apache 2.0 (OSS)", "rest", 3, ["D-01", "G-01"], ["G-01"], "Reverse-proxy 5xx spike analysis, TLS cert expiry alerts, route health"),
    # Category 05: Observability, Incident Management & Monitoring (41 - 50)
    (41, "prometheus", 5, "Prometheus & Alertmanager", "Apache 2.0 (100% Free OSS)", "mcp", 1, ["C-01", "D-01", "D-04"], ["G-01"], "Primary metric alert webhook trigger and live PromQL root-cause queries"),
    (42, "grafana_oss", 5, "Grafana OSS", "AGPL-3.0 (100% Free OSS)", "mcp", 3, ["D-01", "D-11"], ["G-01"], "Automated dashboard alert enrichment and metric snapshot narration"),
    (43, "grafana_loki", 5, "Grafana Loki", "AGPL-3.0 (100% Free OSS)", "mcp", 1, ["D-01", "D-02"], ["G-01"], "High-speed LogQL error log retrieval correlated to recent deployments"),
    (44, "uptime_kuma", 5, "Uptime Kuma", "MIT (100% Free OSS)", "webhook", 1, ["C-01", "D-01", "C-06"], ["G-01"], "Instant website/API downtime detection triggering automated triage runs"),
    (45, "signoz", 5, "SigNoz Community", "MIT (100% Free OSS)", "rest", 2, ["D-01", "D-02", "D-11"], ["G-01"], "Open-source Datadog APM replacement: distributed trace & latency triage"),
    (46, "glitchtip", 5, "GlitchTip", "MIT (100% Free OSS)", "rest", 1, ["C-01", "D-01", "D-02"], ["G-01"], "Open-source Sentry-compatible exception tracking mapped to Git commits"),
    (47, "otel_collector", 5, "OpenTelemetry Collector", "Apache 2.0 (100% Free OSS)", "rest", 3, ["D-01", "G-06"], ["G-01"], "Unified traces, metrics, and agent execution telemetry pipeline"),
    (48, "zabbix", 5, "Zabbix", "AGPL-3.0 (100% Free OSS)", "rest", 3, ["C-01", "D-01", "D-04"], ["G-01"], "Enterprise server, hardware, and network alert correlation & diagnostics"),
    (49, "netdata", 5, "Netdata", "GPL-3.0 (100% Free OSS)", "rest", 3, ["D-01", "D-04"], ["G-01"], "Per-second CPU/RAM/disk anomaly diagnostics on production hosts"),
    (50, "goalert", 5, "GoAlert", "Apache 2.0 (100% Free OSS)", "graphql", 2, ["C-01", "C-05", "C-06"], ["G-01", "C-05", "SETNX"], "Open-source PagerDuty replacement for on-call routing and escalation"),
    # Category 06: Project Management, Docs & Knowledge Bases (51 - 60)
    (51, "plane", 6, "Plane", "AGPL-3.0 (100% Free OSS)", "mcp", 1, ["D-08", "D-21", "C-06"], ["G-01", "SETNX", "C-05"], "Self-hosted Jira/Linear replacement: idempotent bug tickets & sprints"),
    (52, "openproject", 6, "OpenProject Community", "GPL-3.0 (100% Free OSS)", "rest", 2, ["D-21", "D-11"], ["G-01", "SETNX", "C-05"], "Enterprise client project setup, milestone tracking, and slip alerts"),
    (53, "taiga", 6, "Taiga", "MPL-2.0 (100% Free OSS)", "rest", 3, ["D-08", "D-21"], ["G-01", "SETNX", "C-05"], "Agile Scrum/Kanban issue creation from verified customer bug reports"),
    (54, "vikunja", 6, "Vikunja", "AGPL-3.0 (100% Free OSS)", "rest", 3, ["D-21", "D-14"], ["G-01", "SETNX"], "Lightweight operational checklists, onboarding tasks, and deadline alerts"),
    (55, "planka", 6, "Planka", "AGPL-3.0 (100% Free OSS)", "rest", 3, ["D-21", "D-05"], ["G-01", "SETNX"], "Clean real-time Trello Kanban clone for agency and ops task tracking"),
    (56, "appflowy", 6, "AppFlowy", "AGPL-3.0 (100% Free OSS)", "rest", 2, ["G-03", "D-11", "D-21"], ["G-01", "G-03"], "Open-source Notion replacement for SOPs, client wikis, and KPI briefs"),
    (57, "bookstack", 6, "BookStack", "MIT (100% Free OSS)", "rest", 1, ["G-03", "D-01", "D-06"], ["G-01", "G-03"], "Structured IT runbooks and help-center documentation indexed to pgvector"),
    (58, "wikijs", 6, "Wiki.js", "AGPL-3.0 (100% Free OSS)", "graphql", 3, ["G-03", "D-01", "D-06"], ["G-01", "G-03"], "Git-synced engineering knowledge base grounding support & SRE agents"),
    (59, "nextcloud", 6, "Nextcloud Files & Deck", "AGPL-3.0 (100% Free OSS)", "rest", 2, ["G-03", "D-13", "D-20"], ["G-01", "G-03", "SETNX"], "Self-hosted Google Drive/Docs for SOP files, proposals, and contracts"),
    (60, "affine", 6, "AFFiNE", "MIT (100% Free OSS)", "graphql", 3, ["G-03", "D-11", "D-21"], ["G-01", "G-03"], "Collaborative open-source workspace for kickoff docs and executive pages"),
    # Category 07: Finance, Invoicing, Expenses & Accounting (61 - 70)
    (61, "invoice_ninja", 7, "Invoice Ninja (Self-Hosted)", "100% Free Self-Hosted", "rest", 1, ["D-12", "D-20", "D-24"], ["G-01", "C-05", "SETNX"], "Automated quote-to-invoice sync, payment matching, and gated reminders"),
    (62, "crater", 7, "Crater", "AGPL-3.0 (100% Free OSS)", "rest", 3, ["D-12", "D-24"], ["G-01", "C-05", "SETNX"], "Clean SMB invoicing, expense tracking, and overdue aging summaries"),
    (63, "akaunting", 7, "Akaunting", "GPL-3.0 (100% Free OSS)", "rest", 2, ["D-12", "D-24"], ["G-01", "C-05", "SETNX"], "Vendor bill validation, PO reconciliation, and weekly cashflow reports"),
    (64, "bigcapital", 7, "Bigcapital", "AGPL-3.0 (100% Free OSS)", "rest", 2, ["D-12", "D-24"], ["G-01", "C-05", "SETNX"], "Modern QuickBooks/Xero replacement for automated ledger reconciliation"),
    (65, "erpnext_accounting", 7, "ERPNext Accounting", "GPL-3.0 (100% Free OSS)", "rest", 3, ["D-12", "D-24", "D-14"], ["G-01", "C-05", "SETNX"], "Full double-entry accounting, GST/tax compliance, and PO audit drafts"),
    (66, "lago", 7, "Lago (Open Source)", "AGPL-3.0 (100% Free OSS)", "rest", 2, ["D-22", "D-23", "D-24"], ["G-01", "C-05", "SETNX"], "Usage-based SaaS metering, seat-expansion triggers, and billing sync"),
    (67, "killbill", 7, "Kill Bill", "Apache 2.0 (100% Free OSS)", "rest", 3, ["D-07", "D-23", "D-24"], ["G-01", "C-05", "SETNX"], "Subscription renewals, dunning coordination, and HITL-gated refunds"),
    (68, "firefly_iii", 7, "Firefly III", "AGPL-3.0 (100% Free OSS)", "rest", 3, ["D-12", "G-02"], ["G-01", "C-05", "SETNX"], "Automated spend anomaly detection and budget threshold alerting"),
    (69, "invoiceplane", 7, "InvoicePlane", "MIT (100% Free OSS)", "rest", 3, ["D-20", "D-24"], ["G-01", "C-05", "SETNX"], "Lightweight client quotes, idempotent invoice creation, and ledger sync"),
    (70, "btcpay_server", 7, "BTCPay Server", "MIT (100% Free OSS)", "rest", 3, ["D-07", "D-24"], ["G-01", "C-05", "SETNX"], "Zero-fee self-hosted payment confirmation webhooks and HITL refunds"),
    # Category 08: E-Commerce, Retail, Inventory & Logistics (71 - 80)
    (71, "woocommerce", 8, "WooCommerce", "GPL-3.0 (100% Free OSS)", "rest", 1, ["D-05", "D-07", "D-15"], ["G-01", "G-08", "C-05", "SETNX"], "Order lookup, return eligibility checks, CRM sync, and HITL refunds"),
    (72, "medusajs", 8, "Medusa.js", "MIT (100% Free OSS)", "rest", 2, ["D-05", "D-07", "D-24"], ["G-01", "G-08", "C-05", "SETNX"], "Headless commerce order exception handling, claims, and stock alerts"),
    (73, "saleor", 8, "Saleor", "BSD-3-Clause (OSS)", "graphql", 3, ["D-05", "D-07", "D-11"], ["G-01", "C-05", "SETNX"], "High-scale headless commerce order triage and daily revenue summaries"),
    (74, "bagisto", 8, "Bagisto", "MIT (100% Free OSS)", "rest", 3, ["D-05", "D-07", "D-22"], ["G-01", "C-05", "SETNX"], "Multi-vendor store support triage, customer health, and order updates"),
    (75, "prestashop", 8, "PrestaShop", "OSL-3.0 (100% Free OSS)", "rest", 3, ["D-05", "D-07", "D-24"], ["G-01", "C-05", "SETNX"], "Online store catalog monitoring, order status replies, and billing sync"),
    (76, "opencart", 8, "OpenCart", "GPL-3.0 (100% Free OSS)", "rest", 3, ["D-05", "D-07", "D-15"], ["G-01", "C-05", "SETNX"], "SMB storefront order tracking, return drafts, and customer deduplication"),
    (77, "magento_oss", 8, "Magento Open Source", "OSL-3.0 (100% Free OSS)", "rest", 3, ["D-05", "D-07", "D-09"], ["G-01", "C-05", "SETNX"], "Enterprise catalog sync checks and automated RMA/return workflows"),
    (78, "vendure", 8, "Vendure", "MIT (100% Free OSS)", "graphql", 3, ["D-05", "D-07", "D-24"], ["G-01", "C-05", "SETNX"], "TypeScript commerce fulfillment automation and payment reconciliation"),
    (79, "inventree", 8, "InvenTree", "MIT (100% Free OSS)", "rest", 2, ["D-05", "D-11", "D-12"], ["G-01", "C-05", "SETNX"], "Low-stock threshold alerts, supplier PO drafts, and BOM verification"),
    (80, "karrio", 8, "Karrio", "Apache 2.0 (100% Free OSS)", "rest", 2, ["D-05", "D-06", "C-06"], ["G-01", "C-05", "SETNX"], "Multi-carrier shipment tracking, delivery delay alerts, and reshipment HITL"),
    # Category 09: Data, Databases, BI Analytics & Marketing Ops (81 - 90)
    (81, "postgresql_pgvector", 9, "PostgreSQL 16 + pgvector", "PostgreSQL License (OSS)", "sql", 1, ["D-09", "D-10", "G-03"], ["G-01", "G-03"], "Sandboxed SQL analytics, schema health checks, and vector RAG memory"),
    (82, "duckdb", 9, "DuckDB", "MIT (100% Free OSS)", "sql", 1, ["D-10", "D-11", "D-12"], ["G-01"], "Zero-cost local analytical queries over CSV, Parquet, and JSON exports"),
    (83, "clickhouse", 9, "ClickHouse", "Apache 2.0 (100% Free OSS)", "sql", 2, ["D-09", "D-10", "D-11"], ["G-01"], "Real-time high-volume event analytics and revenue attribution queries"),
    (84, "metabase", 9, "Metabase OSS", "AGPL-3.0 (100% Free OSS)", "rest", 1, ["D-10", "D-11"], ["G-01"], "Self-hosted BI dashboard narration and automated KPI anomaly alerts"),
    (85, "apache_superset", 9, "Apache Superset", "Apache 2.0 (100% Free OSS)", "rest", 3, ["D-10", "D-11"], ["G-01"], "Enterprise visual analytics briefings and scheduled executive summaries"),
    (86, "nocodb", 9, "NocoDB", "AGPL-3.0 (100% Free OSS)", "rest", 2, ["D-15", "D-21", "D-10"], ["G-01", "SETNX"], "Open-source Airtable alternative for ops directories & campaign trackers"),
    (87, "baserow", 9, "Baserow", "MIT (100% Free OSS)", "rest", 3, ["D-15", "D-21", "D-12"], ["G-01", "SETNX"], "Self-hosted operational tables, pricing rate cards, and approval logs"),
    (88, "dbt_core", 9, "dbt Core", "Apache 2.0 (100% Free OSS)", "cli", 2, ["D-09", "D-10"], ["G-01"], "Automated SQL pipeline test failure diagnosis and schema-drift alerts"),
    (89, "apache_airflow", 9, "Apache Airflow", "Apache 2.0 (100% Free OSS)", "rest", 2, ["D-09", "D-01", "C-06"], ["G-01", "C-05", "SETNX"], "Failed ETL DAG root-cause triage and HITL-approved backfill triggers"),
    (90, "matomo", 9, "Matomo", "GPL-3.0 (100% Free OSS)", "rest", 2, ["D-10", "D-11", "D-16"], ["G-01"], "Privacy-first Google Analytics replacement: funnel drop & intent signals"),
    # Category 10: Scheduling, Contracts, Forms, HR & Intelligence (91 - 100)
    (91, "calcom", 10, "Cal.com (Self-Hosted)", "AGPL-3.0 (100% Free OSS)", "rest", 1, ["D-18", "D-16"], ["G-01", "G-03"], "Open-source Calendly replacement: booking sync, no-show alerts, pre-call prep"),
    (92, "rallly", 10, "Rallly", "AGPL-3.0 (100% Free OSS)", "rest", 3, ["D-18", "D-21"], ["G-01", "SETNX"], "Group stakeholder scheduling polls synced with kickoff onboarding workflows"),
    (93, "docuseal", 10, "DocuSeal", "AGPL-3.0 (100% Free OSS)", "rest", 1, ["D-13", "D-20", "D-21"], ["G-01", "G-03", "C-05", "SETNX"], "Open-source DocuSign replacement: gated contracts & Closed-Won triggers"),
    (94, "documenso", 10, "Documenso", "AGPL-3.0 (100% Free OSS)", "rest", 3, ["D-13", "D-20", "D-21"], ["G-01", "G-03", "C-05", "SETNX"], "Modern self-hosted e-signature dispatch behind C-05 SHA-256 HITL lock"),
    (95, "formbricks", 10, "Formbricks", "AGPL-3.0 (100% Free OSS)", "rest", 2, ["D-16", "D-22", "D-23"], ["G-01", "G-07", "SETNX"], "Open-source NPS, customer feedback, and review collection (G-07 gated)"),
    (96, "jitsi_meet", 10, "Jitsi Meet", "Apache 2.0 (100% Free OSS)", "webhook", 3, ["D-18", "D-19"], ["G-01", "G-03"], "Self-hosted video calls paired with local Faster-Whisper for Deal Risk Radar"),
    (97, "orangehrm", 10, "OrangeHRM Open Source", "GPL-3.0 (100% Free OSS)", "rest", 3, ["D-14", "D-21"], ["G-01", "G-03", "C-05"], "Employee directory sync, leave tracking, and automated onboarding checklists"),
    (98, "horilla_hrms", 10, "Horilla HRMS", "LGPL-3.0 (100% Free OSS)", "rest", 2, ["D-14", "D-21"], ["G-01", "G-03", "C-05", "SETNX"], "End-to-end open-source recruiting, attendance, and HITL-gated payroll prep"),
    (99, "opencats", 10, "OpenCATS", "CPL / 100% Free OSS", "rest", 3, ["D-14"], ["G-01", "G-03"], "Open-source Applicant Tracking System for rubric-based candidate screening"),
    (100, "changedetection_crawl4ai", 10, "Changedetection.io + Crawl4AI", "Apache 2.0 (100% Free OSS)", "rest", 3, ["D-16", "D-19", "D-11"], ["G-01"], "Free competitor pricing tracker, hiring signal monitor, and web intelligence"),
]


def build_manifest_for_spec(
    spec: tuple[int, str, int, str, str, str, int, list[str], list[str], str],
) -> ConnectorManifest:
    """Build a strict declarative ConnectorManifest for any catalog entry."""
    _num, cid, cat, name, lic, proto, _wave, agents, guardrails, use_case = spec
    cat_name, _replaces = CATEGORIES[cat]
    default_wf = CATEGORY_DEFAULT_WORKFLOW.get(cat, "incident_triage")
    auth_scheme, health_path, read_path, write_path = APP_RUNTIME_PROFILES.get(
        cid,
        (
            "bearer",
            "/health",
            "/graphql" if proto == "graphql" else "/api/v1/records",
            "/graphql" if proto == "graphql" else "/api/v1/actions",
        ),
    )

    read_method = (
        "SQL"
        if proto == "sql"
        else ("JSONRPC" if proto == "xmlrpc" else ("GRAPHQL" if proto == "graphql" else ("CLI" if proto == "cli" else "GET")))
    )
    write_method = "JSONRPC" if proto == "xmlrpc" else ("GRAPHQL" if proto == "graphql" else "POST")

    tools: list[ManifestToolSpec] = [
        ManifestToolSpec(
            name=f"{cid}_read",
            description=f"Read records or diagnostics from {name}: {use_case[:180]}",
            method=read_method,  # type: ignore[arg-type]
            path=read_path,
            graphql_query="query ReadRecords($limit: Int) { records(limit: $limit) { id status } }" if proto == "graphql" else "",
            is_write_action=False,
            risk_level="low",
            allowed_roles=["planner", "executor", "verifier"],
            guardrails=guardrails,
            fields={
                "query": ManifestFieldSpec(type="string", required=False, default="SELECT 1" if proto == "sql" else "", description="Query or filter"),
                "limit": ManifestFieldSpec(type="integer", required=False, default=20),
            },
            dry_run_fixture={"records": [{"id": f"{cid}-101", "status": "ok", "source": name}]},
        ),
        ManifestToolSpec(
            name=f"{cid}_write",
            description=f"Execute HITL-approved action in {name} (C-05 + SETNX gated).",
            method=write_method,  # type: ignore[arg-type]
            path=write_path,
            graphql_query="mutation ApplyAction($action: String!, $payload: JSON) { applyAction(action: $action, payload: $payload) { id ok } }" if proto == "graphql" else "",
            is_write_action=True,
            risk_level="high",
            allowed_roles=["executor", "notifier"],
            guardrails=list(dict.fromkeys([*guardrails, "C-05", "SETNX"])),
            fields={
                "action": ManifestFieldSpec(type="string", required=True, description="Operation identifier"),
                "payload": ManifestFieldSpec(type="object", required=False, default={}),
                "recipient": ManifestFieldSpec(type="string", required=False, default=""),
            },
            dry_run_fixture={"applied": True, "connector_id": cid, "status": "simulated"},
        ),
    ]

    return ConnectorManifest(
        connector_id=cid,
        name=name,
        category_number=cat,
        category_name=cat_name,
        license=lic,
        protocol=proto,  # type: ignore[arg-type]
        auth_scheme=auth_scheme,  # type: ignore[arg-type]
        healthcheck_path=health_path,
        mapped_agents=agents,
        guardrails=guardrails,
        tools=tools,
        webhooks=[
            ManifestWebhookSpec(
                event_type=f"{cid}.event",
                signature_header="X-Signature-256",
                signature_algorithm="hmac_sha256_ts",
                target_workflow_id=default_wf,
            )
        ],
    )


def get_all_catalog_records() -> list[dict[str, Any]]:
    """Return all 100 catalog records ready for DB seeding and API catalog listing."""
    records: list[dict[str, Any]] = []
    for spec in CATALOG_SPECS:
        num, cid, cat, name, lic, proto, wave, agents, guardrails, use_case = spec
        cat_name, replaces = CATEGORIES[cat]
        adapter_type = (
            "native_wave1"
            if wave == 1
            else ("protocol_wrapper" if wave == 2 else "declarative_manifest")
        )
        manifest = build_manifest_for_spec(spec)
        records.append(
            {
                "connector_id": cid,
                "catalog_number": num,
                "category_number": cat,
                "category_name": cat_name,
                "name": name,
                "license": lic,
                "protocol": proto,
                "wave": wave,
                "adapter_type": adapter_type,
                "replaces_saas": replaces,
                "mapped_agents": agents,
                "guardrails": guardrails,
                "use_case": use_case,
                "manifest_json": manifest.model_dump(),
            }
        )
    return records


def register_all_connectors() -> int:
    """
    Register Wave 1 native tools + multi-CRM hub tools + Wave 2/3 manifest tools into TOOL_REGISTRY.
    Returns total newly registered tools.
    """
    count = register_wave1_tools()
    count += register_crm_tools()
    for spec in CATALOG_SPECS:
        _num, _cid, _cat, _name, _lic, _proto, wave, _agents, _guardrails, _use_case = spec
        if wave in (2, 3):
            manifest = build_manifest_for_spec(spec)
            before = len(manifest.tools)
            register_manifest(manifest.model_dump(), overwrite=False)
            count += before
    return count
