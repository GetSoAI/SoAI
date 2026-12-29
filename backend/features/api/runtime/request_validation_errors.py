"""SoAI - API request validation error extraction [backend/features/api/runtime/request_validation_errors.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from fastapi.exceptions import RequestValidationError
from pydantic import TypeAdapter, ValidationError
from pydantic_core import PydanticKnownError
from pydantic_core.core_schema import ErrorType

from core.types.json import JSONValue
from core.types.json_value import coerce_json_dict

__all__ = (
    "extract_request_validation_message_and_param",
    "project_request_validation_errors",
)


def _append_location_part(parts: list[str], entry: int | str) -> None:
    if isinstance(entry, int):
        if parts:
            parts[-1] = f"{parts[-1]}[{entry}]"
        else:
            parts.append(f"[{entry}]")
        return
    if isinstance(entry, str) and entry:
        if (
            entry in {"assistant", "user", "system", "developer", "tool"}
            and parts
            and parts[-1].startswith("messages[")
            and parts[-1].endswith("]")
        ):
            return
        parts.append(entry)


def _extract_validation_param(exception: RequestValidationError) -> str | None:
    errors = exception.errors()
    first = errors[0] if errors and isinstance(errors[0], dict) else None
    if first is None:
        return None
    parts: list[str] = []
    for entry in _public_validation_location(first.get("type"), first.get("loc")):
        if isinstance(entry, str) and entry in {"body", "query", "path"}:
            continue
        _append_location_part(parts, entry)
    joined = ".".join(parts)
    return joined or None


def _refine_message_role_param(exception: RequestValidationError, param: str | None) -> str | None:
    if not isinstance(param, str):
        return param
    if not (param.startswith("messages[") and param.endswith("]") and param.find(".") == -1):
        return param
    index_text = param.removeprefix("messages[").removesuffix("]")
    if not index_text.isdigit():
        return param
    try:
        body = exception.body
    except AttributeError:
        body = None
    if not isinstance(body, dict):
        return param
    messages_value = body.get("messages")
    if not isinstance(messages_value, list):
        return param
    index = int(index_text)
    if not 0 <= index < len(messages_value):
        return param
    message_value = messages_value[index]
    if isinstance(message_value, dict) and "role" in message_value:
        return f"{param}.role"
    return param


def extract_request_validation_message_and_param(
    exception: RequestValidationError,
) -> tuple[str, str | None]:
    errors = project_request_validation_errors(exception)
    first_message = errors[0]["msg"] if errors else None
    message = (
        first_message
        if isinstance(first_message, str)
        else "The request is invalid. Check its fields and retry."
    )
    param = _extract_validation_param(exception)
    return (message, _refine_message_role_param(exception, param))


def project_request_validation_errors(
    exception: RequestValidationError,
) -> list[dict[str, JSONValue]]:
    projected: list[dict[str, JSONValue]] = []
    error_adapter: TypeAdapter[ErrorType] = TypeAdapter(ErrorType)
    for error in exception.errors():
        try:
            error_type = error_adapter.validate_python(error.get("type"))
        except ValidationError:
            error_type = "value_error"
        context = coerce_json_dict(error.get("ctx")) or {}
        numeric_context = {
            key: value
            for key, value in context.items()
            if isinstance(value, int | float) and not isinstance(value, bool)
        }
        try:
            message = PydanticKnownError(error_type, numeric_context).message()
        except (TypeError, KeyError):
            message = (
                "The field does not match the required schema. Check its type and allowed values."
            )
        original_message = error.get("msg")
        if original_message == f"{message}.":
            message = original_message
        public_location = [
            str(segment) for segment in _public_validation_location(error_type, error.get("loc"))
        ]
        projected.append({"type": error_type, "loc": public_location, "msg": message})
    return projected


def _public_validation_location(
    error_type: JSONValue, location: JSONValue
) -> tuple[str | int, ...]:
    if error_type == "extra_forbidden" or not isinstance(location, tuple | list):
        return ()
    segments: list[str | int] = []
    for segment in location:
        if isinstance(segment, str) and segment.isidentifier():
            segments.append(segment)
        elif isinstance(segment, int) and not isinstance(segment, bool) and segment >= 0:
            segments.append(segment)
        else:
            return ()
    return tuple(segments)
