import hashlib
import hmac
import json
import time
from uuid import uuid4

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.seed import seed_initial_data
from app.main import create_app
from app.models.db_models import AuditEvent, ConnectorCatalogEntry
from app.orchestrator.state import AgentRole
from app.tools.connectors.base import ConnectorContext, build_auth_headers
from app.tools.connectors.catalog_data import register_all_connectors
from app.tools.gateway import ToolGateway, ToolPolicyError


@pytest.mark.asyncio
async def test_all_10_crm_apps_execute_and_enforce_hitl(db_session):
    await seed_initial_data(db_session)
    register_all_connectors()

    crm_apps = (
        "twenty_crm",
        "espocrm",
        "suitecrm",
        "frappe_crm",
        "odoo_crm",
        "dolibarr_crm",
        "krayin_crm",
        "civicrm",
        "monica_crm",
        "mautic",
    )

    for crm_id in crm_apps:
        read_res = await ToolGateway.execute(
            run_id=str(uuid4()),
            step_id=f"read-{crm_id}",
            agent_role=AgentRole.PLANNER,
            tool_name="crm_search_records",
            tool_args={"crm_app": crm_id, "query": "acme@example.com", "limit": 5},
            dry_run=False,
            db=db_session,
        )
        assert read_res["ok"] is True
        assert read_res["connector"] == crm_id
        assert read_res["mode"] == "sandbox"

        with pytest.raises(ToolPolicyError):
            await ToolGateway.execute(
                run_id=str(uuid4()),
                step_id=f"blocked-{crm_id}",
                agent_role=AgentRole.EXECUTOR,
                tool_name="crm_upsert_record",
                tool_args={
                    "crm_app": crm_id,
                    "email": "lead@acme.example",
                    "full_name": "Jane Lead",
                    "company": "Acme Corp",
                    "stage": "QUALIFIED",
                },
                dry_run=False,
                approval_granted=False,
                db=db_session,
            )

        dry_res = await ToolGateway.execute(
            run_id=str(uuid4()),
            step_id=f"dry-{crm_id}",
            agent_role=AgentRole.EXECUTOR,
            tool_name="crm_upsert_record",
            tool_args={
                "crm_app": crm_id,
                "email": "lead@acme.example",
                "full_name": "Jane Lead",
                "company": "Acme Corp",
                "stage": "QUALIFIED",
            },
            dry_run=True,
            db=db_session,
        )
        assert dry_res["simulated"] is True


def test_crm_auth_header_builders():
    hdrs, _ = build_auth_headers(
        "frappe_token", {"api_key": "fk_123", "api_secret": "fs_456"}, connector_id="frappe_crm"
    )
    assert hdrs["Authorization"] == "token fk_123:fs_456"

    hdrs_doli, _ = build_auth_headers("api_key_header", {"api_key": "dol_key"}, connector_id="dolibarr_crm")
    assert hdrs_doli["DOLAPIKEY"] == "dol_key"

    hdrs_civi, _ = build_auth_headers("api_key_header", {"token": "civi_tok"}, connector_id="civicrm")
    assert hdrs_civi["X-Civi-Auth"] == "Bearer civi_tok"

    hdrs_espo, _ = build_auth_headers("api_key_header", {"api_key": "espo_key"}, connector_id="espocrm")
    assert hdrs_espo["X-Api-Key"] == "espo_key"


@pytest.mark.asyncio
async def test_live_crm_http_adapter_and_oauth2_exchange(monkeypatch):
    calls: list[tuple[str, str, dict[str, str], dict | None]] = []

    class FakeResp:
        def __init__(self, status_code: int, payload: dict):
            self.status_code = status_code
            self._payload = payload
            self.content = json.dumps(payload).encode("utf-8")
            self.text = json.dumps(payload)

        def json(self):
            return self._payload

        def raise_for_status(self):
            return None

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, data=None, headers=None, **kwargs):
            calls.append(("POST", str(url), dict(headers or {}), data))
            return FakeResp(200, {"access_token": "oauth_tok_abc", "expires_in": 600})

        async def request(self, method, url, json=None, params=None, headers=None):
            calls.append((method, str(url), dict(headers or {}), json))
            return FakeResp(200, {"data": [{"id": "lead-live-1"}], "ok": True})

    import socket

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, *a, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("172.20.0.5", port))],
    )

    suite_ctx = ConnectorContext(
        connector_id="suitecrm",
        instance_slug="suite-prod",
        base_url="http://twenty-crm:3000",
        credentials={"client_id": "cid", "client_secret": "csec"},
        allow_internal_service=True,
    )
    res = await ToolGateway.execute(
        run_id=str(uuid4()),
        step_id="live-suite-read",
        agent_role=AgentRole.PLANNER,
        tool_name="crm_search_records",
        tool_args={"crm_app": "suitecrm", "query": "northstar@acme.com", "limit": 5},
        connector_context=suite_ctx,
    )
    assert res["ok"] is True
    assert any("/oauth/token" in c[1] for c in calls)
    assert any(c[2].get("Authorization") == "Bearer oauth_tok_abc" for c in calls)


