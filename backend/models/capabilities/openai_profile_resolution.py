"""SoAI - OpenAI profile resolution helpers [backend/models/capabilities/openai_profile_resolution.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.media.image_descriptor_encoding import encode_image_model_descriptor
from core.openai.capabilities import normalize_openai_capabilities
from core.openai.capability_checks import is_openai_capability_enabled
from core.openai.compatibility import normalize_openai_modalities_strict
from core.openai.effective_profile import (
    OPENAI_MODALITY_CHAT_FEATURE_LINKS,
    OPENAI_MODALITY_MEDIA_CAPABILITY_LINKS,
    compute_effective_openai_model_profile,
    parse_openai_capability_enabled_overrides,
)
from core.validation.boolean_coercion import coerce_bool_with_default
from models.capabilities.image_profile_resolution import resolve_model_image_descriptor

if TYPE_CHECKING:
    from core.media.image_contracts import ImageModelDescriptor
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "compose_model_openai_base_profile",
    "build_virtual_openai_profile",
    "resolve_effective_openai_profile",
)

_MODALITIES_CATEGORY = "modalities"
_CHAT_FEATURES_CATEGORY = "chat_features"


def compose_model_openai_base_profile(
    *,
    plugin_profile: JSONDict,
    model_data: JSONDict,
    include_enabled_overrides: bool = True,
) -> JSONDict:
    base_profile: JSONDict = {}
    enabled = (
        _link_enabled_overrides(
            parse_openai_capability_enabled_overrides(
                model_data.get("openai_capabilities_overrides")
            )
        )
        if include_enabled_overrides
        else {}
    )
    model_modalities = model_data.get("modalities")
    plugin_modalities = plugin_profile.get("modalities")
    composed_modalities = _compose_modalities(
        plugin_modalities,
        model_modalities,
        enabled.get(_MODALITIES_CATEGORY) or set(),
    )
    if composed_modalities:
        base_profile["modalities"] = composed_modalities
    plugin_openai_capabilities = normalize_openai_capabilities(
        plugin_profile.get("openai_capabilities")
    )
    model_openai_capabilities = model_data.get("openai_capabilities")
    composed_openai_capabilities = _compose_openai_capabilities(
        plugin_openai_capabilities,
        model_openai_capabilities,
    )
    for category, tokens in enabled.items():
        if category == _MODALITIES_CATEGORY:
            continue
        for token in tokens:
            if is_openai_capability_enabled(plugin_openai_capabilities, category, token):
                _enable_capability(composed_openai_capabilities, category, token)
    if composed_openai_capabilities:
        base_profile["openai_capabilities"] = composed_openai_capabilities
    if "image_descriptor" in model_data:
        base_profile["image_descriptor"] = model_data["image_descriptor"]
    return base_profile


def _link_enabled_overrides(enabled: dict[str, set[str]]) -> dict[str, set[str]]:
    linked = {category: set(tokens) for category, tokens in enabled.items()}
    modalities = linked.get(_MODALITIES_CATEGORY) or set()
    features = linked.get(_CHAT_FEATURES_CATEGORY) or set()
    for modality, feature in OPENAI_MODALITY_CHAT_FEATURE_LINKS:
        if modality in modalities or feature in features:
            modalities.add(modality)
            features.add(feature)
    for category, modality, feature in OPENAI_MODALITY_MEDIA_CAPABILITY_LINKS:
        if feature in linked.get(category, set()):
            modalities.add(modality)
    if modalities:
        linked[_MODALITIES_CATEGORY] = modalities
    if features:
        linked[_CHAT_FEATURES_CATEGORY] = features
    return linked


def _enable_capability(openai_caps: JSONDict, category: str, token: str) -> None:
    openai_caps[token] = True
    section_value = openai_caps.get(category)
    section: JSONDict = dict(section_value) if isinstance(section_value, Mapping) else {}
    section[token] = True
    openai_caps[category] = section


def _compose_modalities(
    plugin_modalities: JSONValue,
    model_modalities: JSONValue,
    enabled_modalities: set[str],
) -> list[str]:
    if not isinstance(plugin_modalities, list):
        return []
    normalized_plugin_modalities = normalize_openai_modalities_strict(
        [
            item.strip().lower()
            for item in plugin_modalities
            if isinstance(item, str) and item.strip()
        ],
        field_name="modalities",
    )
    if not isinstance(model_modalities, list):
        return list(normalized_plugin_modalities)
    normalized_model_modalities = normalize_openai_modalities_strict(
        [
            item.strip().lower()
            for item in model_modalities
            if isinstance(item, str) and item.strip()
        ],
        field_name="modalities",
    )
    narrowed_modalities = [
        modality
        for modality in normalized_plugin_modalities
        if modality in set(normalized_model_modalities) or modality in enabled_modalities
    ]
    return narrowed_modalities


def _compose_openai_capabilities(
    plugin_openai_capabilities: JSONDict,
    model_openai_capabilities: JSONValue,
) -> JSONDict:
    if not isinstance(model_openai_capabilities, Mapping):
        return dict(plugin_openai_capabilities)
    normalized_model_openai_capabilities = normalize_openai_capabilities(
        dict(model_openai_capabilities)
    )
    return _narrow_openai_capabilities(
        plugin_openai_capabilities,
        normalized_model_openai_capabilities,
    )


def _narrow_openai_capabilities(
    plugin_openai_capabilities: JSONDict,
    model_openai_capabilities: JSONDict,
) -> JSONDict:
    narrowed: JSONDict = dict(plugin_openai_capabilities)
    for key, plugin_value in plugin_openai_capabilities.items():
        if key not in model_openai_capabilities:
            continue
        model_value = model_openai_capabilities[key]
        if isinstance(plugin_value, Mapping) and isinstance(model_value, Mapping):
            narrowed[key] = _narrow_openai_capabilities(
                dict(plugin_value),
                dict(model_value),
            )
            continue
        if isinstance(plugin_value, list) and isinstance(model_value, list):
            narrowed[key] = [
                item for item in plugin_value if isinstance(item, str) and item in set(model_value)
            ]
            continue
        if isinstance(plugin_value, bool) and isinstance(model_value, bool):
            narrowed[key] = plugin_value and model_value
            continue
        if not plugin_value:
            narrowed[key] = plugin_value
            continue
        narrowed[key] = model_value
    return narrowed


def resolve_effective_openai_profile(
    *,
    model_id: str,
    base_profile: JSONDict,
    overrides: JSONValue,
) -> JSONDict:
    image_descriptor, _image_error = resolve_model_image_descriptor(base_profile)
    descriptors: tuple[ImageModelDescriptor, ...] = (
        (image_descriptor,) if image_descriptor is not None else ()
    )
    alternatives = base_profile.get("image_descriptors")
    if isinstance(alternatives, list):
        for alternative in alternatives:
            decoded, _error = resolve_model_image_descriptor({"image_descriptor": alternative})
            if decoded is not None:
                descriptors += (decoded,)
    try:
        effective_modalities, effective_caps = compute_effective_openai_model_profile(
            base_modalities=base_profile.get("modalities"),
            base_openai_capabilities=base_profile.get("openai_capabilities"),
            overrides=overrides,
            image_descriptors=descriptors,
        )
    except ValidationError as error:
        raise ValidationError(
            f"Model '{model_id}' has an invalid OpenAI capability profile.",
        ) from error
    result: JSONDict = {
        "modalities": list(effective_modalities),
        "openai_capabilities": dict(effective_caps),
    }
    if descriptors:
        result["image_descriptors"] = [
            encode_image_model_descriptor(descriptor) for descriptor in descriptors
        ]
    return result


def build_virtual_openai_profile(constituent_profiles: list[JSONDict]) -> JSONDict | None:
    modality_tokens: list[str] = []
    image_descriptors: list[JSONValue] = []
    merged_capabilities: JSONDict = {}
    for profile in constituent_profiles:
        alternatives = profile.get("image_descriptors")
        if isinstance(alternatives, list):
            for alternative in alternatives:
                descriptor, _error = resolve_model_image_descriptor(
                    {"image_descriptor": alternative}
                )
                if descriptor is not None:
                    image_descriptors.append(encode_image_model_descriptor(descriptor))
        else:
            descriptor, _error = resolve_model_image_descriptor(profile)
            if descriptor is not None:
                image_descriptors.append(encode_image_model_descriptor(descriptor))
        modalities_value = profile.get("modalities")
        if isinstance(modalities_value, list):
            for item in modalities_value:
                if isinstance(item, str) and item.strip():
                    modality_tokens.append(item.strip().lower())
        capabilities_value = profile.get("openai_capabilities")
        if isinstance(capabilities_value, Mapping):
            _merge_openai_capabilities(
                merged_capabilities,
                normalize_openai_capabilities(dict(capabilities_value)),
            )
    payload: JSONDict = {}
    if modality_tokens:
        payload["modalities"] = normalize_openai_modalities_strict(
            list(dict.fromkeys(modality_tokens)),
            field_name="modalities",
        )
    if merged_capabilities:
        payload["openai_capabilities"] = merged_capabilities
    if image_descriptors:
        payload["image_descriptors"] = image_descriptors
    return payload or None


def _merge_openai_capabilities(target: JSONDict, incoming: Mapping[str, JSONValue]) -> None:
    for key, value in incoming.items():
        if not isinstance(key, str) or not key or key == "modalities":
            continue
        if isinstance(value, Mapping):
            existing_value = target.get(key)
            nested_target: JSONDict = {}
            if isinstance(existing_value, Mapping):
                nested_target = dict(existing_value)
            _merge_openai_capabilities(nested_target, value)
            if nested_target:
                target[key] = nested_target
            continue
        if isinstance(value, list):
            continue
        enabled = coerce_bool_with_default(value, default=False, strict=True)
        if not enabled:
            continue
        target[key] = True
