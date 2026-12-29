"""SoAI - Terminal resource settlement before Studio deletion [backend/features/studio/deletion_settlement.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.studio.image_terminal_result import ImageTerminalResult

if TYPE_CHECKING:
    from core.studio.protocols import StudioAccountImageSettlement
    from core.tasks.protocols import TaskRegistryProtocol
    from core.tasks.task import Task

__all__ = ("settle_studio_private_resources",)


async def settle_studio_private_resources(
    registry: TaskRegistryProtocol, settle: StudioAccountImageSettlement, task: Task
) -> None:
    await settle(task)
    current = await registry.get(task.task_id, force_refresh=True)
    if current is not None and current.status.is_terminal():
        terminal = ImageTerminalResult.from_dict(current.result)
        if terminal.settled and terminal.retained_original_indices:
            await settle(current, reclaim_deleted_original=True)
