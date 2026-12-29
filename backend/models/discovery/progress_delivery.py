"""SoAI - Recoverable delivery of discovery revisions [backend/models/discovery/progress_delivery.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio

from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.events.protocols import EventBusProtocol
from core.events.types_models_model_events import ModelDiscoveryChangedEvent
from core.tasks.periodic import wait_for_periodic_tick
from core.timing.constants import BACKGROUND_TIMEOUT_SEC
from core.timing.retry_backoff import compute_exponential_backoff_seconds

__all__ = ("ModelDiscoveryProgressDelivery",)


class ModelDiscoveryProgressDelivery:
    def __init__(self, event_bus: EventBusProtocol) -> None:
        self._event_bus = event_bus
        self._pending: ModelDiscoveryChangedEvent | None = None
        self._retry: asyncio.Task[None] | None = None

    def publish(self, event: ModelDiscoveryChangedEvent) -> None:
        if self._event_bus.shutdown_event.is_set():
            return
        self._pending = event
        if self._retry is None:
            if self._event_bus.try_publish_nowait(event):
                self._pending = None
                return
            self._retry = create_ephemeral_task(
                self._deliver_pending(), name="model-discovery-progress"
            )

    async def _deliver_pending(self) -> None:
        attempt = 0
        try:
            while self._pending is not None and await wait_for_periodic_tick(
                stop_event=self._event_bus.shutdown_event,
                interval_seconds=compute_exponential_backoff_seconds(
                    attempt,
                    base_seconds=0.25,
                    maximum_seconds=BACKGROUND_TIMEOUT_SEC,
                    jitter_ratio=0.2,
                ),
            ):
                pending = self._pending
                if pending is not None and self._event_bus.try_publish_nowait(pending):
                    return
                attempt += 1
        finally:
            self._pending = None
            self._retry = None
