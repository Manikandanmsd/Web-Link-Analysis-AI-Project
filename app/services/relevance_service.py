"""Prospect relevance scoring and noise filtering service."""

from __future__ import annotations

import re

from app.schemas.prospect import ParsedQueryIntent
from app.services.profile_extractor import ExtractedProfile

_NOISE_TITLES = (
    "wikipedia",
    "dictionary",
    "definition of",
    "top 10",
    "best 10",
    "reddit",
    "quora",
    "indeed",
    "glassdoor",
    "job openings",
    "hiring now",
    "news",
)


class RelevanceService:
    """Scores candidate profiles for interest, location, audience, and authenticity."""

    def filter_and_rank(
        self,
        profiles: list[ExtractedProfile],
        intent: ParsedQueryIntent,
        min_score: float = 0.25,
    ) -> list[ExtractedProfile]:
        interest_tokens = self._tokenize(intent.interest)
        audience_tokens = self._tokenize(intent.audience)
        location_tokens = self._tokenize(
            f"{intent.location.city} {intent.location.state} {intent.location.country}"
        )

        accepted: list[ExtractedProfile] = []
        for profile in profiles:
            name_lower = profile.name.lower()
            if any(noise in name_lower for noise in _NOISE_TITLES):
                continue

            corpus = f"{profile.name} {profile.evidence_text} {profile.location}".lower()
            score = 0.0

            # Interest alignment (up to 0.45)
            if interest_tokens:
                hits = sum(1 for tok in interest_tokens if tok in corpus)
                score += 0.45 * (hits / len(interest_tokens))

            # Location alignment (up to 0.30)
            if location_tokens:
                loc_hits = sum(1 for tok in location_tokens if tok in corpus)
                score += 0.30 * min(1.0, loc_hits / max(1, len(location_tokens) / 2))
            else:
                score += 0.15

            # Audience alignment (up to 0.15)
            if audience_tokens:
                aud_hits = sum(1 for tok in audience_tokens if tok in corpus)
                score += 0.15 * (aud_hits / len(audience_tokens))

            # Authenticity signal: social profile URL or public contact info (+0.10)
            if profile.social_links:
                score += 0.10

            profile.relevance_score = round(score, 3)
            if score >= min_score:
                accepted.append(profile)

        accepted.sort(key=lambda p: p.relevance_score, reverse=True)
        return accepted

    @staticmethod
    def _tokenize(text: str) -> list[str]:
        return [t for t in re.findall(r"[a-z0-9]{2,}", (text or "").lower()) if t not in {"in", "the", "and", "for", "of"}]
