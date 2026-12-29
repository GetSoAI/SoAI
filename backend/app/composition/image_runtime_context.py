"""SoAI - Verified current runtime context for image execution [backend/app/composition/image_runtime_context.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from functools import partial

from core.bootstrap.runtime_record_path import resolve_runtime_record_path
from core.concurrency.bounded_blocking import BoundedBlockingPool
from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.config.protocols import ConfigProtocol
from core.licensing.types import Edition
from core.logging.trace import get_logger
from core.runtime.instance_record import (
    RuntimeInstanceRecord,
    read_verified_runtime_instance_record,
)
from core.studio.protocols import ImageRuntimeContextProtocol
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC

__all__ = ("build_image_runtime_context",)


LOGGER_NAME = "SoAI.app.composition.image_runtime_context"


def build_image_runtime_context(
    config: ConfigProtocol, edition: Edition, pool: BoundedBlockingPool
) -> ImageRuntimeContextProtocol:
    base_dir = config.require_str("SYSTEM.PATHS.BASE")
    record_path = resolve_runtime_record_path(base_dir, logger=get_logger(LOGGER_NAME))

    async def read_runtime() -> RuntimeInstanceRecord | None:
        return await run_joined_thread_call(
            partial(
                read_verified_runtime_instance_record,
                record_path,
                base_dir=base_dir,
                expected_edition=edition,
                expected_pid=os.getpid(),
            ),
            task_name="image-runtime-context",
            pool=pool,
            admission_deadline=deadline_after(LOCAL_IO_TIMEOUT_SEC),
            retain_resources_until_complete=True,
        )

    return read_runtime
