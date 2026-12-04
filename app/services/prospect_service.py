"""Orchestrates multi-platform prospect discovery end-to-end."""

from __future__ import annotations

import asyncio
import time
from typing import Optional

from app.config import Settings, get_settings
from app.platforms.base import BasePlatform, PlatformStatus, RawSearchHit
from app.platforms.facebook import FacebookPlatform
from app.platforms.google import GooglePlatform
from app.platforms.instagram import InstagramPlatform
from app.platforms.linkedin import LinkedInPlatform
from app.platforms.threads import ThreadsPlatform
from app.platforms.whatsapp import WhatsAppPlatform
from app.platforms.x_platform import XPlatform
from app.platforms.youtube import YouTubePlatform
from app.schemas.prospect import ProspectDiscoveryResponse
from app.services.cache_service import TTLCache, get_cache
from app.services.deduplication_service import DeduplicationService
from app.services.profile_extractor import ProfileExtractor
from app.services.query_service import QueryService
from app.services.relevance_service import RelevanceService
from app.services.search_service import SearchGateway


class ProspectService:
    """Coordinates NL query parsing, concurrent platform discovery, filtering, and consolidation."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        query_service: Optional[QueryService] = None,
        platforms: Optional[list[BasePlatform]] = None,
        extractor: Optional[ProfileExtractor] = None,
        relevance_service: Optional[RelevanceService] = None,
        deduplication_service: Optional[DeduplicationService] = None,
        cache: Optional[TTLCache] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.cache = cache or get_cache(self.settings.CACHE_TTL_SECONDS)
        search_gateway = SearchGateway(self.settings, self.cache)

        self.query_service = query_service or QueryService(self.settings, cache=self.cache)
        self.platforms: list[BasePlatform] = platforms or [
            GooglePlatform(search_gateway),
            LinkedInPlatform(search_gateway),
            XPlatform(search_gateway),
            YouTubePlatform(self.settings, search_gateway),
            InstagramPlatform(search_gateway),
            FacebookPlatform(search_gateway),
            ThreadsPlatform(search_gateway),
            WhatsAppPlatform(search_gateway),
        ]
        self.extractor = extractor or ProfileExtractor()
        self.relevance_service = relevance_service or RelevanceService()
        self.deduplication_service = deduplication_service or DeduplicationService()

    async def discover(self, raw_query: str) -> ProspectDiscoveryResponse:
        """Execute full prospect discovery pipeline for a natural-language query."""
        started = time.perf_counter()
        cache_key = TTLCache.make_key("prospect_discovery", raw_query)
        cached = self.cache.get(cache_key)
        if cached is not None:
            resp = ProspectDiscoveryResponse.model_validate(cached)
            if resp.meta is not None:
                resp.meta["cached"] = True
                resp.meta["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 1)
            return resp

        intent, intent_provider = await self.query_service.parse(raw_query)

        # Run all platform connectors concurrently with independent error isolation
        tasks = [self._safe_discover(platform, intent, raw_query) for platform in self.platforms]
        results = await asyncio.gather(*tasks)

        all_hits: list[RawSearchHit] = []
        platform_statuses: list[dict[str, object]] = []
        for hits, status in results:
            all_hits.extend(hits)
            platform_statuses.append(
                {
                    "platform": status.platform,
                    "status": status.status,
                    "results_count": status.results_count,
                    "detail": status.detail,
                }
            )

        extracted = self.extractor.extract(all_hits, intent)
        relevant = self.relevance_service.filter_and_rank(extracted, intent)
        consolidated = self.deduplication_service.consolidate(relevant)

        response = ProspectDiscoveryResponse(
            success=True,
            query=raw_query,
            total_prospects=len(consolidated),
            prospects=consolidated,
            parsed_intent=intent,
            meta={
                "intent_provider": intent_provider,
                "search_backends": self.settings.configured_search_sources(),
                "raw_hits_collected": len(all_hits),
                "platform_status": platform_statuses,
                "cached": False,
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
            },
        )

        # Only cache responses that actually queried successfully (avoid caching transient all-throttled empty responses)
        if consolidated or all(s["status"] != "rate_limited" for s in platform_statuses):
            self.cache.set(cache_key, response.model_dump(), ttl=900)

        return response

    async def _safe_discover(
        self,
        platform: BasePlatform,
        intent,
        raw_query: str,
    ) -> tuple[list[RawSearchHit], PlatformStatus]:
        try:
            return await platform.discover(intent, raw_query)
        except Exception as exc:
            return [], PlatformStatus(
                platform=platform.platform_name,
                status="error",
                detail=str(exc),
            )
