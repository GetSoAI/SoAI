"""SoAI - Durable GPU temperature episode receipts [backend/database/repositories/users/notification_gpu_temperature.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.hardware.gpu_temperature_episodes import (
    GPUTemperaturePersistenceOutcome,
    GPUTemperatureTransition,
)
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
    GPU_TEMPERATURE_NOTIFICATION_SOURCE,
)
from core.notifications.notification_text_models import notification_text_from_template
from database.core.query_execution import sync_fetch_one_as_dict
from database.core.sqlite_numbers import (
    coerce_optional_int_from_sqlite_row,
    coerce_required_int_from_sqlite_row,
)
from database.repositories.users.notification_admin_alerts import sync_resolve_alert_count
from database.repositories.users.notification_recipients import (
    sync_list_notification_recipient_user_ids,
)
from database.repositories.users.notifications_sync_creation import sync_create_notification_record

__all__ = ("GPU_TEMPERATURE_OBSERVER_ID", "sync_apply_gpu_temperature_transition")

GPU_TEMPERATURE_OBSERVER_ID = "hardware.gpu_temperature.owner"


def sync_apply_gpu_temperature_transition(
    connection: sqlite3.Connection,
    generation: str,
    transition: GPUTemperatureTransition,
    now_ms: int,
    max_per_user: int,
) -> GPUTemperaturePersistenceOutcome:
    owner = sync_fetch_one_as_dict(
        connection.execute(
            "SELECT observation_generation FROM webui_notification_alert_state WHERE alert_id = ?",
            (GPU_TEMPERATURE_OBSERVER_ID,),
        )
    )
    if owner is None or owner.get("observation_generation") != generation:
        return GPUTemperaturePersistenceOutcome.RETIRED
    alert_id = build_admin_alert_id(GPU_TEMPERATURE_NOTIFICATION_SOURCE, (transition.device_id,))
    previous = sync_fetch_one_as_dict(
        connection.execute(
            "SELECT * FROM webui_notification_alert_state WHERE alert_id = ?", (alert_id,)
        )
    )
    if (
        previous is not None
        and previous.get("observation_generation") == generation
        and coerce_required_int_from_sqlite_row(previous, "observation_sequence")
        >= transition.sequence
    ):
        return (
            GPUTemperaturePersistenceOutcome.OBSERVED
            if transition.temperature is not None
            and previous.get("episode_open") == 1
            and previous.get("episode_attempted") == 0
            else GPUTemperaturePersistenceOutcome.SETTLED
        )
    emitted_at_ms = (
        coerce_optional_int_from_sqlite_row(previous, "last_emitted_at_ms")
        if previous is not None
        else None
    )
    was_open = previous is not None and previous.get("episode_open") == 1
    attempted = was_open and previous is not None and previous.get("episode_attempted") == 1
    is_hot = transition.temperature is not None
    delivered_generation = (
        previous.get("last_notified_generation") if was_open and previous is not None else None
    )
    if is_hot and not attempted:
        recipients = sync_list_notification_recipient_user_ids(
            connection, GPU_TEMPERATURE_NOTIFICATION_SOURCE
        )
        if recipients:
            attempted = True
            cooldown_id = build_admin_alert_id(
                "hardware.gpu_temperature.cooldown", (transition.device_id,)
            )
            if sync_resolve_alert_count(
                connection, cooldown_id, now_ms, 900_000, once_per_identity=False
            ):
                delivered_generation = f"{generation}:{transition.sequence}"
                emitted_at_ms = now_ms
                for user_id in recipients:
                    notification = NotificationRecord(
                        id=build_admin_alert_id(
                            "notif_gpu_temperature",
                            (transition.device_id, delivered_generation, str(user_id)),
                        ),
                        user_id=user_id,
                        created_at_ms=now_ms,
                        type=NotificationType.WARNING,
                        title=notification_text_from_template(
                            NotificationTemplateId.GPU_TEMPERATURE_TITLE,
                            {
                                "deviceLabel": normalize_admin_alert_label(
                                    transition.label, transition.device_id
                                ),
                            },
                        ),
                        message=notification_text_from_template(
                            NotificationTemplateId.GPU_TEMPERATURE_MESSAGE,
                            {
                                "temperatureCelsius": str(transition.temperature),
                            },
                        ),
                        source=GPU_TEMPERATURE_NOTIFICATION_SOURCE,
                        link=NotificationLink(link_type=NotificationLinkType.URL, value="hardware"),
                    )
                    sync_create_notification_record(connection, notification, max_per_user)
    connection.execute(
        """INSERT INTO webui_notification_alert_state (
            alert_id, last_emitted_at_ms, pending_count, updated_at_ms,
            observation_generation, observation_sequence, episode_open, episode_attempted,
            last_notified_generation
        ) VALUES (?, ?, 0, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(alert_id) DO UPDATE SET last_emitted_at_ms = excluded.last_emitted_at_ms,
            updated_at_ms = excluded.updated_at_ms,
            observation_generation = excluded.observation_generation,
            observation_sequence = excluded.observation_sequence,
            episode_open = excluded.episode_open, episode_attempted = excluded.episode_attempted,
            last_notified_generation = excluded.last_notified_generation""",
        (
            alert_id,
            emitted_at_ms,
            now_ms,
            generation,
            transition.sequence,
            int(is_hot),
            int(attempted) if is_hot else 0,
            delivered_generation if is_hot else None,
        ),
    )
    return (
        GPUTemperaturePersistenceOutcome.OBSERVED
        if is_hot and not attempted
        else GPUTemperaturePersistenceOutcome.SETTLED
    )
