"""SSRF-safe website fetcher and BeautifulSoup content extractor."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from app.config import Settings, get_settings
from app.utils.validators import (
    InvalidURLError,
    SSRFProtectionError,
    is_valid_email,
    normalize_and_validate_phone,
    validate_public_url,
)


class WebsiteFetchError(RuntimeError):
    """Raised when a target website cannot be fetched or parsed."""


@dataclass
class ExtractedWebsite:
    """Structured content extracted from a target website."""

    requested_url: str
    final_url: str
    domain: str
    title: str = ""
    meta_description: str = ""
    meta_keywords: list[str] = field(default_factory=list)
    og_site_name: str = ""
    h1s: list[str] = field(default_factory=list)
    h2s: list[str] = field(default_factory=list)
    nav_links: list[str] = field(default_factory=list)
    body_text: str = ""
    emails: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)
    social_links: list[str] = field(default_factory=list)
    schema_types: list[str] = field(default_factory=list)


_SOCIAL_HOSTS = (
    "linkedin.com",
    "facebook.com",
    "instagram.com",
    "twitter.com",
    "x.com",
    "youtube.com",
    "threads.net",
    "wa.me",
)

_EMAIL_FINDER = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_FINDER = re.compile(r"(?:\+?\d[\d\s().-]{7,18}\d)")


class WebsiteExtractor:
    """Fetches a public URL safely (with redirect SSRF checks) and extracts clean text."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()

    async def extract(self, raw_url: str) -> ExtractedWebsite:
        """Validate URL, fetch HTML safely across redirects, and parse structured fields."""
        current_url = validate_public_url(raw_url)
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/128.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }

        max_redirects = 5
        response: Optional[httpx.Response] = None
        async with httpx.AsyncClient(
            timeout=self.settings.REQUEST_TIMEOUT_SECONDS,
            follow_redirects=False,
            headers=headers,
        ) as client:
            for _ in range(max_redirects + 1):
                try:
                    response = await client.get(current_url)
                except httpx.TimeoutException as exc:
                    raise WebsiteFetchError(f"Request timed out while fetching {current_url}") from exc
                except httpx.HTTPError as exc:
                    raise WebsiteFetchError(f"Failed to connect to {current_url}: {exc}") from exc

                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location")
                    if not location:
                        break
                    next_url = urljoin(current_url, location)
                    # Validate every redirect hop against SSRF rules
                    current_url = validate_public_url(next_url)
                    continue
                break
            else:
                raise WebsiteFetchError("Too many redirects while fetching website.")

        assert response is not None
        if response.status_code >= 400:
            raise WebsiteFetchError(
                f"Website returned HTTP {response.status_code} for {current_url}"
            )

        content_type = (response.headers.get("content-type") or "").lower()
        if "text/html" not in content_type and "application/xhtml" not in content_type and content_type:
            raise WebsiteFetchError(
                f"Unsupported content type '{content_type}'. Expected an HTML web page."
            )

        return self.parse_html(
            requested_url=raw_url,
            final_url=str(response.url),
            html=response.text,
        )

    def parse_html(self, requested_url: str, final_url: str, html: str) -> ExtractedWebsite:
        """Parse raw HTML into clean structured fields without sending bloat to the LLM."""
        soup = BeautifulSoup(html or "", "html.parser")
        parsed_url = urlparse(final_url)
        domain = (parsed_url.hostname or "").lower().removeprefix("www.")

        # Extract schema.org types before stripping <script> tags
        schema_types: list[str] = []
        for ld_tag in soup.find_all("script", attrs={"type": "application/ld+json"}):
            raw_json = (ld_tag.string or "").strip()
            if not raw_json:
                continue
            try:
                data = json.loads(raw_json)
                items = data if isinstance(data, list) else [data]
                for item in items:
                    if isinstance(item, dict) and item.get("@type"):
                        t = item["@type"]
                        if isinstance(t, list):
                            schema_types.extend(str(x) for x in t)
                        else:
                            schema_types.append(str(t))
            except (json.JSONDecodeError, TypeError):
                continue

        title = soup.title.get_text(" ", strip=True) if soup.title else ""

        meta_desc = ""
        meta_keywords: list[str] = []
        og_site_name = ""
        for meta in soup.find_all("meta"):
            name = (meta.get("name") or "").strip().lower()
            prop = (meta.get("property") or "").strip().lower()
            content = (meta.get("content") or "").strip()
            if not content:
                continue
            if name == "description" and not meta_desc:
                meta_desc = content
            elif prop == "og:description" and not meta_desc:
                meta_desc = content
            elif name == "keywords":
                meta_keywords = [k.strip() for k in content.split(",") if k.strip()][:15]
            elif prop == "og:site_name" and not og_site_name:
                og_site_name = content

        # Extract links before stripping nav/footer
        social_links: list[str] = []
        emails: set[str] = set()
        phones: set[str] = set()
        nav_links: list[str] = []

        for anchor in soup.find_all("a", href=True):
            href = anchor["href"].strip()
            label = anchor.get_text(" ", strip=True)
            if href.startswith("mailto:"):
                candidate = href[7:].split("?")[0].strip()
                if is_valid_email(candidate):
                    emails.add(candidate.lower())
            elif href.startswith("tel:"):
                normalized = normalize_and_validate_phone(href[4:])
                if normalized:
                    phones.add(normalized)
            elif any(s in href.lower() for s in _SOCIAL_HOSTS):
                if href not in social_links and len(social_links) < 15:
                    social_links.append(href)

            # Capture top navigation labels as service/offering hints
            if label and 2 <= len(label) <= 45 and label not in nav_links:
                if anchor.find_parent(["nav", "header"]):
                    nav_links.append(label)

        h1s = [h.get_text(" ", strip=True) for h in soup.find_all("h1") if h.get_text(strip=True)][:10]
        h2s = [h.get_text(" ", strip=True) for h in soup.find_all("h2") if h.get_text(strip=True)][:15]

        # Remove non-content tags to minimize LLM tokens and noise
        for tag in soup(["script", "style", "noscript", "svg", "iframe", "canvas"]):
            tag.decompose()

        raw_text = soup.get_text(" ", strip=True)
        cleaned_text = re.sub(r"\s+", " ", raw_text).strip()

        # Also scan visible text for emails/phones
        for match in _EMAIL_FINDER.findall(cleaned_text[:8000]):
            if is_valid_email(match):
                emails.add(match.lower())
        for match in _PHONE_FINDER.findall(cleaned_text[:8000]):
            normalized = normalize_and_validate_phone(match)
            if normalized and len(re.sub(r"\D", "", normalized)) >= 10:
                phones.add(normalized)

        return ExtractedWebsite(
            requested_url=requested_url,
            final_url=final_url,
            domain=domain,
            title=title,
            meta_description=meta_desc,
            meta_keywords=meta_keywords,
            og_site_name=og_site_name,
            h1s=h1s,
            h2s=h2s,
            nav_links=nav_links[:20],
            body_text=cleaned_text[: self.settings.MAX_HTML_CHARS],
            emails=sorted(emails)[:5],
            phones=sorted(phones)[:5],
            social_links=social_links,
            schema_types=list(dict.fromkeys(schema_types))[:8],
        )


__all__ = [
    "ExtractedWebsite",
    "InvalidURLError",
    "SSRFProtectionError",
    "WebsiteExtractor",
    "WebsiteFetchError",
]
