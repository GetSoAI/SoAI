"""SoAI - Conversation input worker execution [backend/app/background/conversation_input_worker.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from core.chat.execution_identity import resolve_conversation_input_request_id
from core.concurrency.cancellation_cleanup import (
    cancellation_cleanup,
    current_task_has_pending_cancellation,
)
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.errors.exception_logging import log_exception, log_handled_exception
from core.errors.exceptions import ConflictError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.timing.retry_backoff import compute_exponential_backoff_seconds
from features.api.routes.webui.conversation_input_queue_events import (
    publish_current_input_queue_changed,
)
from features.api.runtime.chat_stream_registry import ChatStreamReservation
from features.chat.conversation_input_claim_execution import (
    execute_claimed_conversation_input_preparation,
)
from features.chat.conversation_input_runtime import require_conversation_input_identity

if TYPE_CHECKING:
    from core.logging.protocols import LoggerProtocol
    from core.types.json import JSONDict
    from features.api.runtime.container.types import ApiDependencies

__all__ = ("run_conversation_input_worker",)

OPERATION_WORKER = "app.background.conversation_input_dispatcher.worker"
IDLE_WAIT_SECONDS = 0.25
TERMINALIZATION_BACKOFF_MAX_SECONDS = 30.0


async def _wait_for_work(wake_event: asyncio.Event) -> None:
    try:
        await asyncio.wait_for(wake_event.wait(), timeout=IDLE_WAIT_SECONDS)
    except TimeoutError:
        return
    finally:
        wake_event.clear()


async def _reconcile_interrupted_input(
    api_dependencies: ApiDependencies,
    *,
    input_id: str,
    claim_generation: int,
    claim_owner: str,
    server_boot_id: str,
    shutdown_event: asyncio.Event,
    logger: LoggerProtocol,
) -> None:
    attempt = 0
    while not shutdown_event.is_set():
        try:
            recovered = (
                await api_dependencies.database_input_execution.reconcile_abandoned_input_claims(
                    claim_owner=claim_owner,
                    server_boot_id=server_boot_id,
                    input_id=input_id,
                    claim_generation=claim_generation,
                )
            )
            for record in recovered:
                _, conv_id, user_id, _ = require_conversation_input_identity(record)
                await publish_current_input_queue_changed(
                    api_dependencies=api_dependencies, user_id=user_id, conv_id=conv_id
                )
            return
        except ConflictError:
            return
        except RECOVERABLE_EXCEPTIONS as exception:
            log_handled_exception(
                logger,
                exception,
                message="Conversation input recovery will be retried.",
                operation=OPERATION_WORKER,
                level="warning",
            )
        delay = compute_exponential_backoff_seconds(
            attempt,
            base_seconds=1.0,
            maximum_seconds=TERMINALIZATION_BACKOFF_MAX_SECONDS,
            jitter_ratio=0.2,
        )
        attempt += 1
        try:
            await asyncio.wait_for(shutdown_event.wait(), timeout=delay)
        except TimeoutError:
            continue


async def _claim_reservable_input(
    api_dependencies: ApiDependencies,
    *,
    claim_owner: str,
    server_boot_id: str,
) -> tuple[JSONDict, ChatStreamReservation] | None:
    excluded_conversation_ids: set[str] = set()
    while True:
        claimed = await api_dependencies.database_input_execution.claim_next_input(
            claim_owner=claim_owner,
            server_boot_id=server_boot_id,
            excluded_conversation_ids=tuple(sorted(excluded_conversation_ids)),
        )
        if claimed is None:
            return None
        input_id, conv_id, user_id, claim_generation = require_conversation_input_identity(
            claimed,
        )
        reservation = ChatStreamReservation(
            user_id=user_id,
            conv_id=conv_id,
            request_id=resolve_conversation_input_request_id(input_id, claimed.get("request_id")),
        )
        if await api_dependencies.chat_stream_registry.try_reserve(reservation):
            return claimed, reservation
        deferred = await api_dependencies.database_input_execution.defer_claim(
            input_id=input_id,
            claim_generation=claim_generation,
            claim_owner=claim_owner,
            server_boot_id=server_boot_id,
        )
        if not deferred:
            await api_dependencies.database_input_execution.reconcile_abandoned_input_claims(
                claim_owner=claim_owner,
                server_boot_id=server_boot_id,
                input_id=input_id,
                claim_generation=claim_generation,
            )
        excluded_conversation_ids.add(conv_id)


async def run_conversation_input_worker(
    api_dependencies: ApiDependencies,
    *,
    worker_index: int,
    server_boot_id: str,
    shutdown_event: asyncio.Event,
    wake_event: asyncio.Event,
    logger: LoggerProtocol,
) -> None:
    claim_owner = f"worker-{worker_index}"
    failures = 0
    needs_recovery = False
    reservation: ChatStreamReservation | None = None
    try:
        while not shutdown_event.is_set():
            try:
                if needs_recovery:
                    if reservation is not None:
                        await api_dependencies.chat_stream_registry.release_reservation(reservation)
                        reservation = None
                    await api_dependencies.database_input_execution.reconcile_abandoned_input_claims(
                        claim_owner=claim_owner,
                        server_boot_id=server_boot_id,
                    )
                    needs_recovery = False
                claim_result = await _claim_reservable_input(
                    api_dependencies, claim_owner=claim_owner, server_boot_id=server_boot_id
                )
                if claim_result is None:
                    await _wait_for_work(wake_event)
                else:
                    claimed, reservation = claim_result
                    if not shutdown_event.is_set() and not current_task_has_pending_cancellation():
                        await _execute_reserved_input(
                            api_dependencies,
                            claimed=claimed,
                            claim_owner=claim_owner,
                            server_boot_id=server_boot_id,
                            shutdown_event=shutdown_event,
                            logger=logger,
                        )
                    await api_dependencies.chat_stream_registry.release_reservation(reservation)
                    reservation = None
                    wake_event.set()
                if failures:
                    api_dependencies.metrics_manager.set_gauge(
                        "chat", "conversation_input", "worker_degraded", claim_owner, value=0.0
                    )
                    failures = 0
            except HANDLED_RUNTIME_EXCEPTIONS as exception:
                needs_recovery = True
                if failures == 0:
                    log_exception(
                        logger,
                        exception,
                        message="Conversation input worker is recovering.",
                        operation=OPERATION_WORKER,
                        details={"worker_index": worker_index},
                    )
                    api_dependencies.metrics_manager.set_gauge(
                        "chat", "conversation_input", "worker_degraded", claim_owner, value=1.0
                    )
                delay = compute_exponential_backoff_seconds(
                    failures, base_seconds=1.0, maximum_seconds=30.0, jitter_ratio=0.2
                )
                failures += 1
                try:
                    await asyncio.wait_for(shutdown_event.wait(), timeout=delay)
                except TimeoutError:
                    continue
    finally:
        if reservation is not None:
            await cancellation_cleanup(
                api_dependencies.chat_stream_registry.release_reservation(reservation),
                retain_resources_until_complete=True,
            )


async def _execute_reserved_input(
    api_dependencies: ApiDependencies,
    *,
    claimed: JSONDict,
    claim_owner: str,
    server_boot_id: str,
    shutdown_event: asyncio.Event,
    logger: LoggerProtocol,
) -> None:
    input_id, _conv_id, _user_id, claim_generation = require_conversation_input_identity(claimed)
    execution_task = create_ephemeral_task(
        execute_claimed_conversation_input_preparation(
            api_dependencies,
            claimed=claimed,
            claim_owner=claim_owner,
            server_boot_id=server_boot_id,
            logger=logger,
        ),
        name=f"conversation-input-{input_id}",
        log_exceptions=False,
    )
    api_dependencies.application_control.track_background_task(execution_task)
    try:
        await execution_task
    except asyncio.CancelledError:
        if shutdown_event.is_set() or current_task_has_pending_cancellation():
            raise
        await _reconcile_interrupted_input(
            api_dependencies,
            input_id=input_id,
            claim_generation=claim_generation,
            claim_owner=claim_owner,
            server_boot_id=server_boot_id,
            shutdown_event=shutdown_event,
            logger=logger,
        )
    except HANDLED_RUNTIME_EXCEPTIONS:
        await _reconcile_interrupted_input(
            api_dependencies,
            input_id=input_id,
            claim_generation=claim_generation,
            claim_owner=claim_owner,
            server_boot_id=server_boot_id,
            shutdown_event=shutdown_event,
            logger=logger,
        )
        raise
