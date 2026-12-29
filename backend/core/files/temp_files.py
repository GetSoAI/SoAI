"""SoAI - Secure temporary file creation helpers [backend/core/files/temp_files.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import io
import os
import tempfile
import uuid
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError, ValidationError
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.files.commit_receipt import FileCleanupIncompleteError
from core.files.managed_storage_traversal import close_file_descriptor_stack
from core.files.windows_handle_operations import mark_windows_file_descriptor_for_deletion
from core.filesystem.component_limits import filesystem_component_limit, filesystem_component_size
from core.filesystem.descriptor_io import open_descriptor
from core.filesystem.path_coercion import normalize_filesystem_path, require_direct_entry_name
from core.types.json import JSONDict

if TYPE_CHECKING:
    from core.files.protocols_anchored import AnchoredDirectoryProtocol

__all__ = (
    "acquire_directory_lock",
    "create_persistent_staging_directory",
    "create_secure_temp_directory",
    "create_secure_temp_binary_handle",
    "create_secure_temp_file_descriptor",
    "release_directory_lock",
    "system_temp_directory",
)


def system_temp_directory() -> str:
    return tempfile.gettempdir()


def acquire_directory_lock(path: str) -> bool:
    try:
        os.mkdir(normalize_filesystem_path(path), 0o700)
    except FileExistsError:
        return False
    return True


def release_directory_lock(path: str) -> None:
    os.rmdir(normalize_filesystem_path(path))


def create_persistent_staging_directory(
    *,
    directory: str | None,
    prefix: str,
    suffix: str = "",
) -> str:
    if os.name != "nt":
        return tempfile.mkdtemp(prefix=prefix, suffix=suffix, dir=directory)
    parent_directory = os.path.abspath(
        directory if directory is not None else tempfile.gettempdir()
    )
    _validate_windows_temporary_component(parent_directory, prefix, suffix)
    for attempt in range(3):
        staging_path = os.path.join(parent_directory, f"{prefix}{uuid.uuid4().hex}{suffix}")
        try:
            os.mkdir(normalize_filesystem_path(staging_path), 0o700)
        except FileExistsError:
            if attempt == 2:
                raise
        else:
            return staging_path
    raise StateError(
        "Windows temporary directory allocation exhausted without an explicit outcome."
    )


def _validate_windows_temporary_component(directory: str, prefix: str, suffix: str) -> None:
    affixes = prefix + suffix
    if any(character in '\\/:<>"|?*' or ord(character) < 32 for character in affixes):
        raise ValidationError(
            "Temporary name affixes must contain only valid component characters."
        )
    if suffix.endswith((".", " ")):
        raise ValidationError("Temporary name suffix must not end in a dot or space.")
    component_size = filesystem_component_size(prefix + "0" * 32 + suffix)
    if component_size > filesystem_component_limit(directory):
        raise ValidationError("Temporary name exceeds the destination filesystem component budget.")


def _allocate_windows_temp_file(directory: str | None, prefix: str, suffix: str) -> tuple[int, str]:
    parent = os.path.abspath(directory if directory is not None else tempfile.gettempdir())
    _validate_windows_temporary_component(parent, prefix, suffix)
    for attempt in range(3):
        temp_path = os.path.join(parent, f"{prefix}{uuid.uuid4().hex}{suffix}")
        try:
            descriptor = open_descriptor(
                normalize_filesystem_path(temp_path),
                os.O_RDWR | os.O_CREAT | os.O_EXCL | 0x8000,
                0o600,
            )
        except FileExistsError:
            if attempt == 2:
                raise
        else:
            return descriptor, temp_path
    raise StateError("Windows temporary allocation exhausted without an explicit outcome.")


def create_secure_temp_file_descriptor(
    *,
    directory: str | None,
    prefix: str,
    suffix: str = "",
) -> tuple[int, str]:
    if os.name == "nt":
        file_descriptor, temp_path = _allocate_windows_temp_file(directory, prefix, suffix)
    else:
        file_descriptor, temp_path = tempfile.mkstemp(prefix=prefix, suffix=suffix, dir=directory)
    try:
        if os.name != "nt":
            os.fchmod(file_descriptor, 0o600)
    except OSError as exception:
        close_file_descriptor_stack([file_descriptor], primary_exception=exception)
        raise FileCleanupIncompleteError(
            "Temporary allocation could not be safely removed.",
            details={"retained_paths": [temp_path]},
            cause=exception,
        ) from exception
    return (file_descriptor, temp_path)


def create_secure_temp_binary_handle(
    *,
    directory: str | None,
    prefix: str,
    suffix: str = "",
    directory_authority: AnchoredDirectoryProtocol | None = None,
    delete_access: bool = False,
) -> tuple[io.BufferedRandom, str]:
    file_descriptor, temp_path = (
        create_secure_temp_file_descriptor(directory=directory, prefix=prefix, suffix=suffix)
        if directory_authority is None
        else _allocate_anchored_temp_file(
            directory, directory_authority, prefix, suffix, delete_access
        )
    )
    try:
        file_handle = os.fdopen(file_descriptor, "w+b")
    except (OSError, ValueError) as exception:
        if os.name == "nt" and delete_access:
            try:
                mark_windows_file_descriptor_for_deletion(file_descriptor)
            except HANDLED_RUNTIME_EXCEPTIONS as cleanup_exception:
                exception.add_note(f"Temporary handle deletion failed: {cleanup_exception}")
            else:
                close_file_descriptor_stack([file_descriptor], primary_exception=exception)
                raise
        close_file_descriptor_stack([file_descriptor], primary_exception=exception)
        raise FileCleanupIncompleteError(
            "Temporary allocation could not be safely removed.",
            details={"retained_paths": [temp_path]},
            cause=exception,
        ) from exception
    if not isinstance(file_handle, io.BufferedRandom):
        invariant_error = StateError(
            "Secure temporary binary handle must be buffered and seekable.",
            operation="core.files.create_secure_temp_binary_handle",
        )
        try:
            file_handle.close()
        except OSError as close_exception:
            invariant_error.add_note(f"Failed to close temporary file: {close_exception}")
        raise FileCleanupIncompleteError(
            "Temporary allocation could not be safely removed.",
            details={"retained_paths": [temp_path]},
            cause=invariant_error,
        ) from invariant_error
    return file_handle, temp_path


def _allocate_anchored_temp_file(
    directory: str | None,
    authority: AnchoredDirectoryProtocol,
    prefix: str,
    suffix: str,
    delete_access: bool,
) -> tuple[int, str]:
    if directory is None:
        raise ValidationError("An anchored temporary file requires its directory path.")
    if os.name == "nt":
        _validate_windows_temporary_component(directory, prefix, suffix)
    for attempt in range(3):
        name = f"{prefix}{uuid.uuid4().hex}{suffix}"
        try:
            descriptor = (
                authority.open_file(name, create=True, delete=True)
                if delete_access
                else authority.open_file(name, create=True)
            )
        except FileExistsError:
            if attempt == 2:
                raise
        except FileCleanupIncompleteError as exception:
            retained_details: JSONDict = {"retained_paths": [os.path.join(directory, name)]}
            exception.details = retained_details
            raise
        else:
            return descriptor, os.path.join(directory, name)
    raise StateError("Anchored temporary allocation exhausted without an explicit outcome.")


def create_secure_temp_directory(
    *,
    directory: str | None = None,
    prefix: str = "soai-",
    suffix: str = "",
    directory_authority: AnchoredDirectoryProtocol | None = None,
) -> str:
    if directory_authority is not None:
        if directory is None:
            raise ValidationError("An anchored temporary directory requires its directory path.")
        if os.name == "nt":
            _validate_windows_temporary_component(directory, prefix, suffix)
        for attempt in range(3):
            name = require_direct_entry_name(f"{prefix}{uuid.uuid4().hex}{suffix}")
            try:
                allocated = directory_authority.create_directory(name)
            except FileExistsError:
                if attempt == 2:
                    raise
            else:
                temp_path = os.path.join(directory, name)
                try:
                    try:
                        allocated.flush()
                        directory_authority.flush()
                    finally:
                        allocated.close()
                except HANDLED_RUNTIME_EXCEPTIONS as exception:
                    raise FileCleanupIncompleteError(
                        "Anchored temporary directory allocation requires reconciliation.",
                        details={"retained_paths": [temp_path]},
                        cause=exception,
                    ) from exception
                return temp_path
        raise StateError("Anchored temporary directory allocation exhausted without an outcome.")
    temp_path = create_persistent_staging_directory(
        prefix=prefix, suffix=suffix, directory=directory
    )
    try:
        os.chmod(normalize_filesystem_path(temp_path), 0o700)
    except OSError as exception:
        try:
            os.rmdir(normalize_filesystem_path(temp_path))
        except OSError as remove_exception:
            exception.add_note(
                f"Failed to remove temp directory after chmod failure: {remove_exception}",
            )
        raise
    return temp_path
