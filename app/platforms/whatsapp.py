"""Public WhatsApp contact links & public email discovery module."""

from __future__ import annotations

from typing import Optional

from app.platforms.base import BasePlatform, PlatformStatus, RawSearchHit
from app.schemas.prospect import ParsedQueryIntent
from app.services.search_service import SearchGateway
from app.utils.validators import is_valid_profile_url


class WhatsAppPlatform(BasePlatform):
    """Discovers publicly listed WhatsApp contact links (wa.me / api.whatsapp.com)."""

    platform_name = "WhatsApp"

    def __init__(self, search_gateway: Optional[SearchGateway] = None) -> None:
        self.search_gateway = search_gateway or SearchGateway()

    async def discover(
        self,
        intent: ParsedQueryIntent,
        raw_query: str,
    ) -> tuple[list[RawSearchHit], PlatformStatus]:
        loc = " ".join(p for p in (intent.location.city, intent.location.country) if p)
        query = f'(site:wa.me OR "api.whatsapp.com/send") {intent.interest} {loc}'.strip()
        try:
            items, backend_status = await self.search_gateway.search(query, num_results=5)
        except Exception as exc:
            return [], PlatformStatus(platform=self.platform_name, status="error", detail=str(exc))

        if backend_status.startswith("rate_limited"):
            return [], PlatformStatus(
                platform=self.platform_name,
                status="rate_limited",
                detail=f"Public search throttled ({backend_status}).",
            )

        hits: list[RawSearchHit] = []
        for item in items:
            if not is_valid_profile_url(item.url, "WhatsApp"):
                continue
            hits.append(
                RawSearchHit(
                    platform="WhatsApp",
                    title=item.title,
                    url=item.url,
                    snippet=item.snippet,
                    source=item.backend,
                )
            )

        return hits, PlatformStatus(
            platform=self.platform_name,
            status="ok" if hits else "no_results",
            results_count=len(hits),
            detail=backend_status,
        )
