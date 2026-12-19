import ipaddress
import socket
from urllib.parse import urlparse

from app.core.config import get_settings


class SSRFBlockedError(ValueError):
    """Raised when an outbound URL violates the SSRF or domain allow-list policy."""


def _is_forbidden_ip(ip_str: str) -> bool:
    try:
        ip_obj = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
        or str(ip_obj) == "169.254.169.254"
    )


def _domain_matches_allowlist(hostname: str, allowlist: list[str]) -> bool:
    host = hostname.lower().rstrip(".")
    for allowed in allowlist:
        allowed_clean = allowed.lower().lstrip("*.")
        if host == allowed_clean or host.endswith(f".{allowed_clean}"):
            return True
    return False


def validate_outbound_url(
    url: str, *, resolve_dns: bool = False, allow_trusted_internal: bool = False
) -> str:
    """
    Validate an outbound URL against strict scheme, private-IP blocklist, and allow-list.
    Blocks cloud metadata (169.254.169.254), loopback (127.0.0.1), RFC1918, and unapproved domains.
    When allow_trusted_internal=True (for Admin-registered Docker/VPC services), explicitly
    listed service hostnames in TRUSTED_INTERNAL_SERVICES may use HTTP/HTTPS on private VPC
    networks while still blocking cloud metadata, loopback, and raw IP literals.
    """
    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    if allow_trusted_internal:
        if scheme not in {"http", "https"}:
            raise SSRFBlockedError(f"Connector URL must use HTTP or HTTPS scheme (got '{parsed.scheme}')")
    elif scheme != "https":
        raise SSRFBlockedError(f"Outbound URL must use HTTPS scheme (got '{parsed.scheme}')")

    hostname = parsed.hostname
    if not hostname:
        raise SSRFBlockedError("Outbound URL missing hostname")

    host_lower = hostname.lower().rstrip(".")
    if host_lower in {"localhost", "localhost.localdomain", "metadata.google.internal"}:
        raise SSRFBlockedError(f"Forbidden internal hostname: {hostname}")

    if _is_forbidden_ip(hostname):
        raise SSRFBlockedError(f"Forbidden IP address in outbound URL: {hostname}")

    # Also reject pure IP addresses even if public unless explicitly allow-listed
    try:
        ipaddress.ip_address(hostname)
        raise SSRFBlockedError(f"Raw IP literals are blocked for outbound tools: {hostname}")
    except ValueError:
        pass

    settings = get_settings()
    is_trusted_internal = allow_trusted_internal and host_lower in settings.trusted_internal_service_list
    if not is_trusted_internal and not _domain_matches_allowlist(hostname, settings.allowed_outbound_domains):
        raise SSRFBlockedError(f"Domain '{hostname}' is not in outbound allow-list")

    if resolve_dns:
        try:
            default_port = 443 if scheme == "https" else 80
            infos = socket.getaddrinfo(hostname, parsed.port or default_port, type=socket.SOCK_STREAM)
            for info in infos:
                resolved_ip = info[4][0]
                if is_trusted_internal:
                    # Trusted Docker/VPC services may resolve to RFC1918, never link-local/loopback
                    ip_obj = ipaddress.ip_address(resolved_ip)
                    if (
                        ip_obj.is_loopback
                        or ip_obj.is_link_local
                        or ip_obj.is_multicast
                        or ip_obj.is_unspecified
                        or str(ip_obj) == "169.254.169.254"
                    ):
                        raise SSRFBlockedError(
                            f"Trusted service '{hostname}' resolved to forbidden IP {resolved_ip}"
                        )
                elif _is_forbidden_ip(resolved_ip):
                    raise SSRFBlockedError(
                        f"Hostname '{hostname}' resolved to forbidden IP {resolved_ip}"
                    )
        except socket.gaierror as exc:
            raise SSRFBlockedError(f"DNS resolution failed for '{hostname}': {exc}") from exc

    return url
