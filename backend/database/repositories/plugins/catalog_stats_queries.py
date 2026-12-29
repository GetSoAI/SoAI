"""SoAI - Database plugin catalog stats queries [backend/database/repositories/plugins/catalog_stats_queries.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

import aiosqlite

from core.models.local_catalog import STORAGE_FINGERPRINT, STORAGE_ROOT_ID, canonical_replacements
from core.types.json_value import coerce_json_dict
from database.core.json_codec import safe_json_deserialize_required_list
from database.core.query_execution import query_to_dicts

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("get_stats_for_plugins_query",)


async def get_stats_for_plugins_query(
    database: aiosqlite.Connection,
    plugin_names: list[str],
) -> list[JSONDict]:
    if not plugin_names:
        return []
    placeholders = ", ".join(["?"] * len(plugin_names))
    query = f"""
        SELECT plugin_name AS plugin_name, COUNT(*) AS model_count, 0 AS provider_count,
            json_group_array(json_object(
                'plugin', plugin_name, 'universal_id', universal_id, 'model_id', model_id,
                'source_model_id', source_model_id, 'status', status,
                'path', CASE WHEN trim(file_path) != '' THEN file_path
                    ELSE json_extract(raw_details, '$.path') END,
                'file_path', json_extract(raw_details, '$.file_path'),
                '{STORAGE_ROOT_ID}', json_extract(raw_details, '$.{STORAGE_ROOT_ID}'),
                '{STORAGE_FINGERPRINT}', json_extract(raw_details, '$.{STORAGE_FINGERPRINT}')
            )) FILTER (WHERE provider_id IS NULL AND plugin_name IN (
                SELECT plugin_name FROM models_catalog WHERE status = 'inactive_plugin_error'
            )) AS local_records
        FROM models_catalog
        WHERE plugin_name IN ({placeholders})
        GROUP BY plugin_name
        UNION ALL
        SELECT plugin_name AS plugin_name, 0 AS model_count, COUNT(*) AS provider_count, NULL AS local_records
        FROM models_external_providers
        WHERE plugin_name IN ({placeholders})
        GROUP BY plugin_name
    """
    args = tuple(plugin_names + plugin_names)
    rows = await query_to_dicts(database, query, args)
    results: list[JSONDict] = []
    for row in rows:
        encoded = row.pop("local_records", None)
        count = row.get("model_count")
        if encoded and encoded != "[]" and isinstance(count, int):
            records = safe_json_deserialize_required_list(
                encoded, error_message="Invalid local catalog statistics."
            )
            replacements = canonical_replacements(
                [record for record in records if isinstance(record, dict)]
            )
            row["model_count"] = count - len(set(replacements.values()))
        results.append(coerce_json_dict(row) or {})
    return results
