"""Facebook public profile & page discovery module."""

from app.platforms.base import SiteSearchPlatform


class FacebookPlatform(SiteSearchPlatform):
    platform_name = "Facebook"
    site_domain = "facebook.com"
