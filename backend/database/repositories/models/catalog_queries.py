"""SoAI - Database models catalog read operations [backend/database/repositories/models/catalog_queries.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

import aiosqlite

from core.errors.exceptions import ValidationError
from core.models.source_identifier import require_source_model_id
from core.serialization.json import serialize_json_compact_stable
from core.serialization.json_parsing import parse_json_dict
from core.types.json_value import coerce_json_dict, copy_json_dict
from database.core.data_conversions import SQLITE_BATCH_SIZE
from database.core.json_codec import safe_json_deserialize
from database.core.query_execution import query_one_to_dict, query_to_dicts
from database.repositories.plugins.provider_configuration import provider_configuration_fingerprint
from database.repositories.row_formatting import format_row

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from database.core.sqlite_values import SQLiteRowDict

__all__ = (
    "format_model_info",
    "get_all_models_by_plugin_query",
    "get_model_info_query",
    "get_models_info_query",
    "list_model_rows_query",
    "read_studio_image_catalog_rows_query",
    "get_latest_model_usage_query",
)


_PROVIDER_CONFIGURATION_SQL = """
    CASE WHEN provider.id IS NULL THEN NULL ELSE json_object(
        'id', provider.id, 'plugin_name', provider.plugin_name, 'name', provider.name,
        'api_url', provider.api_url, 'api_key', provider.api_key,
        'models_filter', provider.models_filter,
        'context_window_tokens', provider.context_window_tokens,
        'extra_headers', provider.extra_headers, 'extra_query_params', provider.extra_query_params,
        'created_at_ms', provider.created_at_ms
    ) END AS provider_configuration
