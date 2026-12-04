"""Threads public profile discovery module."""

from app.platforms.base import SiteSearchPlatform


class ThreadsPlatform(SiteSearchPlatform):
    platform_name = "Threads"
    site_domain = "threads.net"
