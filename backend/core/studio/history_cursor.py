"""SoAI - Owned Studio history continuation [backend/core/studio/history_cursor.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from core.errors.exceptions import ValidationError
from core.media.image_request_errors import build_image_request_validation_error
from core.serialization.base64_values import (
    decode_base64_ascii_urlsafe,
    encode_base64_urlsafe_ascii,
)
from core.serialization.json import serialize_json_compact_stable_strict
from core.serialization.json_parsing import parse_json_dict
from core.serialization.sha256_hexdigest import require_canonical_sha256_hexdigest
from core.types.json import JSONDict
from core.users.user_id import require_strict_user_id
from core.validation.epoch import require_unix_epoch_ms
from core.validation.strings import require_canonical_trimmed_json_text

__all__ = ("StudioHistoryCursor",)


@dataclass(frozen=True, slots=True)
class StudioHistoryCursor:
    user_id: int
    high_created_at_ms: int
    high_task_id: str
    before_created_at_ms: int
    before_task_id: str
    query_digest: str | None = None

    def __post_init__(self) -> None:
        require_strict_user_id(self.user_id)
        for value in (self.high_created_at_ms, self.before_created_at_ms):
            require_unix_epoch_ms(value, error_message="Invalid Studio history cursor time.")
        for identity in (self.high_task_id, self.before_task_id):
            require_canonical_trimmed_json_text(
                identity, error_message="Invalid Studio history cursor identity."
            )
        if (self.before_created_at_ms, self.before_task_id) > (
            self.high_created_at_ms,
            self.high_task_id,
        ):
            raise ValidationError("Studio history cursor exceeds its initial boundary.")

    def encode(self) -> str:
        payload: JSONDict = {
            "user_id": self.user_id,
            "filter": "studio",
            "high_created_at_ms": self.high_created_at_ms,
            "high_task_id": self.high_task_id,
            "before_created_at_ms": self.before_created_at_ms,
            "before_task_id": self.before_task_id,
        }
        if self.query_digest is not None:
            payload["query_digest"] = self.query_digest
        return encode_base64_urlsafe_ascii(serialize_json_compact_stable_strict(payload).encode())

    @classmethod
    def decode(
        cls, value: str | None, user_id: int, query_digest: str | None, *, exact_task_id: bool
    ) -> StudioHistoryCursor | None:
        if value is None:
            return None
        try:
            if exact_task_id:
                raise ValidationError("An exact Studio task lookup cannot continue a history page.")
            cursor = cls._decode(value, user_id)
            if cursor.query_digest != query_digest:
                raise ValidationError("Studio history cursor has a different query.")
            return cursor
        except ValidationError as exception:
            raise build_image_request_validation_error(
                "The history cursor is invalid for this account. Reload history from the first page.",
                param="cursor",
                reason="history_cursor_invalid",
            ) from exception

    @classmethod
    def _decode(cls, value: str, user_id: int) -> StudioHistoryCursor:
        if not value or len(value) > 4096:
            raise ValidationError("Invalid Studio history cursor length.")
        record = parse_json_dict(
            decode_base64_ascii_urlsafe(value, error_message="Invalid Studio history cursor."),
            reject_duplicate_keys=True,
        )
        query_digest = (
            require_canonical_sha256_hexdigest(
                require_canonical_trimmed_json_text(
                    record.pop("query_digest"), error_message="Invalid Studio history query."
                ),
                label="Studio history query",
            )
            if "query_digest" in record
            else None
        )
        if (
            set(record)
            != {
                "user_id",
                "filter",
                "high_created_at_ms",
                "high_task_id",
                "before_created_at_ms",
                "before_task_id",
            }
            or record["filter"] != "studio"
            or record["user_id"] != user_id
        ):
            raise ValidationError("Studio history cursor does not match this account and filter.")
        require_strict_user_id(record["user_id"])
        high_time = require_unix_epoch_ms(
            record["high_created_at_ms"], error_message="Invalid Studio history cursor time."
        )
        before_time = require_unix_epoch_ms(
            record["before_created_at_ms"], error_message="Invalid Studio history cursor time."
        )
        high_id = require_canonical_trimmed_json_text(
            record["high_task_id"], error_message="Invalid Studio history cursor identity."
        )
        before_id = require_canonical_trimmed_json_text(
            record["before_task_id"], error_message="Invalid Studio history cursor identity."
        )
        return cls(user_id, high_time, high_id, before_time, before_id, query_digest)
