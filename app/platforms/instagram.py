"""Instagram public profile discovery module."""

from app.platforms.base import SiteSearchPlatform


class InstagramPlatform(SiteSearchPlatform):
    platform_name = "Instagram"
    site_domain = "instagram.com"
