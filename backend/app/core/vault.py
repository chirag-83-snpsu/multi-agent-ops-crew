import base64
import hashlib
import json
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


class VaultConfigurationError(RuntimeError):
    """Raised when the Control Plane Vault master key is missing in production."""


def _derive_fernet_key() -> bytes:
    settings = get_settings()
    raw_key = settings.vault_master_key.strip()
    if not raw_key:
        if settings.app_env == "production":
            raise VaultConfigurationError(
                "MAOC VAULT_MASTER_KEY must be configured in production."
            )
        raw_key = f"dev-vault:{settings.jwt_current_secret}"

    digest = hashlib.sha256(raw_key.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def _get_fernet() -> Fernet:
    return Fernet(_derive_fernet_key())


def encrypt_credentials(credentials: dict[str, Any]) -> str:
    """Encrypt a connector credentials dict into an opaque Fernet token."""
    payload = json.dumps(credentials, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return _get_fernet().encrypt(payload).decode("ascii")


def decrypt_credentials(token: str) -> dict[str, Any]:
    """Decrypt an opaque Fernet token back into a credentials dict."""
    if not token:
        return {}
    try:
        raw = _get_fernet().decrypt(token.encode("ascii"))
    except InvalidToken as exc:
        raise VaultConfigurationError("Failed to decrypt connector credentials") from exc
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        return {}
    return data


def mask_credentials(credentials: dict[str, Any]) -> dict[str, str]:
    """Return credential field names with masked placeholders for Admin UI/API responses."""
    return {str(k): "********" if v else "" for k, v in credentials.items()}


def scrub_known_secrets(value: Any, secret_values: list[str]) -> Any:
    """Scrub exact decrypted secret strings from arbitrary structures before logging/persistence."""
    non_empty = [s for s in secret_values if isinstance(s, str) and len(s) >= 4]
    if not non_empty:
        return value

    if isinstance(value, str):
        out = value
        for secret in non_empty:
            if secret in out:
                out = out.replace(secret, "[REDACTED_VAULT_SECRET]")
        return out
    if isinstance(value, dict):
        return {str(k): scrub_known_secrets(v, non_empty) for k, v in value.items()}
    if isinstance(value, list):
        return [scrub_known_secrets(item, non_empty) for item in value]
    if isinstance(value, tuple):
        return [scrub_known_secrets(item, non_empty) for item in value]
    return value
