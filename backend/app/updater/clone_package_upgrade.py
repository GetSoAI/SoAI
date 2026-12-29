"""SoAI - Committed plugin clone ownership across installation copies [backend/app/updater/clone_package_upgrade.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from dataclasses import dataclass

from app.backup.restore_destinations import ensure_restore_destination_is_safe
from core.database.clone_requests import CloneArtifactRecord
from core.errors.exceptions import StateError
from core.mutations.identifiers import require_mutation_request_id
from core.plugins.file_suffixes import PLUGIN_FILE_SUFFIX
from core.plugins.portable_identifiers import require_portable_plugin_identifier
from core.sqlite.connections import connect_existing_sqlite_file
from database.repositories.plugins.clone_committed_transactions import (
    sync_require_committed_clone_package,
)
from database.repositories.plugins.clone_transactions import sync_list_clone_artifacts
from plugins.clone.clone_committed_cleanup import release_committed_clone_artifact_markers
from plugins.clone.clone_committed_integrity import require_committed_clone_journal
from plugins.clone.file_artifact_identity import (
    file_artifact_identity_matches,
    read_file_artifact_identity,
)
from plugins.clone.ownership_marker import (
    OwnershipMarker,
    artifact_ownership_marker_path,
    replace_ownership_marker,
    require_ownership_marker,
)
from plugins.clone.ownership_marker_builders import build_published_file_marker

__all__ = ("finalize_clone_package_publications",)


@dataclass(frozen=True, slots=True)
class _PackagePublication:
    artifact: CloneArtifactRecord
    marker: OwnershipMarker
    current: OwnershipMarker


def _inspect_package(
    connection: sqlite3.Connection,
    directory: str,
    plugin_name: str,
    retained_directory: str | None,
) -> _PackagePublication:
    require_portable_plugin_identifier(plugin_name, field_name="plugin_name")
    filename = plugin_name + PLUGIN_FILE_SUFFIX
    path = os.path.join(directory, filename)
    identity = read_file_artifact_identity(path)
    task_id = require_mutation_request_id(
        sync_require_committed_clone_package(connection, plugin_name, identity.sha256_hex)
    )
    artifacts = sync_list_clone_artifacts(connection, task_id)
    require_committed_clone_journal(artifacts)
    packages = [item for item in artifacts if item.artifact_type == "plugin_package"]
    if len(packages) != 1 or os.path.normcase(packages[0].final_path) != os.path.normcase(path):
        raise StateError("Committed clone package path does not match the upgrade destination.")
    marker = require_ownership_marker(
        artifact_ownership_marker_path(path), task_id, "file", require_published=True
    )
    current = build_published_file_marker(
        task_id,
        device=identity.device,
        inode=identity.inode,
        size_bytes=identity.size_bytes,
        sha256_hex=identity.sha256_hex,
    )
    if retained_directory is None:
        if marker != current:
            raise StateError("Committed clone package identity changed before upgrade.")
        return _PackagePublication(packages[0], marker, current)
    ensure_restore_destination_is_safe(retained_directory)
    retained_path = os.path.join(retained_directory, filename)
    original = require_ownership_marker(
        artifact_ownership_marker_path(retained_path), task_id, "file", require_published=True
    )
    if (
        marker not in (original, current)
        or original.entries
        or original.sha256_hex != identity.sha256_hex
        or original.size_bytes != identity.size_bytes
    ):
        raise StateError("Copied clone marker does not match protected original evidence.")
    retained = read_file_artifact_identity(retained_path)
    if retained.sha256_hex != identity.sha256_hex or retained.size_bytes != identity.size_bytes:
        raise StateError("Copied clone package does not match protected original content.")
    return _PackagePublication(packages[0], marker, current)


def finalize_clone_package_publications(
    database_path: str | None,
    directories: tuple[str, ...],
    *,
    retained_sources: dict[str, str] | None = None,
) -> None:
    suffix = artifact_ownership_marker_path(PLUGIN_FILE_SUFFIX)
    targets: list[tuple[str, str]] = []
    for directory in directories:
        ensure_restore_destination_is_safe(directory)
        if os.path.lexists(directory):
            targets.extend(
                (directory, name.removesuffix(suffix))
                for name in sorted(os.listdir(directory))
                if name.endswith(suffix)
            )
    if not targets:
        return
    if not database_path:
        raise StateError("Verifying committed clone ownership requires the configured database.")
    ensure_restore_destination_is_safe(database_path)
    try:
        with closing(
            connect_existing_sqlite_file(database_path, read_only=True, timeout=5.0)
        ) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN")
            publications = [
                _inspect_package(
                    connection,
                    directory,
                    name,
                    retained_sources[directory] if retained_sources is not None else None,
                )
                for directory, name in targets
            ]
    except sqlite3.Error as exception:
        raise StateError(
            "Could not verify the committed clone journal before upgrade."
        ) from exception

    for publication in publications:
        if retained_sources is None:
            release_committed_clone_artifact_markers(
                (publication.artifact,),
                publication.marker.owner,
                artifact_types=frozenset({"plugin_package"}),
            )
        elif publication.marker != publication.current:
            marker_path = artifact_ownership_marker_path(publication.artifact.final_path)
            current = publication.current
            if not file_artifact_identity_matches(
                read_file_artifact_identity(publication.artifact.final_path),
                device=current.device,
                inode=current.inode,
                size_bytes=current.size_bytes,
                sha256_hex=current.sha256_hex,
            ):
                raise StateError("Clone package changed during upgrade.")
            if (
                require_ownership_marker(
                    marker_path, publication.marker.owner, "file", require_published=True
                )
                != publication.marker
            ):
                raise StateError("Clone ownership changed during upgrade.")
            replace_ownership_marker(marker_path, current)
