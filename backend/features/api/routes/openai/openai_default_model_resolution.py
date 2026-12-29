"""SoAI - OpenAI endpoint default model resolution [backend/features/api/routes/openai/openai_default_model_resolution.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.media.image_request_errors import build_image_request_validation_error
from core.models.model_info_fields import is_model_info_active_and_enabled
from core.openai.capability_checks import is_openai_model_capability_supported
from core.openai.image_request_support import image_request_support_error
from core.validation.strings import coerce_optional_trimmed_str
from features.api.routes.openai.image_model_records import load_openai_image_model_records

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from features.api.runtime.context import ApiContext

__all__ = (
    "require_openai_default_model_id",
    "resolve_openai_default_model_id",
)


async def resolve_openai_default_model_id(
    *,
    api_context: ApiContext,
    explicit_model: str | None,
    required_openai_capability: str,
    trace_id: str | None,
    config_default_dotted_key: str | None,
    image_request: JSONDict | None = None,
) -> str | None:
    normalized_explicit = coerce_optional_trimmed_str(explicit_model)
    if normalized_explicit is not None:
        if image_request is not None:
            await _require_image_model_support(
                api_context, normalized_explicit, required_openai_capability, image_request
            )
        return normalized_explicit
    config_default: str | None = None
    if isinstance(config_default_dotted_key, str) and config_default_dotted_key.strip():
        config_default_value = api_context.dependencies.config.get_str(config_default_dotted_key)
        config_default = coerce_optional_trimmed_str(config_default_value)
    if config_default is not None:
        if image_request is not None:
            await _require_image_model_support(
                api_context, config_default, required_openai_capability, image_request
            )
            return config_default
        details = (
            await api_context.dependencies.model_information_service.model_get_openai_formatted(
                config_default,
                api_context.dependencies.model_resolution_service.model_resolve_to_universal_id,
            )
        )
        if not isinstance(details, dict):
            raise ValidationError(
                f"{config_default_dotted_key} is set, but the model could not be resolved.",
                details={"param": "model"},
                trace_id=trace_id,
            )
        capabilities = details.get("openai_capabilities")
        if not isinstance(capabilities, dict) or not bool(
            capabilities.get(required_openai_capability),
        ):
            raise ValidationError(
                f"{config_default_dotted_key} does not support the requested OpenAI operation.",
                details={"param": "model"},
                trace_id=trace_id,
            )
        return config_default
    candidates = await api_context.dependencies.model_information_service.model_get_available()
    matching: list[str] = []
    catalog_universal_ids: dict[str, str] = {}
    for entry in candidates:
        model_id = entry.get("id")
        normalized_model_id = coerce_optional_trimmed_str(
            model_id if isinstance(model_id, str) else None,
        )
        if normalized_model_id is None:
            continue
        capabilities = entry.get("openai_capabilities")
        if not isinstance(capabilities, dict):
            continue
        if bool(capabilities.get(required_openai_capability)):
            matching.append(normalized_model_id)
            universal_id = coerce_optional_trimmed_str(entry.get("universal_id"))
            if universal_id is not None and normalized_model_id not in catalog_universal_ids:
                catalog_universal_ids[normalized_model_id] = universal_id
    if image_request is not None and matching:
        records = await load_openai_image_model_records(
            api_context, matching, catalog_universal_ids=catalog_universal_ids
        )
        matching = [
            name
            for name in matching
            if any(
                is_model_info_active_and_enabled(record)
                and is_openai_model_capability_supported(record, required_openai_capability)
                and image_request_support_error(record, image_request) is None
                for record in records.get(name, ())
            )
        ]
    if not matching:
        return None
    return sorted(dict.fromkeys(matching))[0]


async def require_openai_default_model_id(
    *,
    api_context: ApiContext,
    explicit_model: str | None,
    required_openai_capability: str,
    trace_id: str | None,
    config_default_dotted_key: str | None,
    image_request: JSONDict | None = None,
) -> str:
    resolved = await resolve_openai_default_model_id(
        api_context=api_context,
        explicit_model=explicit_model,
        required_openai_capability=required_openai_capability,
        trace_id=trace_id,
        config_default_dotted_key=config_default_dotted_key,
        image_request=image_request,
    )
    if resolved is None:
        if image_request is not None:
            raise build_image_request_validation_error(
                "No compatible model is available for this request. Select a model that supports the requested image operation."
            )
        raise ValidationError(
            "No compatible model is available for this request.",
            details={"param": "model"},
            trace_id=trace_id,
        )
    return resolved


async def _require_image_model_support(
    api_context: ApiContext, model: str, capability: str, image_request: JSONDict
) -> None:
    records = await load_openai_image_model_records(api_context, [model])
    failure: ValidationError | None = None
    for record in records.get(model, ()):
        if not is_model_info_active_and_enabled(record) or not is_openai_model_capability_supported(
            record, capability
        ):
            continue
        failure = image_request_support_error(record, image_request)
        if failure is None:
            return
    if failure is not None:
        raise failure
    raise build_image_request_validation_error(
        "The selected model has no eligible member for this image request. Select an available model that supports the requested image operation."
    )
