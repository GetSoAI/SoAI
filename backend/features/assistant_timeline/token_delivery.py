"""SoAI - Ephemeral request token throughput [backend/features/assistant_timeline/token_delivery.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.events.protocols import EventBusProtocol
from core.events.types_conversation import ChatStreamTokenRateEvent
from core.openai.token_rate_calculation import (
    TOKEN_RATE_SHORT_WINDOW_MS,
    TOKEN_RATE_UPDATE_INTERVAL_MS,
)
from core.timing.monotonic import monotonic_ms
from core.types.json import JSONDict
from features.assistant_timeline.models import AssistantTimelineRuntime
from features.assistant_timeline.usage_preview_tracking import advance_runtime_completion_usage

__all__ = ("build_token_rate_snapshot", "publish_token_rate_if_due", "record_token_delivery")


def _is_active(runtime: AssistantTimelineRuntime) -> bool:
    return not (
        runtime.terminal_finalization_started
        or runtime.terminal_event_emitted
        or runtime.cancellation_requested
        or (runtime.detach_event is not None and runtime.detach_event.is_set())
    )


def _advance_rate(runtime: AssistantTimelineRuntime, observed_at_ms: int) -> float:
    runtime.token_rate_revision += 1
    if not _is_active(runtime):
        return 0.0
    return round(
        runtime.token_delivery_window.rate(
            now_ms=observed_at_ms, window_ms=TOKEN_RATE_SHORT_WINDOW_MS
        ),
        2,
    )


def _current_usage(runtime: AssistantTimelineRuntime) -> JSONDict | None:
    snapshot = runtime.usage_preview_snapshot
    return dict(snapshot) if snapshot is not None and _is_active(runtime) else None


def build_token_rate_snapshot(
    runtime: AssistantTimelineRuntime, *, now_ms: int | None = None
) -> JSONDict:
    observed_at_ms = monotonic_ms() if now_ms is None else now_ms
    delivered_rate = _advance_rate(runtime, observed_at_ms)
    return {
        "measurement_id": runtime.token_rate_measurement_id,
        "rate_revision": runtime.token_rate_revision,
        "delivered_rate_5s": delivered_rate,
        "usage_preview": _current_usage(runtime),
    }


def publish_token_rate_if_due(
    runtime: AssistantTimelineRuntime, event_bus: EventBusProtocol, *, now_ms: int | None = None
) -> None:
    observed_at_ms = monotonic_ms() if now_ms is None else now_ms
    if not _is_active(runtime):
        return
    if (
        runtime.token_rate_last_publish_ms >= 0
        and observed_at_ms - runtime.token_rate_last_publish_ms < TOKEN_RATE_UPDATE_INTERVAL_MS
    ):
        return
    runtime.token_rate_last_publish_ms = observed_at_ms
    delivered_rate = _advance_rate(runtime, observed_at_ms)
    event_bus.try_publish_nowait(
        ChatStreamTokenRateEvent(
            user_id=runtime.user_id,
            conv_id=runtime.conv_id,
            request_id=runtime.request_id,
            assistant_at_ms=runtime.assistant_at_ms,
            assistant_turn_at_ms=runtime.assistant_turn_at_ms,
            model_variant_index=runtime.model_variant_index,
            measurement_id=runtime.token_rate_measurement_id,
            rate_revision=runtime.token_rate_revision,
            delivered_rate_5s=delivered_rate,
            usage_preview=_current_usage(runtime),
        )
    )


def record_token_delivery(
    runtime: AssistantTimelineRuntime,
    event_bus: EventBusProtocol,
    token_delta: int,
    observed_at_ms: int,
) -> None:
    if not _is_active(runtime) or token_delta <= 0:
        return
    if runtime.agent_tool_events_authoritative and runtime.usage_preview_snapshot is not None:
        advance_runtime_completion_usage(
            runtime=runtime, token_delta=token_delta, now_ms=observed_at_ms
        )
    runtime.token_delivery_window.record(token_delta, observed_at_ms)
    publish_token_rate_if_due(runtime, event_bus, now_ms=observed_at_ms)
