"""SoAI - Plugin model discovery declaration validation [backend/core/models/discovery_declaration.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import ValidationError
from core.serialization.json_parsing import parse_json_value
from core.types.json import JSONDict, JSONValue, is_json_dict, is_str_list

__all__ = ("normalize_model_discovery_declaration", "read_plugin_model_discovery_declaration")


def read_plugin_model_discovery_declaration(record: JSONDict) -> JSONDict | None:
    value = record.get("model_discovery")
    if isinstance(value, str):
        value = parse_json_value(value)
    return normalize_model_discovery_declaration(value)


def normalize_model_discovery_declaration(value: JSONValue) -> JSONDict | None:
    if value is None:
        return None
    if not is_json_dict(value) or set(value).difference({"capability_inspection_formats"}) != {
        "incremental",
        "layouts",
    }:
        raise ValidationError("Model discovery declaration fields are invalid.")
    incremental = value["incremental"]
    layouts = value["layouts"]
    if not isinstance(incremental, bool) or not isinstance(layouts, list):
        raise ValidationError("Model discovery declaration is invalid.")
    normalized: list[JSONValue] = []
    for layout in layouts:
        if not is_json_dict(layout) or set(layout) != {
            "markers",
            "grouping",
            "recursive",
            "roots_key",
        }:
            raise ValidationError("Model discovery layout fields are invalid.")
        markers = layout["markers"]
        if (
            not is_str_list(markers)
            or not markers
            or any(not marker or "/" in marker or "\\" in marker for marker in markers)
        ):
            raise ValidationError("Model discovery layout markers must be file patterns.")
        if layout["grouping"] not in ("directory", "file") or not isinstance(
            layout["recursive"], bool
        ):
            raise ValidationError("Model discovery layout grouping is invalid.")
        roots_key = layout["roots_key"]
        if roots_key is not None and (not isinstance(roots_key, str) or not roots_key.strip()):
            raise ValidationError("Model discovery layout configuration key is invalid.")
        normalized.append(dict(layout))
    declaration: JSONDict = {"incremental": incremental, "layouts": normalized}
    if "capability_inspection_formats" in value:
        formats = value["capability_inspection_formats"]
        if (
            not is_str_list(formats)
            or any(
                not model_format or model_format != model_format.strip() for model_format in formats
            )
            or len(set(formats)) != len(formats)
        ):
            raise ValidationError(
                "Model capability inspection formats must be unique nonempty strings."
            )
        declaration["capability_inspection_formats"] = list(formats)
    return declaration
