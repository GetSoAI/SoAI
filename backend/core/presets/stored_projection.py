"""SoAI - Tolerant stored preset V1 projection [backend/core/presets/stored_projection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError, ValidationError
from core.presets.identity import canonicalize_preset_name, preset_name_key, require_preset_id
from core.serialization.json_parsing import MAX_JSON_NESTING_DEPTH, parse_json_value
from core.types.json import JSONDict, JSONValue
from core.validation.epoch import is_unix_epoch_ms
from core.validation.integers import is_positive_strict_int
from core.validation.javascript_integer import JAVASCRIPT_SAFE_INTEGER_MAX

if TYPE_CHECKING:
    from core.presets.catalog import PresetCatalog
    from core.presets.contracts import PresetProjectedRecord

__all__ = (
    "PresetStoredIntegrityError",
    "project_stored_preset",
)


class PresetStoredIntegrityError(StateError):
    __slots__ = ()


def _integrity_failure() -> PresetStoredIntegrityError:
    return PresetStoredIntegrityError("Stored preset record is structurally invalid.")


def _required_row_value(row: Mapping[str, JSONValue], key: str) -> JSONValue:
    if key not in row:
        raise _integrity_failure()
    return row[key]


def _project_metadata(row: Mapping[str, JSONValue]) -> tuple[str, str, int, int, int]:
    preset_id = _required_row_value(row, "id")
    user_id = _required_row_value(row, "user_id")
    name = _required_row_value(row, "name")
    name_key = _required_row_value(row, "name_key")
    revision = _required_row_value(row, "revision")
    created_at_ms = _required_row_value(row, "created_at_ms")
    modified_at_ms = _required_row_value(row, "modified_at_ms")
    try:
        preset_id = require_preset_id(preset_id)
    except ValidationError as exception:
        raise _integrity_failure() from exception
    if not is_positive_strict_int(user_id) or user_id > JAVASCRIPT_SAFE_INTEGER_MAX:
        raise _integrity_failure()
    try:
        canonical_name = canonicalize_preset_name(name)
    except ValidationError as exception:
        raise _integrity_failure() from exception
    if name != canonical_name or not isinstance(name_key, str):
        raise _integrity_failure()
    try:
        if preset_name_key(canonical_name) != name_key:
            raise _integrity_failure()
    except (UnicodeError, ValidationError) as exception:
        raise _integrity_failure() from exception
    if (
        not is_positive_strict_int(revision)
        or revision > JAVASCRIPT_SAFE_INTEGER_MAX
        or not is_unix_epoch_ms(created_at_ms)
        or not is_unix_epoch_ms(modified_at_ms)
        or modified_at_ms < created_at_ms
    ):
        raise _integrity_failure()
    return preset_id, canonical_name, revision, created_at_ms, modified_at_ms


def _decode_sections(row: Mapping[str, JSONValue], catalog: PresetCatalog) -> JSONDict:
    raw_sections = _required_row_value(row, "sections_json")
    if not isinstance(raw_sections, str):
        raise _integrity_failure()
    try:
        if len(raw_sections.encode("utf-8")) > catalog.max_sections_json_bytes:
            raise _integrity_failure()
        decoded = parse_json_value(
            raw_sections,
            field=f"stored {catalog.label} sections",
            max_depth=MAX_JSON_NESTING_DEPTH,
            reject_duplicate_keys=True,
        )
    except (UnicodeError, ValidationError) as exception:
        raise _integrity_failure() from exception
    if not isinstance(decoded, dict):
        raise _integrity_failure()
    return decoded


def project_stored_preset(
    row: Mapping[str, JSONValue], catalog: PresetCatalog
) -> PresetProjectedRecord:
    preset_id, name, revision, created_at_ms, modified_at_ms = _project_metadata(row)
    sections, omitted_settings_count = catalog.project_sections(_decode_sections(row, catalog))
    return {
        "id": preset_id,
        "name": name,
        "sections": sections,
        "revision": revision,
        "created_at_ms": created_at_ms,
        "modified_at_ms": modified_at_ms,
        "omitted_settings_count": omitted_settings_count,
        "applicable": bool(sections),
    }
