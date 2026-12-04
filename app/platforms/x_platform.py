"""X (Twitter) public profile discovery module."""

from app.platforms.base import SiteSearchPlatform


class XPlatform(SiteSearchPlatform):
    platform_name = "X"
    site_domain = "x.com"
