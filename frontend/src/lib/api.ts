import type {
  AnomalyReportResponse,
  ApiKeyCreatedResponse,
  ApiKeyResponse,
  ApprovalResponse,
  AuditEventResponse,
  ConnectorCatalogEntry,
  ConnectorTestResult,
  OverviewMetricsResponse,
  PromptVersionResponse,
  RunDetailResponse,
  RunListResponse,
  RunResponse,
  TenantConnectorInstance,
  TokenResponse,
  UserResponse,
  UserRole,
  WorkflowConfigResponse,
} from "./types";

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";

let _accessToken: string | null = null;

export function setAccessToken(token: string | null): void {
  _accessToken = token;
}

export function getAccessToken(): string | null {
  return _accessToken;
}

export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, detail: unknown) {
    super(typeof detail === "string" ? detail : JSON.stringify(detail));
    this.status = status;
    this.detail = detail;
  }
}

let _inFlightRefresh: Promise<TokenResponse> | null = null;

function performRefresh(): Promise<TokenResponse> {
  if (!_inFlightRefresh) {
    _inFlightRefresh = apiFetch<TokenResponse>(
      "/api/v1/auth/refresh",
      { method: "POST" },
      false
    )
      .then((res) => {
        _accessToken = res.access_token;
        return res;
      })
      .finally(() => {
        _inFlightRefresh = null;
      });
  }
  return _inFlightRefresh;
}

async function refreshAccessToken(): Promise<string | null> {
  try {
    const data = await performRefresh();
    return data.access_token;
  } catch {
    return null;
  }
}

export async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
  retryOn401 = true
): Promise<T> {
  const headers = new Headers(options.headers);
  if (!headers.has("Content-Type") && options.body) {
    headers.set("Content-Type", "application/json");
  }
  if (_accessToken) {
    headers.set("Authorization", `Bearer ${_accessToken}`);
  }

  const resp = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers,
    credentials: "include",
  });

  if (resp.status === 401 && retryOn401 && !path.includes("/auth/login") && !path.includes("/auth/refresh")) {
    const newToken = await refreshAccessToken();
    if (newToken) {
      return apiFetch<T>(path, options, false);
    }
  }

  if (!resp.ok) {
    let detail: unknown = resp.statusText;
    try {
      const errBody = await resp.json();
      detail = errBody.detail ?? errBody;
    } catch {
      // ignore json parse error
    }
    throw new ApiError(resp.status, detail);
  }

  if (resp.status === 204) {
    return undefined as T;
  }
  return (await resp.json()) as T;
}

