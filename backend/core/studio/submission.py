"""SoAI - Durable Studio submission identity [backend/core/studio/submission.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from core.errors.exceptions import ValidationError
from core.media.image_request_codec import encode_image_request
from core.media.image_request_errors import build_image_request_validation_error
from core.mutations.identifiers import require_mutation_request_id
from core.mutations.identity_window import (
    MutationIdentityExpiredError,
    validate_mutation_identity_window,
)
from core.runtime.soai_identifiers import (
    build_soai_id,
    create_prefixed_hex_id,
    safe_or_hashed_segment,
)
from core.serialization.json import serialize_json_compact_stable
from core.serialization.sha256_hexdigest import is_canonical_sha256_hexdigest
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.users.user_id import require_strict_user_id
from core.validation.strict_numbers import require_non_negative_int_strict
from core.validation.strings import require_canonical_trimmed_json_text

if TYPE_CHECKING:
    from core.media.image_contracts import ImageRequest
    from core.studio.delivery_encoding import StudioDeliveryEncoding
    from core.studio.original_edit_delivery import OriginalEditDelivery

    type StudioSubmissionNamespace = Literal["studio", "studio_tool", "studio_follow_up"]

__all__ = (
    "StudioFollowUpSource",
    "StudioSubmissionRecord",
    "build_studio_follow_up_request_id",
    "build_studio_task_id",
    "studio_request_fingerprint",
    "is_studio_task_id_for_user",
    "build_studio_tool_request_id",
    "read_studio_submission_identity",
)

_TASK_ID_NAMESPACES: tuple[tuple[StudioSubmissionNamespace, str, str | None], ...] = (
    ("studio", "submission", None),
    ("studio_tool", "tool", "Studio tool identity is invalid."),
    ("studio_follow_up", "followup", "Studio follow-up identity is invalid."),
)


def _task_id_namespace(namespace: StudioSubmissionNamespace) -> tuple[str, str | None]:
    for candidate, segment, error_message in _TASK_ID_NAMESPACES:
        if namespace == candidate:
            return segment, error_message
    raise ValidationError("Studio submission namespace is invalid.")


@dataclass(frozen=True, slots=True)
class StudioFollowUpSource:
    user_id: int
    cancelled: bool
    request: JSONDict | None
    admission_duration_ms: int | None


def build_studio_follow_up_request_id(parent_task_id: str, output_index: int) -> str:
    return build_soai_id(
        (
            "upscale",
            require_canonical_trimmed_json_text(
                parent_task_id, error_message="Studio follow-up parent identity is invalid."
            ),
            str(
                require_non_negative_int_strict(
                    output_index, error_message="Studio follow-up output index is invalid."
                )
            ),
        )
    )


def build_studio_tool_request_id(
    *, storage_call_id: str | None = None, parent_task_id: str | None = None
) -> str:
    if storage_call_id is not None:
        return build_soai_id(
            (
                "agent",
                require_canonical_trimmed_json_text(
                    storage_call_id, error_message="Image tool storage identity is invalid."
                ),
            )
        )
    if parent_task_id is not None:
        return build_soai_id(
            (
                "mcp",
                require_canonical_trimmed_json_text(
                    parent_task_id, error_message="Image tool parent identity is invalid."
                ),
            )
        )
    return create_prefixed_hex_id("image-tool")


def build_studio_task_id(
    user_id: int, request_id: str, namespace: StudioSubmissionNamespace = "studio"
) -> str:
    segment, error_message = _task_id_namespace(namespace)
    if error_message is not None:
        identity = safe_or_hashed_segment(
            require_canonical_trimmed_json_text(request_id, error_message=error_message)
        )
    else:
        identity = require_mutation_request_id(request_id)
    return build_soai_id(("studio", segment, str(require_strict_user_id(user_id)), identity))


def is_studio_task_id_for_user(value: str, user_id: int) -> bool:
    parts = value.split("::")
    if len(parts) != 5:
        return False
    prefix, domain, segment, owner, request_id = parts
    if prefix != "soai" or domain != "studio" or owner != str(user_id):
        return False
    for namespace, task_segment, _ in _TASK_ID_NAMESPACES:
        if segment == task_segment:
            try:
                return value == build_studio_task_id(user_id, request_id, namespace)
            except ValidationError:
                return False
    return False


def _read_submission_identity(envelope: JSONDict, field: str, requirement: str) -> str:
    message = f"Studio submissions require {requirement}."
    if field not in envelope:
        raise build_image_request_validation_error(
            message, param=field, reason="image_request_field_missing"
        )
    value = envelope.pop(field)
    try:
        identity = require_canonical_trimmed_json_text(value, error_message=message)
        return require_mutation_request_id(identity) if field == "request_id" else identity
    except ValidationError as exception:
        raise build_image_request_validation_error(
            message, param=field, reason="image_request_field_invalid"
        ) from exception


def read_studio_submission_identity(envelope: JSONDict) -> tuple[str, str]:
    return (
        _read_submission_identity(envelope, "request_id", "a lowercase UUIDv7 request_id"),
        _read_submission_identity(
            envelope, "runtime_id", "the runtime_id from the current image context"
        ),
    )


def studio_request_fingerprint(
    request: ImageRequest,
    provenance_references: JSONDict | None = None,
    *,
    total_count: int | None = None,
    delivery_encoding: StudioDeliveryEncoding | None = None,
    original_delivery: OriginalEditDelivery | None = None,
) -> str:
    payload = encode_image_request(request)
    if original_delivery is not None:
        payload["original_delivery"] = original_delivery.to_dict()
    if delivery_encoding is not None:
        payload.update(delivery_encoding.request_fields())
    if provenance_references:
        payload["provenance_references"] = provenance_references
    if total_count is not None:
        payload["total_count"] = total_count
    return hashlib.sha256(serialize_json_compact_stable(payload).encode("utf-8")).hexdigest()


def _decode_namespace(value: JSONValue) -> StudioSubmissionNamespace:
    if value == "studio":
        return "studio"
    if value == "studio_tool":
        return "studio_tool"
    if value == "studio_follow_up":
        return "studio_follow_up"
    raise ValidationError("Studio submission fields are invalid.")


@dataclass(frozen=True, slots=True)
class StudioSubmissionRecord:
    request_id: str
    fingerprint: str
    runtime_id: str
    namespace: StudioSubmissionNamespace = "studio"

    def __post_init__(self) -> None:
        _, error_message = _task_id_namespace(self.namespace)
        if error_message is None:
            require_mutation_request_id(self.request_id)
        else:
            require_canonical_trimmed_json_text(self.request_id, error_message=error_message)
        if not is_canonical_sha256_hexdigest(self.fingerprint):
            raise ValidationError("Studio submission fingerprint is invalid.")
        require_canonical_trimmed_json_text(
            self.runtime_id, error_message="Studio runtime identity is invalid."
        )

    def task_id(self, user_id: int) -> str:
        return build_studio_task_id(user_id, self.request_id, self.namespace)

    def validate_new_identity(self, now_ms: int) -> None:
        if self.namespace != "studio":
            return
        try:
            validate_mutation_identity_window(self.request_id, now_ms)
        except MutationIdentityExpiredError as exception:
            raise build_image_request_validation_error(
                "This request_id has expired. Generate a new UUIDv7 request_id and submit again.",
                param="request_id",
                reason="request_id_expired",
            ) from exception

    def require_current_runtime(self, runtime_id: str) -> None:
        if self.runtime_id != runtime_id:
            stale_context = build_image_request_validation_error(
                "The server has restarted since this request was prepared. Refresh the image context and submit again.",
                param="runtime_id",
                reason="stale_runtime_context",
            )
            stale_context.http_status = 412
            raise stale_context

    def to_dict(self) -> JSONDict:
        return {
            "namespace": self.namespace,
            "request_id": self.request_id,
            "fingerprint": self.fingerprint,
            "runtime_id": self.runtime_id,
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> StudioSubmissionRecord:
        if not is_json_dict(value) or set(value) != {
            "namespace",
            "request_id",
            "fingerprint",
            "runtime_id",
        }:
            raise ValidationError("Studio submission fields are invalid.")
        return cls(
            namespace=_decode_namespace(value["namespace"]),
            request_id=require_canonical_trimmed_json_text(
                value["request_id"], error_message="Studio submission identity is invalid."
            ),
            fingerprint=require_canonical_trimmed_json_text(
                value["fingerprint"], error_message="Studio submission fingerprint is invalid."
            ),
            runtime_id=require_canonical_trimmed_json_text(
                value["runtime_id"], error_message="Studio runtime identity is invalid."
            ),
        )
