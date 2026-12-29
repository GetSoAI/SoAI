"""SoAI - Bounded managed process log diagnostics [backend/plugin_sdk/contracts/process_diagnostics.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Sequence

from core.files.file_identity import FileIdentity
from core.filesystem.descriptor_io import open_descriptor
from core.timing.constants import STANDARD_DELAY_SEC
from core.validation.strict_numbers import require_non_negative_int_strict

__all__ = ("read_recent_process_log", "wait_for_process_output_drained")


def _read_recent_process_log(
    file_path: str, max_bytes: int, minimum_offset: int, expected_identity: FileIdentity | None
) -> str:
    file_descriptor = open_descriptor(file_path, os.O_RDONLY)
    try:
        if expected_identity is not None and not expected_identity.matches_file_object(
            FileIdentity.from_stat(os.fstat(file_descriptor))
        ):
            return ""
        end_offset = os.lseek(file_descriptor, 0, os.SEEK_END)
        os.lseek(file_descriptor, max(minimum_offset, end_offset - max_bytes), os.SEEK_SET)
        return os.read(file_descriptor, max_bytes).decode("utf-8", errors="replace")
    finally:
        os.close(file_descriptor)


async def wait_for_process_output_drained(
    log_consumer_tasks: Sequence[asyncio.Task[None]],
) -> None:
    pending_consumers = {task for task in log_consumer_tasks if not task.done()}
    if pending_consumers:
        await asyncio.wait(pending_consumers, timeout=STANDARD_DELAY_SEC)


async def read_recent_process_log(
    file_path: str | None,
    *,
    logger: logging.Logger,
    log_consumer_tasks: Sequence[asyncio.Task[None]] = (),
    max_bytes: int = 65536,
    minimum_offset: int = 0,
    expected_identity: FileIdentity | None = None,
) -> str:
    if not file_path or max_bytes <= 0:
        return ""
    minimum_offset = require_non_negative_int_strict(
        minimum_offset, error_message="Process diagnostic offset must be nonnegative."
    )
    await wait_for_process_output_drained(log_consumer_tasks)
    try:
        return await asyncio.to_thread(
            _read_recent_process_log, file_path, max_bytes, minimum_offset, expected_identity
        )
    except OSError as exception:
        logger.warning(
            "Failed to read managed process diagnostics from %s: %s",
            file_path,
            f"{type(exception).__name__}: {exception}",
        )
        return ""
