"""SoAI - Model info field extraction helpers [backend/core/models/model_info_fields.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from core.state.state_names import PLUGIN_STATE_ABSENT
from core.validation.boolean_coercion import coerce_bool_with_default
from core.validation.strings import coerce_optional_trimmed_str

if TYPE_CHECKING:
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "MODEL_USAGE_FIELDS",
    "is_model_orphaned",
    "coerce_plugin_name",
    "is_model_info_active_and_enabled",
    "is_same_model_definition",
    "resolve_plugin_name_from_model_info",
)

MODEL_USAGE_FIELDS: frozenset[str] = frozenset(
    ("last_used_at_ms", "last_used_revision", "request_count")
)


def coerce_plugin_name(model_info: JSONDict | None) -> str | None:
    if not model_info:
        return None
    plugin_value = model_info.get("plugin")
    if not isinstance(plugin_value, str):
        return None
    plugin_name = plugin_value.strip()
    return plugin_name or None


def is_model_info_active_and_enabled(
    model_info: Mapping[str, JSONValue] | None,
) -> bool:
    if not model_info:
        return False
    status_value = model_info.get("status", "active")
    if isinstance(status_value, str) and status_value != "active":
        return False
    return coerce_bool_with_default(model_info.get("is_enabled"), default=True, strict=True)


def resolve_plugin_name_from_model_info(
    model_info: JSONDict | None,
    *,
    universal_id: str,
) -> tuple[str | None, str | None]:
    if not universal_id:
        return (None, "Model universal_id is required.")
    if not model_info:
        return (None, f"Model info for {universal_id} not found.")
    plugin_name = coerce_plugin_name(model_info)
    if plugin_name is None:
        return (None, f"Model info for {universal_id} missing plugin name.")
    return (plugin_name, None)


def is_same_model_definition(first: JSONDict, second: JSONDict) -> bool:
    return is_model_orphaned(first) == is_model_orphaned(second) and all(
        first.get(field) == second.get(field)
        for field in (first.keys() | second.keys()) - MODEL_USAGE_FIELDS
        if field != "plugin_catalog_state"
    )


def is_model_orphaned(model_data: JSONDict) -> bool:
    plugin_name = coerce_optional_trimmed_str(model_data.get("plugin"))
    plugin_catalog_state = coerce_optional_trimmed_str(
        model_data.get("plugin_catalog_state"),
    )
    return (
        not plugin_name or not plugin_catalog_state or plugin_catalog_state == PLUGIN_STATE_ABSENT
    )
