"""SoAI - Atomic provider-guarded discovery reconciliation [backend/database/repositories/models/discovery_commit.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.database.model_discovery_mutations import ModelDiscoveryCommitOutcome
from core.errors.exceptions import ValidationError
from core.models.provider_backing import get_model_provider_id
from core.types.json import JSONDict
from database.core.data_conversions import SQLITE_BATCH_SIZE
from database.core.query_execution import sync_fetch_all_as_dicts, sync_fetch_one_as_dict
from database.repositories.models.catalog_mutations import (
    sync_delete_models_by_universal_ids,
    sync_set_model_status_for_ids,
)
from database.repositories.models.catalog_upsert import sync_upsert_models
from database.repositories.models.initial_setup import sync_complete_initial_model_setup
from database.repositories.plugins.provider_configuration import provider_configuration_fingerprint
from database.repositories.row_formatting import format_row
from database.repositories.tasks.model_discovery import (
    sync_check_discovery_admission,
    sync_record_discovery_admissions,
)

__all__ = ("sync_reconcile_model_discovery",)


def sync_reconcile_model_discovery(
    connection: sqlite3.Connection,
    models: list[JSONDict],
    removal_provider_ids: dict[str, str | None],
    provider_configuration_fingerprints: dict[str, str],
    discovery_task_id: str | None = None,
    invalid_universal_ids: tuple[str, ...] = (),
) -> ModelDiscoveryCommitOutcome:
    if discovery_task_id is not None and not sync_check_discovery_admission(
        connection, discovery_task_id
    ):
        return ModelDiscoveryCommitOutcome((), (), (), cancelled=True)
    superseded: set[str] = set()
    for provider_id, fingerprint in provider_configuration_fingerprints.items():
        configuration = format_row(
            sync_fetch_one_as_dict(
                connection.execute(
                    "SELECT * FROM models_external_providers WHERE id = ?", (provider_id,)
                )
            )
        )
        if (
            configuration is None
            or provider_configuration_fingerprint(configuration) != fingerprint
        ):
            superseded.add(provider_id)
    committed: list[JSONDict] = []
    committed_ids: list[str] = []
    for model in models:
        universal_id = model.get("universal_id")
        if not isinstance(universal_id, str) or not universal_id:
            raise ValidationError("Discovered model is missing universal_id.")
        if get_model_provider_id(model) in superseded:
            continue
        committed.append(model)
        committed_ids.append(universal_id)
    removals: list[str] = []
    for universal_id, removal_provider_id in removal_provider_ids.items():
        if removal_provider_id in superseded:
            continue
        row = sync_fetch_one_as_dict(
            connection.execute(
                "SELECT provider_id FROM models_catalog WHERE universal_id = ?", (universal_id,)
            )
        )
        if row is not None:
            removals.append(universal_id)
    previous_ids: set[str] = set()
    for offset in range(0, len(committed_ids), SQLITE_BATCH_SIZE):
        identifiers = committed_ids[offset : offset + SQLITE_BATCH_SIZE]
        placeholders = ",".join("?" for _identifier in identifiers)
        for row in sync_fetch_all_as_dicts(
            connection.execute(
                f"SELECT universal_id FROM models_catalog WHERE universal_id IN ({placeholders})",
                identifiers,
            )
        ):
            identifier = row.get("universal_id")
            if isinstance(identifier, str):
                previous_ids.add(identifier)
    sync_delete_models_by_universal_ids(connection, removals)
    persisted_ids = sync_upsert_models(connection, committed)
    if persisted_ids:
        sync_complete_initial_model_setup(connection)
    invalid_ids = sorted(set(invalid_universal_ids).difference(persisted_ids, removals))
    deactivated = sync_set_model_status_for_ids(connection, invalid_ids, "inactive_plugin_error")
    added_ids = tuple(identifier for identifier in persisted_ids if identifier not in previous_ids)
    if discovery_task_id is not None:
        sync_record_discovery_admissions(
            connection, discovery_task_id, added_ids, tuple(removals + deactivated)
        )
    return ModelDiscoveryCommitOutcome(
        persisted_ids,
        tuple(removals),
        tuple(sorted(superseded)),
        added_ids,
        tuple(deactivated),
    )