"""


def format_model_info(
    row: SQLiteRowDict | None,
    *,
    details_cache: dict[str, JSONDict] | None = None,
    populate_cache: bool = False,
) -> JSONDict | None:
    model_info = format_row(row)
    if model_info is None or row is None:
        return model_info
    configuration = model_info.pop("provider_configuration", None)
    if isinstance(configuration, str):
        model_info["provider_configuration_fingerprint"] = provider_configuration_fingerprint(
            parse_json_dict(configuration, reject_duplicate_keys=True)
        )
    elif model_info.get("provider_id") is not None:
        model_info["provider_configuration_fingerprint"] = None
    plugin_name_value = model_info.get("plugin_name")
    if isinstance(plugin_name_value, str) and plugin_name_value.strip():
        model_info["plugin"] = plugin_name_value.strip()
    model_info.pop("plugin_name", None)
    model_info.pop("last_used_revision", None)
    file_path_value = model_info.get("file_path")
    if isinstance(file_path_value, str) and file_path_value.strip():
        model_info["path"] = file_path_value
    model_info.pop("file_path", None)
    encoded = row.get("raw_details")
    cached = (
        details_cache.get(encoded)
        if details_cache is not None and isinstance(encoded, str)
        else None
    )
    raw_details = copy_json_dict(cached) if cached is not None else safe_json_deserialize(encoded)
    if raw_details is not None and not isinstance(raw_details, dict):
        raise ValidationError(
            "models_catalog.raw_details must be a JSON object or null.",
            details={"universal_id": model_info.get("universal_id")},
        )
    if isinstance(raw_details, dict):
        if (
            populate_cache
            and cached is None
            and details_cache is not None
            and isinstance(encoded, str)
        ):
            details_cache[encoded] = copy_json_dict(raw_details)
        protected_keys = set(model_info.keys())
        protected_keys.add("provider_configuration")
        for key, value in raw_details.items():
            if isinstance(key, str):
                if key == "size":
                    continue
                if key in protected_keys:
                    continue
                model_info[key] = value
    model_info.pop("raw_details", None)
    capabilities_value = safe_json_deserialize(row.get("capabilities"), [])
    if not isinstance(capabilities_value, list):
        raise ValidationError(
            "models_catalog.capabilities must be a JSON list or null.",
            details={"universal_id": model_info.get("universal_id")},
        )
    model_info["capabilities"] = capabilities_value
    tags_value = safe_json_deserialize(row.get("tags"), [])
    if not isinstance(tags_value, list):
        raise ValidationError(
            "models_catalog.tags must be a JSON list or null.",
            details={"universal_id": model_info.get("universal_id")},
        )
    model_info["tags"] = tags_value
    overrides_value = safe_json_deserialize(row.get("openai_capabilities_overrides"), None)
    if overrides_value is None:
        model_info["openai_capabilities_overrides"] = None
    elif isinstance(overrides_value, dict):
        model_info["openai_capabilities_overrides"] = overrides_value or None
    else:
        raise ValidationError(
            "models_catalog.openai_capabilities_overrides must be a JSON object or null.",
            details={"universal_id": model_info.get("universal_id")},
        )
    model_info["source_model_id"] = require_source_model_id(model_info)
    return model_info


async def get_all_models_by_plugin_query(
    database: aiosqlite.Connection,
    plugin_name: str | None = None,
    provider_ids: tuple[str, ...] | None = None,
    details_cache: dict[str, JSONDict] | None = None,
) -> dict[str, dict[str, JSONDict]]:
    result: dict[str, dict[str, JSONDict]] = defaultdict(dict)
    query = f"""SELECT model.*, provider.revision AS provider_revision,
        {_PROVIDER_CONFIGURATION_SQL} FROM models_catalog AS model
        LEFT JOIN models_external_providers AS provider ON provider.id = model.provider_id"""
    rows: list[SQLiteRowDict]
    if plugin_name is None:
        rows = await query_to_dicts(database, query)
    elif provider_ids is None:
        rows = await query_to_dicts(
            database, f"{query} WHERE model.plugin_name = ?", (plugin_name,)
        )
    else:
        rows = []
        for start in range(0, len(provider_ids), SQLITE_BATCH_SIZE - 1):
            batch = provider_ids[start : start + SQLITE_BATCH_SIZE - 1]
            placeholders = ",".join("?" for _ in batch)
            rows.extend(
                await query_to_dicts(
                    database,
                    f"{query} WHERE model.plugin_name = ? AND model.provider_id IN ({placeholders})",
                    (plugin_name, *batch),
                )
            )
    for row in rows:
        stored_plugin = row.get("plugin_name")
        model_id = row.get("model_id")
        if isinstance(stored_plugin, str) and isinstance(model_id, str):
            formatted = format_model_info(row, details_cache=details_cache)
            if formatted is not None:
                result[stored_plugin][model_id] = formatted
    return dict(result)


async def get_model_info_query(
    database: aiosqlite.Connection,
    universal_id: str,
    details_cache: dict[str, JSONDict] | None = None,
) -> JSONDict | None:
    row = await query_one_to_dict(
        database,
        f"""SELECT model.*, provider.revision AS provider_revision,
        {_PROVIDER_CONFIGURATION_SQL} FROM models_catalog AS model
        LEFT JOIN models_external_providers AS provider ON provider.id = model.provider_id
        WHERE model.universal_id = ?""",
        (universal_id,),
    )
    return format_model_info(row, details_cache=details_cache)


async def get_models_info_query(
    database: aiosqlite.Connection,
    universal_ids: list[str],
    details_cache: dict[str, JSONDict] | None = None,
) -> dict[str, JSONDict]:
    if not universal_ids:
        return {}
    all_rows: list[SQLiteRowDict] = []
    for start in range(0, len(universal_ids), SQLITE_BATCH_SIZE):
        batch = universal_ids[start : start + SQLITE_BATCH_SIZE]
        placeholders = ",".join("?" for _ in batch)
        rows = await query_to_dicts(
            database,
            f"""SELECT model.*, plugin.state AS plugin_catalog_state,
            provider.revision AS provider_revision,
            {_PROVIDER_CONFIGURATION_SQL} FROM models_catalog AS model
            LEFT JOIN plugins_catalog AS plugin ON plugin.plugin_name = model.plugin_name
            LEFT JOIN models_external_providers AS provider ON provider.id = model.provider_id
            WHERE model.universal_id IN ({placeholders})""",
            tuple(batch),
        )
        all_rows.extend(rows)
    formatted_rows: dict[str, JSONDict] = {}
    for row in all_rows:
        universal_id_value = row.get("universal_id")
        if not isinstance(universal_id_value, str):
            continue
        formatted = format_model_info(row, details_cache=details_cache)
        if formatted:
            formatted_rows[universal_id_value] = formatted
    return formatted_rows


async def list_model_rows_query(
    database: aiosqlite.Connection,
    details_cache: dict[str, JSONDict] | None = None,
) -> list[JSONDict]:
    rows = await query_to_dicts(
        database,
        f"""SELECT model.*, plugin.state AS plugin_catalog_state,
        provider.revision AS provider_revision, {_PROVIDER_CONFIGURATION_SQL}
        FROM models_catalog AS model
        LEFT JOIN plugins_catalog AS plugin ON plugin.plugin_name = model.plugin_name
        LEFT JOIN models_external_providers AS provider ON provider.id = model.provider_id
        ORDER BY model.display_name""",
    )
    if details_cache is not None:
        current = {row.get("raw_details") for row in rows}
        for stale in details_cache.keys() - current:
            del details_cache[stale]
    return [
        formatted
        for row in rows
        if (formatted := format_model_info(row, details_cache=details_cache, populate_cache=True))
    ]


async def read_studio_image_catalog_rows_query(
    database: aiosqlite.Connection, pool_members: list[str]
) -> tuple[dict[str, JSONDict], set[str]]:
    rows = await query_to_dicts(
        database,
        """WITH candidates AS (
            SELECT model.*, plugin.state AS plugin_catalog_state,
                model.provider_id IS NULL AND (
                    json_type(model.raw_details, '$.local_image_execution') IS NOT NULL
                ) AS image_candidate
            FROM models_catalog AS model
            LEFT JOIN plugins_catalog AS plugin ON plugin.plugin_name = model.plugin_name
        )
        SELECT * FROM candidates
        WHERE image_candidate OR universal_id IN (SELECT value FROM json_each(?))""",
        (serialize_json_compact_stable(pool_members),),
    )
    models: dict[str, JSONDict] = {}
    non_image_members: set[str] = set()
    for row in rows:
        identity = row.get("universal_id")
        if not isinstance(identity, str) or not identity:
            continue
        if row.pop("image_candidate") == 1:
            if formatted := format_model_info(row):
                models[identity] = formatted
        else:
            non_image_members.add(identity)
    return models, non_image_members


async def get_latest_model_usage_query(
    database: aiosqlite.Connection,
) -> JSONDict | None:
    row = await query_one_to_dict(
        database,
        "SELECT universal_id, last_used_at_ms, last_used_revision AS revision FROM models_catalog WHERE last_used_revision > 0 ORDER BY last_used_revision DESC LIMIT 1",
    )
    return coerce_json_dict(row)
