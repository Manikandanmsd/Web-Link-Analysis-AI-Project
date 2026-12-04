"""Pydantic schemas for the Website Link Analysis endpoint."""

from __future__ import annotations

from typing import Any, Optional
from pydantic import BaseModel, Field, field_validator


class LinkAnalysisRequest(BaseModel):
    """Request payload for POST /link-analysis."""

    url: str = Field(
        ...,
        min_length=3,
        max_length=2048,
        description="Public website URL to fetch and analyze.",
        examples=["https://stripe.com"],
    )

    @field_validator("url")
    @classmethod
    def strip_url(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("URL must not be empty.")
        return cleaned


class BrandInfo(BaseModel):
    name: str
    category: str
    summary: str


class CompetitorItem(BaseModel):
    name: str
    main_service: str = ""
    target_market: str = ""
    strengths: list[str] = Field(default_factory=list)
    weaknesses: list[str] = Field(default_factory=list)
    source_note: str = "AI-suggested market competitor"


class CompetitorAnalysis(BaseModel):
    brand_overview: str
    competitors: list[CompetitorItem] = Field(default_factory=list)
    strengths: list[str] = Field(default_factory=list)
    opportunities: list[str] = Field(default_factory=list)


class TargetSearchQuery(BaseModel):
    query: str
    platforms: list[str] = Field(default_factory=list)
    intent: str
    relevance: str = ""
    target_audience: str = ""


class SEOImprovements(BaseModel):
    primary_keyword: str
    secondary_keywords: list[str] = Field(default_factory=list)
    long_tail_keywords: list[str] = Field(default_factory=list)
    recommended_title: str
    meta_description: str
    supporting_content: list[str] = Field(default_factory=list)


class ServiceItem(BaseModel):
    service_name: str
    description: str
    target_industry: str
    target_customer: str
    main_benefit: str
    inferred: bool = False


class TargetAudience(BaseModel):
    primary_audience: list[str] = Field(default_factory=list)
    secondary_audience: list[str] = Field(default_factory=list)
    industries: list[str] = Field(default_factory=list)
    business_types: list[str] = Field(default_factory=list)
    customer_profiles: list[str] = Field(default_factory=list)
    location_focus: str = "Global / Not explicitly specified"
    customer_needs: list[str] = Field(default_factory=list)
    interests: list[str] = Field(default_factory=list)
    marketing_segments: list[str] = Field(default_factory=list)


class LinkAnalysisDetail(BaseModel):
    competitor_analysis: CompetitorAnalysis
    target_search_queries: list[TargetSearchQuery] = Field(default_factory=list)
    seo_improvements: SEOImprovements
    top_services: list[ServiceItem] = Field(default_factory=list)
    target_audience: TargetAudience


class LinkAnalysisResponse(BaseModel):
    """Structured 5-section response for POST /link-analysis."""

    success: bool = True
    website: str
    brand: BrandInfo
    analysis: LinkAnalysisDetail
    meta: Optional[dict[str, Any]] = None
