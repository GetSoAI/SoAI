"""SoAI - Bounded ZIP and TAR repacking [backend/core/archives/archive_repack.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import gzip
import stat
import tarfile
import zipfile
import zlib
from calendar import timegm
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from hashlib import sha256
from typing import TYPE_CHECKING

from backports.zstd import CompressionParameter, ZstdError, ZstdFile

from core.archives.archive_member_stream import ArchiveMember, stream_archive_members
from core.archives.constants import CHUNK_READ_SIZE
from core.archives.resource_limits import default_archive_resource_limits
from core.archives.zstandard_reading import ArchiveCompressionError
from core.errors.exceptions import StateError, ValidationError
from core.files.content_errors import (
    build_conversion_consent_error,
    build_conversion_validation_error,
)
from core.files.conversion_staging import ConversionStageStream
from core.filesystem.open_files import open_binary

if TYPE_CHECKING:
    from core.archives.archive_member_stream import ArchiveContainer
    from core.files.conversion_staging import ConversionStageWriter

__all__ = ("repack_archive",)


class _MemberReader:
    def __init__(self, chunks: Iterator[bytes]) -> None:
        self._chunks = chunks
        self._pending = b""

    def read(self, size: int = CHUNK_READ_SIZE, /) -> bytes:
        result = bytearray()
        while len(result) < size:
            if not self._pending:
                self._pending = next(self._chunks, b"")
                if not self._pending:
                    break
            accepted = size - len(result)
            result.extend(self._pending[:accepted])
            self._pending = self._pending[accepted:]
        return bytes(result)


def _write_zip(archive: zipfile.ZipFile, member: ArchiveMember, chunks: Iterator[bytes]) -> None:
    modified = member.modified
    if not isinstance(modified, tuple):
        raise StateError("ZIP output requires a normalized member timestamp.")
    entry = zipfile.ZipInfo(member.name, date_time=modified)
    entry.create_system = 3
    entry.file_size = member.size
    entry.external_attr = (
        (stat.S_IFDIR if member.is_directory else stat.S_IFREG) | member.mode
    ) << 16
    if member.is_directory:
        entry.external_attr |= 0x10
    else:
        entry.compress_type = zipfile.ZIP_DEFLATED
    with archive.open(entry, "w", force_zip64=member.size >= zipfile.ZIP64_LIMIT) as target:
        for chunk in chunks:
            target.write(chunk)


def _write_tar(archive: tarfile.TarFile, member: ArchiveMember, chunks: Iterator[bytes]) -> None:
    modified = member.modified
    if isinstance(modified, tuple):
        raise StateError("TAR output requires a normalized member timestamp.")
    info = tarfile.TarInfo(member.name)
    info.mtime = modified
    info.mode = member.mode
    info.size = member.size
    if member.is_directory:
        info.type = tarfile.DIRTYPE
        archive.addfile(info)
        if next(chunks, b""):
            raise ValidationError("The archive directory contains data.")
        return
    reader = _MemberReader(chunks)
    archive.addfile(info, reader)
    if reader.read(1):
        raise ValidationError("The archive member exceeds its declared size.")


@contextmanager
def _open_writer(
    output: ConversionStageStream, target_format: ArchiveContainer
) -> Generator[Callable[[ArchiveMember, Iterator[bytes]], None]]:
    if target_format == "zip":
        with zipfile.ZipFile(output, "w") as archive:
            yield partial(_write_zip, archive)
        return
    with (
        gzip.GzipFile(filename="", fileobj=output, mode="wb", mtime=0)
        if target_format == "tar_gz"
        else (
            ZstdFile(output, "wb", options={CompressionParameter.checksum_flag: 1})
            if target_format == "tar_zst"
            else nullcontext(output)
        )
    ) as stream:
        with tarfile.open(fileobj=stream, mode="w|", format=tarfile.PAX_FORMAT) as archive:
            yield partial(_write_tar, archive)


def _target_member(
    member: ArchiveMember, target_format: ArchiveContainer, allow_metadata_loss: bool
) -> ArchiveMember:
    modified = member.modified
    try:
        seconds = float(timegm(modified)) if isinstance(modified, tuple) else modified
        timestamp = datetime.fromtimestamp(seconds, UTC)
    except (OSError, OverflowError, ValueError) as error:
        raise build_conversion_validation_error(
            "The archive contains an invalid member timestamp."
        ) from error
    loses_metadata = member.has_extra_metadata
    if target_format == "zip":
        loses_metadata |= timestamp.year < 1980 or timestamp.year > 2107 or seconds % 2 != 0
        if timestamp.year < 1980:
            timestamp = datetime(1980, 1, 1, tzinfo=UTC)
        elif timestamp.year > 2107:
            timestamp = datetime(2107, 12, 31, 23, 59, 58, tzinfo=UTC)
        target_modified: float | tuple[int, int, int, int, int, int] = (
            timestamp.year,
            timestamp.month,
            timestamp.day,
            timestamp.hour,
            timestamp.minute,
            timestamp.second - timestamp.second % 2,
        )
    else:
        target_modified = seconds
    if loses_metadata and not allow_metadata_loss:
        raise build_conversion_consent_error("The archive has metadata the target cannot preserve.")
    return replace(member, modified=target_modified, has_extra_metadata=False)


def _digest_chunks(
    chunks: Iterator[bytes], update: Callable[[bytes], None], checkpoint: Callable[[], None]
) -> Iterator[bytes]:
    for chunk in chunks:
        checkpoint()
        update(chunk)
        yield chunk


def repack_archive(
    source_path: str,
    output: ConversionStageWriter,
    output_path: str,
    checkpoint: Callable[[], None],
    *,
    source_format: ArchiveContainer,
    target_format: ArchiveContainer,
    maximum_expanded_bytes: int,
    allow_metadata_loss: bool,
) -> bool:
    limits = replace(default_archive_resource_limits(), max_expanded_bytes=maximum_expanded_bytes)
    expected: dict[str, tuple[ArchiveMember, str]] = {}
    metadata_changed = False
    try:
        with (
            open_binary(source_path, mode="rb") as source,
            ConversionStageStream(output, checkpoint) as stage,
            _open_writer(stage, target_format) as write,
        ):

            def convert(member: ArchiveMember, chunks: Iterator[bytes]) -> None:
                nonlocal metadata_changed
                normalized = _target_member(member, target_format, allow_metadata_loss)
                metadata_changed |= member.has_extra_metadata
                if isinstance(normalized.modified, tuple) and not isinstance(
                    member.modified, tuple
                ):
                    metadata_changed |= timegm(normalized.modified) != member.modified
                digest = sha256()
                write(normalized, _digest_chunks(chunks, digest.update, checkpoint))
                expected[member.name] = (normalized, digest.hexdigest())

            archive_metadata = stream_archive_members(
                source, source_format, limits, convert, checkpoint
            )
            if archive_metadata and not allow_metadata_loss:
                raise build_conversion_consent_error(
                    "The archive has metadata the target cannot preserve."
                )
        output.handle.flush()

        def verify(member: ArchiveMember, chunks: Iterator[bytes]) -> None:
            digest = sha256()
            for chunk in chunks:
                checkpoint()
                digest.update(chunk)
            normalized = _target_member(member, target_format, True)
            if expected.pop(member.name, None) != (normalized, digest.hexdigest()):
                raise StateError("The repacked archive differs from the verified members.")

        with open_binary(output_path, mode="rb") as converted:
            stream_archive_members(converted, target_format, limits, verify, checkpoint)
        if expected:
            raise StateError("The repacked archive is missing verified members.")
    except (
        tarfile.TarError,
        zipfile.BadZipFile,
        gzip.BadGzipFile,
        EOFError,
        zlib.error,
        ZstdError,
    ) as error:
        raise ArchiveCompressionError("The archive container is invalid or incomplete.") from error
    return metadata_changed or archive_metadata
