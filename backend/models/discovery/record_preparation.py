"""SoAI - Model record fingerprinting and upsert preparation [backend/models/discovery/record_preparation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
from collections import defaultdict
from dataclasses import replace
from typing import TYPE_CHECKING, TypedDict

from core.errors.exceptions import StateError, ValidationError
from core.models.artifact_observation import compact_model_artifact_record
from core.models.context_window import extract_context_window_tokens_from_metadata
from core.models.discovery_snapshot import ModelDiscoverySnapshot
from core.models.model_info_fields import MODEL_USAGE_FIELDS
from core.models.provider_backing import get_model_provider_id
from core.models.source_identifier import resolve_source_model_id
from core.models.universal_id import generate_universal_id
from core.serialization.json import serialize_json_compact_stable_strict
from core.timing.epoch import epoch_ms
from models.discovery.provider_bounded_execution import ProviderCatalogDiscovery
from models.discovery.reconciliation import model_slot_occupant

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from models.discovery.provider_bounded_execution import PluginDiscoveryResult

__all__ = (
    "IndexedModelCandidates",
    "PreparedModelUpserts",
    "index_model_candidates",
    "model_fingerprint_records",
    "prepare_model_upserts",
    "reconcile_discovery_identity_scopes",
)


def model_fingerprint_records(records: list[JSONDict]) -> str | None:
    if not records:
        return None
    volatile_keys = MODEL_USAGE_FIELDS | {
        "last_discovered_at_ms",
        "plugin_name",
        "file_path",
    }
    fingerprints: list[str] = []
    for record in records:
        filtered: JSONDict = {
            key: value for key, value in record.items() if key not in volatile_keys
        }
        plugin_name = record.get("plugin_name", record.get("plugin"))
        if plugin_name is not None:
            filtered["plugin"] = plugin_name
        file_path = record.get("file_path", record.get("path"))
        if file_path is not None:
            filtered["path"] = file_path
        universal_id = record.get("universal_id")
        if not isinstance(universal_id, str) or not universal_id:
            raise ValidationError("Model record is missing universal_id.")
        payload = serialize_json_compact_stable_strict(filtered)
        fingerprints.append(f"{universal_id}:{hashlib.sha256(payload.encode('utf-8')).hexdigest()}")
    return "|".join(sorted(fingerprints))


class PreparedModelUpserts(TypedDict):
    models_to_upsert: list[JSONDict]
    added_universal_ids: list[str]
    all_discovered_universal_ids_by_plugin: dict[str, set[str]]


class IndexedModelCandidates(TypedDict):
    candidate_records_by_universal_id: dict[str, JSONDict]
    all_discovered_universal_ids_by_plugin: dict[str, set[str]]


def _index_existing_provider_model_ids(
    models: dict[str, JSONDict],
) -> dict[tuple[str, str], str]:
    universal_ids: dict[tuple[str, str], str] = {}
    for record in models.values():
        provider_id = get_model_provider_id(record)
        if provider_id is None:
            continue
        source_model_id = resolve_source_model_id(record)
        universal_id = record.get("universal_id")
        if not source_model_id or not isinstance(universal_id, str) or not universal_id:
            raise ValidationError("Stored provider model is missing its source identity.")
        identity = (provider_id, source_model_id)
        if identity in universal_ids:
            raise ValidationError("Stored provider models have duplicate source identities.")
        universal_ids[identity] = universal_id
    return universal_ids


def index_model_candidates(
    discovered_data: dict[str, PluginDiscoveryResult],
    existing_models_by_plugin: dict[str, dict[str, JSONDict]] | None = None,
) -> IndexedModelCandidates:
    candidate_records_by_universal_id: dict[str, JSONDict] = {}
    all_discovered_universal_ids_by_plugin: dict[str, set[str]] = defaultdict(set)
    discovery_timestamp_ms = int(epoch_ms())
    for plugin_name, discovery_result in discovered_data.items():
        models = (
            discovery_result.models
            if isinstance(discovery_result, ProviderCatalogDiscovery | ModelDiscoverySnapshot)
            else discovery_result
        )
        if not isinstance(models, dict):
            continue
        if isinstance(discovery_result, ProviderCatalogDiscovery | ModelDiscoverySnapshot):
            all_discovered_universal_ids_by_plugin[plugin_name] = set()
        existing_provider_model_ids = _index_existing_provider_model_ids(
            existing_models_by_plugin.get(plugin_name, {}) if existing_models_by_plugin else {}
        )
        for model_id, data in models.items():
            source_model_id = resolve_source_model_id(data)
            if not source_model_id:
                raise ValidationError(
                    "Discovered model is missing required field 'source_model_id'.",
                    details={"plugin_name": plugin_name, "model_id": model_id},
                )
            provider_id = get_model_provider_id(data)
            if data.get("provider_id") is not None and provider_id is None:
                raise ValidationError("Discovered model has an invalid provider_id.")
            universal_id = (
                existing_provider_model_ids.get((provider_id, source_model_id))
                if provider_id
                else None
            )
            if universal_id is None:
                universal_id = generate_universal_id(
                    plugin_name, source_model_id, provider_id=provider_id
                )
            if not universal_id:
                raise ValidationError(
                    "Failed to generate universal_id for discovered model.",
                    details={
                        "plugin_name": plugin_name,
                        "model_id": model_id,
                        "source_model_id": source_model_id,
                    },
                )
            if universal_id in candidate_records_by_universal_id:
                raise ValidationError(
                    "Discovery returned duplicate model source identities.",
                    details={
                        "plugin_name": plugin_name,
                        "model_id": model_id,
                        "source_model_id": source_model_id,
                        "universal_id": universal_id,
                    },
                )
            all_discovered_universal_ids_by_plugin[plugin_name].add(universal_id)
            filtered_data = {
                key: value
                for key, value in compact_model_artifact_record(data).items()
                if key not in {"source_model_id", "soai_model_parameters"}
            }
            new_record = {
                **filtered_data,
                "plugin_name": plugin_name,
                "model_id": model_id,
                "source_model_id": source_model_id,
                "universal_id": universal_id,
                "last_discovered_at_ms": discovery_timestamp_ms,
            }
            if "context_window_tokens" not in new_record:
                context_window_tokens = extract_context_window_tokens_from_metadata(data)
                if context_window_tokens is not None:
                    new_record["context_window_tokens"] = context_window_tokens
            candidate_records_by_universal_id[universal_id] = new_record
        if isinstance(discovery_result, ModelDiscoverySnapshot) and existing_models_by_plugin:
            existing_plugin_models = existing_models_by_plugin.get(plugin_name, {})
            for model_id in discovery_result.retained_model_ids:
                retained_record = existing_plugin_models.get(model_id)
                if retained_record is not None:
                    retained_id = retained_record.get("universal_id")
                    if isinstance(retained_id, str):
                        all_discovered_universal_ids_by_plugin[plugin_name].add(retained_id)
    return {
        "candidate_records_by_universal_id": candidate_records_by_universal_id,
        "all_discovered_universal_ids_by_plugin": all_discovered_universal_ids_by_plugin,
    }


def prepare_model_upserts(
    indexed_candidates: IndexedModelCandidates,
    existing_models_by_plugin: dict[str, dict[str, JSONDict]],
    *,
    replacing: set[str] | None = None,
) -> PreparedModelUpserts:
    existing_by_universal_id: dict[str, JSONDict] = {}
    for models in existing_models_by_plugin.values():
        for stored_record in models.values():
            universal_id = stored_record.get("universal_id")
            if isinstance(universal_id, str) and universal_id:
                existing_by_universal_id[universal_id] = stored_record
    models_to_upsert: list[JSONDict] = []
    added_universal_ids: list[str] = []
    preserved_fields = (
        "created_at_ms",
        "description",
        "display_name",
        "is_enabled",
        "last_used_at_ms",
        "openai_capabilities_overrides",
        "parameter_version",
        "request_count",
    )
    for candidate_record in indexed_candidates["candidate_records_by_universal_id"].values():
        occupant = model_slot_occupant(candidate_record, existing_models_by_plugin)
        if occupant is not None and (replacing is None or occupant not in replacing):
            continue
        universal_id_value = candidate_record.get("universal_id")
        if not isinstance(universal_id_value, str) or not universal_id_value:
            raise ValidationError("Indexed model candidate is missing universal_id.")
        authoritative_record = existing_by_universal_id.get(universal_id_value)
        if authoritative_record is None:
            added_universal_ids.append(universal_id_value)
            models_to_upsert.append(candidate_record)
            continue
        if get_model_provider_id(authoritative_record) != get_model_provider_id(candidate_record):
            raise ValidationError("Discovered model ID belongs to a different provider identity.")
        merged_record = {**authoritative_record, **candidate_record, "status": "active"}
        for field_name in (
            "soai_model_parameters",
            "instruction_text_execution",
            "speech_model_aliases",
            "image_request_support",
            "local_image_execution",
            "image_descriptor",
            "image_quantization",
            "image_quantization_issue",
            "execution_concurrency_limit",
        ):
            if field_name not in candidate_record:
                merged_record.pop(field_name, None)
        for field_name in preserved_fields:
            if field_name in authoritative_record:
                merged_record[field_name] = authoritative_record[field_name]
        if model_fingerprint_records([merged_record]) != model_fingerprint_records(
            [authoritative_record]
        ):
            models_to_upsert.append(merged_record)
    return {
        "models_to_upsert": models_to_upsert,
        "added_universal_ids": added_universal_ids,
        "all_discovered_universal_ids_by_plugin": indexed_candidates[
            "all_discovered_universal_ids_by_plugin"
        ],
    }


def reconcile_discovery_identity_scopes(
    discovered_data: dict[str, PluginDiscoveryResult],
    initial_candidates: IndexedModelCandidates,
    authoritative_candidates: IndexedModelCandidates,
    existing_models: dict[str, dict[str, JSONDict]],
    authoritative_models: dict[str, dict[str, JSONDict]],
    lock_universal_ids: set[str],
    authoritative_removals: list[str],
) -> tuple[dict[str, PluginDiscoveryResult], set[str], dict[str, dict[str, str]]]:
    initial_ids = {
        (
            record["plugin_name"],
            get_model_provider_id(record),
            record["source_model_id"],
        ): universal_id
        for universal_id, record in initial_candidates["candidate_records_by_universal_id"].items()
    }
    initial_by_id = {
        str(record["universal_id"]): record
        for records in existing_models.values()
        for record in records.values()
    }
    authoritative_by_id = {
        str(record["universal_id"]): record
        for records in authoritative_models.values()
        for record in records.values()
    }
    authoritative_plugins = {
        str(record["universal_id"]): plugin_name
        for plugin_name, records in authoritative_models.items()
        for record in records.values()
    }
    changed_scopes: list[tuple[str, str | None]] = []
    for universal_id, record in authoritative_candidates[
        "candidate_records_by_universal_id"
    ].items():
        plugin_name = str(record["plugin_name"])
        provider_id = get_model_provider_id(record)
        previous_id = initial_ids.get((plugin_name, provider_id, record["source_model_id"]))
        stored = authoritative_by_id.get(universal_id)
        if (
            previous_id != universal_id
            or universal_id not in lock_universal_ids
            or (stored is not None and get_model_provider_id(stored) != provider_id)
        ):
            changed_scopes.append((plugin_name, provider_id))
    for universal_id in set(authoritative_removals) - lock_universal_ids:
        record = authoritative_by_id[universal_id]
        provider_id = get_model_provider_id(
            initial_by_id.get(universal_id, {})
        ) or get_model_provider_id(record)
        changed_scopes.append((authoritative_plugins[universal_id], provider_id))
    rejected: dict[str, set[str]] = defaultdict(set)
    for plugin_name, provider_id in changed_scopes:
        if provider_id is None or not isinstance(
            discovered_data.get(plugin_name), ModelDiscoverySnapshot
        ):
            raise StateError(
                "Model source identities changed while acquiring discovery reconciliation locks.",
                operation="models.discovery.update_discovered_models_in_db",
            )
        rejected[plugin_name].add(provider_id)
    if not rejected:
        return discovered_data, set(), {}
    filtered = dict(discovered_data)
    superseded: dict[str, dict[str, str]] = {}
    for plugin_name, provider_ids in rejected.items():
        snapshot = discovered_data[plugin_name]
        if isinstance(snapshot, ModelDiscoverySnapshot):
            fingerprints = snapshot.provider_configuration_fingerprints
            superseded[plugin_name] = {
                provider: fingerprints[provider] for provider in fingerprints.keys() & provider_ids
            }
            filtered[plugin_name] = replace(
                snapshot,
                models={
                    model_id: record
                    for model_id, record in snapshot.models.items()
                    if get_model_provider_id(record) not in provider_ids
                },
                provider_configuration_fingerprints={
                    provider_id: fingerprint
                    for provider_id, fingerprint in fingerprints.items()
                    if provider_id not in provider_ids
                },
            )
    excluded_ids = {
        str(record["universal_id"])
        for catalog in (existing_models, authoritative_models)
        for plugin_name, records in catalog.items()
        for record in records.values()
        if get_model_provider_id(record) in rejected.get(plugin_name, set())
    }
    return filtered, excluded_ids, superseded
