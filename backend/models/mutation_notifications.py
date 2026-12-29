"""SoAI - Shared mutation side effects for model catalog changes [backend/models/mutation_notifications.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.concurrency.shutdown_waits import wait_for_shutdown_or_schedule_change
from core.events.protocols import EventBusProtocol
from core.events.types_models_model_events import ModelDatabaseChangeEvent
from core.timing.constants import MODERATE_DELAY_SEC

if TYPE_CHECKING:
    from models.internal_protocols import ModelMutationEffectsProtocol

__all__ = ("ModelCatalogChangeBatch", "notify_model_catalog_changed")


class ModelCatalogChangeBatch:
    def __init__(self, effects: ModelMutationEffectsProtocol) -> None:
        self._effects = effects
        self._closing = asyncio.Event()
        self._worker: asyncio.Task[None] | None = None
        self._pending = False
        self._added: set[str] = set()
        self._removed: set[str] = set()

    @asynccontextmanager
    async def execution(self) -> AsyncGenerator[ModelCatalogChangeBatch]:
        try:
            yield self
        finally:
            self._closing.set()
            if self._worker is not None:
                await uncancel_then_cleanup(self._worker, retain_resources_until_complete=True)

    def record(self, added: list[str], removed: list[str]) -> None:
        if self._worker is not None and self._worker.done():
            self._worker.result()
        self._added.update(added)
        self._removed.update(removed)
        self._pending = True
        if self._worker is None:
            self._worker = create_ephemeral_task(
                self._drain(), name="model-discovery-catalog-notifications", log_exceptions=False
            )

    async def _drain(self) -> None:
        while self._pending:
            await wait_for_shutdown_or_schedule_change(self._closing, None, MODERATE_DELAY_SEC)
            added, removed = sorted(self._added), sorted(self._removed)
            self._added.clear()
            self._removed.clear()
            self._pending = False
            await self._effects.publish_catalog_changed(
                added_universal_ids=added, removed_universal_ids=removed
            )
        self._worker = None


async def notify_model_catalog_changed(
    *,
    model_invalidate_list_caches: Callable[[], Awaitable[None]],
    event_bus: EventBusProtocol,
    added_universal_ids: list[str] | None = None,
    removed_universal_ids: list[str] | None = None,
) -> None:
    await model_invalidate_list_caches()
    event = ModelDatabaseChangeEvent(
        added_universal_ids=list(added_universal_ids or []),
        removed_universal_ids=list(removed_universal_ids or []),
    )
    await event_bus.publish(event)
