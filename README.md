# Multi Agent Ops Crew (`OPS//CREW`)

Deterministic, observable, and human-supervised multi-agent operational automation platform.

- **Orchestrator:** 4-node `LangGraph` state machine (`Planner → Executor → Verifier → HITL Gate → Notifier`) backed by PostgreSQL 16 checkpoints
- **Safety Gateways:** Centralized `ToolGateway` (role allow-lists, Pydantic v2 `extra="forbid"`, SSRF/IP blocklist, Dry-Run switch, SHA-256 TOCTOU verification, Redis `SETNX` idempotency, Tenacity 3x backoff) & `LiteLLM` fallback router (`max_steps` / `max_cost_usd` ceilings)
- **Control Plane & Workers:** FastAPI + `PyJWT` + `Argon2id` RBAC + `SSE` single-use stream tickets + Redis 7 + `ARQ` concurrency semaphores & SLA watchdog
- **Frontend:** Next.js App Router + React Flow styled in **Kinetic Orange** (`#FF4D00` · `#000000` · `#FFFFFF`)

---

## Quickstart (< 10 Minutes)

### 1. Docker Compose Full Stack (Recommended)

```bash
cp .env.example .env
# Edit .env to set strong passwords/secrets if exposing beyond localhost
docker compose up --build
```

Services started:
- **Ops Console UI:** `http://localhost:3000`
- **FastAPI Control Plane & Docs:** `http://localhost:8000/docs`
- **Langfuse Trace Inspector:** `http://localhost:3001`
- **PostgreSQL 16:** `localhost:5432`
- **Redis 7:** `localhost:6379`

### 2. Local Development & Test Verification

#### Backend + Golden Evaluation Suite
```bash
cd backend
uv sync --python 3.12
uv run pytest tests/ ../evals/ -v
uv run ruff check app tests ../evals
```

#### Frontend
```bash
cd frontend
npm install
npm run typecheck
npm run build
npm run dev
```

### 3. Seeded Development RBAC Accounts (`SEED_DEMO_USERS=true`)
| Role | Email | Default Password (from `.env.example`) |
| :--- | :--- | :--- |
| `admin` | `admin@opscrew.dev` | `AdminOpsCrew!2026` |
| `operator` | `operator@opscrew.dev` | `OperatorOpsCrew!2026` |
| `viewer` | `viewer@opscrew.dev` | `ViewerOpsCrew!2026` |

---

## Signed Webhook Usage (`POST /api/v1/webhooks/{provider}`)

Supported providers: `pagerduty`, `github`, `slack`.

Requests must include:
- `X-Timestamp`: Unix epoch seconds within `±300s`
- `X-Signature-256`: `sha256=<hex>` computed over `f"{X-Timestamp}.{raw_body}"` using the provider's shared secret
- Body size `<= 256 KB`

---

## Operational Incident Runbooks

### Runbook 1: Emergency Kill Switch Activation
1. Activate immediately via UI (`/settings` or `[K]` in the Ops Console as `Admin`), or via API:
   ```bash
   curl -X POST http://localhost:8000/api/v1/admin/kill-switch \
     -H "Authorization: Bearer <ADMIN_JWT>" \
     -H "Content-Type: application/json" \
     -d '{"enabled": true, "reason": "Runaway webhook loop"}'
   ```
2. This immediately blocks new ARQ worker pickups, webhook triggers (`503`), live runs, and all write-tool calls in `ToolGateway`, and records `admin.kill_switch_toggled` in `audit_events`.
3. Once mitigated, clear the flag with `{"enabled": false, "reason": "Mitigated"}`.

### Runbook 2: Resuming a Failed Checkpoint Without Re-Running Completed Writes
1. Open the failed run in `/runs/<run_id>` (or inspect `GET /api/v1/runs/<run_id>`).
2. Click the failed node in the React Flow trace graph to review `error_detail`, `input_snapshot`, and `tool_calls`.
3. Supply sanitized `parameter_overrides` if needed and invoke **Resume from Checkpoint** (`POST /api/v1/runs/<run_id>/resume`). Already-completed write tools remain protected by 24h Redis `SETNX` idempotency locks (`run_id:step_id:tool_name`).

### Runbook 3: Zero-Downtime JWT & Webhook Secret Rotation
1. Copy the active secret into `JWT_PREVIOUS_SECRET` (or `WEBHOOK_<PROVIDER>_PREVIOUS_SECRET`).
2. Set the newly generated secret in `JWT_CURRENT_SECRET` (or `WEBHOOK_<PROVIDER>_CURRENT_SECRET`).
3. Rolling-restart `api` and `worker`. Tokens/signatures signed with either key validate cleanly during the rotation window.
4. Remove the `*_PREVIOUS_SECRET` value after the token TTL (15m access / 7d refresh) elapses.

### Runbook 4: Approval SLA Timeout & Escalation
- Every `WAITING_APPROVAL` gate schedules `expire_approval_job` in ARQ (`DEFAULT_APPROVAL_SLA_MINUTES=60`).
- If unaddressed when the timer fires, the approval marks `expired`, the run transitions to `CANCELLED`, and `approval.expired` is recorded in `audit_events`.
- To trigger a fresh triage after expiry, launch a new run from `/runs/new`.
