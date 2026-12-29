"""SoAI - Local catalog identity and path supersession [backend/core/models/local_catalog.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os

from core.files.path_policy import is_same_path, iter_path_ancestors
from core.models.artifact_observation import model_discovery_artifact_id
from core.models.provider_backing import is_provider_backed_model
from core.types.json import JSONDict

__all__ = (
    "STORAGE_FINGERPRINT",
    "STORAGE_ROOT_ID",
    "canonical_replacements",
    "local_model_path",
    "superseded_path_record",
)

STORAGE_FINGERPRINT = "discovery_storage_fingerprint"
STORAGE_ROOT_ID = "discovery_storage_root_id"


def local_model_path(record: JSONDict) -> str | None:
    path = record.get("path") or record.get("file_path")
    if not isinstance(path, str) or not os.path.isabs(path) or is_provider_backed_model(record):
        return None
    return path


def superseded_path_record(
    candidate: JSONDict, previous: dict[str, JSONDict], root: str | None = None
) -> tuple[str, str] | None:
    path = local_model_path(candidate)
    if path is None or not previous:
        return None
    if root is None:
        root_id = candidate.get(STORAGE_ROOT_ID)
        if not isinstance(root_id, str):
            return None
        root = next(
            (
                parent
                for parent in iter_path_ancestors(path)
                if model_discovery_artifact_id(parent) == root_id
            ),
            None,
        )
        if root is None:
            return None
    relative = os.path.relpath(path, root).replace(os.sep, "/")
    record = previous.get(relative)
    if (
        record is None
        or candidate.get("source_model_id") in (relative, None)
        or record.get("source_model_id") != relative
    ):
        return None
    if (
        (prior_path := local_model_path(record)) is None
        or not is_same_path(path, prior_path)
        or not isinstance(identifier := record.get("universal_id"), str)
        or record.get(STORAGE_FINGERPRINT) not in (None, candidate.get(STORAGE_FINGERPRINT))
    ):
        return None
    return relative, identifier


def canonical_replacements(records: list[JSONDict]) -> dict[str, str]:
    inactive: dict[str, dict[str, JSONDict]] = {}
    for record in records:
        plugin, model_id = record.get("plugin"), record.get("model_id")
        if (
            record.get("status") == "inactive_plugin_error"
            and isinstance(plugin, str)
            and isinstance(model_id, str)
        ):
            if plugin not in inactive:
                inactive[plugin] = {}
            inactive[plugin][model_id] = record
    if not inactive:
        return {}
    replacements: dict[str, str] = {}
    for record in records:
        plugin, identifier = record.get("plugin"), record.get("universal_id")
        if (
            isinstance(plugin, str)
            and isinstance(identifier, str)
            and record.get("status") == "active"
            and (prior := superseded_path_record(record, inactive.get(plugin, {}))) is not None
        ):
            replacements[identifier] = prior[1]
    return replacements
