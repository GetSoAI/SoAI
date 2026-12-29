"""SoAI - Canonical OpenAI inference payload normalization [backend/core/openai/inference_normalization.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.concurrency.bounded_blocking import (
    BoundedBlockingPool,
    BoundedBlockingTimeoutBase,
    run_bounded_blocking_call,
)
from core.errors.exceptions import SoAITimeoutError, ValidationError
from core.openai.capability_requirements import augment_openai_capability_requirements
from core.openai.function_tool_schemas import validate_function_tool_schemas
from core.openai.payload_validation import (
    normalize_inference_payload_messages,
    sanitize_openai_request_messages,
)
from core.openai.request_field_filtering import build_inference_request_payload
from core.openai.structured_output import validate_structured_output_schema
from core.timing.constants import LONG_REQUEST_TIMEOUT_SEC
from core.types.json import JSONDict

if TYPE_CHECKING:
    from core.logging.protocols import LoggerProtocol

__all__ = (
    "NormalizedOpenAIInferencePayload",
    "normalize_openai_inference_payload",
    "normalize_openai_inference_payload_triple",
    "run_openai_request_validation",
)


@dataclass(frozen=True, slots=True)
class NormalizedOpenAIInferencePayload:
    payload: JSONDict
    required_capabilities: tuple[str, ...]
    required_modalities: tuple[str, ...]


async def run_openai_request_validation[ResultT](
    pool: BoundedBlockingPool,
    validation: Callable[[], ResultT],
    *,
    trace_id: str | None,
) -> ResultT:
    try:
        return await run_bounded_blocking_call(
            pool,
            validation,
            total_timeout_sec=LONG_REQUEST_TIMEOUT_SEC,
        )
    except BoundedBlockingTimeoutBase as exception:
        error = SoAITimeoutError(
            "Request validation timed out. Wait for server load to decrease and retry.",
            cause=exception,
            trace_id=trace_id,
        )
        error.public_message = error.message
        raise error from exception


def normalize_openai_inference_payload(
    request_json: JSONDict,
    *,
    logger: LoggerProtocol | None,
    trace_id: str | None,
    base_capabilities: tuple[str, ...] = (),
    filter_request_fields: bool = True,
) -> NormalizedOpenAIInferencePayload:
    working_payload = dict(request_json)
    if filter_request_fields:
        working_payload = build_inference_request_payload(working_payload)
    validate_function_tool_schemas(working_payload.get("tools"), request_format="chat")
    validate_structured_output_schema(working_payload.get("response_format"), request_format="chat")
    try:
        normalized_messages = normalize_inference_payload_messages(working_payload)
        sanitized = sanitize_openai_request_messages(
            normalized_messages,
            logger=logger,
            trace_id=trace_id,
        )
    except ValidationError as error:
        if error.public_message is None:
            error.public_message = (
                "A chat message or tool call is invalid. Check message roles, content types, "
                "tool-call fields and matching tool-result IDs, then retry."
            )
            error.public_param = "messages"
        raise
    required_capabilities, required_modalities = augment_openai_capability_requirements(
        tuple(base_capabilities or ()),
        sanitized,
    )
    return NormalizedOpenAIInferencePayload(
        payload=sanitized,
        required_capabilities=required_capabilities,
        required_modalities=required_modalities,
    )


def normalize_openai_inference_payload_triple(
    request_json: JSONDict,
    *,
    logger: LoggerProtocol | None,
    trace_id: str | None,
    base_capabilities: tuple[str, ...] = (),
    filter_request_fields: bool = True,
) -> tuple[JSONDict, tuple[str, ...], tuple[str, ...]]:
    normalized = normalize_openai_inference_payload(
        request_json,
        logger=logger,
        trace_id=trace_id,
        base_capabilities=base_capabilities,
        filter_request_fields=filter_request_fields,
    )
    return (
        normalized.payload,
        normalized.required_capabilities,
        normalized.required_modalities,
    )
