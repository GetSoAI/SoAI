"""SoAI - Automation run terminal state commits and notifications [backend/database/repositories/users/automation_run_state_commits.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.config.protocols import ConfigProtocol
from core.validation.booleans import parse_bool
from database.repositories.users.automation_run_terminal_transitions import (
    sync_complete_run_terminal,
)
from database.repositories.users.automation_run_transitions import (
    sync_mark_restarted_running_runs,
)
from database.repositories.users.domain_event_outbox_dispatch_signal import (
    notify_domain_event_outbox_dispatch_requested,
)
from database.repositories.users.notifications_value_validation import (
    read_max_notifications_per_user,
)

if TYPE_CHECKING:
    from typing import Literal

    from core.types.json import JSONDict
    from database.repositories.dependencies import DatabaseRepositoryDependencies

    type AutomationRunTerminalStatus = Literal["completed", "cancelled", "abandoned", "error"]

__all__ = (
    "complete_automation_run_abandoned",
    "complete_automation_run_cancelled",
    "complete_automation_run_completed",
    "complete_automation_run_error",
    "mark_restarted_running_automation_runs",
)


def _read_automation_run_notification_emission_settings(
    config: ConfigProtocol,
) -> bool:
    emit_notifications = parse_bool(
        config.get("SERVER.WEBUI.NOTIFICATIONS.EMIT_ON_AUTOMATION_COMPLETE", False),
        default=False,
    )
    return bool(emit_notifications)


async def _complete_automation_run_terminal(
    deps: DatabaseRepositoryDependencies,
    config: ConfigProtocol,
    *,
    run_id: str,
    user_id: int,
    finished_at_ms: int,
    final_status: AutomationRunTerminalStatus,
    status_message: str | None,
    result_excerpt: str | None,
) -> JSONDict | None:
    emit_notifications = _read_automation_run_notification_emission_settings(config)
    result = await deps.core.writer.queue_write_operation(
        sync_complete_run_terminal,
        run_id,
        user_id,
        finished_at_ms,
        final_status,
        status_message,
        result_excerpt,
        read_max_notifications_per_user(config) if emit_notifications else None,
    )
    if isinstance(result, dict):
        notify_domain_event_outbox_dispatch_requested(deps.event_bus)
    return result


async def complete_automation_run_completed(
    deps: DatabaseRepositoryDependencies,
    config: ConfigProtocol,
    *,
    run_id: str,
    user_id: int,
    finished_at_ms: int,
    result_excerpt: str | None,
) -> JSONDict | None:
    return await _complete_automation_run_terminal(
        deps,
        config,
        run_id=run_id,
        user_id=user_id,
        finished_at_ms=finished_at_ms,
        final_status="completed",
        status_message=None,
        result_excerpt=result_excerpt,
    )


async def complete_automation_run_cancelled(
    deps: DatabaseRepositoryDependencies,
    config: ConfigProtocol,
    *,
    run_id: str,
    user_id: int,
    finished_at_ms: int,
    status_message: str,
    result_excerpt: str | None,
) -> JSONDict | None:
    return await _complete_automation_run_terminal(
        deps,
        config,
        run_id=run_id,
        user_id=user_id,
        finished_at_ms=finished_at_ms,
        final_status="cancelled",
        status_message=status_message,
        result_excerpt=result_excerpt,
    )


async def complete_automation_run_error(
    deps: DatabaseRepositoryDependencies,
    config: ConfigProtocol,
    *,
    run_id: str,
    user_id: int,
    finished_at_ms: int,
    status_message: str,
    result_excerpt: str | None,
) -> JSONDict | None:
    return await _complete_automation_run_terminal(
        deps,
        config,
        run_id=run_id,
        user_id=user_id,
        finished_at_ms=finished_at_ms,
        final_status="error",
        status_message=status_message,
        result_excerpt=result_excerpt,
    )


async def complete_automation_run_abandoned(
    deps: DatabaseRepositoryDependencies,
    config: ConfigProtocol,
    *,
    run_id: str,
    user_id: int,
    finished_at_ms: int,
    status_message: str,
    result_excerpt: str | None,
) -> JSONDict | None:
    return await _complete_automation_run_terminal(
        deps,
        config,
        run_id=run_id,
        user_id=user_id,
        finished_at_ms=finished_at_ms,
        final_status="abandoned",
        status_message=status_message,
        result_excerpt=result_excerpt,
    )


async def mark_restarted_running_automation_runs(
    deps: DatabaseRepositoryDependencies,
    config: ConfigProtocol,
    *,
    now_ms: int,
    status_message: str,
) -> list[JSONDict]:
    emit_notifications = _read_automation_run_notification_emission_settings(config)
    result = await deps.core.writer.queue_write_operation(
        sync_mark_restarted_running_runs,
        now_ms,
        status_message,
        read_max_notifications_per_user(config) if emit_notifications else None,
    )
    if result:
        notify_domain_event_outbox_dispatch_requested(deps.event_bus)
    return result
