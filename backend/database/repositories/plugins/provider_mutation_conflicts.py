"""SoAI - Provider mutation uniqueness conflicts [backend/database/repositories/plugins/provider_mutation_conflicts.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from database.core.sqlite_values import SQLiteValue

__all__ = ("read_provider_conflict_revision", "read_provider_revision")


def read_provider_revision(
    connection: sqlite3.Connection,
    *,
    plugin_name: str,
    provider_id: str,
) -> int | None:
    row = connection.execute(
        "SELECT revision FROM models_external_providers WHERE id = ? AND plugin_name = ?",
        (provider_id, plugin_name),
    ).fetchone()
    return row["revision"] if row is not None else None


def read_provider_conflict_revision(
    connection: sqlite3.Connection,
    *,
    plugin_name: str,
    provider_id: str,
    normalized_fields: dict[str, SQLiteValue],
    include_same_id: bool,
) -> int | None:
    canonical_name = normalized_fields.get("canonical_name")
    if canonical_name is None and not include_same_id:
        return None
    scoped_conflict = "(plugin_name = ? AND canonical_name = ?)"
    if include_same_id:
        query = f"SELECT revision FROM models_external_providers WHERE id = ? OR {scoped_conflict}"
    else:
        query = (
            f"SELECT revision FROM models_external_providers WHERE id != ? AND {scoped_conflict}"
        )
    row = connection.execute(query, (provider_id, plugin_name, canonical_name)).fetchone()
    return row["revision"] if row is not None else None
