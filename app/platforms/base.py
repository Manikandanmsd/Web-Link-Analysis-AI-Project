"""Base abstractions for independent platform discovery modules."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Optional

from app.schemas.prospect import ParsedQueryIntent
from app.services.search_service import SearchGateway
from app.utils.normalizers import extract_handle_from_url
from app.utils.validators import is_valid_profile_url


@dataclass
class RawSearchHit:
    """Normalized raw discovery result from any search or platform API."""

    platform: str
    title: str
    url: str
    snippet: str = ""
    source: str = "web_search"
    handle: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class PlatformStatus:
    """Execution status for an individual platform connector."""

    platform: str
    status: str  # ok | no_results | rate_limited | unavailable | error
    results_count: int = 0
    detail: str = ""


class BasePlatform(ABC):
    """Abstract base class for each supported discovery platform."""

    platform_name: str = "Base"

    @abstractmethod
    async def discover(
        self,
        intent: ParsedQueryIntent,
        raw_query: str,
    ) -> tuple[list[RawSearchHit], PlatformStatus]:
        """Discover public profiles on this platform for the given intent."""


class SiteSearchPlatform(BasePlatform):
    """Reusable site-scoped discovery connector powered by authorized SearchGateway."""

    site_domain: str = ""
    extra_terms: str = ""

    def __init__(self, search_gateway: Optional[SearchGateway] = None) -> None:
        self.search_gateway = search_gateway or SearchGateway()

    def build_query(self, intent: ParsedQueryIntent, raw_query: str) -> str:
        loc_parts = [p for p in (intent.location.city, intent.location.country) if p]
        loc_str = " ".join(loc_parts)
        parts = [f"site:{self.site_domain}", intent.interest]
        if loc_str:
            parts.append(loc_str)
        if self.extra_terms:
            parts.append(self.extra_terms)
        return " ".join(p for p in parts if p).strip()

    async def discover(
        self,
        intent: ParsedQueryIntent,
        raw_query: str,
    ) -> tuple[list[RawSearchHit], PlatformStatus]:
        search_query = self.build_query(intent, raw_query)
        try:
            items, backend_status = await self.search_gateway.search(search_query, num_results=6)
        except Exception as exc:
            return [], PlatformStatus(
                platform=self.platform_name,
                status="error",
                detail=str(exc),
            )

        if backend_status.startswith("rate_limited"):
            return [], PlatformStatus(
                platform=self.platform_name,
                status="rate_limited",
                detail=f"Public search throttled ({backend_status}); configure SERPAPI_API_KEY or GOOGLE_CSE_API_KEY for guaranteed quota.",
            )

        hits: list[RawSearchHit] = []
        for item in items:
            if not is_valid_profile_url(item.url, self.platform_name):
                continue
            hits.append(
                RawSearchHit(
                    platform=self.platform_name,
                    title=item.title,
                    url=item.url,
                    snippet=item.snippet,
                    source=item.backend,
                    handle=extract_handle_from_url(item.url),
                )
            )

        status = "ok" if hits else "no_results"
        return hits, PlatformStatus(
            platform=self.platform_name,
            status=status,
            results_count=len(hits),
            detail=backend_status,
        )
