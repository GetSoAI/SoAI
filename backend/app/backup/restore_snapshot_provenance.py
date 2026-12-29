"""SoAI - Pre-restore SQLite snapshot provenance [backend/app/backup/restore_snapshot_provenance.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hmac
import os

from core.errors.exceptions import StateError, ValidationError
from core.files.staged_transfer import compute_file_sha256
from core.filesystem.atomic_writes import atomic_create_text_content_exclusive
from core.filesystem.open_files import read_regular_file_no_symlink
from core.serialization.json import serialize_json_compact_stable_strict
from core.serialization.json_parsing import parse_json_dict
from core.serialization.sha256_hexdigest import require_canonical_sha256_hexdigest
from core.validation.object_fields import require_exact_json_fields
from core.validation.record_fields import require_int, require_non_empty_str

__all__ = (
    "require_trusted_snapshot_database",
    "snapshot_database_provenance_exists",
    "write_snapshot_database_provenance",
)

_PROVENANCE_FILENAME = ".sqlite_snapshot_provenance.json"
_PROVENANCE_SCHEMA_VERSION = 1
_PROVENANCE_METHOD = "sqlite_backup_exclusive"
_MAX_PROVENANCE_BYTES = 16 * 1024


def _provenance_path(snapshot_path: str) -> str:
    return os.path.join(snapshot_path, _PROVENANCE_FILENAME)


def snapshot_database_provenance_exists(snapshot_path: str) -> bool:
    return os.path.lexists(_provenance_path(snapshot_path))


def write_snapshot_database_provenance(snapshot_path: str, rel_path: str) -> None:
    digest = compute_file_sha256(os.path.join(snapshot_path, rel_path))
    atomic_create_text_content_exclusive(
        _provenance_path(snapshot_path),
        serialize_json_compact_stable_strict(
            {
                "schema_version": _PROVENANCE_SCHEMA_VERSION,
                "method": _PROVENANCE_METHOD,
                "rel_path": rel_path,
                "size_bytes": digest.size_bytes,
                "sha256": digest.sha256_hex,
            },
        ),
        errors="strict",
        ensure_parent=False,
        fsync=True,
        file_mode=0o600,
        fsync_parent_directory=True,
    )


def require_trusted_snapshot_database(snapshot_path: str, rel_path: str) -> None:
    if not snapshot_database_provenance_exists(snapshot_path):
        raise StateError(
            "The pre-restore database snapshot has no provenance record and cannot be trusted for rollback. Preserve the restore journal, snapshot and database files, then restore a verified backup.",
            details={"snapshot_path": snapshot_path, "rel_path": rel_path},
        )
    try:
        payload = parse_json_dict(
            read_regular_file_no_symlink(
                _provenance_path(snapshot_path),
                max_bytes=_MAX_PROVENANCE_BYTES,
            ),
            field="restore snapshot provenance",
            reject_duplicate_keys=True,
        )
        require_exact_json_fields(
            payload,
            allowed_fields={"schema_version", "method", "rel_path", "size_bytes", "sha256"},
            label="Restore snapshot provenance",
        )
        recorded = (
            require_int(
                payload.get("schema_version"),
                label="Restore snapshot provenance schema version",
                build_error=ValidationError,
            ),
            require_non_empty_str(
                payload.get("method"),
                label="Restore snapshot provenance method",
                build_error=ValidationError,
            ),
            require_non_empty_str(
                payload.get("rel_path"),
                label="Restore snapshot provenance path",
                build_error=ValidationError,
            ),
        )
        size_bytes = require_int(
            payload.get("size_bytes"),
            label="Restore snapshot provenance size",
            build_error=ValidationError,
            minimum=1,
        )
        sha256_hex = require_canonical_sha256_hexdigest(
            str(payload.get("sha256")),
            label="Restore snapshot provenance digest",
        )
    except (ValidationError, StateError) as exception:
        raise StateError(
            "The pre-restore database snapshot provenance is invalid. Preserve the restore journal, snapshot and database files, then restore a verified backup.",
            details={"snapshot_path": snapshot_path},
            cause=exception,
        ) from exception
    current = compute_file_sha256(os.path.join(snapshot_path, rel_path))
    if (
        recorded != (_PROVENANCE_SCHEMA_VERSION, _PROVENANCE_METHOD, rel_path)
        or current.size_bytes != size_bytes
        or not hmac.compare_digest(current.sha256_hex, sha256_hex)
    ):
        raise StateError(
            "The pre-restore database snapshot does not match its provenance record. Preserve the restore journal, snapshot and database files, then restore a verified backup.",
            details={"snapshot_path": snapshot_path, "rel_path": rel_path},
        )
