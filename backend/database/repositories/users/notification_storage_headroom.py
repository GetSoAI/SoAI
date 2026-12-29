"""SoAI - Durable low storage space episodes and notices [backend/database/repositories/users/notification_storage_headroom.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ntpath
import posixpath
import sqlite3

from core.filesystem.path_coercion import remove_windows_path_namespace
from core.hardware.storage_space_episodes import StorageSpaceStage, StorageSpaceTransition
from core.notifications.admin_alert_identity import (
    build_admin_alert_id,
    normalize_admin_alert_label,
)
from core.notifications.notification_contracts import (
    NotificationLinkType,
    NotificationTemplateId,
    NotificationType,
)
from core.notifications.notification_record_models import NotificationLink, NotificationRecord
from core.notifications.notification_source_visibility import (
    STORAGE_HEADROOM_NOTIFICATION_SOURCE,
)
from core.notifications.notification_text_models import (
    NotificationTextTemplate,
    notification_text_from_template,
)
from core.platform.os import is_windows
from database.core.query_execution import sync_fetch_one_as_dict
from database.repositories.users.notification_recipients import (
    sync_list_notification_recipient_user_ids,
)
from database.repositories.users.notifications_sync_creation import sync_create_notification_record

__all__ = ("sync_apply_storage_space_transitions",)


def _storage_headroom_label(disk_usage_path: str, volume_id: str) -> str:
    if is_windows():
        path = ntpath.normpath(remove_windows_path_namespace(disk_usage_path))
        drive, relative_path = ntpath.splitdrive(path)
        label = ntpath.basename(relative_path)
        if len(drive) == 2 and drive.endswith(":"):
            label = ntpath.join(f"{drive}\\", label)
    else:
        label = posixpath.basename(posixpath.normpath(disk_usage_path)) or "/"
    return normalize_admin_alert_label(label, volume_id)


def _storage_space_texts(
    transition: StorageSpaceTransition, label: str
) -> tuple[NotificationTextTemplate, NotificationTextTemplate]:
    headroom = transition.headroom
    label_params = {"storageLabel": label}
    if headroom.safety_deficit_bytes > 0:
        return (
            notification_text_from_template(
                NotificationTemplateId.STORAGE_HEADROOM_TITLE, label_params
            ),
            notification_text_from_template(
                NotificationTemplateId.STORAGE_HEADROOM_MESSAGE,
                {
                    "availableBytes": str(headroom.available_bytes),
                    "toleranceBytes": str(headroom.tolerance_bytes),
                },
            ),
        )
    return (
        notification_text_from_template(
            NotificationTemplateId.STORAGE_SPACE_LOW_TITLE, label_params
        ),
        notification_text_from_template(
            NotificationTemplateId.STORAGE_SPACE_LOW_MESSAGE,
            {
                "availableBytes": str(headroom.available_bytes),
                "totalBytes": str(headroom.target.total_bytes),
            },
        ),
    )


def _sync_read_durable_stage(connection: sqlite3.Connection, alert_id: str) -> StorageSpaceStage:
    row = sync_fetch_one_as_dict(
        connection.execute(
            """
            SELECT episode_open, last_notified_generation
            FROM webui_notification_alert_state WHERE alert_id = ?
            """,
            (alert_id,),
        )
    )
    if row is None or row.get("episode_open") != 1:
        return StorageSpaceStage.CLEAR
    return StorageSpaceStage[str(row.get("last_notified_generation"))]


def sync_apply_storage_space_transitions(
    connection: sqlite3.Connection,
    transitions: tuple[StorageSpaceTransition, ...],
    now_ms: int,
    max_per_user: int,
) -> dict[str, StorageSpaceStage]:
    recipients = sync_list_notification_recipient_user_ids(
        connection, STORAGE_HEADROOM_NOTIFICATION_SOURCE
    )
    durable_stages: dict[str, StorageSpaceStage] = {}
    for transition in transitions:
        volume_id = transition.headroom.target.mount_key
        alert_id = build_admin_alert_id(STORAGE_HEADROOM_NOTIFICATION_SOURCE, (volume_id,))
        durable_stage = _sync_read_durable_stage(connection, alert_id)
        stage = transition.stage
        durable_stages[volume_id] = durable_stage
        if stage is None or stage is durable_stage:
            continue
        if stage is StorageSpaceStage.CLEAR:
            connection.execute(
                """UPDATE webui_notification_alert_state
                SET episode_open = 0, last_notified_generation = NULL, updated_at_ms = ?
                WHERE alert_id = ?""",
                (now_ms, alert_id),
            )
            durable_stages[volume_id] = stage
            continue
        if not recipients:
            continue
        label = _storage_headroom_label(transition.headroom.target.disk_usage_path, volume_id)
        title, message = _storage_space_texts(transition, label)
        for user_id in recipients:
            notice = NotificationRecord(
                id=build_admin_alert_id(
                    "notif_storage_headroom", (volume_id, stage.name, str(now_ms), str(user_id))
                ),
                user_id=user_id,
                created_at_ms=now_ms,
                type=NotificationType.WARNING,
                title=title,
                message=message,
                source=STORAGE_HEADROOM_NOTIFICATION_SOURCE,
                link=NotificationLink(link_type=NotificationLinkType.URL, value="hardware"),
            )
            sync_create_notification_record(connection, notice, max_per_user)
        connection.execute(
            """INSERT INTO webui_notification_alert_state (
                alert_id, last_emitted_at_ms, pending_count, updated_at_ms,
                episode_open, last_notified_generation
            ) VALUES (?, ?, 0, ?, 1, ?)
            ON CONFLICT(alert_id) DO UPDATE SET last_emitted_at_ms = excluded.last_emitted_at_ms,
                pending_count = 0, updated_at_ms = excluded.updated_at_ms,
                episode_open = excluded.episode_open,
                last_notified_generation = excluded.last_notified_generation""",
            (alert_id, now_ms, now_ms, stage.name),
        )
        durable_stages[volume_id] = stage
    return durable_stages
