"""SoAI - Model parameter schema validation helpers [backend/models/parameters/schema_validation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Iterable

from core.errors.exceptions import ValidationError
from core.models.context_parameter_mapping import (
    map_standardized_context_keys,
    map_standardized_context_updates,
    resolve_context_parameter_name,
)
from core.models.parameter_errors import (
    apply_model_parameter_key_guidance,
    apply_model_parameter_value_guidance,
)
from core.models.parameter_schema_contract import validate_parameter_value
from core.openai.upstream_request_customization import (
    validate_openai_request_customization_parameter,
)
from core.types.json import JSONDict

__all__ = (
    "validate_parameter_keys_exist",
    "validate_parameter_values",
)


def validate_parameter_values(
    *,
    plugin_name: str,
    schema: JSONDict,
    parameters: JSONDict,
) -> None:
    context_parameter_name = resolve_context_parameter_name(schema)
    normalized_parameters = map_standardized_context_updates(
        parameters,
        context_parameter_name,
        schema,
        accept_reset=True,
    )
    for key, value in normalized_parameters.items():
        definition_value = schema.get(key)
        if not isinstance(definition_value, dict):
            unsupported = {
                name for name in normalized_parameters if not isinstance(schema.get(name), dict)
            }
            raise _unknown_parameter_error(plugin_name, unsupported)
        validate_openai_request_customization_parameter(key, value)
        if value is None:
            continue
        try:
            validate_parameter_value(
                definition=definition_value,
                value=value,
                label=f"Parameter '{key}' for plugin '{plugin_name}'",
            )
        except ValidationError as error:
            expected_type = definition_value.get("type")
            if isinstance(expected_type, str):
                apply_model_parameter_value_guidance(
                    error, parameter_name=key, expected_type=expected_type
                )
            raise


def validate_parameter_keys_exist(
    *,
    plugin_name: str,
    schema: JSONDict,
    keys: list[str],
    persisted_keys: Iterable[str] | None = None,
) -> None:
    context_parameter_name = resolve_context_parameter_name(schema)
    normalized_keys = map_standardized_context_keys(keys, context_parameter_name, schema)
    bad_keys = set(normalized_keys) - schema.keys() - set(persisted_keys or ())
    if bad_keys:
        raise _unknown_parameter_error(plugin_name, bad_keys)


def _unknown_parameter_error(plugin_name: str, names: set[str]) -> ValidationError:
    error = ValidationError(
        f"Invalid parameter keys for '{plugin_name}': {', '.join(sorted(names))}"
    )
    apply_model_parameter_key_guidance(
        error, parameter_name=next(iter(names)) if len(names) == 1 else "parameters"
    )
    return error
