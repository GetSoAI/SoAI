"""SoAI - Clone configuration contract validation [backend/core/plugins/clone_configuration.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import socket
from collections.abc import Iterator, Mapping, Sequence
from typing import TYPE_CHECKING, TypeGuard

from core.errors.exceptions import ValidationError
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import apply_public_error_payload
from core.types.json import JSONDict, JSONValue
from core.validation.integers import coerce_positive_exact_int_or_none

if TYPE_CHECKING:
    from typing import Literal

    from core.plugins.protocols_instance import ClonableFieldProtocol

    type CloneFieldType = Literal["path", "port", "string"]

__all__ = (
    "suggest_clone_ports",
    "require_distinct_clone_ports",
    "validate_clone_configuration_inputs",
)

_FIELD_TYPES = frozenset({"path", "port", "string"})


def _is_clone_field_type(value: JSONValue) -> TypeGuard[CloneFieldType]:
    return isinstance(value, str) and value in _FIELD_TYPES


def _validate_override(field_name: str, field_type: str, value: JSONValue) -> None:
    if field_type == "port":
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 65535:
            raise ValidationError(f"Clone override '{field_name}' must be a port from 1 to 65535.")
        return
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"Clone override '{field_name}' must be a non-empty string.")


def validate_clone_configuration_inputs(
    clonable_fields: Sequence[ClonableFieldProtocol],
    field_overrides: Mapping[str, JSONValue] | None,
) -> tuple[JSONDict, ...]:
    validated_fields: list[JSONDict] = []
    field_types: dict[str, CloneFieldType] = {}
    for index, field in enumerate(clonable_fields):
        name = field.get("name")
        display_name = field.get("display_name")
        field_type = field.get("field_type")
        required = field.get("required")
        valid_name = isinstance(name, str) and bool(name.strip())
        valid_display_name = isinstance(display_name, str) and bool(display_name.strip())
        valid_contract = _is_clone_field_type(field_type) and isinstance(required, bool)
        if not valid_name or not valid_display_name or not valid_contract:
            raise ValidationError(f"Clone field metadata at index {index} is malformed.")
        normalized_name = name.strip()
        if normalized_name in field_types:
            raise ValidationError(f"Clone field metadata duplicates '{normalized_name}'.")
        normalized_type = field_type
        field_types[normalized_name] = normalized_type
        validated_fields.append(
            {
                "name": normalized_name,
                "display_name": display_name.strip(),
                "field_type": normalized_type,
                "required": required,
            }
        )
    for field_name, value in (field_overrides or {}).items():
        override_field_type = field_types.get(field_name)
        if override_field_type is None:
            raise ValidationError(
                f"Clone override '{field_name}' is not declared by the source plugin."
            )
        _validate_override(field_name, override_field_type, value)
    return tuple(validated_fields)


def _required_ports(clonable_fields: Sequence[JSONDict]) -> Iterator[tuple[str, str]]:
    for field in clonable_fields:
        if field.get("field_type") != "port" or field.get("required") is not True:
            continue
        name = field.get("name")
        display_name = field.get("display_name")
        if not isinstance(name, str) or not isinstance(display_name, str):
            raise ValidationError("Clone field metadata is malformed.")
        yield name, display_name


def suggest_clone_ports(
    clonable_fields: Sequence[JSONDict], source_config: Mapping[str, JSONValue]
) -> list[JSONDict]:
    ports = [
        (name, coerce_positive_exact_int_or_none(source_config.get(name)))
        for name, _display_name in _required_ports(clonable_fields)
    ]
    excluded = {port for _, port in ports}
    suggestions: list[JSONDict] = []
    for name, source in ports:
        for _attempt in range(8):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as candidate:
                candidate.bind(("127.0.0.1", 0))
                port = int(candidate.getsockname()[1])
            if port not in excluded:
                excluded.add(port)
                suggestions.append({"name": name, "source": source, "suggested": port})
                break
        else:
            raise ValidationError("Could not select a distinct port for the clone.")
    return suggestions


def require_distinct_clone_ports(
    clonable_fields: Sequence[JSONDict],
    clone_values: Mapping[str, JSONValue],
    source_config: Mapping[str, JSONValue],
) -> None:
    for name, display_name in _required_ports(clonable_fields):
        clone_port = coerce_positive_exact_int_or_none(clone_values.get(name))
        source_port = coerce_positive_exact_int_or_none(source_config.get(name))
        if clone_port is not None and clone_port <= 65535 and clone_port != source_port:
            continue
        error = ValidationError(f"Clone field '{name}' must not reuse the active source port.")
        apply_public_error_payload(
            error,
            ErrorPublicPayload(
                code="clone_port_inherited",
                message=(
                    f"Choose a different {display_name} for the clone. The active source "
                    "plugin requires its configured port, so the clone cannot inherit it."
                ),
                details={"reason": "clone_port_inherited", "field": name},
                http_status=422,
            ),
        )
        raise error
