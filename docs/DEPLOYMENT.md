# Deployment Readiness Guide (`OPS//CREW`)

This repository is container-ready (`backend/Dockerfile`, `frontend/Dockerfile`, `docker-compose.yml`, `infra/docker-compose.free.yml`) and passes automated CI gates across unit tests, PostgreSQL 16 + Redis 7 integration, ESLint/TypeScript/Next.js builds, Selenium E2E, and Trivy container scans.

Continuous deployment (CD) is **intentionally not auto-enabled** until you choose a target environment and configure its secrets.

---

## Supported Deployment Targets & Required Configuration

### Option 1: Docker Compose on a VPS / Cloud VM (Recommended for Full 100-App Stack)
Includes PostgreSQL 16, Redis 7, FastAPI API, ARQ Worker, Next.js Frontend, Langfuse, and optional Wave 1–3 self-hosted OSS containers (`infra/docker-compose.free.yml`).

**Required GitHub Secrets (if automating via SSH CD):**
- `DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_KEY`
- Production `.env` on target host with:
  - `APP_ENV=production`
  - `VAULT_MASTER_KEY` (32+ char random secret)
  - `JWT_CURRENT_SECRET` (32+ char random secret) & `COOKIE_SECURE=true`
  - `POSTGRES_PASSWORD`, `MAOC_APP_PASSWORD`, `REDIS_PASSWORD`
  - `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` and `LLM_MOCK_MODE=false`
  - `SEED_DEMO_USERS=false`
  - `CORS_ORIGINS` & `NEXT_PUBLIC_API_BASE_URL` set to your HTTPS domain

### Option 2: GitHub Container Registry (GHCR) Image Publishing
**Required Setup:**
- Workflow permission `packages: write` on a release/tag workflow (`on: push: tags: ['v*']`) using `${{ secrets.GITHUB_TOKEN }}` to push `ghcr.io/<owner>/maoc-backend` and `ghcr.io/<owner>/maoc-frontend`.

### Option 3: Vercel (Frontend) + Managed Container Backend
`frontend/` is a Next.js 15 App Router project (`package.json`).
**Required GitHub Secrets / Vercel Env Vars:**
- `VERCEL_TOKEN`, `VERCEL_ORG_ID`, `VERCEL_PROJECT_ID`
- Build/Runtime env: `NEXT_PUBLIC_API_BASE_URL` pointing to your deployed HTTPS FastAPI backend, `NEXT_PUBLIC_ENABLE_DEV_ROLE_SWITCH=false`.
- Note: The FastAPI backend, ARQ worker, PostgreSQL 16, and Redis 7 still require container/managed hosting outside Vercel.
