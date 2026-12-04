"""Natural-language query understanding service for Prospect Discovery."""

from __future__ import annotations

import re
from typing import Optional

from app.config import Settings, get_settings
from app.schemas.prospect import ParsedLocation, ParsedQueryIntent
from app.services.cache_service import TTLCache, get_cache
from app.services.llm_service import LLMService

_QUERY_SYSTEM_PROMPT = """You extract structured prospect search intent from natural language queries.
Return ONLY valid JSON matching:
{
  "interest": "core topic, sport, industry, or niche",
  "audience": "target audience phrase",
  "location": {
    "city": "city name or empty string",
    "state": "state/province/region or empty string",
    "country": "country name or empty string"
  },
  "target_type": "individual | business | organization"
}"""

_CITY_TO_STATE_COUNTRY = {
    "washington dc": ("Washington DC", "District of Columbia", "USA"),
    "washington d.c.": ("Washington DC", "District of Columbia", "USA"),
    "new york": ("New York", "New York", "USA"),
    "san francisco": ("San Francisco", "California", "USA"),
    "los angeles": ("Los Angeles", "California", "USA"),
    "chicago": ("Chicago", "Illinois", "USA"),
    "austin": ("Austin", "Texas", "USA"),
    "london": ("London", "England", "UK"),
    "manchester": ("Manchester", "England", "UK"),
    "ahmedabad": ("Ahmedabad", "Gujarat", "India"),
    "mumbai": ("Mumbai", "Maharashtra", "India"),
    "bengaluru": ("Bengaluru", "Karnataka", "India"),
    "bangalore": ("Bengaluru", "Karnataka", "India"),
    "delhi": ("Delhi", "Delhi", "India"),
    "dubai": ("Dubai", "Dubai", "UAE"),
    "abu dhabi": ("Abu Dhabi", "Abu Dhabi", "UAE"),
    "toronto": ("Toronto", "Ontario", "Canada"),
    "singapore": ("Singapore", "", "Singapore"),
    "sydney": ("Sydney", "New South Wales", "Australia"),
}

_KNOWN_COUNTRIES = {
    "usa", "us", "united states", "uk", "united kingdom", "india", "uae",
    "united arab emirates", "canada", "australia", "germany", "france",
    "singapore", "japan", "brazil", "spain", "italy",
}

_BUSINESS_MARKERS = (
    "agency", "owners", "owner", "company", "companies", "business", "businesses",
    "restaurant", "restaurants", "clinic", "clinics", "studio", "studios", "firm",
    "shop", "store", "brand", "startup", "startups", "founders",
)


class QueryService:
    """Parses natural-language prospect queries into structured intent with caching."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        llm_service: Optional[LLMService] = None,
        cache: Optional[TTLCache] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.llm = llm_service or LLMService(self.settings)
        self.cache = cache or get_cache(self.settings.CACHE_TTL_SECONDS)

    async def parse(self, raw_query: str) -> tuple[ParsedQueryIntent, str]:
        """Return structured intent and provider label ('gemini', 'heuristic', etc.)."""
        cleaned = re.sub(r"\s+", " ", raw_query).strip()
        cache_key = TTLCache.make_key("nl_query_intent", cleaned)
        cached = self.cache.get(cache_key)
        if cached is not None:
            return ParsedQueryIntent.model_validate(cached["intent"]), cached["provider"]

        llm_res = await self.llm.generate_json(
            _QUERY_SYSTEM_PROMPT,
            f"Query: {cleaned}",
            temperature=0.1,
        )
        if llm_res.data:
            try:
                intent = ParsedQueryIntent.model_validate(llm_res.data)
                self.cache.set(
                    cache_key,
                    {"intent": intent.model_dump(), "provider": llm_res.provider},
                )
                return intent, llm_res.provider
            except Exception:
                pass

        intent = self._parse_heuristic(cleaned)
        self.cache.set(
            cache_key,
            {"intent": intent.model_dump(), "provider": "heuristic"},
        )
        return intent, "heuristic"

    def _parse_heuristic(self, query: str) -> ParsedQueryIntent:
        """Dynamic rule-based parser for arbitrary '<audience> in <location>' queries."""
        # Split on the first ' in ' / ' near ' / ' from ' / ' around '
        match = re.match(
            r"^(?P<audience>.+?)\s+(?:in|near|from|around|at)\s+(?P<loc>.+)$",
            query,
            flags=re.IGNORECASE,
        )
        if match:
            audience = match.group("audience").strip(" ,.-")
            loc_raw = match.group("loc").strip(" ,.-")
        else:
            audience = query
            loc_raw = ""

        # Extract interest by stripping generic audience nouns
        interest = re.sub(
            r"\b(lovers|enthusiasts|fans|owners|founders|experts|specialists|professionals|consultants|creators|agency)\b",
            "",
            audience,
            flags=re.IGNORECASE,
        )
        interest = re.sub(r"\s+", " ", interest).strip(" ,.-") or audience

        target_type = "individual"
        aud_lower = audience.lower()
        if any(m in aud_lower for m in ("agency", "restaurant", "company", "business", "clinic", "studio")):
            if "founder" not in aud_lower and "owner" not in aud_lower:
                target_type = "business"
            elif "agency" in aud_lower or "restaurant" in aud_lower:
                target_type = "business"

        location = self._parse_location(loc_raw)
        return ParsedQueryIntent(
            interest=interest,
            audience=audience,
            location=location,
            target_type=target_type,
        )

    def _parse_location(self, loc_raw: str) -> ParsedLocation:
        if not loc_raw:
            return ParsedLocation()

        # Normalize patterns like "Washington DC in USA" or "New York, USA"
        cleaned = re.sub(r"\s+\bin\b\s+", ", ", loc_raw, flags=re.IGNORECASE)
        lower_full = cleaned.lower()

        for known_city, (city, state, country) in _CITY_TO_STATE_COUNTRY.items():
            if known_city in lower_full:
                return ParsedLocation(city=city, state=state, country=country)

        parts = [p.strip() for p in re.split(r"[,/]+", cleaned) if p.strip()]
        if len(parts) == 1:
            tokens = parts[0].split()
            if len(tokens) >= 2 and tokens[-1].lower() in _KNOWN_COUNTRIES:
                country = tokens[-1].upper() if len(tokens[-1]) <= 3 else tokens[-1].title()
                city = " ".join(tokens[:-1])
                return ParsedLocation(city=city, country=country)
            if parts[0].lower() in _KNOWN_COUNTRIES:
                return ParsedLocation(country=parts[0])
            return ParsedLocation(city=parts[0])

        if len(parts) == 2:
            return ParsedLocation(city=parts[0], country=parts[1])

        return ParsedLocation(city=parts[0], state=parts[1], country=parts[-1])
