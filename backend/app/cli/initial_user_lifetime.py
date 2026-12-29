"""SoAI - Single offline database lifetime for initial-user creation [backend/app/cli/initial_user_lifetime.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from app.cli.offline_database import close_offline_database
from app.cli.process_control import ManagementCancellation
from app.composition.build_cancellation_system import build_cancellation_system
from core.concurrency.cancellation_cleanup import wait_for_task_completion
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.config.runtime_config import Config
from core.errors.exceptions import DatabaseQuiescenceError
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.logging.protocols import StandardLogger
from core.tasks.type_catalog import TaskTypeCatalog
from core.timing.constants import YIELD_CONTROL_SEC
from database.core.core import DatabaseCore
from database.core.factory import create_database_core
from database.repositories.users.initial_user_provisioning import sync_provision_initial_user

LIFETIME_EXCEPTIONS: tuple[type[BaseException], ...] = (
    asyncio.CancelledError,
    *HANDLED_RUNTIME_EXCEPTIONS,
)


@dataclass(slots=True)
class InitialUserWriteState:
    failure: BaseException | None = field(default=None, repr=False)
    quiescent: bool = False


async def run_initial_user_database_lifetime(
    *,
    config: Config,
    database_path: str,
    username: str,
    hashed_password: str,
    edition: str,
    task_catalog: TaskTypeCatalog,
    logger: StandardLogger,
    cancellation: ManagementCancellation,
    state: InitialUserWriteState,
) -> None:
    cancellation.attach_current_task()
    core: DatabaseCore | None = None
    operation: asyncio.Task[tuple[str, int]] | None = None
    cancellation_system = build_cancellation_system(logger=logger)
    try:
        await asyncio.sleep(YIELD_CONTROL_SEC)
        core = await create_database_core(
            config=config,
            database_path=database_path,
            logger=logger,
            cancellation_binder=cancellation_system.binder,
            finalizer_tracker=cancellation_system.finalizer_tracker,
            task_catalog=task_catalog,
            full_durability=True,
        )
        await asyncio.sleep(YIELD_CONTROL_SEC)
        operation = create_ephemeral_task(
            core.writer.queue_write_operation(
                sync_provision_initial_user,
                username,
                hashed_password,
                edition,
                enqueue_timeout=None,
                retain_resources_until_complete=True,
            ),
            name="initial-user-provisioning-write",
            log_exceptions=False,
        )
        await asyncio.shield(operation)
    except DatabaseQuiescenceError as exception:
        state.failure = exception
        raise
    except LIFETIME_EXCEPTIONS as exception:
        state.failure = exception
    finally:
        try:
            if operation is not None:
                if not operation.done():
                    operation.cancel()
                await wait_for_task_completion(operation, retain_resources_until_complete=True)
                if not operation.cancelled():
                    try:
                        operation.result()
                    except HANDLED_RUNTIME_EXCEPTIONS as exception:
                        if state.failure is None:
                            state.failure = exception
            if core is not None:
                failures = await close_offline_database(
                    core, finalizer_tracker=cancellation_system.finalizer_tracker, logger=logger
                )
                for failure in failures:
                    if state.failure is None:
                        state.failure = failure
                    else:
                        state.failure.add_note(
                            f"Offline database cleanup also failed: {type(failure).__name__}"
                        )
            state.quiescent = not isinstance(state.failure, DatabaseQuiescenceError)
        finally:
            cancellation.detach_task()


__all__ = ("InitialUserWriteState", "run_initial_user_database_lifetime")
