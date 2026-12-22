from functools import lru_cache
import os

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: str = "development"
    log_level: str = "INFO"
    cors_origins: str = "http://localhost:3000"

    # Database
    database_url: str = "sqlite+aiosqlite:///./maoc_dev.db"
    migration_database_url: str = ""
    checkpoint_database_url: str = ""

    # Redis
    redis_url: str = "redis://localhost:6379/0"

    # Auth & JWT (dual-key rotation supported)
    jwt_algorithm: str = "HS256"
    jwt_current_secret: str = "dev-only-insecure-secret-change-me-32chars"
    jwt_previous_secret: str = ""
    jwt_access_token_expire_minutes: int = 15
    jwt_refresh_token_expire_days: int = 7
    cookie_secure: bool = False

    # Webhook secrets (dual-key rotation)
    webhook_pagerduty_current_secret: str = "dev-pagerduty-secret"
    webhook_pagerduty_previous_secret: str = ""
    webhook_github_current_secret: str = "dev-github-secret"
    webhook_github_previous_secret: str = ""
    webhook_slack_current_secret: str = "dev-slack-secret"
    webhook_slack_previous_secret: str = ""
    webhook_max_body_bytes: int = 256 * 1024  # 256 KB
    webhook_replay_window_seconds: int = 300  # +- 5 minutes

    # Login brute-force & API rate limiting
    login_max_attempts: int = 5
    login_lockout_seconds: int = 900  # 15 minutes
    api_rate_limit_per_minute: int = 180
    webhook_rate_limit_per_minute: int = 60

    # Optional live integration credentials (blank = deterministic sandbox mode)
    slack_approval_webhook_url: str = ""
    jira_base_url: str = ""
    jira_user_email: str = ""
    jira_api_token: str = ""

    # LLM Routing (Free providers supported natively: Groq, Google Gemini, NVIDIA NIM, OpenRouter, Ollama)
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    groq_api_key: str = ""
    gemini_api_key: str = ""
    nvidia_nim_api_key: str = ""
    openrouter_api_key: str = ""
    ollama_api_base: str = ""
    llm_planner_primary: str = "gpt-4o"
    llm_planner_fallback: str = "claude-3-5-sonnet-20241022"
    llm_executor_primary: str = "gpt-4o-mini"
    llm_executor_fallback: str = "claude-3-5-haiku-20241022"
    llm_verifier_primary: str = "gpt-4o"
    llm_verifier_fallback: str = "claude-3-5-sonnet-20241022"
    llm_notifier_primary: str = "gpt-4o-mini"
    llm_notifier_fallback: str = "claude-3-5-haiku-20241022"
    llm_mock_mode: bool = True

    # Guardrails, Quotas & Retention
    default_max_steps: int = 12
    default_max_cost_usd: float = 1.0
    default_max_retries: int = 3
    default_concurrency_quota: int = 5
    default_approval_sla_minutes: int = 60
    retention_run_steps_days: int = 90
    retention_audit_events_days: int = 365

    # Outbound SSRF domain allowlist & Trusted Self-Hosted Docker Services (G-01)
    outbound_domain_allowlist: str = (
        "api.github.com,slack.com,hooks.slack.com,api.pagerduty.com,atlassian.net,"
        "api.telegram.org,discord.com"
    )
    trusted_internal_services: str = (
        "twenty-crm,espocrm,mattermost,postal,chatwoot,zammad,gitlab,gitea,"
        "prometheus,alertmanager,loki,uptime-kuma,glitchtip,plane,bookstack,"
        "invoice-ninja,woocommerce,postgres,metabase,calcom,docuseal"
    )

    # Control Plane Credential Vault & Connector Guardrails
    vault_master_key: str = ""
    connectors_manifest_dir: str = ""
    g07_fatigue_cap_per_hour: int = 10
    refund_hitl_threshold_usd: float = 100.0

    # Langfuse & OpenTelemetry Observability
    langfuse_enabled: bool = False
    langfuse_host: str = "http://localhost:3001"
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    otel_exporter_otlp_endpoint: str = ""

    # Seed Demo Users (Development Only)
    seed_demo_users: bool = True
    seed_admin_password: str = "AdminOpsCrew!2026"
    seed_operator_password: str = "OperatorOpsCrew!2026"
    seed_viewer_password: str = "ViewerOpsCrew!2026"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def allowed_outbound_domains(self) -> list[str]:
        return [d.strip().lower() for d in self.outbound_domain_allowlist.split(",") if d.strip()]

    @property
    def trusted_internal_service_list(self) -> list[str]:
        return [s.strip().lower() for s in self.trusted_internal_services.split(",") if s.strip()]

    @property
    def effective_migration_url(self) -> str:
        return self.migration_database_url or self.database_url


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    if os.environ.get("APP_ENV") == "test":
        return Settings(_env_file=None)
    return Settings()
