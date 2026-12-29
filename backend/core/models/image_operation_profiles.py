"""SoAI - Image operation parameter profile projection [backend/core/models/image_operation_profiles.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping

from core.errors.exceptions import ValidationError
from core.media.image_contracts import ImageOperationDescriptor, is_image_operation
from core.media.image_outcome_fields import (
    is_safe_image_detail_identifier,
    require_image_request_seed,
)
from core.media.image_request_errors import build_image_request_validation_error
from core.models.parameter_request_overrides import is_request_overridable_parameter
from core.models.parameter_schema_contract import (
    definition_has_default,
    read_parameter_bounds,
    resolve_semantic_parameter_name,
    validate_parameter_definition,
    validate_parameter_value,
)
from core.models.persisted_parameter_values import resolve_effective_parameter_values
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.types.json_value import copy_json_dict, copy_json_value

__all__ = (
    "project_image_parameter_schema",
    "resolve_image_parameter_values",
    "resolve_image_upscale_factors",
)

_NARROWING_FIELDS = frozenset({"minimum", "maximum", "enum", "has_default", "default"})
_DESCRIBED_CHOICE_MAXIMUM = 16


def _parameter_value_error(name: str, definition: JSONDict) -> ValidationError:
    parameter_type = definition.get("type")
    details: JSONDict = {"parameter": name}
    semantic_role = definition.get("semantic_role")
    if is_safe_image_detail_identifier(semantic_role):
        details["field"] = semantic_role
    if is_safe_image_detail_identifier(parameter_type):
        details["parameter_type"] = parameter_type
    choices = definition.get("enum", definition.get("choices"))
    constraint = f"a valid {parameter_type} value"
    if isinstance(choices, list) and 0 < len(choices) <= _DESCRIBED_CHOICE_MAXIMUM:
        details["allowed_values"] = list(choices)
        constraint = (
            f"exactly {choices[0]}"
            if len(choices) == 1
            else f"one of {', '.join(str(choice) for choice in choices)}"
        )
    elif parameter_type in ("integer", "float"):
        minimum, maximum = read_parameter_bounds(definition, parameter_type, name)
        parameter_label = "an integer" if parameter_type == "integer" else "a float"
        if minimum is not None:
            details["minimum"] = minimum
        if maximum is not None:
            details["maximum"] = maximum
        if minimum is not None and minimum == maximum:
            constraint = f"exactly {minimum}"
        elif minimum is not None and maximum is not None:
            constraint = f"{parameter_label} from {minimum} to {maximum}"
        elif minimum is not None:
            constraint = f"{parameter_label} of at least {minimum}"
        elif maximum is not None:
            constraint = f"{parameter_label} of at most {maximum}"
    return build_image_request_validation_error(
        f"Image parameter '{name}' must be {constraint} for the selected model. Adjust it in the request or model settings.",
        param=name,
        reason="image_parameter_invalid",
        details=details,
    )


def _narrow_parameter(name: str, base: JSONDict, narrowing: JSONDict) -> JSONDict:
    if set(narrowing) - _NARROWING_FIELDS:
        raise ValidationError(f"Image profile changes unsupported definition fields for '{name}'.")
    projected = copy_json_dict(base)
    if "has_default" in narrowing:
        if not isinstance(narrowing["has_default"], bool):
            raise ValidationError(f"Image profile default declaration for '{name}' is invalid.")
        if narrowing["has_default"] is False:
            if "default" in narrowing:
                raise ValidationError(f"Image profile '{name}' cannot omit and supply a default.")
            projected.pop("default", None)
        elif "default" not in narrowing:
            raise ValidationError(f"Image profile '{name}' replacement default is missing.")
    elif "default" in narrowing:
        raise ValidationError(f"Image profile '{name}' replacement requires has_default.")
    for field, value in narrowing.items():
        projected[field] = copy_json_value(value)
    if "minimum" in narrowing or "maximum" in narrowing:
        base_range = base.get("range")
        if isinstance(base_range, list):
            projected.pop("range", None)
            if "minimum" not in projected:
                projected["minimum"] = base_range[0]
            if "maximum" not in projected:
                projected["maximum"] = base_range[1]
    if "enum" in narrowing:
        projected.pop("choices", None)
    validate_parameter_definition(name, projected)
    base_type = base.get("type")
    if base_type in ("integer", "float"):
        if not isinstance(base_type, str):
            raise ValidationError("Image profile parameter type is invalid.")
        base_minimum, base_maximum = read_parameter_bounds(base, base_type, name)
        minimum, maximum = read_parameter_bounds(projected, base_type, name)
        if base_minimum is not None and (minimum is None or minimum < base_minimum):
            raise ValidationError("Image profile broadens the parameter minimum.")
        if base_maximum is not None and (maximum is None or maximum > base_maximum):
            raise ValidationError("Image profile broadens the parameter maximum.")
    narrowed_choices = narrowing.get("enum")
    if isinstance(narrowed_choices, list):
        choice_definition = copy_json_dict(base)
        if base_type == "array":
            choice_definition["type"] = base.get("item_type")
        for choice in narrowed_choices:
            validate_parameter_value(definition=choice_definition, value=choice, label=name)
    if definition_has_default(projected):
        validate_parameter_value(definition=base, value=projected.get("default"), label=name)
    return projected


def project_image_parameter_schema(definitions: JSONDict, profile: JSONValue) -> JSONDict:
    required_fields = {"operation", "parameter_refs", "parameter_overrides"}
    if (
        not is_json_dict(profile)
        or not required_fields <= set(profile)
        or set(profile) - required_fields - {"size", "upscale", "preparation"}
    ):
        raise ValidationError("Image parameter profile fields are invalid.")
    if not is_image_operation(profile["operation"]):
        raise ValidationError("Image parameter profile operation is invalid.")
    references = profile["parameter_refs"]
    overrides = profile["parameter_overrides"]
    if not isinstance(references, list) or not is_json_dict(overrides):
        raise ValidationError("Image parameter profile references or overrides are invalid.")
    projected: JSONDict = {}
    for reference in references:
        if not isinstance(reference, str) or reference not in definitions or reference in projected:
            raise ValidationError("Image parameter profile has an unknown or duplicate reference.")
        definition = definitions[reference]
        if not is_json_dict(definition):
            raise ValidationError("Image parameter profile references an invalid definition.")
        narrowing = overrides.get(reference, {})
        if not is_json_dict(narrowing):
            raise ValidationError("Image parameter narrowing must be an object.")
        projected[reference] = _narrow_parameter(reference, definition, narrowing)
    if set(overrides) - set(projected):
        raise ValidationError("Image parameter overrides must refer to selected definitions.")
    return projected


def resolve_image_parameter_values(
    schema: JSONDict,
    *,
    saved_values: JSONDict,
    member_values: JSONDict,
    request_values: JSONDict,
) -> JSONDict:
    selected_saved = {
        name: value
        for name, value in saved_values.items()
        if name in schema and name not in member_values and name not in request_values
    }
    values = resolve_effective_parameter_values(schema, selected_saved)
    for supplied, is_request_override in ((member_values, False), (request_values, True)):
        for name, value in supplied.items():
            definition = schema.get(name)
            if not is_json_dict(definition):
                raise build_image_request_validation_error(
                    "The image profile does not support the indicated parameter. Remove it or select a compatible model.",
                    param=name,
                )
            if is_request_override and not is_request_overridable_parameter(definition):
                raise build_image_request_validation_error(
                    "The indicated image parameter cannot be overridden per request. Change it in model settings or omit the override.",
                    param=name,
                )
            values[name] = copy_json_value(value)
    seed_parameter = resolve_semantic_parameter_name(schema, "image_seed")
    for name, value in values.items():
        definition = schema.get(name)
        if not is_json_dict(definition):
            raise ValidationError(f"Image parameter '{name}' has no definition.")
        try:
            parameter_value = require_image_request_seed(value) if name == seed_parameter else value
            validate_parameter_value(definition=definition, value=parameter_value, label=name)
        except ValidationError as exception:
            raise _parameter_value_error(name, definition) from exception
    return values


def resolve_image_upscale_factors(
    operation: ImageOperationDescriptor, definitions: Mapping[str, JSONValue]
) -> tuple[int, ...]:
    if operation.upscale is None:
        return ()
    name = resolve_semantic_parameter_name(definitions, "scale_factor")
    if name is None:
        return operation.upscale.scale_factors
    definition = definitions.get(name)
    if not is_json_dict(definition) or not is_request_overridable_parameter(definition):
        return ()
    factors: list[int] = []
    for factor in operation.upscale.scale_factors:
        try:
            validate_parameter_value(definition=definition, value=factor, label=name)
        except ValidationError:
            continue
        factors.append(factor)
    return tuple(factors)
