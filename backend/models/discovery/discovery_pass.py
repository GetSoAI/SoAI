"""SoAI - Independently reconciled plugin discovery operations [backend/models/discovery/discovery_pass.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from core.concurrency.bounded_blocking import BoundedBlockingPool, BoundedBlockingTimeoutBase
from core.concurrency.cancellation_cleanup import (
    current_task_has_pending_cancellation,
    uncancel_then_cleanup,
    wait_for_task_completion,
)
from core.concurrency.deadlines import deadline_after
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.concurrency.task_groups import DEFAULT_CANCELLATION_TIMEOUT_SEC, cancel_and_await
from core.errors.exception_logging import log_exception
from core.errors.exceptions import DatabaseError, SoAITimeoutError
from core.logging.trace import get_logger
from core.models.discovery_budget import MODEL_DISCOVERY_TIMEOUT_MESSAGE, ModelDiscoveryBudget
from core.models.discovery_report import ModelDiscoveryReport
from core.models.discovery_snapshot import ModelDiscoverySnapshot
from core.plugins.protocols_lifecycle import (
    PluginDiscoveryOperationProtocol,
    PluginDiscoveryOwnershipProtocol,
)
from core.timing.constants import LONG_IDLE_TIMEOUT_SEC
from models.discovery.artifact_reconciliation import ModelDiscoveryArtifactReconciliation
from models.discovery.provider_bounded_execution import (
    DiscoveryAdmission,
    DiscoveryPassCoordination,
    PluginCheckFailure,
    PluginCheckSuccess,
    PluginCheckUnchanged,
)
from models.discovery.provider_execution import (
    DiscoveryProviderContext,
    release_discovery_plugin,
    run_bounded_plugin_precheck,
)
from models.discovery.provider_invocation import discover_plugin_models

if TYPE_CHECKING:
    from core.tasks.protocols import TaskFinalizerTrackerProtocol
    from models.discovery.artifact_reconciliation import (
        DiscoveryCatalogReader,
        DiscoveryCatalogReconcile,
    )
    from models.discovery.provider_bounded_execution import PluginDiscoveryResult

__all__ = ("DiscoveryPassContext", "run_discovery_pass")

LOGGER_NAME = "SoAI.models.discovery.discovery_pass"
OPERATION_RECONCILE = "models.discovery.reconcile"


def _scope_retry(
    plugin: str, error: DatabaseError | BoundedBlockingTimeoutBase
) -> PluginCheckFailure:
    if isinstance(error, DatabaseError) and not error.is_transient:
        raise error
    log_exception(
        get_logger(LOGGER_NAME),
        error,
        message="Model discovery could not verify or reconcile this scope. It will retry.",
        operation=OPERATION_RECONCILE,
        details={"plugin_name": plugin},
        level="warning",
    )
    return PluginCheckFailure(plugin, error, retryable=True)


@dataclass(frozen=True, slots=True)
class DiscoveryPassContext:
    ownership: PluginDiscoveryOwnershipProtocol
    lock_timeout_seconds: float | None
    provider: DiscoveryProviderContext
    load_existing_models: DiscoveryCatalogReader
    reconcile: DiscoveryCatalogReconcile
    storage_probe_pool: BoundedBlockingPool | None = None
    report: Callable[[str, ModelDiscoveryReport], Awaitable[None]] | None = None
    finalizer_tracker: TaskFinalizerTrackerProtocol | None = None
    settled: Callable[[str, PluginDiscoveryResult, DiscoveryAdmission], Awaitable[None]] | None = (
        None
    )
    cleanup_settled: Callable[[str], Awaitable[None]] | None = None
    provider_timeout_seconds: float = LONG_IDLE_TIMEOUT_SEC
    prechecked: Callable[[PluginCheckSuccess], None] | None = None
    invalidated_paths: dict[str, tuple[str, ...]] = field(
        default_factory=dict[str, tuple[str, ...]]
    )


@dataclass(slots=True)
class _PluginDiscoveryRecord:
    plugin_name: str
    operation: PluginDiscoveryOperationProtocol | None = None
    result: PluginDiscoveryResult = None
    admission: DiscoveryAdmission = DiscoveryAdmission.DEFERRED
    artifacts: ModelDiscoveryArtifactReconciliation | None = None


async def _run_plugin_operation(
    record: _PluginDiscoveryRecord,
    completed: asyncio.Queue[_PluginDiscoveryRecord],
    coordination: DiscoveryPassCoordination,
    context: DiscoveryPassContext,
    observe_progress: Callable[[str, ModelDiscoveryReport], None],
) -> None:
    reported = False
    try:
        async with context.ownership.discovery_scope(
            record.plugin_name,
            timeout_seconds=context.lock_timeout_seconds,
        ) as operation:
            if operation is None:
                return
            record.operation = operation
            plugin_check = await run_bounded_plugin_precheck(
                record.plugin_name, context.provider, coordination.precheck_permits
            )
            if plugin_check is None:
                record.admission = DiscoveryAdmission.SKIPPED
                return
            if plugin_check is DiscoveryAdmission.DOWNLOAD_PENDING:
                record.admission = plugin_check
                return
            if isinstance(plugin_check, PluginCheckSuccess):
                artifacts = ModelDiscoveryArtifactReconciliation(
                    record.plugin_name,
                    coordination.existing_models,
                    plugin_check.configured_storage_roots,
                    context.storage_probe_pool,
                )
                record.artifacts = artifacts
                prepared = False
                try:
                    if context.prechecked is not None:
                        context.prechecked(plugin_check)
                    await artifacts.begin()
                    prepared = True
                finally:
                    if not prepared:
                        operation.begin_cleanup()
                        await release_discovery_plugin(plugin_check)

                async def report(observation: ModelDiscoveryReport) -> None:
                    observe_progress(record.plugin_name, observation)
                    verified = await artifacts.reconcile_report(
                        observation, operation, context.reconcile
                    )
                    if context.report is not None and not operation.superseded:
                        await context.report(record.plugin_name, verified)

                record.result = await discover_plugin_models(
                    plugin_check,
                    operation,
                    coordination,
                    context.provider.plugin_manager,
                    report=report,
                )
                if (
                    isinstance(record.result, dict)
                    and record.result
                    and plugin_check.configured_storage_roots is not None
                ):
                    record.result = ModelDiscoverySnapshot(record.result, {})
                if not isinstance(record.result, ModelDiscoverySnapshot):
                    await artifacts.reconcile_lost_storage(
                        context.load_existing_models, operation, context.reconcile
                    )
            else:
                record.result = plugin_check
            record.admission = DiscoveryAdmission.ADMITTED
            completed.put_nowait(record)
            reported = True
            try:
                if not isinstance(record.result, PluginCheckUnchanged):
                    await operation.await_reconciliation()
            finally:
                if (
                    isinstance(record.result, PluginCheckFailure)
                    and record.result.cleanup_task is not None
                ):
                    operation.begin_cleanup()
                    try:
                        await uncancel_then_cleanup(
                            record.result.cleanup_task, retain_resources_until_complete=True
                        )
                    finally:
                        if context.cleanup_settled is not None:
                            await context.cleanup_settled(record.plugin_name)
    except (BoundedBlockingTimeoutBase, DatabaseError) as exception:
        record.result = _scope_retry(record.plugin_name, exception)
        record.admission = DiscoveryAdmission.ADMITTED
        record.operation = None
    finally:
        if not reported:
            completed.put_nowait(record)


async def run_discovery_pass(plugin_names: set[str], context: DiscoveryPassContext) -> bool:
    records = [_PluginDiscoveryRecord(plugin_name) for plugin_name in sorted(plugin_names)]
    coordination = DiscoveryPassCoordination(
        existing_models=await context.load_existing_models(None),
        retry_degraded_inspection=not context.provider.reuse_existing_models_for_unloaded_plugins,
        provider_timeout_seconds=context.provider_timeout_seconds,
        invalidated_paths=context.invalidated_paths,
    )
    completed_records: asyncio.Queue[_PluginDiscoveryRecord] = asyncio.Queue()
    budget = ModelDiscoveryBudget(deadline_after(context.provider_timeout_seconds))
    event_loop = asyncio.get_running_loop()
    accepting_reports = True
    settled_plugins: set[str] = set()

    async def settle(
        record: _PluginDiscoveryRecord, result: PluginDiscoveryResult, admission: DiscoveryAdmission
    ) -> None:
        settled_plugins.add(record.plugin_name)
        if context.settled is not None:
            if (
                admission is not DiscoveryAdmission.TIMED_OUT
                and record.operation is not None
                and record.operation.superseded
            ):
                admission = DiscoveryAdmission.CANCELLED
            await context.settled(record.plugin_name, result, admission)

    tasks: list[asyncio.Task[None]] = []
    completed = False
    cancelled = False
    try:
        async with asyncio.timeout(budget.deadline.remaining_seconds()) as execution_timeout:

            def observe_progress(plugin: str, report: ModelDiscoveryReport) -> None:
                if not accepting_reports:
                    raise asyncio.CancelledError()
                budget.observe(replace(report, artifact_path=f"{plugin}:{report.artifact_path}"))
                if not execution_timeout.expired():
                    execution_timeout.reschedule(
                        event_loop.time() + budget.deadline.remaining_seconds()
                    )

            for record in records:
                tasks.append(
                    create_ephemeral_task(
                        _run_plugin_operation(
                            record, completed_records, coordination, context, observe_progress
                        ),
                        name=f"model-discovery-{record.plugin_name}",
                    )
                )
            for _record_index in range(len(records)):
                record = await completed_records.get()
                operation = record.operation
                if record.admission is not DiscoveryAdmission.ADMITTED or operation is None:
                    await settle(record, record.result, record.admission)
                    continue
                result = record.result
                catalog = coordination.existing_models
                try:
                    try:
                        if isinstance(result, PluginCheckUnchanged):
                            admitted = not operation.superseded
                            if admitted:
                                await context.reconcile({record.plugin_name: result}, catalog)
                        else:
                            async with operation.reconciliation_scope(final=True) as admitted:
                                if admitted:
                                    if (
                                        isinstance(result, ModelDiscoverySnapshot)
                                        and record.artifacts
                                    ):
                                        result, catalog = await record.artifacts.settle_inventory(
                                            result, context.load_existing_models
                                        )
                                    await context.reconcile({record.plugin_name: result}, catalog)
                    except (BoundedBlockingTimeoutBase, DatabaseError) as exception:
                        result = _scope_retry(record.plugin_name, exception)
                        admitted = True
                    await settle(
                        record,
                        result,
                        DiscoveryAdmission.ADMITTED if admitted else DiscoveryAdmission.DEFERRED,
                    )
                finally:
                    operation.settle()
            joined_tasks: list[asyncio.Task[None]] = []
            for record, task in zip(records, tasks, strict=True):
                if (
                    isinstance(record.result, PluginCheckFailure)
                    and record.result.cleanup_task is not None
                    and context.finalizer_tracker is not None
                ):
                    context.finalizer_tracker.track_finalizer(task)
                else:
                    joined_tasks.append(task)
            await asyncio.gather(*joined_tasks, return_exceptions=False)
            completed = True
    except asyncio.CancelledError:
        cancelled = True
        raise
    except TimeoutError as exception:
        if not budget.deadline.expired():
            raise
        accepting_reports = False
        for record in records:
            if record.plugin_name not in settled_plugins:
                await settle(record, None, DiscoveryAdmission.TIMED_OUT)
        failure = SoAITimeoutError(MODEL_DISCOVERY_TIMEOUT_MESSAGE)
        failure.public_message = MODEL_DISCOVERY_TIMEOUT_MESSAGE
        raise failure from exception
    finally:
        accepting_reports = False
        for record in records:
            if record.operation is not None:
                record.operation.settle()
        if not completed:
            await uncancel_then_cleanup(
                cancel_and_await(
                    tasks,
                    task_label="model discovery",
                    timeout_sec=(
                        DEFAULT_CANCELLATION_TIMEOUT_SEC
                        if context.finalizer_tracker is not None and not cancelled
                        else None
                    ),
                ),
                retain_resources_until_complete=cancelled,
            )
            if current_task_has_pending_cancellation():

                async def join_cleanup() -> None:
                    for task in tasks:
                        await wait_for_task_completion(task, retain_resources_until_complete=True)
                    for task in tasks:
                        if not task.cancelled():
                            task.result()

                await uncancel_then_cleanup(join_cleanup(), retain_resources_until_complete=True)
            if context.finalizer_tracker is not None:
                for task in tasks:
                    if not task.done():
                        context.finalizer_tracker.track_finalizer(task)
    return any(record.operation is not None for record in records)
