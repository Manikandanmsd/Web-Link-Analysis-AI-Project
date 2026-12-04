"""URL, SSRF, email, phone, and profile URL validation utilities."""

from __future__ import annotations

import ipaddress
import re
import socket
from typing import Optional
from urllib.parse import urlparse


class InvalidURLError(ValueError):
    """Raised when a URL is malformed or uses an unsupported scheme."""


class SSRFProtectionError(ValueError):
    """Raised when a URL resolves to a private, loopback, or internal IP."""


_BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",
    "metadata",
}

_EMAIL_REGEX = re.compile(
    r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$"
)

_IGNORED_EMAIL_DOMAINS = {
    "example.com",
    "example.org",
    "example.net",
    "domain.com",
    "email.com",
    "test.com",
    "sentry.io",
    "wixpress.com",
    "w3.org",
    "schema.org",
}

_IGNORED_EMAIL_EXTENSIONS = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".svg",
    ".webp",
    ".css",
    ".js",
)

_NON_PROFILE_PATHS = (
    "/search",
    "/login",
    "/signin",
    "/signup",
    "/register",
    "/privacy",
    "/terms",
    "/help",
    "/support",
    "/policies",
    "/sharer",
    "/intent/",
    "/oauth",
)


def _is_disallowed_ip(ip_str: str) -> bool:
    """Return True if IP address is private, loopback, link-local, or reserved."""
    ip_obj = ipaddress.ip_address(ip_str)
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_public_url(raw_url: str, resolve_dns: bool = True) -> str:
    """Validate that a URL is a well-formed public http/https URL safe from SSRF.

    Args:
        raw_url: User-supplied URL string.
        resolve_dns: Whether to perform DNS lookup to block private IP targets.

    Returns:
        Normalized URL string.

    Raises:
        InvalidURLError: If URL syntax or scheme is invalid.
        SSRFProtectionError: If hostname or resolved IP targets an internal network.
    """
    candidate = (raw_url or "").strip()
    if not candidate:
        raise InvalidURLError("URL cannot be empty.")

    if "://" not in candidate:
        candidate = f"https://{candidate}"

    parsed = urlparse(candidate)
    if parsed.scheme.lower() not in {"http", "https"}:
        raise InvalidURLError("Only http and https URLs are supported.")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise InvalidURLError("URL must contain a valid hostname.")

    if (
        hostname in _BLOCKED_HOSTNAMES
        or hostname.endswith(".local")
        or hostname.endswith(".internal")
        or hostname.endswith(".localhost")
    ):
        raise SSRFProtectionError(
            f"Blocked access to internal or restricted host: {hostname}"
        )

    # Check literal IP addresses first
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        if _is_disallowed_ip(hostname):
            raise SSRFProtectionError(
                f"Blocked access to non-public IP address: {hostname}"
            )
        return parsed.geturl()

    if "." not in hostname:
        raise InvalidURLError("Hostname must be a valid public domain name.")

    if resolve_dns:
        try:
            addr_info = socket.getaddrinfo(hostname, parsed.port or 443, type=socket.SOCK_STREAM)
        except socket.gaierror:
            # Allow HTTP layer to report unreachable domain gracefully if DNS fails temporarily,
            # unless it's clearly an internal name already caught above.
            return parsed.geturl()

        for _, _, _, _, sockaddr in addr_info:
            ip_str = sockaddr[0]
            if _is_disallowed_ip(ip_str):
                raise SSRFProtectionError(
                    f"Blocked SSRF attempt: {hostname} resolved to non-public IP {ip_str}"
                )

    return parsed.geturl()


def is_valid_email(email: str) -> bool:
    """Validate an extracted email address and filter out dummy/asset strings."""
    cleaned = (email or "").strip().lower()
    if not cleaned or len(cleaned) > 254:
        return False
    if cleaned.endswith(_IGNORED_EMAIL_EXTENSIONS):
        return False
    if not _EMAIL_REGEX.match(cleaned):
        return False
    domain = cleaned.split("@", 1)[1]
    if domain in _IGNORED_EMAIL_DOMAINS:
        return False
    return True


def normalize_and_validate_phone(raw_phone: str) -> Optional[str]:
    """Validate and normalize a public phone number to a clean display/tel format."""
    text = (raw_phone or "").strip()
    if not text:
        return None
    has_plus = text.startswith("+")
    digits = re.sub(r"\D", "", text)
    if len(digits) < 7 or len(digits) > 15:
        return None
    # Reject obvious placeholder sequences
    if len(set(digits)) <= 2 or digits in {"1234567890", "0123456789", "9876543210"}:
        return None
    return f"+{digits}" if has_plus or len(digits) >= 11 else digits


def is_valid_profile_url(url: str, platform: str) -> bool:
    """Check that a URL is a plausible public profile/website link (not search/login noise)."""
    try:
        parsed = urlparse((url or "").strip())
    except ValueError:
        return False

    if parsed.scheme.lower() not in {"http", "https", "mailto", "tel"}:
        return False

    if parsed.scheme.lower() == "mailto":
        return is_valid_email(parsed.path)

    if parsed.scheme.lower() == "tel":
        return normalize_and_validate_phone(parsed.path) is not None

    host = (parsed.hostname or "").lower()
    path = (parsed.path or "").lower()
    if not host:
        return False

    # Never emit generic search engine result pages
    if any(
        search_host in host
        for search_host in ("google.com", "bing.com", "duckduckgo.com", "yahoo.com")
    ) and ("/search" in path or "q=" in (parsed.query or "")):
        return False

    if any(bad in path for bad in _NON_PROFILE_PATHS):
        return False

    platform_norm = platform.lower()
    if platform_norm == "linkedin":
        return "linkedin.com" in host and any(
            seg in path for seg in ("/in/", "/company/", "/pub/")
        )
    if platform_norm == "x":
        return ("x.com" in host or "twitter.com" in host) and len(path.strip("/")) > 0
    if platform_norm == "youtube":
        return ("youtube.com" in host or "youtu.be" in host) and any(
            seg in path for seg in ("/@", "/channel/", "/c/", "/user/")
        )
    if platform_norm == "instagram":
        return "instagram.com" in host and len(path.strip("/")) > 0 and "/p/" not in path
    if platform_norm == "facebook":
        return ("facebook.com" in host or "fb.com" in host) and len(path.strip("/")) > 0
    if platform_norm == "threads":
        return "threads.net" in host and len(path.strip("/")) > 0
    if platform_norm == "whatsapp":
        return "wa.me" in host or "api.whatsapp.com" in host or "chat.whatsapp.com" in host
    return True
