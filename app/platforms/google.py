"""Google public web & profile discovery module."""

from __future__ import annotations

from typing import Optional

from app.platforms.base import BasePlatform, PlatformStatus, RawSearchHit
from app.schemas.prospect import ParsedQueryIntent
from app.services.search_service import SearchGateway
from app.utils.normalizers import extract_handle_from_url
from app.utils.validators import is_valid_profile_url


def _classify_url_platform(url: str) -> str:
    lower = url.lower()
    if "linkedin.com" in lower:
        return "LinkedIn"
    if "x.com" in lower or "twitter.com" in lower:
        return "X"
    if "youtube.com" in lower or "youtu.be" in lower:
        return "YouTube"
    if "instagram.com" in lower:
        return "Instagram"
    if "facebook.com" in lower or "fb.com" in lower:
        return "Facebook"
    if "threads.net" in lower:
        return "Threads"
    if "wa.me" in lower or "api.whatsapp.com" in lower:
        return "WhatsApp"
    return "Google"


class GooglePlatform(BasePlatform):
    """Discovers public websites and indexed profiles via web search."""

    platform_name = "Google"

    def __init__(self, search_gateway: Optional[SearchGateway] = None) -> None:
        self.search_gateway = search_gateway or SearchGateway()

    async def discover(
        self,
        intent: ParsedQueryIntent,
        raw_query: str,
    ) -> tuple[list[RawSearchHit], PlatformStatus]:
        loc = " ".join(p for p in (intent.location.city, intent.location.country) if p)
        query = f"{intent.audience} {loc} profile OR contact OR website".strip()
        try:
            items, backend_status = await self.search_gateway.search(query, num_results=8)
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
            detected_platform = _classify_url_platform(item.url)
            if not is_valid_profile_url(item.url, detected_platform):
                continue
            hits.append(
                RawSearchHit(
                    platform=detected_platform,
                    title=item.title,
                    url=item.url,
                    snippet=item.snippet,
                    source=f"google_discovery:{item.backend}",
                    handle=extract_handle_from_url(item.url),
                )
            )

        return hits, PlatformStatus(
            platform=self.platform_name,
            status="ok" if hits else "no_results",
            results_count=len(hits),
            detail=backend_status,
        )