export const api = {
  register: (email: string, password: string) =>
    apiFetch<TokenResponse>("/api/v1/auth/register", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  login: (email: string, password: string) =>
    apiFetch<TokenResponse>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  refresh: () => performRefresh(),
  logout: () => apiFetch<void>("/api/v1/auth/logout", { method: "POST" }),
  me: () => apiFetch<UserResponse>("/api/v1/auth/me"),

  overview: () => apiFetch<OverviewMetricsResponse>("/api/v1/overview"),
  listWorkflows: () => apiFetch<WorkflowConfigResponse[]>("/api/v1/workflows"),

  createRun: (payload: {
    workflow_id: string;
    input_payload: Record<string, unknown>;
    dry_run: boolean;
    max_steps?: number;
    max_cost_usd?: number;
  }) =>
    apiFetch<RunResponse>("/api/v1/runs", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listRuns: (params?: {
    status?: string;
    workflow_id?: string;
    q?: string;
    date_from?: string;
    page?: number;
    page_size?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params?.status) qs.set("status", params.status);
    if (params?.workflow_id) qs.set("workflow_id", params.workflow_id);
    if (params?.q) qs.set("q", params.q);
    if (params?.date_from) qs.set("date_from", params.date_from);
    if (params?.page) qs.set("page", String(params.page));
    if (params?.page_size) qs.set("page_size", String(params.page_size));
    const q = qs.toString();
    return apiFetch<RunListResponse>(`/api/v1/runs${q ? `?${q}` : ""}`);
  },

  getRun: (runId: string) => apiFetch<RunDetailResponse>(`/api/v1/runs/${runId}`),
  replayRun: (runId: string, dry_run?: boolean) =>
    apiFetch<RunResponse>(`/api/v1/runs/${runId}/replay`, {
      method: "POST",
      body: JSON.stringify(dry_run === undefined ? {} : { dry_run }),
    }),
  resumeRun: (runId: string, parameter_overrides: Record<string, unknown> = {}, reason?: string) =>
    apiFetch<RunResponse>(`/api/v1/runs/${runId}/resume`, {
      method: "POST",
      body: JSON.stringify({ parameter_overrides, reason: reason || "Operator resumed failed checkpoint" }),
    }),
  cancelRun: (runId: string, reason?: string) =>
    apiFetch<RunResponse>(`/api/v1/runs/${runId}/cancel`, {
      method: "POST",
      body: JSON.stringify({ reason: reason || "Cancelled by operator" }),
    }),
  createStreamTicket: (runId: string) =>
    apiFetch<{ ticket: string; expires_in_seconds: number }>(
      `/api/v1/runs/${runId}/stream-ticket`,
      { method: "POST" }
    ),

  listApprovals: (decision: "pending" | "all" = "pending") =>
    apiFetch<ApprovalResponse[]>(`/api/v1/approvals?decision=${decision}`),
  decideApproval: (approvalId: string, decision: "approved" | "rejected", reason: string) =>
    apiFetch<ApprovalResponse>(`/api/v1/approvals/${approvalId}/decide`, {
      method: "POST",
      body: JSON.stringify({ decision, reason }),
    }),

  getKillSwitch: () => apiFetch<{ enabled: boolean }>("/api/v1/admin/kill-switch"),
  setKillSwitch: (enabled: boolean, reason: string) =>
    apiFetch<{ enabled: boolean }>("/api/v1/admin/kill-switch", {
      method: "POST",
      body: JSON.stringify({ enabled, reason }),
    }),
  listAdminWorkflows: () => apiFetch<WorkflowConfigResponse[]>("/api/v1/admin/workflows"),
  updateWorkflow: (workflowId: string, body: Record<string, unknown>) =>
    apiFetch<WorkflowConfigResponse>(`/api/v1/admin/workflows/${workflowId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  listPrompts: () => apiFetch<PromptVersionResponse[]>("/api/v1/admin/prompts"),
  createPrompt: (body: Record<string, unknown>) =>
    apiFetch<PromptVersionResponse>("/api/v1/admin/prompts", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  listUsers: () => apiFetch<UserResponse[]>("/api/v1/admin/users"),
  updateUserRole: (userId: string, role: UserRole) =>
    apiFetch<UserResponse>(`/api/v1/admin/users/${userId}/role`, {
      method: "PATCH",
      body: JSON.stringify({ role }),
    }),
  listAuditEvents: (limit = 100) =>
    apiFetch<AuditEventResponse[]>(`/api/v1/admin/audit-events?limit=${limit}`),
  getAnomalies: () => apiFetch<AnomalyReportResponse>("/api/v1/admin/anomalies"),
  listApiKeys: () => apiFetch<ApiKeyResponse[]>("/api/v1/admin/api-keys"),
  createApiKey: (body: { name: string; workflow_id: string; role: "viewer" | "operator" }) =>
    apiFetch<ApiKeyCreatedResponse>("/api/v1/admin/api-keys", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  revokeApiKey: (keyId: string) =>
    apiFetch<void>(`/api/v1/admin/api-keys/${keyId}`, { method: "DELETE" }),

  listConnectorCatalog: (params?: { category?: number; wave?: number; q?: string }) => {
    const qs = new URLSearchParams();
    if (params?.category) qs.set("category", String(params.category));
    if (params?.wave) qs.set("wave", String(params.wave));
    if (params?.q) qs.set("q", params.q);
    const q = qs.toString();
    return apiFetch<ConnectorCatalogEntry[]>(`/api/v1/admin/connectors/catalog${q ? `?${q}` : ""}`);
  },
  listConnectorInstances: () =>
    apiFetch<TenantConnectorInstance[]>("/api/v1/admin/connectors/instances"),
  createConnectorInstance: (body: {
    connector_id: string;
    instance_slug: string;
    display_name: string;
    base_url: string;
    is_enabled: boolean;
    dry_run_default: boolean;
    allow_internal_service: boolean;
    credentials: Record<string, string>;
    webhook_secret_current: string;
    target_workflow_id: string;
  }) =>
    apiFetch<TenantConnectorInstance>("/api/v1/admin/connectors/instances", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateConnectorInstance: (id: string, body: Record<string, unknown>) =>
    apiFetch<TenantConnectorInstance>(`/api/v1/admin/connectors/instances/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteConnectorInstance: (id: string) =>
    apiFetch<void>(`/api/v1/admin/connectors/instances/${id}`, { method: "DELETE" }),
  testConnectorInstance: (id: string) =>
    apiFetch<ConnectorTestResult>(`/api/v1/admin/connectors/instances/${id}/test`, {
      method: "POST",
    }),
  generateConnectorManifest: (body: Record<string, unknown>) =>
    apiFetch<Record<string, unknown>>("/api/v1/admin/connectors/manifests/generate", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  importConnectorManifest: (manifest: Record<string, unknown>) =>
    apiFetch<ConnectorCatalogEntry>("/api/v1/admin/connectors/manifests/import", {
      method: "POST",
      body: JSON.stringify({ manifest }),
    }),

  downloadAuditExport: async (format: "csv" | "json") => {
    const headers = new Headers();
    if (_accessToken) headers.set("Authorization", `Bearer ${_accessToken}`);
    const resp = await fetch(
      `${API_BASE_URL}/api/v1/admin/audit-events/export?format=${format}`,
      { headers, credentials: "include" }
    );
    if (!resp.ok) throw new ApiError(resp.status, "Export failed");
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `maoc_audit_events.${format}`;
    a.click();
    URL.revokeObjectURL(url);
  },
};
