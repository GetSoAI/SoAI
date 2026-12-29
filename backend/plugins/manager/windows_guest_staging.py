"""SoAI - Recoverable Windows guest staging [backend/plugins/manager/windows_guest_staging.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
import re
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack, ExitStack

from core.concurrency.cancellation_cleanup import cancellation_cleanup
from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import SecurityError
from core.files.anchored_directory import open_anchored_workspace, read_anchored_workspace_identity
from core.files.content_hashing import hash_file_content
from core.files.file_identity import FileIdentity
from core.files.managed_file_deletion import delete_managed_file
from core.files.managed_storage_errors import FileDeletionSecurityError
from core.files.windows_managed_path_handles import retain_windows_path_ancestors
from core.files.windows_reparse_points import is_windows_reparse_point
from core.filesystem.atomic_writes import atomic_create_text_content_exclusive
from core.filesystem.exclusive_rename import rename_file_without_replacement
from core.filesystem.open_files import open_binary
from core.filesystem.windows_access_control import copy_windows_discretionary_acl
from core.filesystem.windows_sharing_conflicts import is_windows_sharing_conflict
from core.plugins.windows_guest_layout import (
    windows_guest_directory,
    windows_guest_storage_exists,
)
from core.runtime.platform import get_runtime_platform
from core.serialization.json import serialize_json_compact_stable
from core.serialization.json_parsing import parse_json_dict
from core.timing.retry_backoff import compute_exponential_backoff_seconds
from core.types.json import JSONDict

__all__ = (
    "guest_ownership_path",
    "has_retained_guest",
    "publish_guest_file",
    "recover_guest_publications",
    "record_guest_scratch",
)

_MAX_CATALOG_RELEASE_ATTEMPTS = 12
_SCRATCH_RECORD = ".pending-download"
_PUBLICATION = r"[.]pending-(bootstrap[.]active|rootfs[.]tar|wsl[.]msi|dependencies[.]json|dependency-[0-9a-f]{64})"


def _staged_identity(path: str) -> FileIdentity:
    observed = os.lstat(path)
    identity = FileIdentity.from_stat(observed)
    if not identity.is_regular_file or observed.st_nlink != 1 or is_windows_reparse_point(observed):
        raise SecurityError("Invalid Windows guest staging entry.")
    return identity


def _publication_records(directory: str) -> list[str]:
    try:
        names = os.listdir(directory)
    except FileNotFoundError:
        return []
    records = [name for name in names if re.fullmatch(_PUBLICATION, name)]
    priority = {".pending-bootstrap.active": 0, ".pending-dependencies.json": 1}
    return sorted(records, key=lambda name: priority.get(name, 2))


def _read_record(record: str) -> tuple[FileIdentity, JSONDict]:
    journal = _staged_identity(record)
    if journal.size > 2048:
        raise SecurityError("Oversized guest publication record.")
    with open_binary(record, mode="rb") as stream:
        payload = stream.read(2049)
        if not journal.matches_path_snapshot(FileIdentity.from_stat(os.fstat(stream.fileno()))):
            raise SecurityError("Guest publication record changed during recovery.")
    entry = parse_json_dict(payload, field="guest publication", reject_duplicate_keys=True)
    return journal, entry


def _read_publication(record: str, destination: str) -> tuple[FileIdentity, FileIdentity | None]:
    journal, entry = _read_record(record)
    if set(entry) != {"filename", "identity", "sha256"} or entry["filename"] != os.path.basename(
        destination
    ):
        raise SecurityError("Guest publication target changed.")
    expected = FileIdentity.from_dict(entry["identity"])
    try:
        observed = _staged_identity(destination)
    except FileNotFoundError:
        return journal, None
    _require_published_identity(expected, observed)
    if (
        hash_file_content(
            destination, maximum_bytes=observed.size, deadline=deadline_after(1800)
        ).sha256_hex
        != entry["sha256"]
    ):
        raise SecurityError("Guest publication content changed.")
    return journal, observed


def _require_published_identity(verified: FileIdentity, published: FileIdentity) -> None:
    if not published.matches_renamed_file(verified):
        raise SecurityError("Guest staging file changed during publication.")


async def _discard_publication(
    directory: str, record: str, journal: FileIdentity, published: FileIdentity | None
) -> None:
    if published is not None:
        destination = os.path.join(directory, os.path.basename(record).removeprefix(".pending-"))
        await delete_managed_file(directory, destination, expected_identity=published)
    await delete_managed_file(directory, record, expected_identity=journal)


def _entry_present(path: str) -> bool:
    try:
        os.lstat(path)
    except FileNotFoundError:
        return False
    return True


async def _release_scratch_record(
    directory: str, scratch: str, record: str, journal: FileIdentity
) -> None:
    async def release() -> None:
        if await asyncio.to_thread(_entry_present, scratch):
            raise SecurityError("Guest download cleanup is incomplete.")
        await delete_managed_file(directory, record, expected_identity=journal)

    await cancellation_cleanup(release(), retain_resources_until_complete=True)


async def record_guest_scratch(directory: str, scratch: str, cleanup: AsyncExitStack) -> None:
    record = os.path.join(directory, _SCRATCH_RECORD)

    def persist() -> FileIdentity:
        copy_windows_discretionary_acl(directory, scratch)
        identity = read_anchored_workspace_identity(scratch)
        atomic_create_text_content_exclusive(
            record,
            serialize_json_compact_stable(
                {"directory": os.path.basename(scratch), "identity": identity.to_dict()}
            ),
            ensure_parent=False,
        )
        return _staged_identity(record)

    async def commit() -> None:
        journal = await asyncio.to_thread(persist)
        cleanup.push_async_callback(_release_scratch_record, directory, scratch, record, journal)

    await cancellation_cleanup(
        commit(), propagate_cancellation=True, retain_resources_until_complete=True
    )


def _inspect_scratch(
    scratch: str, expected: FileIdentity, retained: ExitStack
) -> tuple[str, FileIdentity] | None:
    retain_windows_path_ancestors(scratch, retained)
    observed = read_anchored_workspace_identity(scratch)
    if not expected.matches_file_object(observed):
        raise SecurityError("Guest download directory changed.")
    names = os.listdir(scratch)
    if not names:
        return None
    if len(names) != 1 or not (
        re.fullmatch(_PUBLICATION, f".pending-{names[0]}")
        or re.fullmatch(r"[.]soai_download_[a-z0-9_]{8,32}[.]part", names[0])
    ):
        raise SecurityError("Unrecognized guest download content.")
    path = os.path.join(scratch, names[0])
    return path, _staged_identity(path)


async def _recover_scratch(
    directory: str, validate_install: Callable[[], Awaitable[None]] | None
) -> None:
    record = os.path.join(directory, _SCRATCH_RECORD)
    if not await asyncio.to_thread(_entry_present, record):
        return
    journal, entry = await asyncio.to_thread(_read_record, record)
    name = entry.get("directory")
    if (
        set(entry) != {"directory", "identity"}
        or not isinstance(name, str)
        or not re.fullmatch(r"[.]guest-[a-z0-9_]{8,32}", name)
    ):
        raise SecurityError("Invalid guest download directory.")
    expected = FileIdentity.from_dict(entry["identity"])
    scratch = os.path.join(directory, name)

    def remove_empty() -> None:
        with open_anchored_workspace(directory) as parent:
            parent.remove_directory(name, expected_identity=(expected.device, expected.inode))

    if await asyncio.to_thread(_entry_present, scratch):
        with ExitStack() as retained:
            partial = await run_joined_thread_call(
                _inspect_scratch,
                scratch,
                expected,
                retained,
                task_name="verify-guest-scratch",
                retain_resources_until_complete=True,
            )
            if validate_install is not None:
                await validate_install()
            if partial is not None:
                await delete_managed_file(scratch, partial[0], expected_identity=partial[1])
        await run_joined_thread_call(
            remove_empty, task_name="remove-guest-scratch", retain_resources_until_complete=True
        )
    if validate_install is not None:
        await validate_install()
    await _release_scratch_record(directory, scratch, record, journal)


def guest_ownership_path(directory: str) -> str:
    return os.path.join(directory, "runtime", "ownership")


def _has_unfinished_guest(directory: str) -> bool:
    with ExitStack() as retained:
        ownership = guest_ownership_path(directory)
        retain_windows_path_ancestors(os.path.dirname(ownership), retained)
        try:
            _staged_identity(ownership)
        except FileNotFoundError:
            return False
        try:
            os.lstat(os.path.join(directory, "windows-guest.json"))
        except FileNotFoundError:
            return True
        return False


async def has_retained_guest(plugin_name: str) -> bool:
    if not get_runtime_platform().is_windows:
        return False
    if not await asyncio.to_thread(windows_guest_storage_exists, plugin_name):
        return False
    return await asyncio.to_thread(_has_unfinished_guest, windows_guest_directory(plugin_name))


async def recover_guest_publications(
    plugin_name: str,
    *,
    root: str | None = None,
    validate_install: Callable[[], Awaitable[None]] | None = None,
) -> str:
    directory = windows_guest_directory(plugin_name, root)
    with ExitStack() as retained:
        await run_joined_thread_call(
            retain_windows_path_ancestors,
            directory,
            retained,
            task_name="retain-guest-recovery",
            retain_resources_until_complete=True,
        )
        await _recover_scratch(directory, validate_install)
        for name in await asyncio.to_thread(_publication_records, directory):
            record = os.path.join(directory, name)
            destination = os.path.join(directory, name.removeprefix(".pending-"))
            journal, published = await run_joined_thread_call(
                _read_publication,
                record,
                destination,
                task_name="verify-guest-publication",
                retain_resources_until_complete=True,
            )
            for attempt in range(_MAX_CATALOG_RELEASE_ATTEMPTS):
                if validate_install is not None:
                    await validate_install()
                try:
                    await _discard_publication(directory, record, journal, published)
                    break
                except FileDeletionSecurityError as exception:
                    if (
                        name != ".pending-dependencies.json"
                        or attempt + 1 == _MAX_CATALOG_RELEASE_ATTEMPTS
                        or exception.__cause__ is None
                        or not is_windows_sharing_conflict(exception.__cause__)
                    ):
                        raise
                    await asyncio.sleep(
                        compute_exponential_backoff_seconds(
                            attempt, base_seconds=0.25, maximum_seconds=12.0, jitter_ratio=0.1
                        )
                    )
    return directory


async def publish_guest_file(
    source: str,
    directory: str,
    verified: FileIdentity,
    cleanup: AsyncExitStack,
    digest: str | None = None,
) -> None:
    filename = os.path.basename(source)
    destination = os.path.join(directory, filename)
    record = os.path.join(directory, f".pending-{filename}")

    def publish() -> tuple[FileIdentity, FileIdentity | None]:
        if not re.fullmatch(_PUBLICATION, os.path.basename(record)) or not _staged_identity(
            source
        ).matches_path_snapshot(verified):
            raise SecurityError("Guest staging file changed before publication.")
        checksum = (
            digest
            or hash_file_content(
                source, maximum_bytes=verified.size, deadline=deadline_after(1800)
            ).sha256_hex
        )
        atomic_create_text_content_exclusive(
            record,
            serialize_json_compact_stable(
                {"filename": filename, "identity": verified.to_dict(), "sha256": checksum}
            ),
            ensure_parent=False,
        )
        journal = _staged_identity(record)
        try:
            rename_file_without_replacement(source, destination)
        except FileExistsError:
            return journal, None
        published = _staged_identity(destination)
        _require_published_identity(verified, published)
        return journal, published

    async def commit() -> None:
        journal, published = await asyncio.to_thread(publish)
        cleanup.push_async_callback(_discard_publication, directory, record, journal, published)
        if published is None:
            raise SecurityError("The Windows guest staging target is occupied.")

    await cancellation_cleanup(
        commit(), propagate_cancellation=True, retain_resources_until_complete=True
    )
