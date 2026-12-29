"""SoAI - Core moving-window rate limiter [backend/core/rate_limiting/moving_window.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field
from heapq import heappop, heappush
from math import ceil
from typing import TYPE_CHECKING

from core.rate_limiting.definitions import (
    RateLimitDecision,
    RateLimitRule,
    RateLimitWindowStats,
)
from core.timing.epoch import epoch_seconds_float

if TYPE_CHECKING:
    type _BucketKey = tuple[str, str, str]

__all__ = ("MovingWindowRateLimiter",)

_EXPIRATIONS_PER_HIT = 256


@dataclass(slots=True)
class _RateLimitBucket:
    window_seconds: int
    timestamps: deque[float] = field(default_factory=deque[float])


class MovingWindowRateLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[_BucketKey, _RateLimitBucket] = {}
        self._expirations: list[tuple[float, _BucketKey]] = []

    def hit(
        self,
        *,
        rules: tuple[RateLimitRule, ...],
        client_key: str,
        scope_key: str,
    ) -> RateLimitDecision:
        with self._lock:
            now_monotonic = time.monotonic()
            self._expire_due_buckets(now_monotonic)
            writable_windows: dict[_BucketKey, int] = {}
            for rule in rules:
                bucket_key = (client_key, scope_key, rule.storage_key)
                if bucket_key in writable_windows:
                    continue
                bucket = self._buckets.get(bucket_key)
                timestamps = bucket.timestamps if bucket is not None else None
                threshold = now_monotonic - rule.window_seconds
                while timestamps and timestamps[0] <= threshold:
                    timestamps.popleft()
                count = len(timestamps) if timestamps is not None else 0
                if count >= rule.amount:
                    return RateLimitDecision(
                        allowed=False,
                        failed_rule=rule,
                        stats=self._build_stats(rule, timestamps, now_monotonic),
                    )
                writable_windows[bucket_key] = rule.window_seconds
            for bucket_key, window_seconds in writable_windows.items():
                bucket = self._buckets.get(bucket_key)
                if bucket is None:
                    bucket = _RateLimitBucket(window_seconds)
                    self._buckets[bucket_key] = bucket
                    heappush(self._expirations, (now_monotonic + window_seconds, bucket_key))
                bucket.timestamps.append(now_monotonic)
            return RateLimitDecision(allowed=True, failed_rule=None, stats=None)

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()
            self._expirations.clear()

    def _expire_due_buckets(self, now_monotonic: float) -> None:
        for _ in range(_EXPIRATIONS_PER_HIT):
            if not self._expirations or self._expirations[0][0] > now_monotonic:
                return
            _, bucket_key = heappop(self._expirations)
            bucket = self._buckets[bucket_key]
            if bucket.timestamps:
                expires_at = bucket.timestamps[-1] + bucket.window_seconds
                if expires_at > now_monotonic:
                    heappush(self._expirations, (expires_at, bucket_key))
                    continue
            del self._buckets[bucket_key]

    def _build_stats(
        self,
        rule: RateLimitRule,
        timestamps: deque[float] | None,
        now_monotonic: float,
    ) -> RateLimitWindowStats:
        oldest = timestamps[0] if timestamps else now_monotonic
        reset_delta = max(0.0, oldest + float(rule.window_seconds) - now_monotonic)
        reset_epoch_seconds = int(ceil(epoch_seconds_float() + reset_delta))
        count = len(timestamps) if timestamps is not None else 0
        remaining = max(0, rule.amount - count)
        return RateLimitWindowStats(
            limit=rule.amount,
            remaining=remaining,
            reset_epoch_seconds=reset_epoch_seconds,
        )
