"""SoAI - Reclaim retained originals for deleted Studio accounts [backend/orchestrator/execution/image_original_cleanup.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace
from functools import partial

from core.concurrency.cancellation import CancellationToken
from core.concurrency.deadlines import deadline_after
from core.studio.image_terminal_result import ImageTerminalResult
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from orchestrator.execution.image_result_checkpoints import write_image_result_checkpoint
from orchestrator.execution.image_result_dependencies import (
    ImageResultDependencies,
    ImageResultProgress,
)

__all__ = ("reclaim_deleted_studio_original",)


async def reclaim_deleted_studio_original(
    deps: ImageResultDependencies,
    progress: ImageResultProgress,
    terminal: ImageTerminalResult,
    cancellation: CancellationToken,
) -> None:
    deadline = deadline_after(LOCAL_IO_TIMEOUT_SEC)
    source = terminal.assets.inputs[0]
    receipt = await deps.verify_restored_original(
        source.original, pool=deps.pool, deadline=deadline, cancellation=cancellation
    )
    if receipt != source.original:
        assets = replace(
            terminal.assets, inputs=(replace(source, original=receipt), *terminal.assets.inputs[1:])
        )
        await write_image_result_checkpoint(
            deps,
            progress,
            partial(
                deps.database.record_image_terminal_settlement,
                progress.task.task_id,
                terminal,
                replace(terminal, assets=assets),
                reclaim_deleted_original=True,
            ),
        )
        terminal = ImageTerminalResult.from_dict(progress.task.result)
    result = await deps.cleanup_private(
        (receipt,), frozenset(), pool=deps.pool, deadline=deadline, cancellation=cancellation
    )
    if result.failure is not None:
        raise result.failure
    desired = replace(
        terminal,
        assets=replace(
            terminal.assets, released_originals=terminal.assets.released_originals | {0}
        ),
    )
    await write_image_result_checkpoint(
        deps,
        progress,
        partial(
            deps.database.record_image_terminal_settlement,
            progress.task.task_id,
            terminal,
            desired,
            reclaim_deleted_original=True,
        ),
    )
