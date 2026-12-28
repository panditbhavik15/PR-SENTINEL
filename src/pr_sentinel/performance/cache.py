"""Thread-safe bounded LRU/TTL cache reused for unchanged-file analysis."""

from __future__ import annotations

import hashlib
import threading
import time
from collections import OrderedDict
from typing import Generic, TypeVar

from pr_sentinel.core.models import FileDiff
from pr_sentinel.intelligence.parser import ParsedFileResult

T = TypeVar("T")


class BoundedTTLCache(Generic[T]):
    """Small in-memory cache with LRU eviction, TTL expiry, and basic stats."""

    def __init__(self, max_entries: int = 512, ttl_s: float = 3_600.0) -> None:
        self.max_entries = max(1, max_entries)
        self.ttl_s = max(0.0, ttl_s)
        self._lock = threading.Lock()
        self._data: OrderedDict[str, tuple[float, T]] = OrderedDict()
        self._hits = 0
        self._misses = 0
        self._evictions = 0

    def get(self, key: str) -> T | None:
        now = time.monotonic()
        with self._lock:
            item = self._data.get(key)
            if item is None:
                self._misses += 1
                return None
            expires_at, value = item
            if expires_at <= now:
                del self._data[key]
                self._misses += 1
                return None
            self._data.move_to_end(key)
            self._hits += 1
            return value

    def put(self, key: str, value: T) -> None:
        expires_at = time.monotonic() + self.ttl_s
        with self._lock:
            if key in self._data:
                del self._data[key]
            self._data[key] = (expires_at, value)
            while len(self._data) > self.max_entries:
                self._data.popitem(last=False)
                self._evictions += 1

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "entries": len(self._data),
                "hits": self._hits,
                "misses": self._misses,
                "evictions": self._evictions,
            }


def parse_cache_key(fdiff: FileDiff, *, ast_max_bytes: int, parse_timeout_s: float) -> str:
    """Stable cache key for a changed file's parse inputs."""
    payload = fdiff.model_dump_json() + f":{ast_max_bytes}:{parse_timeout_s}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class ParseResultCache(BoundedTTLCache[ParsedFileResult]):
    """Cache parsed Tree-sitter symbols/imports for unchanged file content."""

    @staticmethod
    def key_for(fdiff: FileDiff, *, ast_max_bytes: int, parse_timeout_s: float) -> str:
        return parse_cache_key(fdiff, ast_max_bytes=ast_max_bytes, parse_timeout_s=parse_timeout_s)
