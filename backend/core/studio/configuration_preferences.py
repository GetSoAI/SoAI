"""SoAI - Studio configuration preference persistence [backend/core/studio/configuration_preferences.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import ValidationError
from core.presets.field_validation import require_enum, strict_bool
from core.studio.delivery_encoding import require_studio_output_encoding
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.strict_integer import is_strict_int

__all__ = ("STUDIO_CONFIGURATION_FIELD", "merge_studio_configuration")

STUDIO_CONFIGURATION_FIELD = "studio_configuration"
_LEGACY_FIELDS = frozenset(
    {"image_backdrop", "show_upscale_originals", "enter_generates", "remember_mode"}
)


def _defaults() -> JSONDict:
    return {
        "version": 1,
        "image_backdrop": "blurred",
        "show_upscale_originals": False,
        "enter_generates": False,
        "remember_mode": True,
        "show_clear_button": True,
        "output_encoding": {"format": "jpeg", "quality": 9},
    }


def _field(name: str, value: JSONValue) -> JSONValue:
    if name == "image_backdrop":
        return require_enum(
            value, field=name, allowed=frozenset({"blurred", "solid", "checkerboard"})
        )
    if name == "output_encoding":
        return require_studio_output_encoding(value)
    return strict_bool(value, field=name)


def _require_record(value: JSONValue, fields: set[str]) -> JSONDict:
    if is_json_dict(value) and set(value) == fields:
        version = value["version"]
        if is_strict_int(version) and version == 1:
            return value
    raise ValidationError("Reset the unreadable Studio configuration before saving.")


def merge_studio_configuration(current: JSONDict, patch: JSONValue) -> JSONDict:
    defaults = _defaults()
    if patch is None:
        return defaults
    if not is_json_dict(patch) or not patch or not set(patch) <= defaults.keys() - {"version"}:
        raise ValidationError("Studio configuration fields are invalid.")
    settings = current.get("settings")
    misc = current.get("misc")
    if is_json_dict(settings) and STUDIO_CONFIGURATION_FIELD in settings:
        stored = _require_record(settings[STUDIO_CONFIGURATION_FIELD], set(defaults))
        defaults.update(
            {name: _field(name, value) for name, value in stored.items() if name != "version"}
        )
    elif is_json_dict(misc) and (legacy_value := misc.get("soai_studio_preferences")) is not None:
        legacy = _require_record(legacy_value, set(_LEGACY_FIELDS) | {"version"})
        defaults.update({name: _field(name, legacy[name]) for name in _LEGACY_FIELDS})
    defaults.update({name: _field(name, value) for name, value in patch.items()})
    return defaults
