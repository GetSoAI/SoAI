"""SoAI - Atomic installation suspension and wake [backend/database/repositories/tasks/backend_install_reboot.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from uuid import UUID

import aiosqlite

from core.database.mutation_requests import MutationClaim
from core.errors.exceptions import SecurityError, ValidationError
from core.plugins.backend_install_reboot import INSTALL_RECOVERY_REQUIRED, BackendInstallReboot
from core.plugins.mutation_conflicts import build_plugin_lifecycle_conflict_key
from core.runtime.ownership import http_owner_id_for_user
from core.serialization.json_parsing import parse_json_dict
from core.state.access import AccessAction
from core.state.human_account_actions import resolve_human_account_actions
from core.tasks.type_catalog import TASK_TYPE_BACKEND_INSTALL
from core.timing.epoch import epoch_ms
from core.validation.strict_numbers import (
    require_non_negative_int_strict,
    require_positive_int_strict,
)
from database.core.query_execution import query_one_to_dict, query_to_dicts, sync_fetch_one_as_dict
from database.core.savepoints import SQLiteSavepoint
from database.core.sqlite_numbers import coerce_required_int_from_sqlite_row
from database.core.sqlite_values import SQLiteRowDict
from database.repositories.tasks.account_access import load_human_account_policy

__all__ = (
    "query_suspended_install_candidates",
    "require_installation_access",
    "read_suspended_backend_install",
    "find_plugin_install_suspension",
    "sync_mark_backend_install_recovery_required",
    "sync_suspend_backend_install",
    "sync_wake_backend_install",
    "sync_wake_cancelled_backend_install",
)


def _installation_user(row: SQLiteRowDict, checkpoint: BackendInstallReboot) -> int:
    user_id = row["user_id"]
    metadata = row["metadata"]
    if (
        not isinstance(user_id, int)
        or user_id <= 0
        or row["owner_type"] != "http_request"
        or http_owner_id_for_user(user_id) != checkpoint.owner_id
        or not isinstance(metadata, str)
    ):
        raise ValidationError("Backend installation owner is inconsistent.")
    fields = parse_json_dict(metadata, field="backend_install_task", reject_duplicate_keys=True)
    if (
        fields.get("command") != "InstallPluginBackendCommand"
        or fields.get("plugin_name") != checkpoint.identity.plugin_name
        or fields.get("backend_variant_id") != checkpoint.requested_variant
    ):
        raise ValidationError("Backend installation task metadata changed.")
    return user_id


def require_installation_access(
    connection: sqlite3.Connection, task_id: str, checkpoint: BackendInstallReboot
) -> None:
    row = sync_fetch_one_as_dict(
        connection.execute(
            """SELECT user_id, owner_type, metadata, cancellation_requested_at_ms
           FROM unified_tasks WHERE task_id = ?""",
            (task_id,),
        )
    )
    if row is None:
        raise ValidationError("Backend installation task is missing.")
    user_id = _installation_user(row, checkpoint)
    if row["cancellation_requested_at_ms"] is not None:
        return
    user, overrides = load_human_account_policy(connection, user_id)
    if user is None or AccessAction.PLUGIN_ADMIN not in resolve_human_account_actions(
        user, overrides
    ):
        raise SecurityError("Backend installation permission is no longer available.")


def sync_suspend_backend_install(
    connection: sqlite3.Connection,
    claim: MutationClaim,
    checkpoint: BackendInstallReboot,
    now_ms: int | None = None,
) -> bool:
    if now_ms is None:
        now_ms = epoch_ms()
    require_non_negative_int_strict(now_ms, error_message="Invalid suspension time.")
    require_positive_int_strict(claim.fencing_token, error_message="Invalid suspension fence.")
    admission = checkpoint.validate_claim(claim, expected_fence=checkpoint.claim_fence)
    if (
        claim.execution_phase != checkpoint.initial_phase
        or claim.execution_state != checkpoint.encode()
        or claim.attempt_count != 1
        or not claim.claim_owner
    ):
        raise ValidationError("Installation claim cannot request a host reboot.")
    with SQLiteSavepoint(connection, "suspend_backend_install") as transaction:
        changed = connection.execute(
            """UPDATE mutation_admissions
            SET execution_phase='awaiting_host_reboot',
                lifecycle_status='accepted', claim_owner=NULL, lease_expires_at_ms=NULL,
                fencing_token=fencing_token+1
            WHERE request_id=? AND accepted_task_id=? AND operation_type=? AND target_identity=?
                AND owner_id=? AND authorization_scope=? AND schema_discriminator=?
                AND command_payload=? AND execution_phase=? AND execution_state=?
                AND lifecycle_status='running' AND claim_owner=? AND fencing_token=?
                AND lease_expires_at_ms>? AND attempt_count=1
                AND EXISTS (SELECT 1 FROM mutation_conflict_keys
                    WHERE request_id=? AND conflict_key=? AND access_mode='exclusive')""",
            (
                claim.request_id,
                claim.task_id,
                claim.operation_type,
                admission.target_identity,
                claim.owner_id,
                claim.authorization_scope,
                claim.schema_discriminator,
                admission.command_payload,
                claim.execution_phase,
                claim.execution_state,
                claim.claim_owner,
                claim.fencing_token,
                now_ms,
                claim.request_id,
                admission.conflict_keys[0],
            ),
        ).rowcount
        if changed != 1:
            return False
        updated = connection.execute(
            """UPDATE unified_tasks SET status='input_required', updated_at_ms=MAX(updated_at_ms + 1, ?),
                status_message='Restart the host to continue backend installation.'
            WHERE task_id=? AND task_type=? AND owner_id=? AND status='working'
                AND completed_at_ms IS NULL AND cancellation_requested_at_ms IS NULL""",
            (now_ms, claim.task_id, TASK_TYPE_BACKEND_INSTALL, claim.owner_id),
        ).rowcount
        if updated != 1:
            transaction.rollback()
            return False
        require_installation_access(connection, claim.task_id, checkpoint)
        return True


_PARKED_INSTALL = """request_id=? AND accepted_task_id=request_id AND target_identity=?
    AND operation_type='plugin_backend_install' AND lifecycle_status='accepted'
    AND execution_phase='awaiting_host_reboot' AND execution_state=?
    AND owner_id=? AND fencing_token=? AND claim_owner IS NULL
    AND lease_expires_at_ms IS NULL AND attempt_count=1
    AND authorization_scope=? AND schema_discriminator=? AND command_payload=?
    AND EXISTS (SELECT 1 FROM mutation_conflict_keys
        WHERE request_id=mutation_admissions.request_id AND conflict_key=? AND access_mode='exclusive')"""


def _parked_parameters(task_id: str, checkpoint: BackendInstallReboot) -> tuple[str | int, ...]:
    admission = checkpoint.admission(task_id)
    return (
        task_id,
        admission.target_identity,
        checkpoint.encode(),
        checkpoint.owner_id,
        checkpoint.claim_fence + 1,
        admission.authorization_scope,
        admission.schema_discriminator,
        admission.command_payload,
        admission.conflict_keys[0],
    )


def sync_mark_backend_install_recovery_required(
    connection: sqlite3.Connection, task_id: str, checkpoint: BackendInstallReboot, host_boot: UUID
) -> bool:
    if not host_boot.int or host_boot == checkpoint.host_boot:
        return False
    updated = connection.execute(
        f"""UPDATE unified_tasks SET status_message=?, updated_at_ms=MAX(updated_at_ms + 1, ?)
           WHERE task_id=? AND task_type=? AND owner_id=? AND status='input_required'
             AND completed_at_ms IS NULL AND cancellation_requested_at_ms IS NULL
             AND status_message IS NOT ? AND EXISTS (
                 SELECT 1 FROM mutation_admissions WHERE {_PARKED_INSTALL})""",
        (
            INSTALL_RECOVERY_REQUIRED,
            epoch_ms(),
            task_id,
            TASK_TYPE_BACKEND_INSTALL,
            checkpoint.owner_id,
            INSTALL_RECOVERY_REQUIRED,
            *_parked_parameters(task_id, checkpoint),
        ),
    ).rowcount
    return updated == 1


def sync_wake_backend_install(
    connection: sqlite3.Connection,
    task_id: str,
    checkpoint: BackendInstallReboot,
    host_boot: UUID | None,
    now_ms: int | None = None,
) -> bool:
    if now_ms is None:
        now_ms = epoch_ms()
    require_non_negative_int_strict(now_ms, error_message="Invalid continuation time.")
    if host_boot is not None and not host_boot.int:
        raise ValidationError("Invalid host boot identity.")
    with SQLiteSavepoint(connection, "wake_backend_install") as transaction:
        changed = connection.execute(
            f"""UPDATE mutation_admissions SET execution_phase='resume_after_host_reboot'
            WHERE {_PARKED_INSTALL}""",
            _parked_parameters(task_id, checkpoint),
        ).rowcount
        if changed != 1:
            return False
        updated = connection.execute(
            """UPDATE unified_tasks SET status='working', updated_at_ms=MAX(updated_at_ms + 1, ?),
                status_message=NULL
            WHERE task_id=? AND task_type=? AND owner_id=? AND status='input_required' AND completed_at_ms IS NULL
                AND (? OR cancellation_requested_at_ms IS NOT NULL)""",
            (
                now_ms,
                task_id,
                TASK_TYPE_BACKEND_INSTALL,
                checkpoint.owner_id,
                host_boot is not None and host_boot != checkpoint.host_boot,
            ),
        ).rowcount
        if updated != 1:
            transaction.rollback()
            return False
        require_installation_access(connection, task_id, checkpoint)
        return True


def _decode_suspension(row: SQLiteRowDict) -> BackendInstallReboot:
    target = row["target_identity"]
    state = row["execution_state"]
    if not isinstance(target, str) or not isinstance(state, str):
        raise ValidationError("Invalid suspended backend installation record.")
    return BackendInstallReboot.decode(target, state)


async def read_suspended_backend_install(
    connection: aiosqlite.Connection, task_id: str
) -> BackendInstallReboot | None:
    row = await query_one_to_dict(
        connection,
        """SELECT task.user_id, task.owner_type, task.metadata,
                  admission.target_identity, admission.execution_state, admission.owner_id,
                  admission.fencing_token, admission.command_payload, admission.authorization_scope,
                  admission.schema_discriminator, reservation.conflict_key
           FROM mutation_admissions AS admission
           JOIN unified_tasks AS task ON task.task_id = admission.accepted_task_id
           JOIN mutation_conflict_keys AS reservation ON reservation.request_id = admission.request_id
           WHERE admission.request_id = ? AND admission.accepted_task_id = admission.request_id
             AND admission.operation_type = 'plugin_backend_install'
             AND admission.execution_phase = 'awaiting_host_reboot'
             AND admission.lifecycle_status = 'accepted' AND admission.attempt_count = 1
             AND admission.claim_owner IS NULL AND admission.lease_expires_at_ms IS NULL
             AND task.task_type = ? AND task.owner_id = admission.owner_id
             AND task.status = 'input_required' AND task.completed_at_ms IS NULL
             AND reservation.access_mode = 'exclusive'
             AND NOT EXISTS (SELECT 1 FROM mutation_conflict_keys AS other
                 WHERE other.request_id = admission.request_id
                   AND other.conflict_key <> reservation.conflict_key)""",
        (task_id, TASK_TYPE_BACKEND_INSTALL),
    )
    if row is None:
        return None
    checkpoint = _decode_suspension(row)
    admission = checkpoint.admission(task_id)
    if (
        row["owner_id"] != checkpoint.owner_id
        or row["fencing_token"] != checkpoint.claim_fence + 1
        or row["conflict_key"] != admission.conflict_keys[0]
    ):
        return None
    if (
        row["command_payload"] != admission.command_payload
        or row["authorization_scope"] != admission.authorization_scope
        or row["schema_discriminator"] != admission.schema_discriminator
    ):
        return None
    _installation_user(row, checkpoint)
    return checkpoint


async def find_plugin_install_suspension(
    connection: aiosqlite.Connection, plugin_name: str
) -> BackendInstallReboot | None:
    reservation = await query_one_to_dict(
        connection,
        """SELECT request_id FROM mutation_conflict_keys
           WHERE conflict_key = ? AND access_mode = 'exclusive'""",
        (build_plugin_lifecycle_conflict_key(plugin_name),),
    )
    if reservation is None:
        return None
    task_id = reservation["request_id"]
    if not isinstance(task_id, str):
        raise ValidationError("Invalid backend installation reservation.")
    checkpoint = await read_suspended_backend_install(connection, task_id)
    if checkpoint is None or checkpoint.identity.plugin_name != plugin_name:
        return None
    return checkpoint


def sync_wake_cancelled_backend_install(
    connection: sqlite3.Connection, task_id: str, now_ms: int
) -> None:
    row = sync_fetch_one_as_dict(
        connection.execute(
            """SELECT target_identity, execution_state FROM mutation_admissions
               WHERE request_id=? AND operation_type='plugin_backend_install'
               AND execution_phase='awaiting_host_reboot'""",
            (task_id,),
        )
    )
    if row is None:
        return
    checkpoint = _decode_suspension(row)
    if not sync_wake_backend_install(connection, task_id, checkpoint, None, now_ms):
        raise ValidationError("Cancelled backend installation ownership changed.")


async def query_suspended_install_candidates(
    connection: aiosqlite.Connection, after_task_id: str
) -> tuple[tuple[str, str, int], ...]:
    rows = await query_to_dicts(
        connection,
        """SELECT request_id, target_identity, fencing_token FROM mutation_admissions
           WHERE operation_type = 'plugin_backend_install' AND lifecycle_status = 'accepted'
             AND execution_phase = 'awaiting_host_reboot' AND request_id > ?
           ORDER BY request_id LIMIT 128""",
        (after_task_id,),
    )
    candidates: list[tuple[str, str, int]] = []
    for row in rows:
        task_id = row["request_id"]
        plugin_name = row["target_identity"]
        if not isinstance(task_id, str) or not isinstance(plugin_name, str):
            raise ValidationError("Invalid suspended backend installation identity.")
        fence = coerce_required_int_from_sqlite_row(row, "fencing_token")
        candidates.append((task_id, plugin_name, fence - 1))
    return tuple(candidates)
