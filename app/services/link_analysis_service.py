"""Orchestrates Website Link Analysis: extraction, LLM analysis, caching, and fallback."""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from typing import Any, Optional

from app.config import Settings, get_settings
from app.schemas.link_analysis import (
    BrandInfo,
    CompetitorAnalysis,
    CompetitorItem,
    LinkAnalysisDetail,
    LinkAnalysisResponse,
    SEOImprovements,
    ServiceItem,
    TargetAudience,
    TargetSearchQuery,
)
from app.services.cache_service import TTLCache, get_cache
from app.services.llm_service import LLMService
from app.services.website_extractor import ExtractedWebsite, WebsiteExtractor

_STOPWORDS = {
    "about", "after", "all", "also", "and", "any", "are", "because", "been", "best",
    "build", "business", "but", "can", "com", "company", "contact", "content", "cookie",
    "cookies", "copyright", "could", "create", "data", "day", "for", "from", "get",
    "has", "have", "help", "here", "home", "how", "http", "https", "info", "into",
    "its", "just", "learn", "like", "login", "make", "more", "most", "need", "new",
    "not", "now", "one", "only", "our", "out", "over", "page", "privacy", "read",
    "reserved", "rights", "see", "service", "services", "sign", "site", "some",
    "start", "support", "terms", "than", "that", "the", "their", "them", "then",
    "there", "these", "they", "this", "those", "through", "time", "today", "use",
    "using", "very", "view", "want", "way", "web", "website", "well", "what", "when",
    "where", "which", "who", "why", "will", "with", "work", "world", "would", "www",
    "you", "your",
}

_SYSTEM_PROMPT = """You are a senior digital strategy, competitive intelligence, and SEO analyst.
Analyze the provided website content strictly using the extracted facts.
Do NOT invent fake search volumes or ranking numbers.
Clearly mark inferred competitor insights or inferred services where not explicitly stated on the page.

Return a single valid JSON object with this exact structure:
{
  "brand": {
    "name": "string",
    "category": "string",
    "summary": "string"
  },
  "analysis": {
    "competitor_analysis": {
      "brand_overview": "string",
      "competitors": [
        {
          "name": "string",
          "main_service": "string",
          "target_market": "string",
          "strengths": ["string"],
          "weaknesses": ["string"],
          "source_note": "AI-generated suggestion based on category and positioning"
        }
      ],
      "strengths": ["string"],
      "opportunities": ["string"]
    },
    "target_search_queries": [
      {
        "query": "string",
        "platforms": ["Google", "LinkedIn"],
        "intent": "string",
        "relevance": "string",
        "target_audience": "string"
      }
    ],
    "seo_improvements": {
      "primary_keyword": "string",
      "secondary_keywords": ["string"],
      "long_tail_keywords": ["string"],
      "recommended_title": "string (50-60 chars ideal)",
      "meta_description": "string (140-160 chars ideal)",
      "supporting_content": ["string"]
    },
    "top_services": [
      {
        "service_name": "string",
        "description": "string",
        "target_industry": "string",
        "target_customer": "string",
        "main_benefit": "string",
        "inferred": false
      }
    ],
    "target_audience": {
      "primary_audience": ["string"],
      "secondary_audience": ["string"],
      "industries": ["string"],
      "business_types": ["string"],
      "customer_profiles": ["string"],
      "location_focus": "string",
      "customer_needs": ["string"],
      "interests": ["string"],
      "marketing_segments": ["string"]
    }
  }
}
Requirements:
- Provide at least 3 relevant competitors in competitor_analysis.competitors.
- Provide exactly 5 target_search_queries covering Google, Facebook, Instagram, LinkedIn, and X across the list.
- Provide up to 5 top_services grounded in the extracted headings, navigation, and body text.
"""


