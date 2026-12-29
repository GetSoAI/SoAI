"""SoAI - Shared token throughput calculation [backend/core/openai/token_rate_calculation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
from bisect import bisect_left
from collections import deque

__all__ = (
    "TokenDeliveryWindow",
    "TOKEN_RATE_SHORT_WINDOW_MS",
    "TOKEN_RATE_LONG_WINDOW_MS",
    "TOKEN_RATE_SMOOTHING_TIME_CONSTANT_MS",
    "TOKEN_RATE_UPDATE_INTERVAL_MS",
    "calculate_smoothed_token_rate",
)

TOKEN_RATE_SHORT_WINDOW_MS = 5_000
TOKEN_RATE_LONG_WINDOW_MS = 30_000
TOKEN_RATE_UPDATE_INTERVAL_MS = 250
TOKEN_RATE_SMOOTHING_TIME_CONSTANT_MS = 2_000


def calculate_smoothed_token_rate(
    *,
    previous_rate: float,
    token_delta: int,
    elapsed_ms: int,
) -> float:
    raw_rate = float(token_delta) * 1000.0 / float(elapsed_ms)
    if previous_rate <= 0.0:
        return raw_rate
    alpha = 1.0 - math.exp(
        -float(elapsed_ms) / float(TOKEN_RATE_SMOOTHING_TIME_CONSTANT_MS),
    )
    return previous_rate + alpha * (raw_rate - previous_rate)


class TokenDeliveryWindow:
    def __init__(self) -> None:
        self._observations: deque[tuple[int, int]] = deque()
        self._last_observed_at_ms = -1

    def __bool__(self) -> bool:
        return bool(self._observations)

    @property
    def observation_count(self) -> int:
        return len(self._observations)

    def record(self, token_delta: int, observed_at_ms: int) -> None:
        if token_delta <= 0 or observed_at_ms < 0:
            return
        self._last_observed_at_ms = max(self._last_observed_at_ms, observed_at_ms)
        self.prune(self._last_observed_at_ms)
        if observed_at_ms < self._last_observed_at_ms - TOKEN_RATE_LONG_WINDOW_MS:
            return
        if not self._observations or observed_at_ms > self._observations[-1][0]:
            self._observations.append((observed_at_ms, token_delta))
            return
        insertion_index = bisect_left(
            self._observations, observed_at_ms, key=lambda observation: observation[0]
        )
        if self._observations[insertion_index][0] == observed_at_ms:
            token_delta += self._observations[insertion_index][1]
            self._observations[insertion_index] = (observed_at_ms, token_delta)
        else:
            self._observations.insert(insertion_index, (observed_at_ms, token_delta))

    def prune(self, now_ms: int) -> None:
        self._last_observed_at_ms = max(self._last_observed_at_ms, now_ms)
        cutoff_ms = now_ms - TOKEN_RATE_LONG_WINDOW_MS
        while self._observations and self._observations[0][0] < cutoff_ms:
            self._observations.popleft()

    def rate(self, *, now_ms: int, window_ms: int) -> float:
        self.prune(now_ms)
        cutoff_ms = now_ms - window_ms
        tokens = sum(
            count
            for observed_at_ms, count in self._observations
            if cutoff_ms <= observed_at_ms <= now_ms
        )
        return float(tokens) * 1000.0 / float(window_ms)

    def clear(self) -> None:
        self._observations.clear()
        self._last_observed_at_ms = -1
