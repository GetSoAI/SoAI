"""SoAI - Replayable POSIX installer payload rollback [backend/app/cli/posix_install_rollback.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import argparse
import os
from tempfile import TemporaryDirectory

from core.bootstrap.install_payload import managed_root_entries
from core.bootstrap.launch_console import emit
from core.errors.exceptions import SoAIError, StateError
from core.filesystem.atomic_write_primitives import fsync_directory
from core.filesystem.atomic_writes import atomic_write_json_content
from core.filesystem.exclusive_rename import (
    exchange_filesystem_entries,
    rename_file_without_replacement,
)
from core.filesystem.open_files import read_regular_file_no_symlink
from core.meta.paths import join_data_abs, join_data_relative
from core.serialization.json_parsing import parse_json_value
from core.types.json import JSONDict

__all__ = ("main", "restore_payload_originals", "verify_payload_exchange")

_ROLLBACK_RECORD = ".soai_payload_rollback"


def verify_payload_exchange(target: str, source: str) -> None:
    if os.path.samefile(target, source):
        return
    parents = [target]
    if all(os.path.lexists(join_data_abs(root, "vendor")) for root in (source, target)):
        parents.append(_vendor_parent(target))
    with TemporaryDirectory(dir=target, prefix=".soai_exchange_probe.") as retained:
        for parent in parents:
            with TemporaryDirectory(dir=parent, prefix=".soai_exchange_probe.") as installed:
                try:
                    exchange_filesystem_entries(retained, installed)
                except OSError as exception:
                    raise StateError(
                        "Installer rollback requires a writable volume supporting atomic entry exchange."
                    ) from exception


def _vendor_parent(root: str) -> str:
    parent = join_data_abs(root)
    if os.path.islink(parent) or not os.path.isdir(parent):
        raise StateError("Installer rollback requires a regular vendor parent directory.")
    return parent


def _entry_identity(path: str) -> str | None:
    try:
        status = os.lstat(path)
    except FileNotFoundError:
        return None
    return f"{status.st_dev}:{status.st_ino}"


def restore_payload_originals(target: str, backup: str, edition: str) -> None:
    if (
        os.path.dirname(backup) != target
        or not os.path.basename(backup).startswith(".soai_install_previous.")
        or os.path.islink(backup)
    ):
        raise StateError("Installer originals are outside the rollback directory.")
    if not os.path.lexists(backup):
        return
    if not os.path.isdir(backup):
        raise StateError("Installer rollback storage must be a directory.")
    vendor_entry = join_data_relative("vendor")
    entries = (*managed_root_entries(edition), vendor_entry)
    record_path = os.path.join(backup, _ROLLBACK_RECORD)
    record: JSONDict
    if os.path.lexists(record_path):
        saved = parse_json_value(
            read_regular_file_no_symlink(record_path, max_bytes=64 * 1024),
            field="installer rollback entry identities",
            strict_utf8=True,
            reject_duplicate_keys=True,
        )
        if not isinstance(saved, dict) or not saved.keys() <= set(entries):
            raise StateError("Installer rollback entry identities are invalid.")
        record = saved
        if any(
            entry not in record and os.path.lexists(os.path.join(backup, entry))
            for entry in entries
        ):
            raise StateError("Installer rollback storage contains unrecorded originals.")
        fsync_directory(backup, strict=True)
    else:
        record = {}
        for entry in entries:
            original = _entry_identity(os.path.join(backup, entry))
            if original is not None:
                record[entry] = [original, _entry_identity(os.path.join(target, entry))]
        if vendor_entry in record:
            fsync_directory(_vendor_parent(backup), strict=True)
        atomic_write_json_content(record_path, record, fsync_parent_directory=True)

    retained_entries: list[tuple[str, str, str | None]] = []
    for entry, identities in record.items():
        if (
            not isinstance(identities, list)
            or len(identities) != 2
            or not isinstance(identities[0], str)
            or (identities[1] is not None and not isinstance(identities[1], str))
        ):
            raise StateError("Installer rollback entry identities are invalid.")
        if entry == vendor_entry:
            if os.path.lexists(join_data_abs(backup)):
                _vendor_parent(backup)
            _vendor_parent(target)
        retained_entries.append((entry, identities[0], identities[1]))
    for entry, original, displaced in retained_entries:
        _restore_payload_entry(
            os.path.join(backup, entry), os.path.join(target, entry), original, displaced
        )


def _restore_payload_entry(
    source: str, destination: str, original: str, displaced: str | None
) -> None:
    observed = (_entry_identity(source), _entry_identity(destination))
    if observed not in ((displaced, original), (None, original)):
        if observed != (original, displaced):
            raise StateError(
                "Installer rollback entry changed unexpectedly. Preserve its recovery evidence."
            )
        if displaced is None:
            rename_file_without_replacement(source, destination)
        else:
            exchange_filesystem_entries(source, destination)
    fsync_directory(os.path.dirname(destination), strict=True)
    source_parent = os.path.dirname(source)
    if os.path.isdir(source_parent):
        fsync_directory(source_parent, strict=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=("verify", "restore"))
    parser.add_argument("target")
    parser.add_argument("source")
    parser.add_argument("edition")
    arguments = parser.parse_args()
    try:
        if arguments.operation == "verify":
            verify_payload_exchange(arguments.target, arguments.source)
        else:
            restore_payload_originals(arguments.target, arguments.source, arguments.edition)
    except (OSError, SoAIError) as exception:
        emit("ERROR", str(exception))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
