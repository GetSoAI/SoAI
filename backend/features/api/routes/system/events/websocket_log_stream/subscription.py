"""SoAI - Qualified Core log subscription request ownership [backend/features/api/routes/system/events/websocket_log_stream/subscription.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from re import fullmatch

from core.errors.exceptions import ValidationError
from core.logging.severity import CANONICAL_LOG_LEVELS
from core.types.json import JSONDict
from features.api.routes.system.events.websocket_log_stream.events import (
    build_log_stream_identity,
)

__all__ = (
    "ScopedLogSubscription",
    "parse_scoped_log_subscription",
    "read_log_subscription_error_identity",
)


def _read_subscription_id(data: JSONDict) -> str | None:
    subscription_id = data.get("subscription_id")
    if isinstance(subscription_id, str) and fullmatch(r"[A-Za-z0-9_-]{1,128}", subscription_id):
        return subscription_id
    return None


def read_log_subscription_error_identity(data: JSONDict) -> JSONDict:
    source_name = data.get("source_name")
    return build_log_stream_identity(
        source_name if isinstance(source_name, str) else "", _read_subscription_id(data)
    )


@dataclass(frozen=True, slots=True)
class ScopedLogSubscription:
    subscription_id: str
    minimum_level: str | None

    @property
    def key(self) -> tuple[str, str | None]:
        return "core", self.minimum_level


def parse_scoped_log_subscription(
    data: JSONDict, source_name: str, *, subscribing: bool
) -> ScopedLogSubscription | None:
    if "subscription_id" not in data and "minimum_level" not in data:
        return None
    subscription_id = _read_subscription_id(data)
    minimum_level = data.get("minimum_level")
    if source_name.strip() != "core":
        raise ValidationError("Scoped log streams require the Core source.")
    if subscription_id is None:
        raise ValidationError(
            "subscription_id must be an opaque identifier of at most 128 characters."
        )
    if subscribing and "minimum_level" not in data:
        raise ValidationError("Scoped log streams require minimum_level.")
    if minimum_level is not None and (
        not isinstance(minimum_level, str) or minimum_level not in CANONICAL_LOG_LEVELS
    ):
        raise ValidationError("minimum_level must be a canonical severity or null.")
    return ScopedLogSubscription(subscription_id, minimum_level)
