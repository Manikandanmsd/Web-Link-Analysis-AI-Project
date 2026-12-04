"""YouTube public creator and channel discovery module."""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Optional

import httpx

from app.config import Settings, get_settings
from app.platforms.base import BasePlatform, PlatformStatus, RawSearchHit
from app.schemas.prospect import ParsedQueryIntent
from app.services.search_service import SearchGateway
from app.utils.normalizers import extract_handle_from_url

logger = logging.getLogger(__name__)


class YouTubePlatform(BasePlatform):
    """Discovers public YouTube channels via YouTube Data API v3 or public search."""

    platform_name = "YouTube"

    def __init__(
        self,
        settings: Optional[Settings] = None,
        search_gateway: Optional[SearchGateway] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.search_gateway = search_gateway or SearchGateway(self.settings)

    async def discover(
        self,
        intent: ParsedQueryIntent,
        raw_query: str,
    ) -> tuple[list[RawSearchHit], PlatformStatus]:
        loc = " ".join(p for p in (intent.location.city, intent.location.country) if p)
        query_text = f"{intent.interest} {loc}".strip()

        # 1. Official YouTube Data API v3 when key is configured
        if self.settings.YOUTUBE_API_KEY:
            try:
                hits = await self._discover_via_api(query_text)
                return hits, PlatformStatus(
                    platform=self.platform_name,
                    status="ok" if hits else "no_results",
                    results_count=len(hits),
                    detail="youtube_data_api_v3",
                )
            except Exception as exc:
                logger.warning("YouTube Data API failed: %s", exc)

        # 2. Public YouTube channel search page (parses ytInitialData JSON)
        if self.settings.ENABLE_LIVE_PUBLIC_SEARCH:
            try:
                hits = await self._discover_via_public_search(query_text)
                if hits:
                    return hits, PlatformStatus(
                        platform=self.platform_name,
                        status="ok",
                        results_count=len(hits),
                        detail="youtube_public_search",
                    )
            except Exception as exc:
                logger.debug("YouTube public HTML parse failed: %s", exc)

        # 3. SearchGateway site-scoped fallback
        items, backend_status = await self.search_gateway.search(
            f"site:youtube.com/@ {query_text}", num_results=5
        )
        hits = [
            RawSearchHit(
                platform=self.platform_name,
                title=item.title,
                url=item.url,
                snippet=item.snippet,
                source=item.backend,
                handle=extract_handle_from_url(item.url),
            )
            for item in items
            if "youtube.com/" in item.url.lower()
        ]
        return hits, PlatformStatus(
            platform=self.platform_name,
            status="ok" if hits else ("rate_limited" if backend_status.startswith("rate_limited") else "no_results"),
            results_count=len(hits),
            detail=backend_status,
        )

    async def _discover_via_api(self, query_text: str) -> list[RawSearchHit]:
        params = {
            "part": "snippet",
            "type": "channel",
            "q": query_text,
            "maxResults": 6,
            "key": self.settings.YOUTUBE_API_KEY,
        }
        async with httpx.AsyncClient(timeout=self.settings.REQUEST_TIMEOUT_SECONDS) as client:
            resp = await client.get("https://www.googleapis.com/youtube/v3/search", params=params)
            resp.raise_for_status()
            data = resp.json()

        hits: list[RawSearchHit] = []
        for item in data.get("items") or []:
            snippet = item.get("snippet") or {}
            channel_id = (item.get("id") or {}).get("channelId") or snippet.get("channelId")
            title = snippet.get("title") or ""
            if not channel_id or not title:
                continue
            url = f"https://www.youtube.com/channel/{channel_id}"
            hits.append(
                RawSearchHit(
                    platform=self.platform_name,
                    title=title,
                    url=url,
                    snippet=snippet.get("description") or "",
                    source="youtube_data_api_v3",
                    handle=channel_id.lower(),
                )
            )
        return hits

    async def _discover_via_public_search(self, query_text: str) -> list[RawSearchHit]:
        # sp=EgIQAg%3D%3D filters YouTube public search strictly to Channels
        params = {"search_query": query_text, "sp": "EgIQAg=="}
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/128.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "en-US,en;q=0.9",
        }
        async with httpx.AsyncClient(
            timeout=self.settings.REQUEST_TIMEOUT_SECONDS,
            follow_redirects=True,
            headers=headers,
        ) as client:
            resp = await client.get("https://www.youtube.com/results", params=params)
            resp.raise_for_status()

        match = re.search(r"var ytInitialData = (\{.*?\});</script>", resp.text)
        if not match:
            return []
        data = json.loads(match.group(1))
        hits: list[RawSearchHit] = []
        self._walk_channel_renderers(data, hits)
        return hits[:6]

    def _walk_channel_renderers(self, node: Any, out: list[RawSearchHit]) -> None:
        if len(out) >= 6:
            return
        if isinstance(node, dict):
            if "channelRenderer" in node:
                ch = node["channelRenderer"]
                title = (ch.get("title") or {}).get("simpleText", "").strip()
                canonical = (
                    (ch.get("navigationEndpoint") or {})
                    .get("browseEndpoint", {})
                    .get("canonicalBaseUrl", "")
                )
                channel_id = ch.get("channelId") or ""
                url = (
                    f"https://www.youtube.com{canonical}"
                    if canonical
                    else (f"https://www.youtube.com/channel/{channel_id}" if channel_id else "")
                )
                desc_runs = (ch.get("descriptionSnippet") or {}).get("runs") or []
                snippet = "".join(r.get("text", "") for r in desc_runs).strip()
                if title and url:
                    out.append(
                        RawSearchHit(
                            platform=self.platform_name,
                            title=title,
                            url=url,
                            snippet=snippet,
                            source="youtube_public_search",
                            handle=extract_handle_from_url(url),
                        )
                    )
                return
            for value in node.values():
                self._walk_channel_renderers(value, out)
        elif isinstance(node, list):
            for item in node:
                self._walk_channel_renderers(item, out)