@pytest.mark.asyncio
async def test_catalog_manifests_category_workflows_and_health_probe(db_session):
    await seed_initial_data(db_session)
    entries = {
        e.connector_id: e
        for e in (await db_session.execute(select(ConnectorCatalogEntry))).scalars().all()
    }
    assert entries["frappe_crm"].manifest_json["auth_scheme"] == "frappe_token"
    assert entries["dolibarr_crm"].manifest_json["webhooks"][0]["target_workflow_id"] == "crm_lead_ops"
    assert entries["chatwoot"].manifest_json["webhooks"][0]["target_workflow_id"] == "support_triage"
    assert entries["invoice_ninja"].manifest_json["webhooks"][0]["target_workflow_id"] == "finance_ops"
    assert entries["woocommerce"].manifest_json["webhooks"][0]["target_workflow_id"] == "ecommerce_refund_ops"
    assert entries["duckdb"].manifest_json["webhooks"][0]["target_workflow_id"] == "data_ops"
    assert entries["docuseal"].manifest_json["webhooks"][0]["target_workflow_id"] == "onboarding_ops"


@pytest.mark.asyncio
async def test_user_registration_and_crm_webhook_validation(db_session, monkeypatch):
    await seed_initial_data(db_session)
    app = create_app()
    monkeypatch.setattr("app.api.routes_webhooks.run_crew_execution", lambda *a, **kw: None)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        reg = await client.post(
            "/api/v1/auth/register",
            json={"email": "new.customer@acme.example", "password": "StrongPassword!2026"},
        )
        assert reg.status_code == 201
        reg_data = reg.json()
        assert reg_data["user"]["role"] == "viewer"
        assert reg_data["access_token"]

        dup = await client.post(
            "/api/v1/auth/register",
            json={"email": "new.customer@acme.example", "password": "StrongPassword!2026"},
        )
        assert dup.status_code == 409

        admin_login = await client.post(
            "/api/v1/auth/login",
            json={"email": "admin@opscrew.dev", "password": "AdminOpsCrew!2026"},
        )
        admin_tok = admin_login.json()["access_token"]

        conn = await client.post(
            "/api/v1/admin/connectors/instances",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={
                "connector_id": "dolibarr_crm",
                "instance_slug": "dolibarr-hook-test",
                "display_name": "Dolibarr Test",
                "base_url": "",
                "webhook_secret_current": "doli-hmac-secret",
                "target_workflow_id": "auto",
            },
        )
        assert conn.status_code == 201

        payload_bytes = json.dumps(
            {
                "crm_app": "dolibarr_crm",
                "lead_email": "buyer@dolibarr.example",
                "full_name": "Sam Buyer",
                "company": "Dolibarr Co",
                "stage": "QUALIFIED",
            }
        ).encode("utf-8")
        ts = str(int(time.time()))
        sig = hmac.new(b"doli-hmac-secret", ts.encode("utf-8") + b"." + payload_bytes, hashlib.sha256).hexdigest()

        hook = await client.post(
            "/api/v1/webhooks/dolibarr-hook-test",
            content=payload_bytes,
            headers={
                "Content-Type": "application/json",
                "X-Timestamp": ts,
                "X-Signature-256": f"sha256={sig}",
            },
        )
        assert hook.status_code == 202
        assert hook.json()["workflow_id"] == "crm_lead_ops"

    audits = (
        await db_session.execute(
            select(AuditEvent).where(AuditEvent.event_type == "auth.register")
        )
    ).scalars().all()
    assert len(audits) == 1
