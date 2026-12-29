"""SoAI - Transactional Studio account authorization [backend/database/repositories/tasks/studio_account_access.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from core.media.image_request_errors import build_image_request_validation_error
from core.studio.account_access import (
    resolve_studio_account_access,
    resolve_studio_artifact_access,
    studio_execution_requires_file_read,
)
from core.studio.image_execution import ImageExecutionPolicy
from core.types.json import JSONDict
from core.users.user_id import require_strict_user_id
from database.repositories.tasks.account_access import load_human_account_policy

if TYPE_CHECKING:
    from database.core.sqlite_values import SQLiteRowDict
    from database.repositories.tasks.image_task_state import PersistedImageTaskState

__all__ = (
    "require_studio_account_access",
    "require_image_account_access",
    "require_studio_artifact_access",
    "require_workspace_reference",
)


def require_image_account_access(
    connection: sqlite3.Connection, row: SQLiteRowDict, owned: PersistedImageTaskState
) -> None:
    if owned.execution.policy is ImageExecutionPolicy.STUDIO:
        workspace = owned.recipe.publication_workspace
        require_studio_account_access(
            connection,
            require_strict_user_id(row.get("user_id")),
            read_inputs=studio_execution_requires_file_read(owned.recipe.requested),
            workspace_path=workspace.reference if workspace is not None else None,
        )


def require_studio_account_access(
    connection: sqlite3.Connection,
    user_id: int,
    *,
    read_inputs: bool,
    workspace_path: str | None = None,
) -> JSONDict:
    user, overrides = load_human_account_policy(connection, user_id)
    resolved = resolve_studio_account_access(user, overrides, read_inputs=read_inputs)
    require_workspace_reference(resolved, workspace_path)
    return resolved


def require_studio_artifact_access(
    connection: sqlite3.Connection, user_id: int, workspace_path: str
) -> JSONDict:
    user, overrides = load_human_account_policy(connection, user_id)
    resolved = resolve_studio_artifact_access(user, overrides)
    require_workspace_reference(resolved, workspace_path)
    return resolved


def require_workspace_reference(resolved: JSONDict, workspace_path: str | None) -> None:
    if workspace_path is not None and resolved.get("workspace_path") != workspace_path:
        raise build_image_request_validation_error(
            "Your workspace changed after this image operation was accepted. Refresh the image context and submit a new request.",
            reason="workspace_changed",
        )
