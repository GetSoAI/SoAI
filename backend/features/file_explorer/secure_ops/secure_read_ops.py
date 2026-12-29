"""SoAI - Secure file explorer read operations [backend/features/file_explorer/secure_ops/secure_read_ops.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import errno
import hashlib
import os

from core.concurrency.bounded_blocking import BoundedBlockingPool
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import NotFoundError, SecurityError, StateError, ValidationError
from core.files.content_errors import FileContentChangedError
from core.files.content_verification import (
    require_descriptor_content,
    require_descriptor_snapshot_identity,
)
from core.files.descriptor_reading import read_descriptor_at
from core.files.explorer_models import FileTextPreview
from core.files.file_identity import FileIdentity
from core.files.file_mime_metadata import MIME_SAMPLE_BYTES, native_preview_signature
from core.files.managed_file_opening import open_managed_file_descriptor
from core.files.managed_storage_traversal import close_file_descriptor_stack
from core.files.protocols_explorer import FileSystemRootScopeProtocol
from core.files.text_decoding import BinaryContentError, decode_text_preview
from core.files.text_extensions import resolve_text_file_content_type_from_name
from core.filesystem.descriptor_io import open_descriptor, read_bounded_descriptor
from core.filesystem.open_files import open_binary
from core.serialization.sha256_hexdigest import is_canonical_sha256_hexdigest

__all__ = (
    "read_bytes_sample",
    "read_text_file",
    "read_text_preview",
    "verify_text_source",
    "require_source_identity",
)


def read_text_file(real_path: str, *, max_bytes: int, allow_symlinks: bool) -> str:
    if os.name == "nt":
        return _read_text_file_windows(
            real_path,
            max_bytes=max_bytes,
            allow_symlinks=allow_symlinks,
        )
    return _read_text_file_posix(real_path, max_bytes=max_bytes, allow_symlinks=allow_symlinks)


def read_bytes_sample(real_path: str, *, max_bytes: int, allow_symlinks: bool) -> bytes:
    if os.name == "nt":
        return _read_bytes_sample_windows(
            real_path,
            max_bytes=max_bytes,
            allow_symlinks=allow_symlinks,
        )
    return _read_bytes_sample_posix(real_path, max_bytes=max_bytes, allow_symlinks=allow_symlinks)


def _read_bytes_sample_windows(real_path: str, *, max_bytes: int, allow_symlinks: bool) -> bytes:
    if not allow_symlinks and os.path.islink(real_path):
        raise SecurityError(
            "Cannot read symbolic link target.",
            operation="file_explorer.read_bytes_sample",
        )
    try:
        with open_binary(real_path, mode="rb") as file_handle:
            return file_handle.read(max_bytes)
    except FileNotFoundError as exception:
        raise NotFoundError(
            f"File not found: '{os.path.basename(real_path)}'.",
            operation="file_explorer.read_bytes_sample",
        ) from exception


def _read_bytes_sample_posix(real_path: str, *, max_bytes: int, allow_symlinks: bool) -> bytes:
    open_flags = os.O_RDONLY | os.O_NONBLOCK
    if not allow_symlinks:
        open_flags |= os.O_NOFOLLOW
    try:
        file_fd = open_descriptor(real_path, open_flags)
    except FileNotFoundError as exception:
        raise NotFoundError(
            f"File not found: '{os.path.basename(real_path)}'.",
            operation="file_explorer.read_bytes_sample",
        ) from exception
    except OSError as exception:
        if exception.errno == errno.ELOOP:
            raise SecurityError(
                "Cannot read symbolic link target.",
                operation="file_explorer.read_bytes_sample",
            ) from exception
        raise StateError(
            f"Cannot open file: {exception}",
            operation="file_explorer.read_bytes_sample",
        ) from exception
    try:
        return os.read(file_fd, max_bytes)
    finally:
        os.close(file_fd)


def _read_text_file_windows(real_path: str, *, max_bytes: int, allow_symlinks: bool) -> str:
    if not allow_symlinks and os.path.islink(real_path):
        raise SecurityError(
            "Cannot read symbolic link target.",
            operation="file_explorer.read_text",
        )
    try:
        with open_binary(real_path, mode="rb") as file_handle:
            raw = file_handle.read(max_bytes + 1)
    except FileNotFoundError as exception:
        raise NotFoundError(
            f"File not found: '{os.path.basename(real_path)}'.",
            operation="file_explorer.read_text",
        ) from exception
    return _decode_limited_text(raw, max_bytes=max_bytes)


def _read_text_file_posix(real_path: str, *, max_bytes: int, allow_symlinks: bool) -> str:
    open_flags = os.O_RDONLY
    if not allow_symlinks:
        open_flags |= os.O_NOFOLLOW
    try:
        file_fd = open_descriptor(real_path, open_flags)
    except FileNotFoundError as exception:
        raise NotFoundError(
            f"File not found: '{os.path.basename(real_path)}'.",
            operation="file_explorer.read_text",
        ) from exception
    except OSError as exception:
        if exception.errno == errno.ELOOP:
            raise SecurityError(
                "Cannot read symbolic link target.",
                operation="file_explorer.read_text",
            ) from exception
        raise StateError(
            f"Cannot open file: {exception}",
            operation="file_explorer.read_text",
        ) from exception
    try:
        raw = os.read(file_fd, max_bytes + 1)
    finally:
        os.close(file_fd)
    return _decode_limited_text(raw, max_bytes=max_bytes)


def _decode_limited_text(raw: bytes, *, max_bytes: int) -> str:
    if len(raw) > max_bytes:
        raise ValidationError(
            f"File exceeds preview limit of {max_bytes} bytes.",
        )
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exception:
        raise ValidationError(
            "File preview is only available for UTF-8 text files.",
        ) from exception


def require_source_identity(
    path: str, expected: FileIdentity, *, directory: int | None = None
) -> None:
    try:
        current = FileIdentity.from_stat(os.stat(path, dir_fd=directory, follow_symlinks=False))
    except FileNotFoundError as exception:
        raise FileContentChangedError("Source removed.") from exception
    if not current.matches_path_snapshot(expected):
        raise FileContentChangedError("Source replaced.")


async def verify_text_source(
    root: str,
    path: str,
    expected_sha256: str | None,
    maximum: int,
    pool: BoundedBlockingPool | None,
) -> FileIdentity | None:
    if expected_sha256 is None:
        return None
    return await run_joined_thread_call(
        _verify_text_source,
        root,
        path,
        expected_sha256,
        maximum,
        pool=pool,
        task_name="file-explorer-source-verification",
        retain_resources_until_complete=True,
    )


def _verify_text_source(root: str, path: str, expected_sha256: str, maximum: int) -> FileIdentity:
    if not is_canonical_sha256_hexdigest(expected_sha256):
        raise ValidationError("Invalid source SHA-256.")
    try:
        identity = FileIdentity.from_stat(os.lstat(path))
    except FileNotFoundError as exception:
        raise FileContentChangedError("Source missing.") from exception
    if not identity.is_regular_file or identity.size > maximum:
        raise FileContentChangedError("Invalid source type or size.")
    opened = open_managed_file_descriptor(root, path)
    try:
        require_descriptor_snapshot_identity(opened.descriptor, identity)
        return require_descriptor_content(
            opened.descriptor, expected_size=identity.size, expected_sha256=expected_sha256
        )
    finally:
        close_file_descriptor_stack([opened.descriptor])


def _read_preview_bytes(descriptor: int, size: int, limit: int) -> bytes:
    if size <= limit:
        try:
            raw = read_bounded_descriptor(
                descriptor, size, error_message="File grew during preview."
            )
        except StateError as exception:
            raise FileContentChangedError("File grew during preview.") from exception
        if len(raw) != size:
            raise FileContentChangedError("Short preview read.")
        return raw
    prefix = bytearray()
    while len(prefix) < limit:
        chunk = read_descriptor_at(descriptor, limit - len(prefix), len(prefix))
        if not chunk:
            raise FileContentChangedError("Short preview prefix.")
        prefix.extend(chunk)
    return bytes(prefix)


def read_text_preview(
    scope: FileSystemRootScopeProtocol,
    path: str,
    max_bytes: int,
    *,
    writable: bool,
    windows_1252: bool,
) -> FileTextPreview:
    real_path = scope.resolve(path)
    try:
        before = FileIdentity.from_stat(os.lstat(real_path))
    except FileNotFoundError as exception:
        raise NotFoundError("File not found.") from exception
    if not before.is_regular_file:
        raise BinaryContentError("Not a regular file.")
    opened = open_managed_file_descriptor(scope.root_path, real_path)
    try:
        identity = FileIdentity.from_stat(os.fstat(opened.descriptor))
        if not before.matches_path_snapshot(identity):
            raise FileContentChangedError("Source changed during open.")
        raw = _read_preview_bytes(opened.descriptor, identity.size, max_bytes)
        if not raw and not resolve_text_file_content_type_from_name(path):
            raise BinaryContentError("Unknown empty file.")
        sample = raw[:MIME_SAMPLE_BYTES]
        if native_preview_signature(sample, allow_svg_text=True):
            raise BinaryContentError("Native file format.")
        preview = decode_text_preview(
            raw, truncated=identity.size > max_bytes, windows_1252=windows_1252
        )
        editable = writable and not preview.truncated and preview.encoding in {"utf-8", "utf-8-sig"}
        digest = hashlib.sha256(raw).hexdigest() if editable else None
        require_descriptor_snapshot_identity(opened.descriptor, identity)
        require_source_identity(scope.resolve(path), identity)
        return FileTextPreview(
            preview.content, preview.encoding, identity.size, preview.truncated, digest
        )
    finally:
        close_file_descriptor_stack([opened.descriptor])
