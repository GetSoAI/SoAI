"""SoAI - Atomic model pool impairment and recovery receipts [backend/database/repositories/users/notification_model_pool.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.notifications.admin_alert_identity import (
    build_admin_alert_id,
    normalize_admin_alert_label,
)
from core.notifications.model_pool_observations import ModelPoolObservation
from core.notifications.notification_contracts import (
    NotificationLinkType,
    NotificationTemplateId,
    NotificationType,
)
from core.notifications.notification_record_models import NotificationLink, NotificationRecord
from core.notifications.notification_source_visibility import MODEL_POOL_NOTIFICATION_SOURCE
from core.notifications.notification_text_models import notification_text_from_template
from database.core.query_execution import sync_fetch_one_as_dict
from database.core.sqlite_numbers import (
    coerce_optional_int_from_sqlite_row,
    coerce_optional_str_from_sqlite_row,
    coerce_required_int_from_sqlite_row,
)
from database.repositories.users.notification_admin_alerts import sync_resolve_alert_count
from database.repositories.users.notification_recipients import (
    sync_list_notification_recipient_user_ids,
)
from database.repositories.users.notifications_sync_creation import sync_create_notification_record

__all__ = ("MODEL_POOL_OBSERVER_ID", "sync_apply_model_pool_observation")

MODEL_POOL_OBSERVER_ID = "models.pool_health.owner"


def _create_notice(
    connection: sqlite3.Connection,
    observation: ModelPoolObservation,
    episode: str,
    user_id: int,
    now_ms: int,
    max_per_user: int,
    *,
    recovered: bool,
) -> bool:
    notice = NotificationRecord(
        id=build_admin_alert_id(
            "notif_pool_recovered" if recovered else "notif_pool_impaired",
            (observation.pool_id, episode, str(user_id)),
        ),
        user_id=user_id,
        created_at_ms=now_ms,
        type=NotificationType.SUCCESS if recovered else NotificationType.WARNING,
        title=notification_text_from_template(
            NotificationTemplateId.MODEL_POOL_TITLE,
            {"poolLabel": normalize_admin_alert_label(observation.pool_id, "Model pool")},
        ),
        message=notification_text_from_template(
            NotificationTemplateId.MODEL_POOL_RECOVERED_MESSAGE
            if recovered
            else NotificationTemplateId.MODEL_POOL_IMPAIRED_MESSAGE
        ),
        source=MODEL_POOL_NOTIFICATION_SOURCE,
        link=NotificationLink(link_type=NotificationLinkType.URL, value="models"),
    )
    return sync_create_notification_record(connection, notice, max_per_user)[1]


def sync_apply_model_pool_observation(
    connection: sqlite3.Connection,
    observation: ModelPoolObservation,
    now_ms: int,
    max_per_user: int,
) -> bool:
    owner = sync_fetch_one_as_dict(
        connection.execute(
            "SELECT observation_generation FROM webui_notification_alert_state WHERE alert_id = ?",
            (MODEL_POOL_OBSERVER_ID,),
        )
    )
    if owner is None or owner.get("observation_generation") != observation.source_generation:
        return False
    alert_id = build_admin_alert_id(MODEL_POOL_NOTIFICATION_SOURCE, (observation.pool_id,))
    previous = sync_fetch_one_as_dict(
        connection.execute(
            "SELECT * FROM webui_notification_alert_state WHERE alert_id = ?", (alert_id,)
        )
    )
    emitted_at_ms = (
        coerce_optional_int_from_sqlite_row(previous, "last_emitted_at_ms")
        if previous is not None
        else None
    )
    same_source = (
        previous is not None
        and previous.get("observation_generation") == observation.source_generation
    )
    if (
        same_source
        and previous is not None
        and coerce_required_int_from_sqlite_row(previous, "observation_sequence")
        >= observation.sequence
    ):
        return True
    same_configuration = (
        previous is not None
        and previous.get("episode_configuration") == observation.configuration_identity
    )
    episode_open = same_configuration and previous is not None and previous.get("episode_open") == 1
    attempted = episode_open and previous is not None and previous.get("episode_attempted") == 1
    episode = (
        coerce_optional_str_from_sqlite_row(previous, "last_notified_generation")
        if episode_open and previous is not None
        else None
    )
    failure_sequence = (
        coerce_required_int_from_sqlite_row(previous, "episode_sequence")
        if same_source and episode_open and previous is not None
        else 0
    )
    if not same_configuration or observation.outcome == "retired":
        connection.execute(
            "DELETE FROM webui_notification_alert_state WHERE parent_alert_id = ?", (alert_id,)
        )
    if observation.outcome == "exhausted":
        episode_open = True
        failure_sequence = observation.sequence
    elif observation.outcome == "retired":
        episode_open = False
        attempted = False
        episode = None
    recovery = (
        observation.outcome == "executed"
        and episode_open
        and observation.execution_started_sequence is not None
        and observation.execution_started_sequence > failure_sequence
    )
    recipients = sync_list_notification_recipient_user_ids(
        connection, MODEL_POOL_NOTIFICATION_SOURCE
    )
    if observation.outcome == "exhausted" and not attempted and recipients:
        attempted = True
        cooldown_id = build_admin_alert_id("models.pool_health.cooldown", (observation.pool_id,))
        if sync_resolve_alert_count(
            connection, cooldown_id, now_ms, 900_000, once_per_identity=False
        ):
            episode = f"{observation.source_generation}:{observation.sequence}"
    connection.execute(
        """INSERT INTO webui_notification_alert_state (
            alert_id, last_emitted_at_ms, pending_count, updated_at_ms,
            observation_generation, observation_sequence, episode_open, episode_attempted,
            episode_configuration, episode_sequence, last_notified_generation
        ) VALUES (?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(alert_id) DO UPDATE SET updated_at_ms = excluded.updated_at_ms,
            observation_generation = excluded.observation_generation, observation_sequence = excluded.observation_sequence,
            episode_open = excluded.episode_open, episode_attempted = excluded.episode_attempted,
            episode_configuration = excluded.episode_configuration, episode_sequence = excluded.episode_sequence,
            last_notified_generation = excluded.last_notified_generation""",
        (
            alert_id,
            emitted_at_ms,
            now_ms,
            observation.source_generation,
            observation.sequence,
            int(episode_open and not recovery),
            int(attempted and not recovery),
            observation.configuration_identity,
            failure_sequence,
            episode if not recovery else None,
        ),
    )
    if episode is None:
        return True
    new_impairment = observation.outcome == "exhausted" and (
        previous is None or previous.get("last_notified_generation") != episode
    )
    emitted = False
    for user_id in recipients:
        receipt_id = build_admin_alert_id(
            "models.pool_health.recipient", (observation.pool_id, str(user_id))
        )
        receipt = sync_fetch_one_as_dict(
            connection.execute(
                "SELECT last_notified_generation FROM webui_notification_alert_state WHERE alert_id = ?",
                (receipt_id,),
            )
        )
        previously_notified = (
            receipt is not None and receipt.get("last_notified_generation") == episode
        )
        if not ((recovery and previously_notified) or (new_impairment and not previously_notified)):
            continue
        inserted = _create_notice(
            connection, observation, episode, user_id, now_ms, max_per_user, recovered=recovery
        )
        emitted = emitted or inserted
        if not recovery:
            connection.execute(
                """INSERT INTO webui_notification_alert_state (
                    alert_id, last_emitted_at_ms, pending_count, updated_at_ms,
                    last_notified_generation, user_id, parent_alert_id
                ) VALUES (?, ?, 0, ?, ?, ?, ?)
                ON CONFLICT(alert_id) DO UPDATE SET updated_at_ms = excluded.updated_at_ms,
                    last_notified_generation = excluded.last_notified_generation""",
                (receipt_id, now_ms, now_ms, episode, user_id, alert_id),
            )
    if emitted:
        connection.execute(
            "UPDATE webui_notification_alert_state SET last_emitted_at_ms = ? WHERE alert_id = ?",
            (now_ms, alert_id),
        )
    return True
