"""SoAI - User update and delete sync database operations [backend/database/repositories/users/user_sync_updates.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from core.concurrency.cancellation import check_cancellation_deadline
from core.errors.exceptions import (
    ConflictError,
    SecurityError,
    SoAITimeoutError,
    StateError,
    ValidationError,
)
from core.events.domain_event_payload import build_domain_event_payload
from core.events.types_webui import UserWorkspaceChangedEvent
from core.files.anchored_directory import read_anchored_workspace_identity
from core.files.content_errors import FileContentChangedError
from core.notifications.notification_contracts import NotificationTemplateId
from core.state.access import AccessAction
from core.state.errors import CannotDeleteLastAdminError, CannotDemoteLastAdminError
from core.state.human_account_actions import resolve_human_account_actions
from core.tasks.type_catalog import TASK_TYPE_STUDIO_JOB
from core.timing.epoch import epoch_ms
from core.validation.integers import is_strict_int
from core.validation.javascript_integer import JAVASCRIPT_SAFE_INTEGER_MAX
from core.workspaces.conversation_workspace_path import (
    resolve_conversation_workspace_path_override_with_user_root,
)
from database.core.query_execution import query_to_dicts
from database.repositories.event_outbox.sync_ops import sync_enqueue_domain_event_payload
from database.repositories.people_chat.threads import clear_all_memberships
from database.repositories.tasks.account_access import load_human_account_policy
from database.repositories.users.api_keys.assignment_ops import (
    sync_revoke_assigned_keys_for_user,
)
from database.repositories.users.conversation_deletion_operations import (
    sync_delete_all_conversations,
)
from database.repositories.users.user_event_outbox import sync_enqueue_user_domain_event
from database.repositories.users.user_field_coercion import coerce_user_admin_flag
from database.repositories.users.user_sync_queries import (
    sync_count_human_admins,
    sync_get_human_user_by_id,
)
from database.schema_scripts.unified_tasks import studio_image_recovery_predicate

if TYPE_CHECKING:
    from threading import Event

    import aiosqlite

    from core.concurrency.deadlines import MonotonicDeadline
    from core.files.file_identity import FileIdentity
    from core.types.json import JSONDict
    from database.repositories.users.account_change_notifications import AccountChangeNotifier

__all__ = (
    "invalid_workspace_overrides",
    "read_workspace_overrides",
    "sync_clear_user_preferences",
    "sync_delete_user",
    "sync_update_user_role",
    "sync_update_user_workspace_path",
)


def _require_identity_revision(user: JSONDict) -> int:
    value = user.get("identity_revision")
    if not is_strict_int(value) or int(value) < 1:
        raise StateError("Updated user identity revision is invalid.")
    return int(value)


_WORKSPACE_OVERRIDES_QUERY = """
    SELECT id, json_extract(model_settings, '$.workspace_path') AS workspace_path
    FROM webui_conversations
    WHERE user_id = ? AND json_type(model_settings, '$.workspace_path') = 'text'
        AND trim(json_extract(model_settings, '$.workspace_path')) != ''
    ORDER BY id
