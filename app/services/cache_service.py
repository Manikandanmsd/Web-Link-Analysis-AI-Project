"""Simple thread-safe in-memory TTL cache for LLM, website, and discovery results."""

from __future__ import annotations

import hashlib
import time
from threading import Lock
from typing import Any, Optional


class TTLCache:
    """In-memory key-value cache with per-entry expiration."""

    def __init__(self, default_ttl: int = 1800, max_items: int = 256) -> None:
        self._default_ttl = default_ttl
        self._max_items = max_items
        self._store: dict[str, tuple[float, Any]] = {}
        self._lock = Lock()
        self._hits = 0
        self._misses = 0

    @staticmethod
    def make_key(namespace: str, raw: str) -> str:
        digest = hashlib.sha256(raw.strip().lower().encode("utf-8")).hexdigest()[:24]
        return f"{namespace}:{digest}"

    def get(self, key: str) -> Optional[Any]:
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                self._misses += 1
                return None
            expires_at, value = entry
            if now >= expires_at:
                del self._store[key]
                self._misses += 1
                return None
            self._hits += 1
            return value

    def set(self, key: str, value: Any, ttl: Optional[int] = None) -> None:
        ttl_seconds = ttl if ttl is not None else self._default_ttl
        expires_at = time.monotonic() + max(1, ttl_seconds)
        with self._lock:
            if len(self._store) >= self._max_items and key not in self._store:
                # Evict oldest item
                oldest_key = min(self._store, key=lambda k: self._store[k][0])
                del self._store[oldest_key]
            self._store[key] = (expires_at, value)

    def stats(self) -> dict[str, int]:
        with self._lock:
            now = time.monotonic()
            active = sum(1 for exp, _ in self._store.values() if exp > now)
            return {
                "active_entries": active,
                "hits": self._hits,
                "misses": self._misses,
            }


_shared_cache: Optional[TTLCache] = None


def get_cache(ttl_seconds: int = 1800) -> TTLCache:
    """Return the singleton TTL cache instance."""
    global _shared_cache
    if _shared_cache is None:
        _shared_cache = TTLCache(default_ttl=ttl_seconds)
    return _shared_cache
