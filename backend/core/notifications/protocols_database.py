"""SoAI - WebUI database notification protocol definitions [backend/core/notifications/protocols_database.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import Protocol

from core.hardware.gpu_temperature_episodes import (
    GPUTemperaturePersistenceOutcome,
    GPUTemperatureTransition,
)
from core.hardware.storage_space_episodes import StorageSpaceStage, StorageSpaceTransition
from core.notifications.model_pool_observations import ModelPoolObservation
from core.notifications.notification_contracts import NotificationTemplateId, NotificationType
from core.notifications.notification_record_models import (
    NotificationLink,
    NotificationRecord,
    NotificationsListResponse,
)
from core.notifications.notification_text_models import (
    NotificationTextPlain,
    NotificationTextTemplate,
)
from core.notifications.source_alerts import SourceAlert
from core.people_chat.identity import PeopleSession

__all__ = ("DatabaseNotificationsProtocol",)


class DatabaseNotificationsProtocol(Protocol):
    async def create_notification(
        self,
        user_id: int,
        notification_type: NotificationType,
        title: NotificationTextPlain | NotificationTextTemplate,
        message: NotificationTextPlain | NotificationTextTemplate,
        *,
        source: str | None = None,
        link: NotificationLink | None = None,
        notification_id: str | None = None,
    ) -> NotificationRecord: ...

    async def register_model_pool_observer(self, generation: str) -> None: ...

    async def apply_model_pool_observation(self, observation: ModelPoolObservation) -> bool: ...

    async def apply_storage_space_transitions(
        self, transitions: tuple[StorageSpaceTransition, ...]
    ) -> dict[str, StorageSpaceStage]: ...

    async def register_gpu_temperature_observer(self, generation: str) -> None: ...

    async def apply_gpu_temperature_transition(
        self, generation: str, transition: GPUTemperatureTransition
    ) -> GPUTemperaturePersistenceOutcome: ...

    async def create_login_throttle_admin_alert_if_due(self) -> int: ...

    async def create_template_admin_alert_if_due(
        self,
        *,
        alert_id: str,
        notification_type: NotificationType,
        title_template: NotificationTemplateId,
        title_params: dict[str, str],
        message_template: NotificationTemplateId,
        message_params: dict[str, str],
        aggregate_param_name: str | None,
        source: str | None,
        cooldown_seconds: int,
        once_per_identity: bool = False,
    ) -> int: ...

    async def create_source_alert_if_due(self, alert: SourceAlert) -> None: ...

    async def open_notification(
        self,
        user_id: int,
        *,
        notification_id: str,
        excluded_sources: frozenset[str] = frozenset(),
        people_session: PeopleSession | None = None,
    ) -> NotificationRecord | None: ...

    async def list_notifications(
        self,
        user_id: int,
        *,
        limit: int,
        before_created_at_ms: int | None,
        before_id: str | None,
        unread_only: bool,
        excluded_sources: frozenset[str] = frozenset(),
        people_session: PeopleSession | None = None,
    ) -> NotificationsListResponse: ...

    async def mark_notifications_read(
        self,
        user_id: int,
        *,
        notification_ids: list[str],
        people_session: PeopleSession | None = None,
    ) -> int: ...

    async def delete_notification(
        self, user_id: int, *, notification_id: str, people_session: PeopleSession | None = None
    ) -> bool: ...

    async def clear_notifications(
        self, user_id: int, *, people_session: PeopleSession | None = None
    ) -> int: ...
