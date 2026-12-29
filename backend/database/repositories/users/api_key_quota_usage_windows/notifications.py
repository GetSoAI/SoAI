"""SoAI - Atomic approaching-quota notification receipts [backend/database/repositories/users/api_key_quota_usage_windows/notifications.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.notifications.admin_alert_identity import build_admin_alert_id
from core.notifications.notification_source_visibility import (
    APPROACHING_QUOTA_NOTIFICATION_SOURCE,
)
from core.notifications.quota_outcomes import build_approaching_quota_notification
from core.quotas.api_key_quota_windows import WINDOW_NAMES
from core.runtime.soai_identifiers import create_prefixed_hex_id
from core.types.json import JSONDict
from core.validation.strict_numbers import (
    require_non_negative_int_strict,
    require_positive_int_strict,
)
from database.core.query_execution import sync_fetch_one_as_dict
from database.core.sqlite_numbers import (
    coerce_optional_str_from_sqlite_row,
    coerce_required_int_from_sqlite_row,
)
from database.repositories.users.api_key_quota_config import sync_get_quota_config_row
from database.repositories.users.notification_recipients import (
    sync_list_notification_recipient_user_ids,
)
from database.repositories.users.notifications_sync_creation import sync_create_notification_record

__all__ = ("sync_notify_approaching_quota",)


def sync_notify_approaching_quota(
    connection: sqlite3.Connection,
    key_id: str,
    status: JSONDict,
    now_ms: int,
    max_per_user: int,
) -> None:
    for window_name in WINDOW_NAMES:
        window = status.get(window_name)
        if not isinstance(window, dict):
            continue
        limit = require_positive_int_strict(
            window.get("limit_units"), error_message="Quota limit is invalid."
        )
        used = require_non_negative_int_strict(
            window.get("used_units"), error_message="Quota usage is invalid."
        )
        reserved = require_non_negative_int_strict(
            window.get("reserved_units"), error_message="Quota reservation is invalid."
        )
        if 10 * (used + reserved) < 9 * limit:
            continue
        config = sync_get_quota_config_row(connection, key_id)
        key = sync_fetch_one_as_dict(
            connection.execute("SELECT label FROM openai_api_keys WHERE key_id = ?", (key_id,))
        )
        if config is None or key is None:
            continue
        configuration_generation = coerce_required_int_from_sqlite_row(config, "updated_at_ms")
        start_ms = require_non_negative_int_strict(
            window.get("window_start_ts_ms"), error_message="Quota window is invalid."
        )
        reset_ms = require_non_negative_int_strict(
            window.get("reset_at_ms"), error_message="Quota reset is invalid."
        )
        generation = f"{configuration_generation}:{start_ms}"
        key_label = coerce_optional_str_from_sqlite_row(key, "label") or ""
        recipients = sync_list_notification_recipient_user_ids(
            connection, APPROACHING_QUOTA_NOTIFICATION_SOURCE
        )
        for user_id in recipients:
            alert_id = build_admin_alert_id(
                "openai.quota_approaching", (key_id, window_name, str(user_id))
            )
            previous = sync_fetch_one_as_dict(
                connection.execute(
                    "SELECT last_notified_generation FROM webui_notification_alert_state WHERE alert_id = ?",
                    (alert_id,),
                )
            )
            if previous is not None and previous.get("last_notified_generation") == generation:
                continue
            notification = build_approaching_quota_notification(
                notification_id=create_prefixed_hex_id("notif_quota_approaching"),
                user_id=user_id,
                key_label=key_label,
                window_name=window_name,
                reset_at_ms=reset_ms,
                created_at_ms=now_ms,
            )
            sync_create_notification_record(connection, notification, max_per_user)
            connection.execute(
                """INSERT INTO webui_notification_alert_state (
                alert_id, last_emitted_at_ms, pending_count, updated_at_ms,
                last_notified_generation, key_id, user_id
            ) VALUES (?, ?, 0, ?, ?, ?, ?)
            ON CONFLICT(alert_id) DO UPDATE SET last_emitted_at_ms = excluded.last_emitted_at_ms,
                updated_at_ms = excluded.updated_at_ms,
                last_notified_generation = excluded.last_notified_generation""",
                (alert_id, now_ms, now_ms, generation, key_id, user_id),
            )
