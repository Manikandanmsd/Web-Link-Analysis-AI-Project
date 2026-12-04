"""Extracts structured prospect identity, handles, and public contact info from search hits."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.platforms.base import RawSearchHit
from app.schemas.prospect import ParsedQueryIntent, SocialLinkItem
from app.utils.normalizers import (
    extract_handle_from_url,
    name_match_key,
    normalize_location,
    normalize_name,
    normalize_url,
)
from app.utils.validators import (
    is_valid_email,
    is_valid_profile_url,
    normalize_and_validate_phone,
)

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?:\+\d{1,3}[\s.-]?)?(?:\(?\d{2,4}\)?[\s.-]?){2,4}\d{3,4}")
_WA_RE = re.compile(
    r"https?://(?:wa\.me/|api\.whatsapp\.com/send\?phone=)[0-9A-Za-z_?=&+-]+",
    re.IGNORECASE,
)

_COMMON_LOCATIONS = [
    ("washington dc", "Washington DC, USA"),
    ("new york", "New York, USA"),
    ("san francisco", "San Francisco, USA"),
    ("los angeles", "Los Angeles, USA"),
    ("london", "London, UK"),
    ("manchester", "Manchester, UK"),
    ("ahmedabad", "Ahmedabad, India"),
    ("mumbai", "Mumbai, India"),
    ("bengaluru", "Bengaluru, India"),
    ("delhi", "Delhi, India"),
    ("dubai", "Dubai, UAE"),
    ("abu dhabi", "Abu Dhabi, UAE"),
    ("toronto", "Toronto, Canada"),
    ("singapore", "Singapore"),
    ("sydney", "Sydney, Australia"),
]


@dataclass
class ExtractedProfile:
    """Intermediate prospect record prior to deduplication and filtering."""

    name: str
    match_key: str
    location: str
    social_links: list[SocialLinkItem] = field(default_factory=list)
    handles: set[str] = field(default_factory=set)
    emails: set[str] = field(default_factory=set)
    phones: set[str] = field(default_factory=set)
    evidence_text: str = ""
    sources: set[str] = field(default_factory=set)
    relevance_score: float = 0.0


class ProfileExtractor:
    """Converts raw platform hits into validated intermediate prospect profiles."""

    def extract(self, hits: list[RawSearchHit], intent: ParsedQueryIntent) -> list[ExtractedProfile]:
        profiles: list[ExtractedProfile] = []

        for hit in hits:
            if not is_valid_profile_url(hit.url, hit.platform):
                continue

            clean_name = self._extract_clean_name(hit)
            if not clean_name or len(clean_name) < 2:
                continue

            key = name_match_key(clean_name)
            if not key:
                continue

            links: list[SocialLinkItem] = [
                SocialLinkItem(platform=hit.platform, link=normalize_url(hit.url))
            ]
            handles: set[str] = set()
            handle = hit.handle or extract_handle_from_url(hit.url)
            if handle:
                handles.add(handle.lower())

            combined_text = f"{hit.title} {hit.snippet}".strip()
            emails: set[str] = set()
            phones: set[str] = set()

            for email in _EMAIL_RE.findall(combined_text):
                if is_valid_email(email):
                    em = email.lower()
                    emails.add(em)
                    links.append(SocialLinkItem(platform="Email", link=f"mailto:{em}"))

            text_without_wa = combined_text
            for wa_url in _WA_RE.findall(combined_text):
                if is_valid_profile_url(wa_url, "WhatsApp"):
                    links.append(SocialLinkItem(platform="WhatsApp", link=normalize_url(wa_url)))
                    text_without_wa = text_without_wa.replace(wa_url, " ")

            for raw_phone in _PHONE_RE.findall(text_without_wa):
                digits_only = re.sub(r"\D", "", raw_phone)
                if len(digits_only) >= 10:
                    normalized_phone = normalize_and_validate_phone(raw_phone)
                    if normalized_phone:
                        phones.add(normalized_phone)
                        links.append(SocialLinkItem(platform="Phone", link=f"tel:{normalized_phone}"))

            location = self._infer_location(combined_text, intent)

            profiles.append(
                ExtractedProfile(
                    name=clean_name,
                    match_key=key,
                    location=location,
                    social_links=links,
                    handles=handles,
                    emails=emails,
                    phones=phones,
                    evidence_text=combined_text,
                    sources={hit.source},
                )
            )

        return profiles

    def _extract_clean_name(self, hit: RawSearchHit) -> str:
        title = normalize_name(hit.title)
        title = re.sub(r"\s*[•·|]\s*.*$", "", title).strip()
        title = re.sub(
            r"\s+on\s+(X|Twitter|Instagram|Facebook|Threads|LinkedIn|YouTube)$",
            "",
            title,
            flags=re.IGNORECASE,
        ).strip()
        if hit.platform in {"LinkedIn", "X", "Instagram", "Facebook", "Threads"}:
            title = re.split(r"\s+[-–—]\s+", title, maxsplit=1)[0].strip()
        if not title and hit.handle:
            title = hit.handle.replace("-", " ").replace("_", " ").title()
        if len(title) > 75:
            parts = re.split(r"[:\-–|]", title)
            title = parts[0].strip()[:75]
        return title

    def _infer_location(self, text: str, intent: ParsedQueryIntent) -> str:
        lower = text.lower()
        city = intent.location.city
        country = intent.location.country

        # 1. Check query's target city/country first
        if city and city.lower() in lower:
            return normalize_location(city, "", country)

        # 2. Check other explicit cities mentioned in snippet/title so distinct people aren't conflated
        for known_city, formatted in _COMMON_LOCATIONS:
            if known_city in lower:
                return formatted

        if country and country.lower() in lower:
            return country
        return ""
