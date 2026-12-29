"""SoAI - Immutable local image tool admission intent [backend/core/studio/tool_intent.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.errors.payload import ErrorPublicPayload
from core.media.image_contracts import ImageUpscaleIntent
from core.media.image_outcome_fields import (
    decode_image_failure,
    encode_image_failure,
    require_canonical_image_failure,
)
from core.media.image_request_codec import decode_image_request, encode_image_request
from core.serialization.json import serialize_json_compact_stable_strict
from core.serialization.sha256_hexdigest import is_canonical_sha256_hexdigest
from core.studio.operation_deadline import ImageOperationDeadline
from core.studio.original_edit_delivery import OriginalEditDelivery
from core.studio.recipe_provenance import validate_studio_provenance_references
from core.studio.tool_operations import image_tool_operation
from core.types.dict import FrozenJsonDict, freeze_json_dict
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.javascript_integer import JAVASCRIPT_SAFE_INTEGER_MAX
from core.validation.strict_numbers import require_int_in_range_strict
from core.validation.strings import require_canonical_trimmed_json_text

if TYPE_CHECKING:
    from core.media.image_contracts import ImageRequest

__all__ = (
    "STUDIO_TOOL_INTENT_KEY",
    "StudioConversationLineage",
    "StudioToolIntent",
    "StudioToolIntentFailure",
    "decode_studio_tool_intent",
    "tool_arguments_fingerprint",
    "require_matching_tool_arguments",
    "project_public_tool_calls",
    "project_public_tool_intent_metadata",
)

STUDIO_TOOL_INTENT_KEY = "studio_image_intent"


def tool_arguments_fingerprint(arguments: JSONDict, *, tool_name: str = "generate_image") -> str:
    return hashlib.sha256(
        serialize_json_compact_stable_strict(
            {"tool_name": tool_name, "arguments": arguments}
        ).encode("utf-8")
    ).hexdigest()


@dataclass(frozen=True, slots=True)
class StudioConversationLineage:
    user_id: int
    conv_id: str
    assistant_turn_at_ms: int
    model_variant_index: int

    def __post_init__(self) -> None:
        require_canonical_trimmed_json_text(
            self.conv_id, error_message="Image tool conversation identity is invalid."
        )
        for value, minimum in (
            (self.user_id, 1),
            (self.assistant_turn_at_ms, 0),
            (self.model_variant_index, 0),
        ):
            require_int_in_range_strict(
                value,
                minimum=minimum,
                maximum=JAVASCRIPT_SAFE_INTEGER_MAX,
                error_message="Image tool conversation lineage is invalid.",
            )


@dataclass(frozen=True, slots=True)
class StudioToolIntent:
    runtime_id: str
    request: ImageRequest
    arguments_fingerprint: str
    deadline: ImageOperationDeadline
    tool_name: str
    execution_duration_ms: int
    provenance_references: FrozenJsonDict = field(default_factory=lambda: freeze_json_dict({}))
    original_delivery: OriginalEditDelivery | None = None

    def __post_init__(self) -> None:
        if self.original_delivery is not None:
            self.original_delivery.require_pending(self.request)
        require_canonical_trimmed_json_text(
            self.runtime_id, error_message="Image tool runtime identity is invalid."
        )
        if not is_canonical_sha256_hexdigest(self.arguments_fingerprint):
            raise ValidationError("Image tool argument fingerprint is invalid.")
        if image_tool_operation(self.tool_name) != self.request.operation:
            raise ValidationError("Image tool differs from its recorded operation.")
        require_int_in_range_strict(
            self.execution_duration_ms,
            minimum=1,
            maximum=JAVASCRIPT_SAFE_INTEGER_MAX,
            error_message="Image execution duration is invalid.",
        )
        validate_studio_provenance_references(dict(self.provenance_references))
        if (
            not isinstance(self.request, ImageUpscaleIntent)
            and self.request.parameters.get("image_count") != 1
        ):
            raise ValidationError("Image tools require exactly one output.")

    def to_dict(self) -> JSONDict:
        return {
            "runtime_id": self.runtime_id,
            "request": encode_image_request(self.request),
            "arguments_fingerprint": self.arguments_fingerprint,
            "deadline": self.deadline.to_dict(),
            "tool_name": self.tool_name,
            "execution_duration_ms": self.execution_duration_ms,
            "provenance_references": dict(self.provenance_references),
            **(
                {"original_delivery": self.original_delivery.to_dict()}
                if self.original_delivery is not None
                else {}
            ),
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> StudioToolIntent:
        if not is_json_dict(value) or set(value) - {"original_delivery"} != {
            "runtime_id",
            "request",
            "arguments_fingerprint",
            "deadline",
            "tool_name",
            "execution_duration_ms",
            "provenance_references",
        }:
            raise ValidationError(
                "Image tool intent is missing or invalid. Make a new deliberate call."
            )
        request = decode_image_request(value["request"])
        return cls(
            require_canonical_trimmed_json_text(
                value["runtime_id"], error_message="Image tool runtime is invalid."
            ),
            request,
            require_canonical_trimmed_json_text(
                value["arguments_fingerprint"], error_message="Image tool fingerprint is invalid."
            ),
            ImageOperationDeadline.from_dict(value["deadline"]),
            require_canonical_trimmed_json_text(
                value["tool_name"], error_message="Image tool identity is invalid."
            ),
            require_int_in_range_strict(
                value["execution_duration_ms"],
                minimum=1,
                maximum=JAVASCRIPT_SAFE_INTEGER_MAX,
                error_message="Image execution duration is invalid.",
            ),
            freeze_json_dict(validate_studio_provenance_references(value["provenance_references"])),
            (
                OriginalEditDelivery.from_dict(value["original_delivery"])
                if "original_delivery" in value
                else None
            ),
        )


def project_public_tool_calls(calls: list[JSONDict]) -> list[JSONDict]:
    return [
        {name: value for name, value in call.items() if name != STUDIO_TOOL_INTENT_KEY}
        for call in calls
    ]


def project_public_tool_intent_metadata(metadata: Mapping[str, JSONValue]) -> JSONDict:
    return {name: value for name, value in metadata.items() if name != STUDIO_TOOL_INTENT_KEY}


@dataclass(frozen=True, slots=True)
class StudioToolIntentFailure:
    arguments_fingerprint: str
    failure: ErrorPublicPayload
    rpc_code: int

    def __post_init__(self) -> None:
        if not is_canonical_sha256_hexdigest(self.arguments_fingerprint):
            raise ValidationError("Image tool argument fingerprint is invalid.")
        require_canonical_image_failure(self.failure)
        require_int_in_range_strict(
            self.rpc_code,
            minimum=-32603,
            maximum=-32602,
            error_message="Image tool rejection code is invalid.",
        )

    def to_dict(self) -> JSONDict:
        return {
            "arguments_fingerprint": self.arguments_fingerprint,
            "rpc_code": self.rpc_code,
            "failure": encode_image_failure(self.failure),
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> StudioToolIntentFailure:
        if not is_json_dict(value) or set(value) != {
            "arguments_fingerprint",
            "failure",
            "rpc_code",
        }:
            raise ValidationError("Image tool rejection is invalid.")
        return cls(
            require_canonical_trimmed_json_text(
                value["arguments_fingerprint"], error_message="Image tool fingerprint is invalid."
            ),
            decode_image_failure(value["failure"]),
            require_int_in_range_strict(
                value["rpc_code"],
                minimum=-32603,
                maximum=-32602,
                error_message="Image tool rejection code is invalid.",
            ),
        )


def decode_studio_tool_intent(value: JSONValue) -> StudioToolIntent | StudioToolIntentFailure:
    if is_json_dict(value) and "failure" in value:
        return StudioToolIntentFailure.from_dict(value)
    return StudioToolIntent.from_dict(value)


def require_matching_tool_arguments(
    intent: StudioToolIntent | StudioToolIntentFailure,
    arguments: JSONDict,
    *,
    tool_name: str = "generate_image",
) -> None:
    if intent.arguments_fingerprint != tool_arguments_fingerprint(arguments, tool_name=tool_name):
        raise ValidationError(
            "The recorded image tool arguments changed. Make a new deliberate call."
        )
