"""SoAI - Offline retirement of the bundled CTranslate2 plugin [backend/app/updater/bundled_plugin_retirement.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from contextlib import ExitStack
from dataclasses import dataclass

from app.backup.restore_destinations import ensure_restore_destination_is_safe
from core.errors.exceptions import StateError
from core.files.anchored_directory import require_anchored_directory_identity
from core.files.commit_receipt import FileCleanupIncompleteError
from core.files.content_errors import FileContentChangedError, FileContentLimitExceededError
from core.files.content_hashing import hash_descriptor_content
from core.files.content_verification import require_descriptor_content
from core.files.file_identity import FileIdentity
from core.files.posix_anchored_directory import (
    PosixAnchoredDirectory,
    open_posix_anchored_directory,
)
from core.files.windows_entry_deletion import mark_windows_entry_handle_for_deletion
from core.files.windows_handle_operations import windows_handle_from_descriptor
from core.files.windows_managed_path_handles import open_windows_managed_path_handles
from core.filesystem.exclusive_rename import rename_file_without_replacement
from core.filesystem.open_files import open_regular_binary_no_symlink, read_regular_file_no_symlink
from core.logging.protocols import LoggerProtocol
from core.meta.versioning import parse_semantic_version

__all__ = (
    "COMPATIBILITY_PLUGIN_FILENAME",
    "plan_bundled_plugin_retirement",
    "read_retired_package_hashes",
    "requires_legacy_plugin_payload",
    "retire_bundled_plugins",
)

COMPATIBILITY_PLUGIN_FILENAME = "ctranslate2.soaiplugin"
RETIRED_PACKAGE_ENTRY = ".ctranslate2.soaiplugin.retiring"
_CAPTURE_DIRECTORY = ".soai-ctranslate2-retirement"
_PACKAGE_NAMES = (RETIRED_PACKAGE_ENTRY, COMPATIBILITY_PLUGIN_FILENAME)
_ARCHIVE_CHANGED = "Bundled plugin changed during offline retirement."


@dataclass(frozen=True, slots=True)
class RetirementArchive:
    identity: FileIdentity
    sha256_hex: str


@dataclass(frozen=True, slots=True)
class BundledPluginRetirement:
    archives: dict[str, RetirementArchive]
    recovery_directories: tuple[str, ...]
    hashes: frozenset[str]


def read_retired_package_hashes() -> frozenset[str]:
    path = os.path.join(os.path.dirname(__file__), "bundled_plugin_retirement_hashes.txt")
    contents = read_regular_file_no_symlink(path, max_bytes=4096).decode("ascii")
    return frozenset(contents.splitlines())


def requires_legacy_plugin_payload(core_version: str) -> bool:
    return parse_semantic_version(core_version) <= parse_semantic_version("2.0.0")


def plan_bundled_plugin_retirement(
    directories: tuple[str, ...], target_version: str
) -> BundledPluginRetirement:
    packages: dict[str, RetirementArchive] = {}
    if not requires_legacy_plugin_payload(target_version):
        return BundledPluginRetirement(packages, (), frozenset())
    hashes = read_retired_package_hashes()
    recovery_directories: list[str] = []
    for directory in directories:
        if os.name == "posix" and os.path.lexists(os.path.join(directory, _CAPTURE_DIRECTORY)):
            recovery_directories.append(directory)
        for filename in _PACKAGE_NAMES:
            package = os.path.join(directory, filename)
            if not os.path.lexists(package):
                continue
            ensure_restore_destination_is_safe(package)
            if not os.path.isfile(package):
                continue
            with open_regular_binary_no_symlink(package) as opened:
                archive = _snapshot_archive(opened.fileno())
            if archive.sha256_hex in hashes:
                packages[package] = archive
    return BundledPluginRetirement(packages, tuple(recovery_directories), hashes)


def _snapshot_archive(descriptor: int) -> RetirementArchive:
    identity = FileIdentity.from_stat(os.fstat(descriptor))
    digest = hash_descriptor_content(descriptor, maximum_bytes=identity.size)
    if digest.size_bytes != identity.size or not identity.matches_descriptor_snapshot(
        FileIdentity.from_stat(os.fstat(descriptor))
    ):
        raise StateError(_ARCHIVE_CHANGED)
    return RetirementArchive(identity, digest.sha256_hex)


def _verify_archive(descriptor: int, archive: RetirementArchive, *, moved: bool) -> FileIdentity:
    current = FileIdentity.from_stat(os.fstat(descriptor))
    matches = (
        archive.identity.matches_file_object(current)
        if moved
        else archive.identity.matches_descriptor_snapshot(current)
    )
    if not matches:
        raise StateError(_ARCHIVE_CHANGED)
    try:
        verified = require_descriptor_content(
            descriptor, expected_size=archive.identity.size, expected_sha256=archive.sha256_hex
        )
    except (FileContentChangedError, FileContentLimitExceededError) as exception:
        raise StateError(_ARCHIVE_CHANGED) from exception
    if not current.matches_descriptor_snapshot(verified):
        raise StateError(_ARCHIVE_CHANGED)
    return verified


def _open_capture_directory(parent: PosixAnchoredDirectory) -> PosixAnchoredDirectory:
    capture = parent.open_directory(_CAPTURE_DIRECTORY)
    accepted = False
    try:
        status = os.fstat(capture.descriptor)
        if status.st_uid != os.geteuid() or status.st_mode & 0o777 != 0o700:
            raise StateError("Plugin retirement storage is not private to the installer.")
        accepted = True
        return capture
    finally:
        if not accepted:
            capture.close()


def _dispose_posix_capture(
    capture: PosixAnchoredDirectory, name: str, archive: RetirementArchive
) -> None:
    descriptor = capture.open_file(name)
    try:
        verified = _verify_archive(descriptor, archive, moved=True)
        capture.remove_file(name, expected_identity=verified)
    finally:
        os.close(descriptor)
    capture.flush()


def _recover_posix_captures(
    capture: PosixAnchoredDirectory, capture_path: str, hashes: frozenset[str]
) -> None:
    pending: dict[str, RetirementArchive] = {}
    for name in capture.names():
        if name not in _PACKAGE_NAMES:
            raise FileCleanupIncompleteError(
                "Unexpected entry in plugin retirement storage was retained.",
                details={"retained_paths": [os.path.join(capture_path, name)]},
            )
        descriptor = capture.open_file(name)
        try:
            archive = _snapshot_archive(descriptor)
        finally:
            os.close(descriptor)
        if archive.sha256_hex not in hashes:
            raise FileCleanupIncompleteError(
                "Unverified plugin archive was retained after interrupted retirement.",
                details={"retained_paths": [os.path.join(capture_path, name)]},
            )
        pending[name] = archive
    for name, archive in pending.items():
        _dispose_posix_capture(capture, name, archive)


def _restore_posix_capture(
    parent: PosixAnchoredDirectory, capture: PosixAnchoredDirectory, name: str, path: str
) -> None:
    try:
        rename_file_without_replacement(
            name, name, source_dir_fd=capture.descriptor, destination_dir_fd=parent.descriptor
        )
        parent.flush()
        capture.flush()
    except OSError as exception:
        raise FileCleanupIncompleteError(
            "Plugin archive rollback could not restore its original name.",
            details={"retained_paths": [os.path.join(path, _CAPTURE_DIRECTORY, name)]},
            cause=exception,
        ) from exception


def _remove_empty_capture_directory(
    parent: PosixAnchoredDirectory,
    capture: PosixAnchoredDirectory,
    path: str,
    logger: LoggerProtocol,
) -> None:
    try:
        if not capture.names():
            parent.remove_directory(_CAPTURE_DIRECTORY, expected_identity=capture.identity)
            parent.flush()
    except (OSError, StateError) as exception:
        logger.warning("Could not clean plugin retirement storage at %s: %s", path, str(exception))


def _capture_posix_archive(
    parent: PosixAnchoredDirectory,
    capture: PosixAnchoredDirectory,
    path: str,
    archive: RetirementArchive,
    rollback: ExitStack,
) -> None:
    name = os.path.basename(path)
    descriptor = parent.open_file(name)
    try:
        _verify_archive(descriptor, archive, moved=False)
        rename_file_without_replacement(
            name, name, source_dir_fd=parent.descriptor, destination_dir_fd=capture.descriptor
        )
        rollback.callback(_restore_posix_capture, parent, capture, name, os.path.dirname(path))
        parent.flush()
        capture.flush()
        moved = capture.open_file(name)
        try:
            _verify_archive(moved, archive, moved=True)
        finally:
            os.close(moved)
        require_anchored_directory_identity(os.path.dirname(path), parent.identity)
    finally:
        os.close(descriptor)


def _retire_posix_archives(plan: BundledPluginRetirement, logger: LoggerProtocol) -> None:
    grouped: dict[str, dict[str, RetirementArchive]] = {
        directory: {} for directory in plan.recovery_directories
    }
    for path, archive in plan.archives.items():
        directory = os.path.dirname(path)
        if directory not in grouped:
            grouped[directory] = {}
        grouped[directory][path] = archive
    with ExitStack() as resources:
        pending: list[
            tuple[PosixAnchoredDirectory, PosixAnchoredDirectory, str, RetirementArchive]
        ] = []
        with ExitStack() as rollback:
            for directory, archives in grouped.items():
                parent = open_posix_anchored_directory(directory)
                resources.callback(parent.close)
                try:
                    os.mkdir(_CAPTURE_DIRECTORY, mode=0o700, dir_fd=parent.descriptor)
                except FileExistsError:
                    recovering = True
                else:
                    recovering = False
                    parent.flush()
                capture = _open_capture_directory(parent)
                resources.callback(capture.close)
                capture_path = os.path.join(directory, _CAPTURE_DIRECTORY)
                resources.callback(
                    _remove_empty_capture_directory, parent, capture, capture_path, logger
                )
                if recovering:
                    _recover_posix_captures(capture, capture_path, plan.hashes)
                for path, archive in archives.items():
                    _capture_posix_archive(parent, capture, path, archive, rollback)
                    pending.append((parent, capture, path, archive))
            rollback.pop_all()
        for parent, capture, path, archive in pending:
            name = os.path.basename(path)
            try:
                _dispose_posix_capture(capture, name, archive)
            except StateError:
                _restore_posix_capture(parent, capture, name, os.path.dirname(path))
                raise
            except OSError as exception:
                logger.warning(
                    "Could not dispose of retired plugin archive at %s: %s", path, str(exception)
                )


def _dispose_windows_archive(path: str, archive: RetirementArchive, *, moved: bool) -> None:
    ensure_restore_destination_is_safe(path)
    volume = f"{os.path.splitdrive(path)[0]}{os.sep}"
    with open_windows_managed_path_handles(
        volume, path, require_directory=False, read_leaf=True, allow_leaf_delete=True
    ) as opened:
        descriptor = opened.detach_leaf_file_descriptor()
        try:
            _verify_archive(descriptor, archive, moved=moved)
            mark_windows_entry_handle_for_deletion(windows_handle_from_descriptor(descriptor))
        finally:
            os.close(descriptor)


def _restore_windows_capture(retained: str, original: str) -> None:
    try:
        rename_file_without_replacement(retained, original)
    except OSError as exception:
        raise FileCleanupIncompleteError(
            "Plugin archive rollback could not restore its original name.",
            details={"retained_paths": [retained]},
            cause=exception,
        ) from exception


def _retire_windows_archives(
    archives: dict[str, RetirementArchive], logger: LoggerProtocol
) -> None:
    pending: list[tuple[str, RetirementArchive, str | None]] = []
    with ExitStack() as rollback:
        for package, archive in archives.items():
            if os.path.basename(package) == RETIRED_PACKAGE_ENTRY:
                active = os.path.join(os.path.dirname(package), COMPATIBILITY_PLUGIN_FILENAME)
                if active in archives:
                    _dispose_windows_archive(package, archive, moved=False)
                else:
                    pending.append((package, archive, None))
                continue
            ensure_restore_destination_is_safe(package)
            with open_regular_binary_no_symlink(package) as opened:
                _verify_archive(opened.fileno(), archive, moved=False)
            retained = os.path.join(os.path.dirname(package), RETIRED_PACKAGE_ENTRY)
            rename_file_without_replacement(package, retained)
            rollback.callback(_restore_windows_capture, retained, package)
            with open_regular_binary_no_symlink(retained) as opened:
                _verify_archive(opened.fileno(), archive, moved=True)
            pending.append((retained, archive, package))
        rollback.pop_all()
    for retained, archive, original in pending:
        try:
            _dispose_windows_archive(retained, archive, moved=original is not None)
        except StateError:
            if original is not None:
                _restore_windows_capture(retained, original)
            raise
        except OSError as exception:
            logger.warning(
                "Could not dispose of retired plugin archive at %s: %s", retained, str(exception)
            )


def retire_bundled_plugins(plan: BundledPluginRetirement, logger: LoggerProtocol) -> None:
    if os.name == "posix":
        _retire_posix_archives(plan, logger)
    else:
        _retire_windows_archives(plan.archives, logger)
