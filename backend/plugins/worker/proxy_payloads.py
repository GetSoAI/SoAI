"""SoAI - Proxy plugin response payload helpers [backend/plugins/worker/proxy_payloads.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import ValidationError
from core.plugins.protocols_instance import ModelContextProtocol
from core.runtime.request_context import RequestContext
from core.types.json import JSONDict, JSONValue
from core.validation.record_fields import require_json_object, require_json_object_list
from plugins.worker.serialization import encode_model_context, encode_request_context

__all__ = (
    "decode_json_callback",
    "encode_inference_payload",
    "json_dict_list",
    "payload_from_message",
    "require_json_response_value",
)


def encode_inference_payload(
    request_json: JSONDict, context: RequestContext, model_context: ModelContextProtocol
) -> JSONDict:
    return {
        "request_json": dict(request_json),
        "context": encode_request_context(context),
        "model_context": encode_model_context(model_context),
    }


def payload_from_message(message: JSONDict) -> JSONDict:
    return require_json_object(
        message.get("payload"),
        label="Plugin worker IPC message payload",
        build_error=ValidationError,
        invalid_message="Plugin worker IPC message payload must be a JSON object.",
    )


def require_json_response_value(payload: JSONDict, *, method: str) -> JSONDict:
    return require_json_object(
        payload.get("value"),
        label=f"Plugin worker method '{method}' response",
        build_error=ValidationError,
        invalid_message=f"Plugin worker method '{method}' did not return a JSON object.",
    )


def json_dict_list(value: JSONValue | JSONDict) -> list[JSONDict]:
    return require_json_object_list(
        value,
        label="Plugin worker response value",
        build_error=ValidationError,
        invalid_message="Plugin worker response value must be a JSON object list.",
        entry_message="Plugin worker response list must contain only JSON objects.",
    )


def decode_json_callback(message: JSONDict) -> JSONDict:
    if message.get("type") != "event.callback_json":
        raise ValidationError("Unexpected plugin worker event for JSON callback.")
    return require_json_object(
        payload_from_message(message).get("message"),
        label="Plugin worker JSON callback payload",
        build_error=ValidationError,
        invalid_message="Plugin worker JSON callback payload is malformed.",
    )
