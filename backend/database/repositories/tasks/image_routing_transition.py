"""SoAI - Conditional image routing write policy [backend/database/repositories/tasks/image_routing_transition.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.errors.exceptions import StateError
from core.studio.operation_policy import image_execution_replay_expired
from core.studio.routing_transition import prepare_image_routing_context
from core.tasks.orchestration_context import OrchestrationContext
from core.tasks.status_policy import ACTIVE_TASK_STATUS_VALUES
from core.timing.epoch import epoch_ms
from core.types.json import JSONDict
from database.repositories.tasks.image_task_state import load_image_task_state
from database.repositories.tasks.studio_account_access import require_image_account_access

__all__ = ("resolve_conditional_image_routing",)


def resolve_conditional_image_routing(
    connection: sqlite3.Connection,
    task_id: str,
    incoming: JSONDict | None,
    expected: JSONDict,
) -> JSONDict | None:
    loaded = load_image_task_state(connection, task_id)
    if loaded is None:
        return None
    row, owned = loaded
    if (
        row.get("status") not in ACTIVE_TASK_STATUS_VALUES
        or row.get("cancellation_requested_at_ms") is not None
        or not owned.execution.can_replay
    ):
        return None
    current = OrchestrationContext.from_persisted_dict(owned.orchestration)
    expected_context = OrchestrationContext.from_persisted_dict(expected)
    if current.to_persistable_dict() != expected_context.to_persistable_dict():
        return None
    now = epoch_ms()
    if (
        not max(owned.deadline.accepted_at_ms, owned.execution.clock_observed_at_ms) <= now
    ) or image_execution_replay_expired(owned.execution, now_ms=now):
        return None
    if incoming is None:
        raise StateError("Image routing cannot clear its accepted ownership.")
    proposed = OrchestrationContext.from_persisted_dict(incoming)
    prepared = prepare_image_routing_context(current, proposed, owned.recipe)
    if prepared.to_persistable_dict() != proposed.to_persistable_dict():
        raise StateError("Image routing write differs from its conditional transition.")
    require_image_account_access(connection, row, owned)
    return prepared.to_persistable_dict()
