"""SoAI - Bounded staged archive conversion [backend/core/archives/archive_conversion.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import zlib
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from functools import partial
from hashlib import sha256
from typing import TYPE_CHECKING, Literal, TypeGuard

from backports.zstd import CompressionParameter, ZstdCompressor, ZstdError

from core.archives.archive_repack import repack_archive
from core.archives.gzip_reading import read_gzip_members
from core.archives.zstandard_reading import ArchiveCompressionError, ZstandardArchiveReader
from core.errors.exceptions import PayloadTooLargeError, StateError, ValidationError
from core.files.content_errors import build_conversion_consent_error
from core.files.content_hashing import ContentHashResult
from core.files.content_verification import require_descriptor_content
from core.files.conversion_source import convert_staged_descriptor
from core.files.staged_transfer import iter_reader_chunks
from core.filesystem.open_files import open_binary
from core.validation.strict_numbers import (
    require_non_negative_int_strict,
    require_positive_int_strict,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterator
    from contextlib import AbstractAsyncContextManager
    from io import BufferedReader

    from core.archives.archive_member_stream import ArchiveContainer
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.files.conversion_staging import (
        ConversionResources,
        ConversionStageWriter,
        ConvertedFile,
    )

    type ArchiveFormat = ArchiveContainer | Literal["binary", "gzip", "zstd"]

__all__ = ("ArchiveConversionLimits", "convert_archive", "is_archive_container")

_OPERATION = "archive conversion"


def _format_properties(archive_format: ArchiveFormat) -> tuple[str, str, bytes]:
    match archive_format:
        case "binary":
            return ".bin", "application/octet-stream", b""
        case "gzip":
            return ".gz", "application/gzip", b"\x1f\x8b\x08"
        case "zstd":
            return ".zst", "application/zstd", b"\x28\xb5\x2f\xfd"
        case "zip":
            return ".zip", "application/zip", b""
        case "tar":
            return ".tar", "application/x-tar", b""
        case "tar_gz":
            return ".tar.gz", "application/gzip", b""
        case "tar_zst":
            return ".tar.zst", "application/zstd", b""
        case _:
            raise ValidationError("The requested archive format is unsupported.")


@dataclass(frozen=True, slots=True)
class ArchiveConversionLimits:
    input_bytes: int
    expanded_bytes: int
    output_bytes: int

    def __post_init__(self) -> None:
        for limit in (self.input_bytes, self.expanded_bytes, self.output_bytes):
            require_positive_int_strict(limit, error_message="Archive limits must be positive.")


def is_archive_container(archive_format: str) -> TypeGuard[ArchiveContainer]:
    return archive_format in ("zip", "tar", "tar_gz", "tar_zst")


@contextmanager
def _read_stream(
    source: BufferedReader, source_format: ArchiveFormat
) -> Generator[BufferedReader | ZstandardArchiveReader]:
    _, _, signature = _format_properties(source_format)
    if signature:
        if source.read(len(signature)) != signature:
            raise ArchiveCompressionError("Input does not match the selected compression format.")
        source.seek(0)
    with (
        ZstandardArchiveReader(source) if source_format == "zstd" else nullcontext(source)
    ) as stream:
        yield stream


def _stream_chunks(
    source: BufferedReader, source_format: ArchiveFormat, checkpoint: Callable[[], None]
) -> Iterator[tuple[bytes, bool]]:
    if source_format == "gzip":
        yield from read_gzip_members(source, checkpoint)
        return
    with _read_stream(source, source_format) as content:
        for chunk in iter_reader_chunks(content.read):
            yield chunk, False


def _transfer(
    path: str,
    source_format: ArchiveFormat,
    maximum_expanded_bytes: int,
    checkpoint: Callable[[], None],
    write: Callable[[bytes], int] | None = None,
    *,
    allow_metadata_loss: bool = False,
) -> tuple[ContentHashResult, bool]:
    digest = sha256()
    size = 0
    metadata_changed = False
    try:
        with open_binary(path, mode="rb") as source:
            for chunk, authored_metadata in _stream_chunks(source, source_format, checkpoint):
                checkpoint()
                if authored_metadata and not allow_metadata_loss:
                    raise build_conversion_consent_error(
                        "Conversion removes the authored gzip header metadata."
                    )
                metadata_changed |= authored_metadata
                size += len(chunk)
                if size > maximum_expanded_bytes:
                    raise PayloadTooLargeError("Archive content exceeds its expanded byte limit.")
                digest.update(chunk)
                if write is not None and chunk:
                    write(chunk)
            checkpoint()
    except (EOFError, zlib.error, ZstdError) as error:
        raise ArchiveCompressionError("The compressed stream is invalid or incomplete.") from error
    return ContentHashResult(size, digest.hexdigest()), metadata_changed


def _convert_stream(
    source_path: str,
    output: ConversionStageWriter,
    output_path: str,
    checkpoint: Callable[[], None],
    *,
    source_format: ArchiveFormat,
    target_format: ArchiveFormat,
    maximum_expanded_bytes: int,
    allow_metadata_loss: bool,
) -> bool:
    if target_format == "binary":
        expected, metadata_changed = _transfer(
            source_path,
            source_format,
            maximum_expanded_bytes,
            checkpoint,
            output.write_from_worker,
            allow_metadata_loss=allow_metadata_loss,
        )
        require_descriptor_content(
            output.handle.fileno(),
            expected_size=expected.size_bytes,
            expected_sha256=expected.sha256_hex,
            on_chunk=lambda _chunk: checkpoint(),
        )
        return metadata_changed
    encoder = (
        zlib.compressobj(wbits=31)
        if target_format == "gzip"
        else ZstdCompressor(options={CompressionParameter.checksum_flag: 1})
    )

    def encode(chunk: bytes) -> int:
        output.write_from_worker(encoder.compress(chunk))
        return len(chunk)

    expected, metadata_changed = _transfer(
        source_path,
        source_format,
        maximum_expanded_bytes,
        checkpoint,
        encode,
        allow_metadata_loss=allow_metadata_loss,
    )
    output.write_from_worker(encoder.flush())
    verified, _ = _transfer(output_path, target_format, maximum_expanded_bytes, checkpoint)
    if verified != expected:
        raise StateError("The compressed output differs from the verified source.")
    return metadata_changed


def convert_archive(
    source_descriptor: int,
    *,
    source_format: ArchiveFormat,
    target_format: ArchiveFormat,
    limits: ArchiveConversionLimits,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    resources: ConversionResources,
    allow_metadata_loss: bool = False,
) -> AbstractAsyncContextManager[ConvertedFile]:
    descriptor = require_non_negative_int_strict(
        source_descriptor, error_message="Archive conversion requires a readable descriptor."
    )
    _format_properties(source_format)
    _format_properties(target_format)
    source_is_container = is_archive_container(source_format)
    if source_format == target_format or source_is_container != is_archive_container(target_format):
        raise ValidationError("The requested archive format pair is unsupported.")
    if is_archive_container(source_format) and is_archive_container(target_format):
        stage = partial(
            repack_archive,
            source_format=source_format,
            target_format=target_format,
            maximum_expanded_bytes=limits.expanded_bytes,
            allow_metadata_loss=allow_metadata_loss,
        )
    else:
        stage = partial(
            _convert_stream,
            source_format=source_format,
            target_format=target_format,
            maximum_expanded_bytes=limits.expanded_bytes,
            allow_metadata_loss=allow_metadata_loss,
        )
    suffix, content_type, _ = _format_properties(target_format)
    return convert_staged_descriptor(
        descriptor,
        (suffix, content_type),
        _OPERATION,
        stage,
        limits=limits,
        resources=resources,
        deadline=deadline,
        cancellation=cancellation,
    )
