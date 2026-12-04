"""LinkedIn public profile discovery module."""

from app.platforms.base import SiteSearchPlatform
from app.schemas.prospect import ParsedQueryIntent


class LinkedInPlatform(SiteSearchPlatform):
    platform_name = "LinkedIn"
    site_domain = "linkedin.com/in"

    def build_query(self, intent: ParsedQueryIntent, raw_query: str) -> str:
        domain = "linkedin.com/company" if intent.target_type == "business" else "linkedin.com/in"
        loc = " ".join(p for p in (intent.location.city, intent.location.country) if p)
        return f"site:{domain} {intent.interest} {loc}".strip()
