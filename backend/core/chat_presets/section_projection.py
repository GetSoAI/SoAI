"""SoAI - Tolerant stored chat preset section projection [backend/core/chat_presets/section_projection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping

from core.chat_presets.canonicalization import canonicalize_chat_preset_field
from core.chat_presets.constants import CHAT_PRESET_TOOL_MODES, chat_preset_section_fields
from core.errors.exceptions import ValidationError
from core.presets.tolerant_sections import project_tolerant_sections
from core.rag.parameter_validation import validate_chunking_window
from core.types.json import JSONDict, JSONValue
from core.validation.integers import is_strict_int

__all__ = ("project_chat_preset_sections",)


def _canonical_dynamic_key(raw_key: str) -> str | None:
    try:
        canonical = canonicalize_chat_preset_field(
            "tools",
            "servers",
            {raw_key: True},
        )
    except ValidationError:
        return None
    if not isinstance(canonical, dict) or len(canonical) != 1:
        return None
    for canonical_key in canonical:
        if isinstance(canonical_key, str):
            return canonical_key
    return None


def _project_boolean_map(value: JSONValue) -> tuple[dict[str, bool] | None, int]:
    if not isinstance(value, Mapping) or not value:
        return None, 1
    canonical_keys: dict[str, list[str]] = {}
    for raw_key in value:
        canonical_key = _canonical_dynamic_key(raw_key)
        if canonical_key is not None:
            if canonical_key not in canonical_keys:
                canonical_keys[canonical_key] = []
            canonical_keys[canonical_key].append(raw_key)
    collisions = {
        raw_key for raw_keys in canonical_keys.values() if len(raw_keys) > 1 for raw_key in raw_keys
    }
    projected: dict[str, bool] = {}
    omitted = 0
    for raw_key, raw_value in value.items():
        canonical_key = _canonical_dynamic_key(raw_key)
        if canonical_key is None or raw_key in collisions or not isinstance(raw_value, bool):
            omitted += 1
            continue
        projected[canonical_key] = raw_value
    return (projected or None), omitted


def _project_modes(value: JSONValue) -> tuple[dict[str, dict[str, bool]] | None, int]:
    if not isinstance(value, Mapping) or not value:
        return None, 1
    projected: dict[str, dict[str, bool]] = {}
    omitted = 0
    for mode, tool_map in value.items():
        if mode not in CHAT_PRESET_TOOL_MODES:
            omitted += 1
            continue
        projected_map, map_omitted = _project_boolean_map(tool_map)
        omitted += map_omitted
        if projected_map is not None:
            projected[mode] = projected_map
    return (projected or None), omitted


def _project_field(section: str, field: str, value: JSONValue) -> tuple[JSONValue, int]:
    if section == "tools" and field == "servers":
        projected_servers, servers_omitted = _project_boolean_map(value)
        return projected_servers, servers_omitted
    if section == "tools" and field == "modes":
        projected_modes, modes_omitted = _project_modes(value)
        return projected_modes, modes_omitted
    try:
        return canonicalize_chat_preset_field(section, field, value), 0
    except (UnicodeError, ValidationError):
        return None, 1


def _remove_invalid_chunk_window(section: str, projected: JSONDict) -> int:
    required = {"chunking_strategy", "chunk_size", "chunk_overlap"}
    if section != "knowledge" or not required.issubset(projected):
        return 0
    strategy = projected["chunking_strategy"]
    chunk_size = projected["chunk_size"]
    chunk_overlap = projected["chunk_overlap"]
    if (
        not isinstance(strategy, str)
        or not is_strict_int(chunk_size)
        or not is_strict_int(chunk_overlap)
    ):
        return 0
    try:
        validate_chunking_window(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            chunking_strategy=strategy,
        )
    except ValidationError:
        del projected["chunk_overlap"]
        return 1
    return 0


def project_chat_preset_sections(stored: JSONDict) -> tuple[JSONDict, int]:
    return project_tolerant_sections(
        stored,
        section_fields=chat_preset_section_fields,
        project_field=_project_field,
        finalize_section=_remove_invalid_chunk_window,
    )
