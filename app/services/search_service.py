"""Authorized search gateway supporting SerpAPI, Google CSE, Tavily, and public DuckDuckGo HTML."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Optional
from urllib.parse import parse_qs, unquote, urlparse

import httpx
from bs4 import BeautifulSoup

from app.config import Settings, get_settings
from app.services.cache_service import TTLCache, get_cache

logger = logging.getLogger(__name__)


@dataclass
class SearchResultItem:
    title: str
    url: str
    snippet: str
    backend: str


class SearchGateway:
    """Executes web and site-scoped queries via configured search backends with fallback."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        cache: Optional[TTLCache] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.cache = cache or get_cache(self.settings.CACHE_TTL_SECONDS)

    async def search(self, query: str, num_results: int = 8) -> tuple[list[SearchResultItem], str]:
        """Run search query through configured backends in priority order.

        Returns:
            Tuple of (results, status_note)
        """
        cache_key = TTLCache.make_key("search_gateway", f"{num_results}:{query}")
        cached = self.cache.get(cache_key)
        if cached is not None:
            return [SearchResultItem(**item) for item in cached], "cached"

        results: list[SearchResultItem] = []
        status_note = "no_backend"

        # 1. SerpAPI
        if self.settings.SERPAPI_API_KEY:
            try:
                results = await self._search_serpapi(query, num_results)
                status_note = "serpapi"
            except Exception as exc:
                logger.warning("SerpAPI search failed: %s", exc)
                status_note = f"serpapi_error:{exc}"

        # 2. Google Custom Search JSON API
        if not results and self.settings.GOOGLE_CSE_API_KEY and self.settings.GOOGLE_CSE_CX:
            try:
                results = await self._search_google_cse(query, num_results)
                status_note = "google_cse"
            except Exception as exc:
                logger.warning("Google CSE search failed: %s", exc)
                status_note = f"google_cse_error:{exc}"

        # 3. Tavily Search API
        if not results and self.settings.TAVILY_API_KEY:
            try:
                results = await self._search_tavily(query, num_results)
                status_note = "tavily"
            except Exception as exc:
                logger.warning("Tavily search failed: %s", exc)
                status_note = f"tavily_error:{exc}"

        # 4. Public DuckDuckGo HTML fallback (no API key required)
        if not results and self.settings.ENABLE_LIVE_PUBLIC_SEARCH:
            try:
                results, ddg_status = await self._search_duckduckgo_html(query, num_results)
                status_note = ddg_status
            except Exception as exc:
                logger.warning("Public web discovery failed: %s", exc)
                status_note = f"public_search_error:{exc}"

        if results:
            self.cache.set(
                cache_key,
                [
                    {
                        "title": r.title,
                        "url": r.url,
                        "snippet": r.snippet,
                        "backend": r.backend,
                    }
                    for r in results
                ],
                ttl=900,
            )

        return results, status_note

    async def _search_serpapi(self, query: str, num_results: int) -> list[SearchResultItem]:
        params = {
            "q": query,
            "api_key": self.settings.SERPAPI_API_KEY,
            "engine": "google",
            "num": min(num_results, 10),
        }
        async with httpx.AsyncClient(timeout=self.settings.REQUEST_TIMEOUT_SECONDS) as client:
            resp = await client.get("https://serpapi.com/search.json", params=params)
            resp.raise_for_status()
            data = resp.json()

        items: list[SearchResultItem] = []
        for entry in data.get("organic_results") or []:
            link = entry.get("link") or ""
            if link:
                items.append(
                    SearchResultItem(
                        title=entry.get("title") or "",
                        url=link,
                        snippet=entry.get("snippet") or "",
                        backend="serpapi",
                    )
                )
        return items[:num_results]

    async def _search_google_cse(self, query: str, num_results: int) -> list[SearchResultItem]:
        params = {
            "key": self.settings.GOOGLE_CSE_API_KEY,
            "cx": self.settings.GOOGLE_CSE_CX,
            "q": query,
            "num": min(num_results, 10),
        }
        async with httpx.AsyncClient(timeout=self.settings.REQUEST_TIMEOUT_SECONDS) as client:
            resp = await client.get("https://www.googleapis.com/customsearch/v1", params=params)
            resp.raise_for_status()
            data = resp.json()

        items: list[SearchResultItem] = []
        for entry in data.get("items") or []:
            link = entry.get("link") or ""
            if link:
                items.append(
                    SearchResultItem(
                        title=entry.get("title") or "",
                        url=link,
                        snippet=entry.get("snippet") or "",
                        backend="google_cse",
                    )
                )
        return items[:num_results]

    async def _search_tavily(self, query: str, num_results: int) -> list[SearchResultItem]:
        payload = {
            "api_key": self.settings.TAVILY_API_KEY,
            "query": query,
            "search_depth": "basic",
            "max_results": min(num_results, 10),
        }
        async with httpx.AsyncClient(timeout=self.settings.REQUEST_TIMEOUT_SECONDS) as client:
            resp = await client.post("https://api.tavily.com/search", json=payload)
            resp.raise_for_status()
            data = resp.json()

        items: list[SearchResultItem] = []
        for entry in data.get("results") or []:
            link = entry.get("url") or ""
            if link:
                items.append(
                    SearchResultItem(
                        title=entry.get("title") or "",
                        url=link,
                        snippet=entry.get("content") or "",
                        backend="tavily",
                    )
                )
        return items[:num_results]

    async def _search_duckduckgo_html(
        self, query: str, num_results: int
    ) -> tuple[list[SearchResultItem], str]:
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
            resp = await client.post("https://html.duckduckgo.com/html/", data={"q": query})
            if resp.status_code in {202, 403, 429}:
                return [], f"rate_limited_{resp.status_code}"
            resp.raise_for_status()

        html = resp.text
        if "anomaly" in html.lower() or "captcha" in html.lower():
            return [], "rate_limited_challenge"

        soup = BeautifulSoup(html, "html.parser")
        items: list[SearchResultItem] = []
        for block in soup.select(".result"):
            a_tag = block.select_one("a.result__a")
            if not a_tag:
                continue
            raw_href = a_tag.get("href") or ""
            resolved_url = self._unwrap_ddg_redirect(raw_href)
            if not resolved_url.startswith(("http://", "https://")):
                continue
            snippet_tag = block.select_one(".result__snippet")
            items.append(
                SearchResultItem(
                    title=a_tag.get_text(" ", strip=True),
                    url=resolved_url,
                    snippet=snippet_tag.get_text(" ", strip=True) if snippet_tag else "",
                    backend="duckduckgo_html",
                )
            )
            if len(items) >= num_results:
                break

        return items, "duckduckgo_html"

    @staticmethod
    def _unwrap_ddg_redirect(href: str) -> str:
        if "duckduckgo.com/l/" in href or href.startswith("/l/?"):
            parsed = urlparse(href)
            qs = parse_qs(parsed.query)
            if "uddg" in qs and qs["uddg"]:
                return unquote(qs["uddg"][0])
        if href.startswith("//"):
            return "https:" + href
        return re.sub(r"\s+", "", href)
