"""Pydantic schemas for the Multi-Platform Prospect Discovery endpoint."""

from __future__ import annotations

from typing import Any, Optional
from pydantic import BaseModel, Field, field_validator


class ProspectDiscoveryRequest(BaseModel):
    """Request payload for POST /prospect-discovery."""

    query: str = Field(
        ...,
        min_length=3,
        max_length=500,
        description="Natural-language prospect discovery query.",
        examples=["Football lovers in Washington DC in USA"],
    )

    @field_validator("query")
    @classmethod
    def strip_query(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("Query must contain at least 3 characters.")
        return cleaned


class ParsedLocation(BaseModel):
    city: str = ""
    state: str = ""
    country: str = ""


class ParsedQueryIntent(BaseModel):
    interest: str
    audience: str
    location: ParsedLocation = Field(default_factory=ParsedLocation)
    target_type: str = "individual"  # individual | business | organization


class SocialLinkItem(BaseModel):
    platform: str
    link: str


class ProspectItem(BaseModel):
    name: str
    location: str = ""
    social_link: list[SocialLinkItem] = Field(default_factory=list)


class ProspectDiscoveryResponse(BaseModel):
    """Structured response for POST /prospect-discovery."""

    success: bool = True
    query: str
    total_prospects: int
    prospects: list[ProspectItem] = Field(default_factory=list)
    parsed_intent: Optional[ParsedQueryIntent] = None
    meta: Optional[dict[str, Any]] = None
