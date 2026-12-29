"""SoAI - Verified storage ownership for local model reconciliation [backend/models/discovery/storage_authority.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from collections.abc import Collection
from dataclasses import replace

from core.files.path_policy import iter_path_ancestors
from core.models.artifact_observation import model_discovery_artifact_id
from core.models.discovery_snapshot import ModelDiscoverySnapshot
from core.models.local_catalog import (
    STORAGE_FINGERPRINT,
    STORAGE_ROOT_ID,
    local_model_path,
    superseded_path_record,
)
from core.models.provider_backing import is_provider_backed_model
from core.types.json import JSONDict

__all__ = (
    "configured_storage_root",
    "corroborated_legacy_roots",
    "guard_scanned_model_storage",
    "normalize_storage_witnesses",
    "scanned_storage_owns_model",
    "stamp_storage_model",
    "storage_root_was_removed",
)

_STORAGE_LEGACY_ANCHOR = "discovery_storage_legacy_anchor"


def configured_storage_root(record: JSONDict, configured: Collection[str]) -> str | None:
    path = local_model_path(record)
    if path is None:
        return None
    return next((parent for parent in iter_path_ancestors(path) if parent in configured), None)


def scanned_storage_owns_model(
    roots: dict[str, str], root: str, record: JSONDict, legacy_roots: set[str]
) -> bool:
    fingerprint = record.get(STORAGE_FINGERPRINT)
    return root in roots and (
        roots[root] == fingerprint or root in legacy_roots and _is_legacy_storage_record(record)
    )


def _is_legacy_storage_record(record: JSONDict) -> bool:
    return record.get(STORAGE_FINGERPRINT) is None and record.get(STORAGE_ROOT_ID) is None


def _same_legacy_artifact(previous: JSONDict, current: JSONDict) -> bool:
    if not _is_legacy_storage_record(previous):
        return False
    previous_path, current_path = local_model_path(previous), local_model_path(current)
    source_id = previous.get("source_model_id")
    return (
        previous_path is not None
        and current_path is not None
        and os.path.normcase(os.path.normpath(previous_path))
        == os.path.normcase(os.path.normpath(current_path))
        and isinstance(source_id, str)
        and source_id == current.get("source_model_id")
        and all(
            previous.get(field) is None
            or current.get(field) is None
            or previous[field] == current[field]
            for field in ("content_hash", "size_bytes")
        )
    )


def corroborated_legacy_roots(
    models: dict[str, JSONDict],
    previous: dict[str, JSONDict],
    roots: dict[str, str],
    configured: Collection[str],
) -> set[str]:
    if not any(_is_legacy_storage_record(record) for record in previous.values()):
        return set()
    confirmed = {
        root
        for record in previous.values()
        if (root := configured_storage_root(record, configured)) is not None
        and root in roots
        and record.get(_STORAGE_LEGACY_ANCHOR) == roots[root]
    }
    for model_id, candidate in models.items():
        prior = previous.get(model_id)
        if prior is None:
            continue
        root = configured_storage_root(prior, configured)
        if (
            root is not None
            and root in roots
            and root not in confirmed
            and _same_legacy_artifact(prior, candidate)
        ):
            confirmed.add(root)
    return confirmed


def storage_root_was_removed(
    configured: Collection[str], configured_identities: set[str], record: JSONDict
) -> bool:
    if local_model_path(record) is None:
        return False
    previous_root = record.get(STORAGE_ROOT_ID)
    current_root = configured_storage_root(record, configured)
    if isinstance(previous_root, str):
        return previous_root not in configured_identities and (
            current_root is None
            or all(
                model_discovery_artifact_id(parent) != previous_root
                for parent in iter_path_ancestors(current_root)
            )
        )
    return current_root is None


def normalize_storage_witnesses(witnesses: dict[str, str]) -> dict[str, str]:
    return {
        os.path.normcase(os.path.abspath(path)): fingerprint
        for path, fingerprint in witnesses.items()
    }


def stamp_storage_model(
    record: JSONDict, root: str, fingerprint: str, previous: JSONDict | None
) -> JSONDict:
    stamped = {
        **record,
        STORAGE_FINGERPRINT: fingerprint,
        STORAGE_ROOT_ID: model_discovery_artifact_id(root),
    }
    if previous is not None and (
        previous.get(_STORAGE_LEGACY_ANCHOR) == fingerprint
        or _same_legacy_artifact(previous, record)
    ):
        stamped[_STORAGE_LEGACY_ANCHOR] = fingerprint
    else:
        stamped.pop(_STORAGE_LEGACY_ANCHOR, None)
    return stamped


def guard_scanned_model_storage(
    snapshot: ModelDiscoverySnapshot,
    previous: dict[str, JSONDict],
    *,
    baseline: dict[str, JSONDict] | None = None,
) -> ModelDiscoverySnapshot:
    if snapshot.storage_root_fingerprints is None:
        return snapshot
    roots = normalize_storage_witnesses(snapshot.storage_root_fingerprints)
    configured = (
        set(snapshot.configured_storage_roots)
        if snapshot.configured_storage_roots is not None
        else set(roots)
    )
    configured_ids = {model_discovery_artifact_id(path) for path in configured}
    before_scan = previous if baseline is None else baseline
    retained = set(snapshot.retained_model_ids)
    models: dict[str, JSONDict] = {}
    for model_id, record in snapshot.models.items():
        root = configured_storage_root(record, configured)
        if root is not None and root in roots:
            models[model_id] = stamp_storage_model(
                record, root, roots[root], before_scan.get(model_id)
            )
            prior = superseded_path_record(models[model_id], previous, root)
            if prior is not None and prior[0] not in snapshot.models:
                retained.add(prior[0])
        elif is_provider_backed_model(record):
            models[model_id] = record
    unavailable: set[str] = set()
    legacy_roots = corroborated_legacy_roots(models, before_scan, roots, configured)
    for model_id, record in previous.items():
        if local_model_path(record) is None:
            continue
        if (
            snapshot.configured_storage_roots is not None
            and roots
            and storage_root_was_removed(configured, configured_ids, record)
        ):
            continue
        root = configured_storage_root(record, configured)
        if root is not None and root in roots:
            candidate = models.get(model_id)
            if (
                (
                    candidate is not None
                    and candidate.get("source_model_id") == record.get("source_model_id")
                )
                or model_id in retained
                or scanned_storage_owns_model(roots, root, record, legacy_roots)
            ):
                continue
        retained.add(model_id)
        models.pop(model_id, None)
        identifier = record.get("universal_id")
        if isinstance(identifier, str):
            unavailable.add(identifier)
    return replace(
        snapshot,
        models=models,
        scanned_roots=tuple(sorted(roots)),
        storage_root_fingerprints=roots,
        inventory_complete=snapshot.inventory_complete and not unavailable,
        retained_model_ids=tuple(sorted(retained)),
        invalid_universal_ids=tuple(sorted(unavailable.union(snapshot.invalid_universal_ids))),
    )
