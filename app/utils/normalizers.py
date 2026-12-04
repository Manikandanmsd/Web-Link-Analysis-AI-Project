"""Normalization helpers for prospect names, locations, handles, and URLs."""

from __future__ import annotations

import re
from urllib.parse import urlparse, urlunparse


_SUFFIXES_TO_STRIP = re.compile(
    r"\s*[-|•·]\s*(LinkedIn|Instagram|Facebook|YouTube|Threads|X|Twitter|Official).*$",
    re.IGNORECASE,
)

_HANDLE_PATTERN = re.compile(r"^[A-Za-z0-9._-]+$")


def normalize_url(url: str) -> str:
    """Normalize HTTP(S) URL by removing tracking query params and trailing slashes."""
    cleaned = (url or "").strip()
    if cleaned.startswith(("mailto:", "tel:")):
        return cleaned.lower() if cleaned.startswith("mailto:") else cleaned

    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "https").lower()
    netloc = parsed.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    path = parsed.path.rstrip("/") or ""
    # Drop common tracking queries while keeping functional ones (like ?phone= for WhatsApp)
    query = parsed.query if "phone=" in parsed.query or "v=" in parsed.query else ""
    return urlunparse((scheme, netloc, path, "", query, ""))


def normalize_name(raw_name: str) -> str:
    """Clean noisy platform suffixes and extra whitespace from a prospect name."""
    name = _SUFFIXES_TO_STRIP.sub("", (raw_name or "")).strip()
    name = re.sub(r"\s*\(@[^)]+\)\s*", " ", name)
    name = re.sub(r"\s+", " ", name).strip(" -|•·,:")
    return name


def name_match_key(name: str) -> str:
    """Return a canonical alphanumeric key for fuzzy name comparison."""
    cleaned = normalize_name(name).lower()
    cleaned = re.sub(r"[^a-z0-9\s]", "", cleaned)
    tokens = [t for t in cleaned.split() if len(t) > 1]
    return " ".join(tokens)


def extract_handle_from_url(url: str) -> str:
    """Extract a social media username/handle from a profile URL when present."""
    parsed = urlparse((url or "").strip())
    path = parsed.path.strip("/")
    if not path:
        return ""
    parts = [p for p in path.split("/") if p]
    if not parts:
        return ""

    # Patterns like /in/john-smith, /@johnsmith, /channel/UC..., /johnsmith
    candidate = parts[-1]
    if parts[0] in {"in", "pub", "c", "user", "company"} and len(parts) >= 2:
        candidate = parts[1]
    candidate = candidate.lstrip("@").lower()
    if candidate in {"posts", "reels", "videos", "about", "featured"} and len(parts) >= 2:
        candidate = parts[-2].lstrip("@").lower()

    if _HANDLE_PATTERN.match(candidate) and len(candidate) >= 3:
        return candidate
    return ""


def normalize_location(city: str = "", state: str = "", country: str = "") -> str:
    """Format non-empty location parts into a clean string."""
    parts = []
    for p in (city, state, country):
        cleaned = (p or "").strip()
        if cleaned and cleaned not in parts:
            parts.append(cleaned)
    return ", ".join(parts)
