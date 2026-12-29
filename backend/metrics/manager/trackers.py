"""SoAI - Metrics rate trackers [backend/metrics/manager/trackers.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from threading import Lock

from core.openai.token_rate_calculation import (
    TOKEN_RATE_LONG_WINDOW_MS,
    TOKEN_RATE_SHORT_WINDOW_MS,
    TokenDeliveryWindow,
    calculate_smoothed_token_rate,
)

__all__ = ("TokenRateTracker",)


@dataclass(slots=True)
class TokenStreamState:
    plugin: str
    last_token_at_ms: int | None
    effective_rate: float


class TokenRateTracker:
    def __init__(self) -> None:
        self.lock = Lock()
        self.plugin_token_events: dict[str, TokenDeliveryWindow] = defaultdict(TokenDeliveryWindow)
        self.total_token_events: TokenDeliveryWindow = TokenDeliveryWindow()
        self.active_streams: dict[str, TokenStreamState] = {}

    def _prune_expired_events(self, now_ms: int) -> None:
        expired_plugins: list[str] = []
        for plugin, events in self.plugin_token_events.items():
            events.prune(now_ms)
            if events.observation_count == 0:
                expired_plugins.append(plugin)
        for plugin in expired_plugins:
            self.plugin_token_events.pop(plugin, None)
        self.total_token_events.prune(now_ms)

    def begin_stream(self, stream_id: str, plugin: str, observed_at_ms: int) -> None:
        normalized_stream_id = stream_id.strip()
        normalized_plugin = plugin.strip()
        if not normalized_stream_id or not normalized_plugin or observed_at_ms < 0:
            return
        with self.lock:
            self._prune_expired_events(observed_at_ms)
            self.active_streams[normalized_stream_id] = TokenStreamState(
                plugin=normalized_plugin,
                last_token_at_ms=None,
                effective_rate=0.0,
            )

    def record_stream_delta(
        self,
        stream_id: str,
        plugin: str,
        token_delta: int,
        observed_at_ms: int,
    ) -> None:
        normalized_stream_id = stream_id.strip()
        normalized_plugin = plugin.strip()
        if (
            not normalized_stream_id
            or not normalized_plugin
            or token_delta < 0
            or observed_at_ms < 0
        ):
            return
        with self.lock:
            self._prune_expired_events(observed_at_ms)
            state = self.active_streams.get(normalized_stream_id)
            if state is None or state.plugin != normalized_plugin:
                state = TokenStreamState(
                    plugin=normalized_plugin,
                    last_token_at_ms=None,
                    effective_rate=0.0,
                )
                self.active_streams[normalized_stream_id] = state
            if token_delta <= 0:
                return
            previous_token_at_ms = state.last_token_at_ms
            if previous_token_at_ms is not None and observed_at_ms < previous_token_at_ms:
                return
            self.plugin_token_events[normalized_plugin].record(token_delta, observed_at_ms)
            self.total_token_events.record(token_delta, observed_at_ms)
            state.last_token_at_ms = observed_at_ms
            if previous_token_at_ms is None or observed_at_ms <= previous_token_at_ms:
                return
            state.effective_rate = calculate_smoothed_token_rate(
                previous_rate=state.effective_rate,
                token_delta=token_delta,
                elapsed_ms=observed_at_ms - previous_token_at_ms,
            )

    def record_completion_tokens(
        self,
        plugin: str,
        tokens: int,
        observed_at_ms: int,
    ) -> None:
        normalized_plugin = plugin.strip()
        if not normalized_plugin or tokens <= 0 or observed_at_ms < 0:
            return
        with self.lock:
            self._prune_expired_events(observed_at_ms)
            self.plugin_token_events[normalized_plugin].record(tokens, observed_at_ms)
            self.total_token_events.record(tokens, observed_at_ms)

    def finish_stream(self, stream_id: str, observed_at_ms: int) -> None:
        normalized_stream_id = stream_id.strip()
        if not normalized_stream_id or observed_at_ms < 0:
            return
        with self.lock:
            self._prune_expired_events(observed_at_ms)
            self.active_streams.pop(normalized_stream_id, None)

    def _build_rate_payload(
        self,
        events: TokenDeliveryWindow,
        *,
        effective_rate: float,
        active_streams: int,
        now_ms: int,
    ) -> dict[str, float | int]:
        return {
            "effective_rate": round(effective_rate, 2),
            "delivered_rate_5s": round(
                events.rate(
                    now_ms=now_ms,
                    window_ms=TOKEN_RATE_SHORT_WINDOW_MS,
                ),
                2,
            ),
            "delivered_rate_30s": round(
                events.rate(
                    now_ms=now_ms,
                    window_ms=TOKEN_RATE_LONG_WINDOW_MS,
                ),
                2,
            ),
            "active_streams": active_streams,
        }

    def get_rates(
        self,
        now_ms: int,
    ) -> dict[str, dict[str, float | int] | dict[str, dict[str, float | int]]]:
        with self.lock:
            self._prune_expired_events(now_ms)
            plugin_effective_rates: dict[str, float] = defaultdict(float)
            plugin_active_streams: dict[str, int] = defaultdict(int)
            total_effective_rate = 0.0
            for state in self.active_streams.values():
                plugin_effective_rates[state.plugin] += state.effective_rate
                plugin_active_streams[state.plugin] += 1
                total_effective_rate += state.effective_rate
            plugin_names = (
                set(self.plugin_token_events)
                | set(plugin_effective_rates)
                | set(plugin_active_streams)
            )
            plugins = {
                plugin: self._build_rate_payload(
                    self.plugin_token_events.get(plugin, TokenDeliveryWindow()),
                    effective_rate=plugin_effective_rates.get(plugin, 0.0),
                    active_streams=plugin_active_streams.get(plugin, 0),
                    now_ms=now_ms,
                )
                for plugin in plugin_names
            }
            total = self._build_rate_payload(
                self.total_token_events,
                effective_rate=total_effective_rate,
                active_streams=len(self.active_streams),
                now_ms=now_ms,
            )
            return {"total": total, "plugins": plugins}

    def reset(self) -> None:
        with self.lock:
            self.plugin_token_events.clear()
            self.total_token_events.clear()
            self.active_streams.clear()
