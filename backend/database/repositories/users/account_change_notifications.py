"""SoAI - Account security change notifications [backend/database/repositories/users/account_change_notifications.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass

from core.config.protocols import ConfigProtocol
from core.notifications.notification_contracts import NotificationTemplateId, NotificationType
from core.notifications.notification_record_models import NotificationRecord
from core.notifications.notification_source_visibility import ACCOUNT_CHANGE_NOTIFICATION_SOURCE
from core.notifications.notification_text_models import notification_text_from_template
from database.repositories.users.notifications_sync_creation import (
    sync_create_notification_record,
)
from database.repositories.users.notifications_value_validation import (
    read_max_notifications_per_user,
)

__all__ = ("AccountChangeNotifier",)


@dataclass(frozen=True, slots=True)
class AccountChangeNotifier:
    config: ConfigProtocol

    def sync_notify(
        self,
        connection: sqlite3.Connection,
        *,
        user_id: int,
        title: NotificationTemplateId,
        message: NotificationTemplateId,
        changed_at_ms: int,
    ) -> None:
        sync_create_notification_record(
            connection,
            NotificationRecord(
                id=f"notif_account_change_{uuid.uuid4().hex}",
                user_id=user_id,
                created_at_ms=changed_at_ms,
                type=NotificationType.WARNING,
                title=notification_text_from_template(title),
                message=notification_text_from_template(message),
                source=ACCOUNT_CHANGE_NOTIFICATION_SOURCE,
            ),
            read_max_notifications_per_user(self.config),
        )
