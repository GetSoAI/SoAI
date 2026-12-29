"""SoAI - Account workspace change operation [backend/features/api/routes/webui/user_workspace_change.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import (
    ApiError,
    ConflictError,
    NotFoundError,
    SoAITimeoutError,
    StateError,
    ValidationError,
)
from core.files.anchored_directory import read_anchored_workspace_identity
from core.files.content_errors import FileContentChangedError
from core.files.protected_subtrees import require_unprotected_file_path
from core.files.workspace_path import (
    resolve_existing_workspace_directory,
    resolve_workspace_real_path,
)
from core.timing.constants import CONTROL_TIMEOUT_SEC
from core.workspaces.user_workspace_path import (
    normalize_workspace_path_update,
    require_default_workspace_path,
    require_user_record_workspace_path,
    resolve_user_workspace_update,
    user_workspace_gate,
)

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.files.file_identity import FileIdentity
    from core.files.protocols import FilesPathResolverProtocol
    from core.types.json import JSONDict
    from features.api.runtime.context import ApiContext

__all__ = ("change_user_workspace",)


def _require_writable_directory(path: str) -> None:
    if os.name == "posix":
        access = os.R_OK | os.W_OK | os.X_OK
        writable = os.access(path, access, effective_ids=os.access in os.supports_effective_ids)
        if not writable or os.statvfs(path).f_flag & os.ST_RDONLY:
            raise ValidationError("Select a folder that SoAI can read and write.")


def _resolve_change(
    files: FilesPathResolverProtocol,
    account: JSONDict,
    requested: str | None,
    expected_identity_revision: int | None,
    protected_paths: tuple[str, ...],
    deadline: MonotonicDeadline,
) -> tuple[str, str, FileIdentity, bool]:
    selected = require_user_record_workspace_path(account)
    default = account.get("default_workspace_path")
    if not isinstance(default, str):
        raise StateError("User record is missing its managed workspace.")
    custom = normalize_workspace_path_update(requested)
    stale_revision = (
        expected_identity_revision is not None
        and account.get("identity_revision") != expected_identity_revision
    )
    if custom is None and stale_revision:
        managed_root = resolve_workspace_real_path(files, require_default_workspace_path(default))
        if not os.path.lexists(managed_root):
            raise ConflictError("The account changed. Reopen the folder picker and try again.")
    try:
        try:
            current_root = resolve_existing_workspace_directory(
                resolve_workspace_real_path(files, selected)
            )
            current_identity = read_anchored_workspace_identity(current_root, deadline=deadline)
        except (ValidationError, OSError, FileContentChangedError, StateError):
            current_root = None
            current_identity = None
        update = resolve_user_workspace_update(
            files,
            default_workspace_path=default,
            requested_value=requested,
            require_existing_directory=True,
            create_managed_directory=not stale_revision,
            protected_paths=protected_paths,
            deadline=deadline,
        )
        verified_root = resolve_existing_workspace_directory(update.workspace_real_path)
        require_unprotected_file_path(
            verified_root, protected_paths, operation="file_explorer.workspace_scope"
        )
        identity = read_anchored_workspace_identity(verified_root, deadline=deadline)
        _require_writable_directory(verified_root)
        if not identity.matches_file_object(
            read_anchored_workspace_identity(verified_root, deadline=deadline)
        ):
            raise FileContentChangedError("The destination directory was replaced.")
    except (OSError, FileContentChangedError, StateError) as exception:
        raise ValidationError("Select an accessible workspace folder and try again.") from exception
    equivalent = current_identity is not None and current_identity.matches_file_object(identity)
    if current_root == verified_root and current_identity is not None and not equivalent:
        raise ConflictError("The selected directory changed during validation. Select it again.")
    if equivalent and current_root == verified_root:
        reference = update.workspace_path if custom is None and not stale_revision else selected
        return reference, verified_root, identity, False
    return update.workspace_path, verified_root, identity, True


async def change_user_workspace(
    api_context: ApiContext,
    *,
    actor_id: int,
    user_id: int,
    requested: str | None,
    expected_identity_revision: int | None,
) -> JSONDict:
    deps = api_context.dependencies
    deadline = deadline_after(CONTROL_TIMEOUT_SEC)
    try:
        async with user_workspace_gate(deps.user_workspace_locks, user_id, deadline):
            return await _apply_change(
                api_context, actor_id, user_id, requested, expected_identity_revision, deadline
            )
    except StateError as exception:
        raise ApiError(
            "Internal server error.", code="internal_error", http_status=500
        ) from exception
    except ValidationError as exception:
        exception.public_message = "Select an existing folder that SoAI can read and write."
        raise
    except SoAITimeoutError as exception:
        exception.public_message = "The account workspace is busy. Try again."
        raise
    except TimeoutError as exception:
        failure = SoAITimeoutError("Workspace validation took too long. Try again.")
        failure.public_message = failure.message
        raise failure from exception


async def _apply_change(
    api_context: ApiContext,
    actor_id: int,
    user_id: int,
    requested: str | None,
    expected_identity_revision: int | None,
    deadline: MonotonicDeadline,
) -> JSONDict:
    deps = api_context.dependencies
    database = deps.webui_manager.database_users
    async with asyncio.timeout_at(deadline.deadline_monotonic):
        account = await database.get_human_user_by_id(user_id)
        if account is None:
            raise NotFoundError("User not found.")
        destination, root, identity, changed = await run_joined_thread_call(
            partial(
                _resolve_change,
                deps.files,
                account,
                requested,
                expected_identity_revision,
                deps.private_storage.protected_paths,
                deadline,
            ),
            task_name="user-workspace-validation",
            pool=deps.file_content_pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
        )
    changed = changed and destination != require_user_record_workspace_path(account)
    if changed and (
        expected_identity_revision is not None
        and account.get("identity_revision") != expected_identity_revision
    ):
        raise ConflictError("The account changed. Reopen the folder picker and try again.")
    updated = await database.update_user_workspace_path(
        user_id,
        destination,
        root,
        expected_identity=identity,
        expected_account=account,
        actor_id=actor_id,
        authority_changed=changed,
        pool=deps.file_content_pool,
        deadline=deadline,
    )
    if updated is None:
        raise ConflictError("The account changed. Reopen the folder picker and try again.")
    return updated
