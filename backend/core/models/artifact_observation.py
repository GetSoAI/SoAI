"""SoAI - Identity-bound model artifact observations [backend/core/models/artifact_observation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
import os
from collections.abc import Mapping
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.files.file_identity import FileIdentity
from core.filesystem.directory_walk import raise_directory_walk_error
from core.models.capability_inspection import (
    model_capability_inspection_fingerprint,
    read_cached_model_capability_inspection,
)
from core.platform.os import is_windows
from core.types.json import JSONDict, JSONValue
from core.validation.strings import coerce_optional_trimmed_str

if TYPE_CHECKING:
    from core.models.protocols import ArtifactInvalidationContextProtocol

__all__ = (
    "capture_model_artifact_observation",
    "compact_model_artifact_record",
    "index_model_artifact_records",
    "model_discovery_artifact_id",
    "model_record_artifact_id",
    "read_cached_model_artifact",
    "model_artifact_observation_metadata",
)


def model_discovery_artifact_id(path: str) -> str:
    normalized = os.path.normcase(os.path.abspath(path))
    return hashlib.sha256(os.fsencode(normalized)).hexdigest()


def model_record_artifact_id(record: JSONDict) -> str | None:
    bound_id = coerce_optional_trimmed_str(record.get("discovery_artifact_id"))
    if bound_id is not None:
        return bound_id
    path = record.get("path") or record.get("file_path")
    return model_discovery_artifact_id(path) if isinstance(path, str) and path else None


def capture_model_artifact_observation(
    directory_path: str,
    *,
    inspection_identity: str,
    allow_file_symlinks: bool = False,
) -> JSONDict:
    root = os.path.abspath(directory_path)
    root_identity = FileIdentity.from_stat(os.stat(root, follow_symlinks=False))
    if not root_identity.is_directory:
        raise ValidationError("The model directory is unavailable or is a symbolic link.")
    entries: JSONDict = {}
    for current_path, directories, filenames in os.walk(
        root, followlinks=False, onerror=raise_directory_walk_error
    ):
        for name in sorted(directories + filenames):
            path = os.path.join(current_path, name)
            relative = os.path.relpath(path, root).replace(os.sep, "/")
            identity = FileIdentity.from_stat(os.stat(path, follow_symlinks=False))
            record: JSONDict = {"entry": identity.to_dict()}
            if allow_file_symlinks and os.path.islink(path) and os.path.isfile(path):
                record["target"] = FileIdentity.from_stat(os.stat(path)).to_dict()
            entries[relative] = record
    current_identity = FileIdentity.from_stat(os.stat(root, follow_symlinks=False))
    if not root_identity.matches_descriptor_snapshot(current_identity):
        raise ValidationError("The model directory changed during inspection. Retry discovery.")
    return {
        "artifact_id": model_discovery_artifact_id(root),
        "inspection_identity": inspection_identity,
        "root": root_identity.to_dict(),
        "entries": entries,
        "fingerprint": model_capability_inspection_fingerprint(entries),
    }


def index_model_artifact_records(
    models: Mapping[str, JSONDict],
) -> dict[str, tuple[str, JSONDict]]:
    indexed: dict[str, tuple[str, JSONDict]] = {}
    for model_id, record in models.items():
        path = record.get("path") or record.get("file_path")
        if isinstance(path, str) and path:
            indexed[os.path.normcase(os.path.abspath(path))] = (model_id, record)
    return indexed


def _observation_identity(observation: JSONValue) -> JSONValue:
    if not isinstance(observation, dict) or "entries" not in observation:
        return observation
    return {name: value for name, value in observation.items() if name != "entries"}


def compact_model_artifact_record(record: JSONDict) -> JSONDict:
    observation = record.get("artifact_observation")
    identity = _observation_identity(observation)
    return record if identity is observation else {**record, "artifact_observation": identity}


def read_cached_model_artifact(
    record: JSONDict | None,
    observation: JSONDict,
    *,
    discovery_context: ArtifactInvalidationContextProtocol | None = None,
) -> JSONDict | None:
    if (
        record is None
        or discovery_context is None
        or is_windows()
        or record.get("status", "active") != "active"
    ):
        return None
    path = record.get("path") or record.get("file_path")
    if not isinstance(path, str) or not path or discovery_context.artifact_is_invalidated(path):
        return None
    compact = compact_model_artifact_record(record)
    if compact.get("artifact_observation") != _observation_identity(observation):
        return None
    inspection = record.get("capability_inspection")
    if not isinstance(inspection, dict):
        return None
    fingerprint = inspection.get("input_fingerprint")
    if not isinstance(fingerprint, str):
        return None
    profile = read_cached_model_capability_inspection(record, fingerprint, include_pending=True)
    if profile is None:
        return None
    return {**record, **profile}


def model_artifact_observation_metadata(
    observation: JSONDict, *, relative_files: tuple[str, ...] | None = None
) -> tuple[int, float]:
    entries = observation.get("entries")
    if not isinstance(entries, dict):
        raise ValidationError("Model artifact observation entries are invalid.")
    total_size = 0
    modified_ns = (
        FileIdentity.from_dict(observation.get("root")).modified_ns if relative_files is None else 0
    )
    selected = (
        entries.values()
        if relative_files is None
        else (entries.get(path) for path in relative_files)
    )
    for entry in selected:
        if not isinstance(entry, dict):
            raise ValidationError("Model artifact observation entry is invalid.")
        identity = FileIdentity.from_dict(entry.get("target", entry.get("entry")))
        if identity.is_regular_file:
            total_size += identity.size
            modified_ns = max(modified_ns, identity.modified_ns)
    return total_size, modified_ns / 1_000_000_000