class LinkAnalysisService:
    """End-to-end service for website extraction and 5-section AI analysis."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        extractor: Optional[WebsiteExtractor] = None,
        llm_service: Optional[LLMService] = None,
        cache: Optional[TTLCache] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.extractor = extractor or WebsiteExtractor(self.settings)
        self.llm = llm_service or LLMService(self.settings)
        self.cache = cache or get_cache(self.settings.CACHE_TTL_SECONDS)

    async def analyze(self, url: str) -> LinkAnalysisResponse:
        """Analyze a website URL and return the 5-section structured response."""
        started = time.perf_counter()
        cache_key = TTLCache.make_key("link_analysis", url)
        cached_payload = self.cache.get(cache_key)
        if cached_payload is not None:
            response = LinkAnalysisResponse.model_validate(cached_payload)
            if response.meta is not None:
                response.meta["cached"] = True
                response.meta["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 1)
            return response

        extracted = await self.extractor.extract(url)
        user_prompt = self._build_user_prompt(extracted)
        llm_result = await self.llm.generate_json(_SYSTEM_PROMPT, user_prompt)

        if llm_result.data:
            response = self._normalize_llm_output(extracted, llm_result.data)
            analysis_mode = "llm"
        else:
            response = self._build_heuristic_analysis(extracted)
            analysis_mode = "heuristic_fallback"

        response.meta = {
            "analysis_mode": analysis_mode,
            "llm_provider": llm_result.provider,
            "llm_model": llm_result.model,
            "cached": False,
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
            "extracted_signals": {
                "title": extracted.title,
                "h1_count": len(extracted.h1s),
                "h2_count": len(extracted.h2s),
                "body_chars": len(extracted.body_text),
                "public_emails_found": len(extracted.emails),
                "social_links_found": len(extracted.social_links),
            },
        }
        if llm_result.error:
            response.meta["llm_fallback_reason"] = llm_result.error

        self.cache.set(cache_key, response.model_dump())
        return response

    def _build_user_prompt(self, extracted: ExtractedWebsite) -> str:
        """Format compact extracted signals to minimize LLM input tokens."""
        payload = {
            "website_url": extracted.final_url,
            "domain": extracted.domain,
            "title": extracted.title,
            "og_site_name": extracted.og_site_name,
            "meta_description": extracted.meta_description,
            "meta_keywords": extracted.meta_keywords,
            "schema_types": extracted.schema_types,
            "h1_headings": extracted.h1s[:6],
            "h2_headings": extracted.h2s[:10],
            "navigation_items": extracted.nav_links[:12],
            "body_excerpt": extracted.body_text[:6500],
        }
        return (
            "Analyze this extracted website data and produce the 5 required sections:\n"
            + json.dumps(payload, ensure_ascii=False)
        )

    def _normalize_llm_output(
        self, extracted: ExtractedWebsite, raw: dict[str, Any]
    ) -> LinkAnalysisResponse:
        """Safely map LLM JSON output into strict Pydantic models with defaults."""
        fallback_brand = self._infer_brand_name(extracted)
        brand_raw = raw.get("brand") or {}
        brand = BrandInfo(
            name=str(brand_raw.get("name") or fallback_brand),
            category=str(brand_raw.get("category") or "Digital & Online Services"),
            summary=str(
                brand_raw.get("summary")
                or extracted.meta_description
                or f"Public website operating at {extracted.domain}."
            ),
        )

        analysis_raw = raw.get("analysis") or {}
        comp_raw = analysis_raw.get("competitor_analysis") or {}
        competitors = [
            CompetitorItem.model_validate(item)
            for item in (comp_raw.get("competitors") or [])
            if isinstance(item, dict) and item.get("name")
        ]
        competitor_analysis = CompetitorAnalysis(
            brand_overview=str(comp_raw.get("brand_overview") or brand.summary),
            competitors=competitors,
            strengths=[str(x) for x in (comp_raw.get("strengths") or [])][:6],
            opportunities=[str(x) for x in (comp_raw.get("opportunities") or [])][:6],
        )

        queries = [
            TargetSearchQuery.model_validate(q)
            for q in (analysis_raw.get("target_search_queries") or [])
            if isinstance(q, dict) and q.get("query")
        ][:5]

        seo_raw = analysis_raw.get("seo_improvements") or {}
        seo = SEOImprovements(
            primary_keyword=str(seo_raw.get("primary_keyword") or brand.category),
            secondary_keywords=[str(x) for x in (seo_raw.get("secondary_keywords") or [])][:8],
            long_tail_keywords=[str(x) for x in (seo_raw.get("long_tail_keywords") or [])][:8],
            recommended_title=str(
                seo_raw.get("recommended_title") or f"{brand.name} | {brand.category}"
            ),
            meta_description=str(seo_raw.get("meta_description") or brand.summary[:155]),
            supporting_content=[str(x) for x in (seo_raw.get("supporting_content") or [])][:8],
        )

        services = [
            ServiceItem.model_validate(s)
            for s in (analysis_raw.get("top_services") or [])
            if isinstance(s, dict) and s.get("service_name")
        ][:5]

        aud_raw = analysis_raw.get("target_audience") or {}
        target_audience = TargetAudience(
            primary_audience=[str(x) for x in (aud_raw.get("primary_audience") or [])][:6],
            secondary_audience=[str(x) for x in (aud_raw.get("secondary_audience") or [])][:6],
            industries=[str(x) for x in (aud_raw.get("industries") or [])][:6],
            business_types=[str(x) for x in (aud_raw.get("business_types") or [])][:6],
            customer_profiles=[str(x) for x in (aud_raw.get("customer_profiles") or [])][:6],
            location_focus=str(aud_raw.get("location_focus") or "Global"),
            customer_needs=[str(x) for x in (aud_raw.get("customer_needs") or [])][:6],
            interests=[str(x) for x in (aud_raw.get("interests") or [])][:6],
            marketing_segments=[str(x) for x in (aud_raw.get("marketing_segments") or [])][:6],
        )

        return LinkAnalysisResponse(
            success=True,
            website=extracted.final_url,
            brand=brand,
            analysis=LinkAnalysisDetail(
                competitor_analysis=competitor_analysis,
                target_search_queries=queries,
                seo_improvements=seo,
                top_services=services,
                target_audience=target_audience,
            ),
        )

    def _infer_brand_name(self, extracted: ExtractedWebsite) -> str:
        if extracted.og_site_name:
            return extracted.og_site_name
        if extracted.title:
            first_part = re.split(r"\s*[-|•:]\s*", extracted.title)[0].strip()
            if 2 <= len(first_part) <= 50:
                return first_part
        root = extracted.domain.split(".")[0]
        return root.replace("-", " ").title()

    def _extract_top_keywords(self, extracted: ExtractedWebsite, limit: int = 10) -> list[str]:
        corpus = " ".join(
            [
                extracted.title,
                extracted.meta_description,
                " ".join(extracted.h1s),
                " ".join(extracted.h2s),
                extracted.body_text[:4000],
            ]
        ).lower()
        words = re.findall(r"[a-z]{3,}", corpus)
        filtered = [w for w in words if w not in _STOPWORDS]
        counts = Counter(filtered)
        combined = list(extracted.meta_keywords)
        for word, _ in counts.most_common(limit * 2):
            if word not in combined:
                combined.append(word)
            if len(combined) >= limit:
                break
        return combined

    def _infer_category(self, extracted: ExtractedWebsite, keywords: list[str]) -> str:
        joined = " ".join(
            [extracted.title, extracted.meta_description, " ".join(keywords)]
        ).lower()
        category_rules = [
            (("payment", "checkout", "billing", "fintech", "banking", "invoice"), "Financial Technology & Payments"),
            (("cloud", "api", "developer", "sdk", "devops", "platform", "software"), "Cloud Software & Developer Platform"),
            (("marketing", "seo", "agency", "advertising", "brand", "growth"), "Digital Marketing & Growth Agency"),
            (("shop", "store", "cart", "ecommerce", "retail", "product"), "E-Commerce & Retail"),
            (("health", "medical", "clinic", "care", "wellness", "patient"), "Healthcare & Wellness"),
            (("learn", "course", "academy", "education", "student", "training"), "Education & EdTech"),
            (("food", "restaurant", "menu", "delivery", "dining"), "Food & Hospitality"),
        ]
        for triggers, label in category_rules:
            if any(t in joined for t in triggers):
                return label
        return "Technology & Online Business Services"

    def _build_heuristic_analysis(self, extracted: ExtractedWebsite) -> LinkAnalysisResponse:
        """Generate grounded 5-section analysis directly from extracted HTML when no LLM key is active."""
        brand_name = self._infer_brand_name(extracted)
        keywords = self._extract_top_keywords(extracted, limit=10)
        category = self._infer_category(extracted, keywords)
        primary_kw = keywords[0] if keywords else brand_name.lower()
        secondary_kws = keywords[1:6] if len(keywords) > 1 else [category.lower()]
        summary = (
            extracted.meta_description
            or (extracted.h1s[0] if extracted.h1s else "")
            or f"{brand_name} operates in {category} via {extracted.domain}."
        )

        # Ground services in actual headings and navigation labels
        raw_offerings = [
            item
            for item in (extracted.h1s + extracted.h2s + extracted.nav_links)
            if 3 <= len(item) <= 60
            and item.lower() not in {"home", "about", "about us", "contact", "blog", "login", "sign in", "pricing"}
        ]
        unique_offerings = list(dict.fromkeys(raw_offerings))[:5]
        services: list[ServiceItem] = []
        for idx, title_text in enumerate(unique_offerings):
            services.append(
                ServiceItem(
                    service_name=title_text,
                    description=f"Offering highlighted on {extracted.domain} under '{title_text}'.",
                    target_industry=category,
                    target_customer="Businesses and professionals seeking solutions in this category",
                    main_benefit=f"Addresses core needs related to {keywords[idx % max(1, len(keywords))] if keywords else primary_kw}.",
                    inferred=False,
                )
            )
        if not services:
            services.append(
                ServiceItem(
                    service_name=f"{brand_name} Core Platform",
                    description=summary,
                    target_industry=category,
                    target_customer="Online businesses and end users",
                    main_benefit="Delivers core digital value presented on the homepage.",
                    inferred=True,
                )
            )

        strengths = []
        if extracted.title:
            strengths.append(f"Clear page title presence: '{extracted.title[:70]}'")
        if extracted.meta_description:
            strengths.append("Includes structured meta description for search snippets.")
        if extracted.social_links:
            strengths.append(f"Active multi-channel social presence ({len(extracted.social_links)} linked profiles).")
        if not strengths:
            strengths.append(f"Focused domain positioning on {extracted.domain}.")

        opportunities = []
        if not extracted.meta_description or len(extracted.meta_description) < 80:
            opportunities.append("Expand meta description to 140-160 characters with action-oriented CTA.")
        if len(extracted.h1s) != 1:
            opportunities.append(f"Standardize page hierarchy to a single clear H1 tag (currently {len(extracted.h1s)}).")
        opportunities.append("Publish dedicated industry use-case and FAQ landing pages to capture long-tail search.")

        competitors = [
            CompetitorItem(
                name=f"Category Leader in {category}",
                main_service=services[0].service_name,
                target_market="Mid-market and Enterprise",
                strengths=["High brand recognition", "Extensive content & SEO footprint"],
                weaknesses=["Higher pricing tiers", "Slower onboarding for smaller teams"],
                source_note="Deterministic benchmark placeholder (configure GEMINI_API_KEY/OPENAI_API_KEY for named market competitors)",
            ),
            CompetitorItem(
                name=f"Fast-Growing {category} Challenger",
                main_service=services[0].service_name,
                target_market="SMBs and Startups",
                strengths=["Self-serve onboarding", "Strong social media community"],
                weaknesses=["Narrower feature breadth", "Limited enterprise integrations"],
                source_note="Deterministic benchmark placeholder (configure LLM key for named competitors)",
            ),
            CompetitorItem(
                name=f"Niche {primary_kw.title()} Specialist",
                main_service=f"Specialized {primary_kw} workflows",
                target_market="Niche vertical buyers",
                strengths=["Deep vertical customization", "Targeted landing pages"],
                weaknesses=["Smaller overall market reach"],
                source_note="Deterministic benchmark placeholder (configure LLM key for named competitors)",
            ),
        ]

        queries = [
            TargetSearchQuery(
                query=f"best {primary_kw} solutions for business",
                platforms=["Google"],
                intent="Commercial Investigation",
                relevance=f"Matches core '{primary_kw}' focus extracted from {extracted.domain}",
                target_audience="Decision makers evaluating vendors",
            ),
            TargetSearchQuery(
                query=f"{brand_name} {secondary_kws[0] if secondary_kws else primary_kw} reviews",
                platforms=["Facebook", "X"],
                intent="Social Proof & Brand Discovery",
                relevance="Captures prospects comparing real user feedback",
                target_audience="Prospective buyers checking credibility",
            ),
            TargetSearchQuery(
                query=f"{category.lower()} tools and tips",
                platforms=["Instagram"],
                intent="Visual Inspiration & Awareness",
                relevance="Reaches top-of-funnel audience interested in category workflows",
                target_audience="Creators, founders, and practitioners",
            ),
            TargetSearchQuery(
                query=f"{primary_kw} provider for growing teams",
                platforms=["LinkedIn"],
                intent="B2B Vendor Search",
                relevance="Aligns with B2B decision-makers searching by capability",
                target_audience="Operations, marketing, and engineering leads",
            ),
            TargetSearchQuery(
                query=f"alternatives to {brand_name} for {primary_kw}",
                platforms=["Google", "X"],
                intent="Comparison Search",
                relevance="High-intent comparison query around brand positioning",
                target_audience="Active evaluators comparing options",
            ),
        ]

        long_tail = [
            f"how to choose {primary_kw} for small business",
            f"best {primary_kw} platform {secondary_kws[0] if secondary_kws else ''}".strip(),
            f"{brand_name} pricing and features",
        ]

        recommended_title = f"{brand_name} — {category} | {primary_kw.title()}"[:65]
        recommended_meta = (
            f"Explore {brand_name} for {primary_kw} and {', '.join(secondary_kws[:2])}. "
            f"Built for modern teams seeking reliable {category.lower()} solutions."
        )[:160]

        return LinkAnalysisResponse(
            success=True,
            website=extracted.final_url,
            brand=BrandInfo(name=brand_name, category=category, summary=summary[:300]),
            analysis=LinkAnalysisDetail(
                competitor_analysis=CompetitorAnalysis(
                    brand_overview=summary,
                    competitors=competitors,
                    strengths=strengths,
                    opportunities=opportunities,
                ),
                target_search_queries=queries,
                seo_improvements=SEOImprovements(
                    primary_keyword=primary_kw,
                    secondary_keywords=secondary_kws,
                    long_tail_keywords=long_tail,
                    recommended_title=recommended_title,
                    meta_description=recommended_meta,
                    supporting_content=[
                        f"Dedicated '{services[0].service_name}' product landing page",
                        f"Industry-specific guide for {category}",
                        "Frequently Asked Questions (FAQ) schema page",
                        f"Case studies showcasing measurable outcomes in {primary_kw}",
                    ],
                ),
                top_services=services,
                target_audience=TargetAudience(
                    primary_audience=[
                        f"Teams and buyers looking for {primary_kw}",
                        f"Organizations within {category}",
                    ],
                    secondary_audience=[
                        "Consultants and partner agencies",
                        "Startups and growing SMBs",
                    ],
                    industries=[category, "Technology", "Professional Services"],
                    business_types=["Startups", "SMBs", "Mid-Market Enterprises"],
                    customer_profiles=["Founders & Executives", "Product & Operations Leads"],
                    location_focus="Global / Online (derived from public domain)",
                    customer_needs=[
                        f"Reliable {primary_kw} execution",
                        "Streamlined workflows and measurable ROI",
                    ],
                    interests=[category, *secondary_kws[:3]],
                    marketing_segments=[
                        f"High-intent {primary_kw} searchers",
                        "B2B LinkedIn decision makers",
                    ],
                ),
            ),
        )
