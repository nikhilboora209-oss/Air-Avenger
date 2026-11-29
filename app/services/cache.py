"""In-memory TTL caching and GenAI optimization telemetry."""

from dataclasses import dataclass, field
import hashlib
import json
import threading
import time
from typing import Any, Optional


@dataclass
class CacheEntry:
    value: Any
    expires_at: float


@dataclass
class OptimizationTelemetry:
    total_requests: int = 0
    cache_hits: int = 0
    cache_misses: int = 0
    fast_tier_calls: int = 0
    pro_tier_calls: int = 0
    tool_calls_executed: int = 0
    grounding_calls: int = 0
    vision_calls: int = 0
    tts_calls: int = 0
    image_calls: int = 0
    fallback_calls: int = 0
    estimated_tokens_saved: int = 0
    recent_events: list[dict[str, Any]] = field(default_factory=list)


class OptimizationCache:
    """Thread-safe TTL cache with hit/miss tracking and AI optimization telemetry."""

    def __init__(self, default_ttl_seconds: int = 900) -> None:
        self.default_ttl_seconds = default_ttl_seconds
        self._store: dict[str, CacheEntry] = {}
        self._lock = threading.Lock()
        self.telemetry = OptimizationTelemetry()

    @staticmethod
    def make_key(namespace: str, payload: Any) -> str:
        serialized = json.dumps(payload, sort_keys=True, default=str)
        digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:20]
        return f"{namespace}:{digest}"

    def get(self, key: str, estimated_tokens: int = 1200) -> Optional[Any]:
        now = time.time()
        with self._lock:
            self.telemetry.total_requests += 1
            entry = self._store.get(key)
            if entry and entry.expires_at > now:
                self.telemetry.cache_hits += 1
                self.telemetry.estimated_tokens_saved += estimated_tokens
                return entry.value
            if entry:
                del self._store[key]
            self.telemetry.cache_misses += 1
            return None

    def set(self, key: str, value: Any, ttl_seconds: Optional[int] = None) -> None:
        ttl = ttl_seconds if ttl_seconds is not None else self.default_ttl_seconds
        with self._lock:
            self._store[key] = CacheEntry(value=value, expires_at=time.time() + ttl)

    def record_ai_event(
        self,
        *,
        feature: str,
        model: str,
        tier: str,
        latency_ms: float,
        cached: bool = False,
        tool_calls: int = 0,
        grounded: bool = False,
        fallback: bool = False,
    ) -> None:
        with self._lock:
            if tier == "fast":
                self.telemetry.fast_tier_calls += 1
            elif tier == "pro":
                self.telemetry.pro_tier_calls += 1
            elif tier == "vision":
                self.telemetry.vision_calls += 1
            elif tier == "tts":
                self.telemetry.tts_calls += 1
            elif tier == "image":
                self.telemetry.image_calls += 1

            self.telemetry.tool_calls_executed += tool_calls
            if grounded:
                self.telemetry.grounding_calls += 1
            if fallback:
                self.telemetry.fallback_calls += 1

            self.telemetry.recent_events.insert(
                0,
                {
                    "timestamp": time.strftime("%H:%M:%S"),
                    "feature": feature,
                    "model": model,
                    "tier": tier,
                    "latency_ms": round(latency_ms, 1),
                    "cached": cached,
                    "tool_calls": tool_calls,
                    "grounded": grounded,
                    "fallback": fallback,
                },
            )
            self.telemetry.recent_events = self.telemetry.recent_events[:25]

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            t = self.telemetry
            hit_rate = round((t.cache_hits / t.total_requests) * 100, 1) if t.total_requests else 0.0
            return {
                "total_requests": t.total_requests,
                "cache_hits": t.cache_hits,
                "cache_misses": t.cache_misses,
                "cache_hit_rate_pct": hit_rate,
                "fast_tier_calls": t.fast_tier_calls,
                "pro_tier_calls": t.pro_tier_calls,
                "vision_calls": t.vision_calls,
                "tts_calls": t.tts_calls,
                "image_calls": t.image_calls,
                "tool_calls_executed": t.tool_calls_executed,
                "grounding_calls": t.grounding_calls,
                "fallback_calls": t.fallback_calls,
                "estimated_tokens_saved": t.estimated_tokens_saved,
                "recent_events": list(t.recent_events),
            }
