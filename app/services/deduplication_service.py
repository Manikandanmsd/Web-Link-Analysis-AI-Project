"""Duplicate detection and cross-platform profile consolidation service."""

from __future__ import annotations

import re

from app.schemas.prospect import ProspectItem, SocialLinkItem
from app.services.profile_extractor import ExtractedProfile


class DeduplicationService:
    """Consolidates multiple platform profiles belonging to the same prospect."""

    def consolidate(self, profiles: list[ExtractedProfile]) -> list[ProspectItem]:
        """Group matching ExtractedProfile entries into unique ProspectItem records."""
        groups: list[ExtractedProfile] = []

        for candidate in profiles:
            matched_group = None
            for existing in groups:
                if self._is_same_prospect(existing, candidate):
                    matched_group = existing
                    break

            if matched_group is not None:
                self._merge_into(matched_group, candidate)
            else:
                groups.append(
                    ExtractedProfile(
                        name=candidate.name,
                        match_key=candidate.match_key,
                        location=candidate.location,
                        social_links=list(candidate.social_links),
                        handles=set(candidate.handles),
                        emails=set(candidate.emails),
                        phones=set(candidate.phones),
                        evidence_text=candidate.evidence_text,
                        sources=set(candidate.sources),
                        relevance_score=candidate.relevance_score,
                    )
                )

        prospects: list[ProspectItem] = []
        for grp in groups:
            deduped_links = self._dedupe_links(grp.social_links)
            if not deduped_links:
                continue
            prospects.append(
                ProspectItem(
                    name=grp.name,
                    location=grp.location,
                    social_link=deduped_links,
                )
            )
        return prospects

    def _is_same_prospect(self, a: ExtractedProfile, b: ExtractedProfile) -> bool:
        # 1. Strongest identity signal: shared email or shared phone
        if a.emails and b.emails and (a.emails & b.emails):
            return True
        if a.phones and b.phones and (a.phones & b.phones):
            return True

        # 2. Shared social handle + compatible name tokens
        if a.handles and b.handles and (a.handles & b.handles):
            if self._names_compatible(a.match_key, b.match_key):
                return True

        # 3. Exact normalized full name (at least 2 tokens to avoid merging generic single words)
        tokens_a = a.match_key.split()
        tokens_b = b.match_key.split()
        if len(tokens_a) >= 2 and a.match_key == b.match_key:
            # Guard against merging distinct people in explicitly different cities
            if a.location and b.location:
                city_a = a.location.split(",")[0].strip().lower()
                city_b = b.location.split(",")[0].strip().lower()
                if city_a and city_b and city_a != city_b:
                    return False
            # Guard against merging distinct explicit social handles (e.g., johnsmithdc vs johnsmith_uk)
            if a.handles and b.handles and not (a.handles & b.handles):
                norm_a = {re.sub(r"[^a-z0-9]", "", h) for h in a.handles}
                norm_b = {re.sub(r"[^a-z0-9]", "", h) for h in b.handles}
                if not (norm_a & norm_b):
                    return False
            return True

        return False

    @staticmethod
    def _names_compatible(key_a: str, key_b: str) -> bool:
        tokens_a = set(key_a.split())
        tokens_b = set(key_b.split())
        if not tokens_a or not tokens_b:
            return False
        return bool(tokens_a & tokens_b)

    @staticmethod
    def _merge_into(target: ExtractedProfile, incoming: ExtractedProfile) -> None:
        if len(incoming.name) > len(target.name) and len(incoming.name.split()) <= 5:
            target.name = incoming.name
        if len(incoming.location) > len(target.location):
            target.location = incoming.location
        target.social_links.extend(incoming.social_links)
        target.handles.update(incoming.handles)
        target.emails.update(incoming.emails)
        target.phones.update(incoming.phones)
        target.sources.update(incoming.sources)
        target.relevance_score = max(target.relevance_score, incoming.relevance_score)

    @staticmethod
    def _dedupe_links(links: list[SocialLinkItem]) -> list[SocialLinkItem]:
        seen: set[tuple[str, str]] = set()
        unique: list[SocialLinkItem] = []
        for item in links:
            sig = (item.platform.lower(), item.link.lower())
            if sig not in seen:
                seen.add(sig)
                unique.append(item)
        return unique
