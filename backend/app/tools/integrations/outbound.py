import base64
from typing import Any

import httpx

from app.core.config import get_settings
from app.tools.ssrf import validate_outbound_url


async def send_slack_webhook_message(
    *, webhook_url: str | None, channel: str, message: str, severity: str
) -> dict[str, Any]:
    """
    Send a Slack alert using SSRF-validated webhook URL when configured,
    falling back to deterministic sandbox delivery when no webhook URL is set.
    """
    settings = get_settings()
    target_url = webhook_url or settings.slack_approval_webhook_url
    if not target_url:
        return {
            "delivered": True,
            "mode": "sandbox",
            "target": "slack",
            "channel": channel,
            "severity": severity,
            "ts": "1734500000.000100",
        }

    validate_outbound_url(target_url, resolve_dns=True)
    async with httpx.AsyncClient(timeout=8.0) as client:
        resp = await client.post(
            target_url,
            json={"channel": channel, "text": f"[{severity.upper()}] {message}"},
        )
        resp.raise_for_status()
    return {
        "delivered": True,
        "mode": "live",
        "target": "slack",
        "channel": channel,
        "severity": severity,
        "status_code": resp.status_code,
    }


async def create_jira_issue(
    *,
    api_url: str | None,
    project_key: str,
    summary: str,
    description: str,
    priority: str,
) -> dict[str, Any]:
    """
    Create a Jira issue via REST v3 when Jira credentials are configured,
    falling back cleanly to deterministic sandbox output otherwise.
    """
    settings = get_settings()
    base_url = (api_url or settings.jira_base_url).rstrip("/")
    if not base_url or not settings.jira_api_token or not settings.jira_user_email:
        return {
            "created": True,
            "mode": "sandbox",
            "target": "jira",
            "issue_key": f"{project_key}-4821",
            "priority": priority,
            "summary": summary,
        }

    endpoint = base_url if "/rest/api/" in base_url else f"{base_url}/rest/api/3/issue"
    validate_outbound_url(endpoint, resolve_dns=True)
    auth_raw = f"{settings.jira_user_email}:{settings.jira_api_token}".encode("utf-8")
    auth_header = f"Basic {base64.b64encode(auth_raw).decode('ascii')}"

    payload = {
        "fields": {
            "project": {"key": project_key},
            "summary": summary,
            "description": {
                "type": "doc",
                "version": 1,
                "content": [
                    {
                        "type": "paragraph",
                        "content": [{"type": "text", "text": description}],
                    }
                ],
            },
            "issuetype": {"name": "Task"},
            "priority": {"name": priority},
        }
    }

    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            endpoint,
            json=payload,
            headers={"Authorization": auth_header, "Accept": "application/json"},
        )
        resp.raise_for_status()
        data = resp.json()

    return {
        "created": True,
        "mode": "live",
        "target": "jira",
        "issue_key": data.get("key", f"{project_key}-LIVE"),
        "priority": priority,
        "summary": summary,
    }
