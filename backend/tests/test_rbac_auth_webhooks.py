import hashlib
import hmac
import json
import time
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.routes_runs import set_run_enqueue_override
from app.core.seed import seed_initial_data
from app.main import create_app


async def _login(client: AsyncClient, email: str, password: str):
    return await client.post("/api/v1/auth/login", json={"email": email, "password": password})


@pytest.mark.asyncio
async def test_rbac_viewer_blocked_from_operator_and_admin_routes(db_session):
    await seed_initial_data(db_session)
    app = create_app()
    set_run_enqueue_override(None)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        viewer_login = await _login(client, "viewer@opscrew.dev", "ViewerOpsCrew!2026")
        assert viewer_login.status_code == 200
        viewer_headers = {"Authorization": f"Bearer {viewer_login.json()['access_token']}"}

        # Viewer CAN read runs & overview
        assert (await client.get("/api/v1/runs", headers=viewer_headers)).status_code == 200
        assert (await client.get("/api/v1/overview", headers=viewer_headers)).status_code == 200

        # Viewer receives 403 Forbidden on Operator & Admin endpoints
        assert (
            await client.post(
                "/api/v1/runs",
                json={
                    "workflow_id": "incident_triage",
                    "dry_run": True,
                    "input_payload": {
                        "incident_id": "INC-100",
                        "service": "api",
                        "severity": "sev2",
                        "title": "Forbidden check",
                        "summary": "Viewer cannot launch",
                    },
                },
                headers=viewer_headers,
            )
        ).status_code == 403

        fake_id = str(uuid4())
        assert (
            await client.post(f"/api/v1/runs/{fake_id}/cancel", headers=viewer_headers)
        ).status_code == 403
        assert (
            await client.post(
                f"/api/v1/runs/{fake_id}/resume",
                json={"reason": "test"},
                headers=viewer_headers,
            )
        ).status_code == 403
        assert (
            await client.post(
                f"/api/v1/approvals/{fake_id}/decide",
                json={"decision": "approved", "reason": "test"},
                headers=viewer_headers,
            )
        ).status_code == 403
        assert (
            await client.post(
                "/api/v1/admin/kill-switch",
                json={"enabled": True, "reason": "test"},
                headers=viewer_headers,
            )
        ).status_code == 403
        assert (
            await client.get("/api/v1/admin/audit-events", headers=viewer_headers)
        ).status_code == 403


@pytest.mark.asyncio
async def test_login_lockout_and_refresh_token_rotation(db_session):
    await seed_initial_data(db_session)
    app = create_app()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 5 failed attempts -> 5th triggers lockout (429)
        for _idx in range(4):
            r = await _login(client, "operator@opscrew.dev", "wrong-password")
            assert r.status_code == 401
        r5 = await _login(client, "operator@opscrew.dev", "wrong-password")
        assert r5.status_code == 429

        # Even valid password is locked out
        r6 = await _login(client, "operator@opscrew.dev", "OperatorOpsCrew!2026")
        assert r6.status_code == 429

        # Another account can log in, refresh cookie, and rotate
        adm = await _login(client, "admin@opscrew.dev", "AdminOpsCrew!2026")
        assert adm.status_code == 200
        assert "maoc_refresh" in adm.cookies

        ref = await client.post("/api/v1/auth/refresh")
        assert ref.status_code == 200
        assert ref.json()["access_token"]


@pytest.mark.asyncio
async def test_webhook_hmac_replay_and_size_cap(db_session):
    await seed_initial_data(db_session)
    enqueued: list[str] = []

    async def _noop_enqueue(run_id: str) -> None:
        enqueued.append(run_id)

    set_run_enqueue_override(_noop_enqueue)
    app = create_app()

    payload = json.dumps(
        {
            "incident_id": "INC-777",
            "service": "checkout",
            "severity": "sev1",
            "title": "PagerDuty alert",
            "summary": "Latency exceeded 3s threshold",
        }
    ).encode("utf-8")
    ts = str(int(time.time()))
    sig = hmac.new(b"test-pd-secret", ts.encode() + b"." + payload, hashlib.sha256).hexdigest()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Invalid signature -> 401
        bad_sig = await client.post(
            "/api/v1/webhooks/pagerduty",
            content=payload,
            headers={"X-Timestamp": ts, "X-Signature-256": "sha256=deadbeef"},
        )
        assert bad_sig.status_code == 401

        # Stale timestamp (> 5 min) -> 401
        stale_ts = str(int(time.time()) - 400)
        stale_sig = hmac.new(
            b"test-pd-secret", stale_ts.encode() + b"." + payload, hashlib.sha256
        ).hexdigest()
        stale_resp = await client.post(
            "/api/v1/webhooks/pagerduty",
            content=payload,
            headers={"X-Timestamp": stale_ts, "X-Signature-256": f"sha256={stale_sig}"},
        )
        assert stale_resp.status_code == 401

        # Oversized payload (> 256 KB) -> 413
        big_body = b"x" * (256 * 1024 + 10)
        big_resp = await client.post(
            "/api/v1/webhooks/pagerduty",
            content=big_body,
            headers={"X-Timestamp": ts, "X-Signature-256": f"sha256={sig}"},
        )
        assert big_resp.status_code == 413

        # Valid signed webhook -> 202
        ok_resp = await client.post(
            "/api/v1/webhooks/pagerduty",
            content=payload,
            headers={"X-Timestamp": ts, "X-Signature-256": f"sha256={sig}"},
        )
        assert ok_resp.status_code == 202

        # Admin Kill Switch blocks new webhooks and live runs
        adm_login = await _login(client, "admin@opscrew.dev", "AdminOpsCrew!2026")
        adm_headers = {"Authorization": f"Bearer {adm_login.json()['access_token']}"}
        ks = await client.post(
            "/api/v1/admin/kill-switch",
            json={"enabled": True, "reason": "Incident drill"},
            headers=adm_headers,
        )
        assert ks.status_code == 200
        assert ks.json()["enabled"] is True

        blocked_wh = await client.post(
            "/api/v1/webhooks/pagerduty",
            content=payload,
            headers={"X-Timestamp": ts, "X-Signature-256": f"sha256={sig}"},
        )
        assert blocked_wh.status_code == 503

    set_run_enqueue_override(None)