"""


async def read_workspace_overrides(
    connection: aiosqlite.Connection, user_id: int
) -> tuple[tuple[str, str], ...]:
    rows = await query_to_dicts(connection, _WORKSPACE_OVERRIDES_QUERY, (user_id,))
    return tuple((str(row["id"]), str(row["workspace_path"])) for row in rows)


def invalid_workspace_overrides(
    overrides: tuple[tuple[str, str], ...],
    workspace_real_path: str,
    deadline: MonotonicDeadline,
    cancelled: Event,
) -> tuple[str, ...]:
    invalid: list[str] = []
    for conversation_id, path in overrides:
        check_cancellation_deadline(cancelled, deadline, operation="user_workspace.overrides")
        try:
            resolve_conversation_workspace_path_override_with_user_root(
                user_root_real=workspace_real_path,
                override_workspace_path=path,
                require_existing_directories=True,
            )
        except ValidationError:
            invalid.append(conversation_id)
    return tuple(invalid)


def sync_update_user_role(
    conn: sqlite3.Connection,
    user_id: int,
    is_admin: bool,
    account_change_notifier: AccountChangeNotifier,
) -> JSONDict | None:
    current_user = sync_get_human_user_by_id(conn, user_id)
    if current_user is None:
        return None
    current_is_admin = coerce_user_admin_flag(current_user.get("is_admin"))
    requested_is_admin = bool(is_admin)
    if current_is_admin == requested_is_admin:
        return current_user
    if current_is_admin and (not requested_is_admin) and sync_count_human_admins(conn) <= 1:
        raise CannotDemoteLastAdminError(
            "Cannot remove administrator role from the last administrator.",
        )
    updated = (
        conn.execute(
            """
            UPDATE webui_users
            SET is_admin = ?, identity_revision = identity_revision + 1
            WHERE id = ? AND account_type = 'human' AND is_admin != ?
            """,
            (int(requested_is_admin), user_id, int(requested_is_admin)),
        ).rowcount
        > 0
    )
    if not updated:
        return None
    now = epoch_ms()
    updated_user = sync_get_human_user_by_id(conn, user_id)
    if updated_user is None:
        raise StateError("User role updated but user row could not be reloaded.")
    sync_enqueue_user_domain_event(
        conn,
        event_type="UserRoleChangedEvent",
        created_at_ms=now,
        user_id=user_id,
        username=str(updated_user.get("username") or ""),
        is_admin=requested_is_admin,
        identity_revision=_require_identity_revision(updated_user),
    )
    account_change_notifier.sync_notify(
        conn,
        user_id=user_id,
        title=NotificationTemplateId.ACCOUNT_ROLE_CHANGED_TITLE,
        message=(
            NotificationTemplateId.ACCOUNT_ADMINISTRATOR_GRANTED_MESSAGE
            if requested_is_admin
            else NotificationTemplateId.ACCOUNT_ADMINISTRATOR_REMOVED_MESSAGE
        ),
        changed_at_ms=now,
    )
    return updated_user


def sync_update_user_workspace_path(
    conn: sqlite3.Connection,
    user_id: int,
    workspace_path: str | None,
    workspace_real_path: str,
    expected_identity: FileIdentity,
    overrides: tuple[tuple[str, str], ...],
    invalid_overrides: tuple[str, ...],
    expected_account: JSONDict | None,
    actor_id: int | None,
    authority_changed: bool,
    deadline: MonotonicDeadline,
) -> JSONDict | None:
    if actor_id is not None:
        actor, overrides_policy = load_human_account_policy(conn, actor_id)
        if actor is None or AccessAction.USER_ADMIN not in resolve_human_account_actions(
            actor, overrides_policy
        ):
            raise SecurityError("You no longer have permission to change user workspaces.")
    current_user = sync_get_human_user_by_id(conn, user_id)
    if current_user is None:
        return None
    if workspace_path is None or not str(workspace_path).strip():
        default_workspace_value = current_user.get("default_workspace_path")
        if not isinstance(default_workspace_value, str) or not default_workspace_value:
            raise StateError("User default workspace is invalid.")
        workspace_path_value = default_workspace_value
    else:
        workspace_path_value = str(workspace_path).strip()
    revision = _require_identity_revision(current_user)
    if expected_account is not None and any(
        current_user.get(key) != expected_account.get(key)
        for key in ("workspace_path", "identity_revision", "default_workspace_path")
    ):
        raise ConflictError("The account changed. Reopen the folder picker and try again.")
    unchanged = current_user.get("workspace_path") == workspace_path_value
    if authority_changed and not unchanged:
        current_overrides = tuple(
            tuple(row) for row in conn.execute(_WORKSPACE_OVERRIDES_QUERY, (user_id,))
        )
        if current_overrides != overrides:
            raise ConflictError("A conversation folder changed. Try the workspace change again.")
        if revision >= JAVASCRIPT_SAFE_INTEGER_MAX:
            raise StateError("Account revision limit reached.")
    if deadline.expired():
        raise SoAITimeoutError("Workspace validation took too long. Try again.")
    try:
        current_identity = read_anchored_workspace_identity(workspace_real_path, deadline=deadline)
    except (OSError, StateError, FileContentChangedError) as exception:
        raise ConflictError("The selected directory changed. Select it again.") from exception
    if not expected_identity.matches_file_object(current_identity):
        raise ConflictError("The selected directory changed. Select it again.")
    if deadline.expired():
        raise SoAITimeoutError("Workspace validation took too long. Try again.")
    if unchanged:
        return current_user
    updated = (
        conn.execute(
            """
            UPDATE webui_users
            SET workspace_path = ?, identity_revision = identity_revision + ?
            WHERE id = ? AND account_type = 'human' AND identity_revision = ?
            """,
            (workspace_path_value, int(authority_changed), user_id, revision),
        ).rowcount
        > 0
    )
    if not updated:
        return None
    if not authority_changed:
        conn.execute(
            f"""UPDATE unified_tasks
               SET metadata = json_set(metadata, '$.image_recipe.publication_workspace.reference', ?)
               WHERE user_id = ? AND task_type = ? AND {studio_image_recovery_predicate()}
                 AND json_extract(metadata, '$.image_recipe.publication_workspace.reference') = ?
                 AND json_extract(metadata, '$.image_recipe.publication_workspace.root_path') = ?""",
            (
                workspace_path_value,
                user_id,
                TASK_TYPE_STUDIO_JOB,
                current_user.get("workspace_path"),
                workspace_real_path,
            ),
        )
    conn.executemany(
        """UPDATE webui_conversations SET model_settings = json_remove(model_settings, '$.workspace_path')
           WHERE id = ? AND user_id = ?""",
        ((conversation_id, user_id) for conversation_id in invalid_overrides),
    )
    if authority_changed:
        now = epoch_ms()
        new_revision = revision + 1
        sync_enqueue_domain_event_payload(
            conn,
            event_type=UserWorkspaceChangedEvent.__name__,
            payload=build_domain_event_payload(
                event_id=f"user-workspace:{user_id}:{new_revision}",
                timestamp_unix=now / 1000.0,
                fields={"user_id": user_id, "identity_revision": new_revision},
            ),
            created_at_ms=now,
        )
    return sync_get_human_user_by_id(conn, user_id)


def sync_delete_user(conn: sqlite3.Connection, user_id: int) -> bool:
    user = sync_get_human_user_by_id(conn, user_id)
    if user is None:
        return False
    if coerce_user_admin_flag(user.get("is_admin")) and sync_count_human_admins(conn) <= 1:
        raise CannotDeleteLastAdminError("Cannot delete the last administrator.")
    now = epoch_ms()
    sync_revoke_assigned_keys_for_user(conn, user_id, now)
    sync_delete_all_conversations(conn, user_id)
    clear_all_memberships(conn, user_id)
    deleted = (
        conn.execute(
            "DELETE FROM webui_users WHERE id = ? AND account_type = 'human'",
            (user_id,),
        ).rowcount
        > 0
    )
    if not deleted:
        raise StateError("User disappeared during the deletion transaction.")
    sync_enqueue_user_domain_event(
        conn,
        event_type="UserDeletedEvent",
        created_at_ms=now,
        user_id=user_id,
        username=str(user.get("username") or ""),
    )
    return True


def sync_clear_user_preferences(conn: sqlite3.Connection, user_id: int) -> bool:
    return (
        conn.execute(
            """
            UPDATE webui_users SET preferences = NULL
            WHERE id = ? AND account_type = 'human'
            """,
            (user_id,),
        ).rowcount
        > 0
    )
