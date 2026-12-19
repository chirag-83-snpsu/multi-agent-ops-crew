"""
Live Wave-1 OSS container integration tests (Prometheus, Grafana Loki, Gitea, Metabase).
Intended to run on a Docker network connected to infra/docker-compose.free.yml services.
Run via: uv run --no-sync pytest integration_tests/oss_live_suite.py -v
"""
import os

import httpx
import pytest

from app.core.config import get_settings
from app.tools.connectors.base import ConnectorContext, http_json_request
from app.tools.ssrf import SSRFBlockedError, validate_outbound_url

PROMETHEUS_URL = os.environ.get("OSS_PROMETHEUS_URL", "http://prometheus:9090")
LOKI_URL = os.environ.get("OSS_LOKI_URL", "http://loki:3100")
GITEA_URL = os.environ.get("OSS_GITEA_URL", "http://gitea:3000")
METABASE_URL = os.environ.get("OSS_METABASE_URL", "http://metabase:3000")


@pytest.fixture(autouse=True)
def configure_trusted_oss_services(monkeypatch):
    monkeypatch.setenv("TRUSTED_INTERNAL_SERVICES", "prometheus,loki,gitea,metabase")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_live_prometheus_promql_query():
    ctx = ConnectorContext(
        connector_id="prometheus",
        base_url=PROMETHEUS_URL,
        allow_internal_service=True,
    )
    res = await http_json_request(
        ctx=ctx,
        method="GET",
        path="/api/v1/query",
        auth_scheme="none",
        query_params={"query": "up"},
    )
    assert res["status"] == "success"
    assert "data" in res


@pytest.mark.asyncio
async def test_live_loki_labels_query():
    ctx = ConnectorContext(
        connector_id="grafana_loki",
        base_url=LOKI_URL,
        allow_internal_service=True,
    )
    res = await http_json_request(
        ctx=ctx,
        method="GET",
        path="/loki/api/v1/labels",
        auth_scheme="none",
    )
    assert res["status"] == "success"


@pytest.mark.asyncio
async def test_live_gitea_version_and_404_error_handling():
    ctx = ConnectorContext(
        connector_id="gitea",
        base_url=GITEA_URL,
        allow_internal_service=True,
    )
    res = await http_json_request(
        ctx=ctx,
        method="GET",
        path="/api/v1/version",
        auth_scheme="none",
    )
    assert "version" in res

    with pytest.raises(httpx.HTTPStatusError) as exc_info:
        await http_json_request(
            ctx=ctx,
            method="GET",
            path="/api/v1/repos/nonexistent/nonexistent",
            auth_scheme="none",
        )
    assert exc_info.value.response.status_code == 404


@pytest.mark.asyncio
async def test_live_metabase_health():
    ctx = ConnectorContext(
        connector_id="metabase",
        base_url=METABASE_URL,
        allow_internal_service=True,
    )
    res = await http_json_request(
        ctx=ctx,
        method="GET",
        path="/api/health",
        auth_scheme="none",
    )
    assert res["status"] == "ok"


def test_ssrf_still_blocks_loopback_and_metadata_during_oss_mode():
    for forbidden in (
        "http://127.0.0.1:9090/api/v1/query",
        "http://169.254.169.254/latest/meta-data/",
        "http://localhost:3000/api/health",
    ):
        with pytest.raises(SSRFBlockedError):
            validate_outbound_url(forbidden, allow_trusted_internal=True)
