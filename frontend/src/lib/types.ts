export type UserRole = "viewer" | "operator" | "admin";

export type RunStatus =
  | "PENDING"
  | "RUNNING"
  | "WAITING_APPROVAL"
  | "RETRYING"
  | "COMPLETED"
  | "FAILED"
  | "CANCELLED";

export type StepStatus = "running" | "completed" | "failed" | "skipped";

export interface UserResponse {
  id: string;
  email: string;
  role: UserRole;
  is_active: boolean;
  created_at: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: UserResponse;
}

export interface ToolCallRecord {
  tool_name: string;
  is_write_action?: boolean;
  status?: string;
  simulated?: boolean;
  args?: unknown;
  response?: unknown;
}

export interface RunStepResponse {
  id: string;
  run_id: string;
  step_order: number;
  agent_role: string;
  prompt_version_tag: string;
  model_used: string | null;
  status: StepStatus;
  input_snapshot: Record<string, unknown>;
  output_snapshot: Record<string, unknown> | null;
  tool_calls: ToolCallRecord[];
  tokens_in: number;
  tokens_out: number;
  cost_usd: string | number;
  latency_ms: number;
  error_detail: string | null;
  created_at: string;
}

export interface ApprovalResponse {
  id: string;
  run_id: string;
  step_id: string | null;
  target_system: string;
  action_summary: string;
  proposed_payload: Record<string, unknown>;
  payload_hash: string;
  risk_level: "low" | "medium" | "high";
  decision: "pending" | "approved" | "rejected" | "expired";
  decided_by: string | null;
  decision_reason: string | null;
  expires_at: string;
  decided_at: string | null;
  created_at: string;
}

export interface RunResponse {
  id: string;
  workflow_id: string;
  prompt_version_tag: string;
  status: RunStatus;
  trigger_source: string;
  triggered_by: string | null;
  dry_run: boolean;
  input_payload: Record<string, unknown>;
  final_output: Record<string, unknown> | null;
  step_count: number;
  max_steps: number;
  cost_usd: string | number;
  max_cost_usd: string | number;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface RunDetailResponse extends RunResponse {
  steps: RunStepResponse[];
  pending_approval: ApprovalResponse | null;
}

export interface RunListResponse {
  items: RunResponse[];
  total: number;
  page: number;
  page_size: number;
}

export interface OverviewMetricsResponse {
  active_runs: number;
  pending_approvals: number;
  success_rate_7d: number;
  token_spend_today_usd: number;
  total_tokens_today: number;
  kill_switch_enabled: boolean;
  anomaly_detected: boolean;
  anomaly_alerts: string[];
}

export interface AnomalyReportResponse {
  has_anomaly: boolean;
  baseline_cost_usd: number;
  recent_avg_cost_usd: number;
  cost_spike_ratio: number;
  baseline_latency_ms: number;
  recent_avg_latency_ms: number;
  latency_spike_ratio: number;
  alerts: string[];
}

export interface ApiKeyResponse {
  id: string;
  name: string;
  key_prefix: string;
  workflow_id: string;
  role: "viewer" | "operator";
  is_active: boolean;
  created_at: string;
}

export interface ApiKeyCreatedResponse extends ApiKeyResponse {
  raw_key: string;
}

export interface WorkflowConfigResponse {
  workflow_id: string;
  name: string;
  description: string;
  active_prompt_version: string;
  input_schema: Record<string, unknown>;
  allowed_tools: Record<string, string[]>;
  max_steps: number;
  max_cost_usd: string | number;
  concurrency_quota: number;
  approval_sla_minutes: number;
  updated_at: string;
}

export interface PromptVersionResponse {
  id: string;
  workflow_id: string;
  version_tag: string;
  agent_role: string;
  system_prompt: string;
  primary_model: string;
  fallback_model: string;
  tool_schema_hash: string;
  created_at: string;
}

export interface AuditEventResponse {
  id: number;
  run_id: string | null;
  actor: string;
  event_type: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface ConnectorCatalogEntry {
  connector_id: string;
  catalog_number: number;
  category_number: number;
  category_name: string;
  name: string;
  license: string;
  protocol: string;
  wave: 1 | 2 | 3;
  adapter_type: string;
  replaces_saas: string;
  mapped_agents: string[];
  guardrails: string[];
  use_case: string;
  manifest_json: Record<string, unknown>;
  configured_count: number;
}

export interface TenantConnectorInstance {
  id: string;
  connector_id: string;
  instance_slug: string;
  display_name: string;
  base_url: string;
  is_enabled: boolean;
  dry_run_default: boolean;
  allow_internal_service: boolean;
  masked_credentials: Record<string, string>;
  has_webhook_secret: boolean;
  target_workflow_id: string;
  extra_settings: Record<string, unknown>;
  last_health_status: string;
  last_health_checked_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ConnectorTestResult {
  instance_slug: string;
  connector_id: string;
  ok: boolean;
  ssrf_valid: boolean;
  mode: string;
  detail: string;
  tested_tools: string[];
  live_reachable?: boolean | null;
  http_status?: number | null;
}
