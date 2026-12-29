"""SoAI - Bounded archive member streaming [backend/core/archives/archive_member_stream.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import gzip
import io
import tarfile
import zipfile
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from typing import TYPE_CHECKING, override

from core.archives.constants import CHUNK_READ_SIZE
from core.archives.resource_limits import ArchivePlanningBudget, ArchiveResourceLimits
from core.archives.tar_plan import build_tar_extraction_plan
from core.archives.tar_stream_budget import ResourceLimitedTarFile
from core.archives.zip_bounded_read import iter_bounded_zip_member
from core.archives.zip_creation import PortableZipPathIndex
from core.archives.zip_directory_budget import validate_zip_directory_budget
from core.archives.zip_plan import ZipPlanPolicy, build_validated_zip_plan
from core.archives.zstandard_reading import ZstandardArchiveReader
from core.config.byte_sizes import MIB_BYTES
from core.errors.exceptions import PayloadTooLargeError, ValidationError
from core.files.content_errors import build_conversion_validation_error
from core.files.staged_transfer import iter_reader_chunks

if TYPE_CHECKING:
    from io import BufferedReader
    from typing import Literal

    type ArchiveContainer = Literal["zip", "tar", "tar_gz", "tar_zst"]

__all__ = ("ArchiveMember", "stream_archive_members")

_DECODER_MEMORY_BYTES = 64 * MIB_BYTES


@dataclass(frozen=True, slots=True)
class ArchiveMember:
    name: str
    is_directory: bool
    size: int
    mode: int
    modified: float | tuple[int, int, int, int, int, int]
    has_extra_metadata: bool


class _TarStreamBudget(io.RawIOBase):
    def __init__(
        self,
        read: Callable[[int], bytes],
        limits: ArchiveResourceLimits,
        checkpoint: Callable[[], None],
    ) -> None:
        super().__init__()
        self._read = read
        self._checkpoint = checkpoint
        self._last_chunk = b""
        self._remaining = (
            limits.max_expanded_bytes
            + limits.max_aggregate_metadata_bytes
            + limits.max_members * 1024
            + 10240
        )

    @override
    def read(self, size: int = -1) -> bytes:
        if size < 0:
            raise ValidationError("The TAR stream must be read in bounded chunks.")
        self._checkpoint()
        chunk = self._read(min(size, self._remaining + 1))
        if len(chunk) > self._remaining:
            raise PayloadTooLargeError("The TAR stream exceeds its byte limit.")
        self._remaining -= len(chunk)
        self._last_chunk = chunk
        return chunk

    def drain(self) -> None:
        empty_block = b"\0" * tarfile.BLOCKSIZE
        if self._last_chunk != empty_block or self.read(tarfile.BLOCKSIZE) != empty_block:
            raise build_conversion_validation_error("The TAR archive has no complete end marker.")
        for chunk in iter_reader_chunks(self.read, chunk_size=CHUNK_READ_SIZE):
            if chunk.strip(b"\0"):
                raise build_conversion_validation_error(
                    "The TAR archive has data after its end marker."
                )


def _zip_members(
    source: BufferedReader,
    limits: ArchiveResourceLimits,
    visit: Callable[[ArchiveMember, Iterator[bytes]], None],
    checkpoint: Callable[[], None],
) -> bool:
    validate_zip_directory_budget(source, limits)
    budget = ArchivePlanningBudget(limits)
    paths = PortableZipPathIndex()
    with zipfile.ZipFile(source) as archive:
        plan = build_validated_zip_plan(
            archive, policy=ZipPlanPolicy.strict_portable_paths(resource_limits=limits)
        )
        for item in plan.members:
            checkpoint()
            name = paths.add(item.archive_path, is_directory=item.is_directory)
            info = item.zip_info
            if item.is_directory and item.file_size:
                raise build_conversion_validation_error("A ZIP directory cannot contain data.")
            mode = (
                (item.unix_mode & 0o777)
                if item.unix_mode
                else (0o755 if item.is_directory else 0o644)
            )
            member = ArchiveMember(
                name,
                item.is_directory,
                item.file_size,
                mode,
                info.date_time,
                bool(info.comment or info.extra or item.unix_mode & 0o7000),
            )
            visit(
                member,
                iter_bounded_zip_member(
                    source,
                    archive,
                    info,
                    metadata_budget=budget,
                    maximum_bytes=item.file_size,
                    maximum_decoder_memory_bytes=_DECODER_MEMORY_BYTES,
                ),
            )
        return bool(archive.comment)


@contextmanager
def _tar_input(
    source: BufferedReader,
    container: ArchiveContainer,
    limits: ArchiveResourceLimits,
    checkpoint: Callable[[], None],
) -> Generator[tuple[ResourceLimitedTarFile, _TarStreamBudget]]:
    source.seek(0)
    with (
        gzip.GzipFile(fileobj=source, mode="rb")
        if container == "tar_gz"
        else ZstandardArchiveReader(source) if container == "tar_zst" else nullcontext(source)
    ) as stream:
        reader = _TarStreamBudget(stream.read, limits, checkpoint)
        with ResourceLimitedTarFile.open(
            fileobj=reader, mode="r|", bufsize=tarfile.BLOCKSIZE
        ) as archive:
            archive.progress_check = checkpoint
            yield archive, reader


def _safe_tar_members(
    archive: ResourceLimitedTarFile, limits: ArchiveResourceLimits
) -> Iterator[tarfile.TarInfo]:
    paths = PortableZipPathIndex()
    for member in archive:
        if (
            member.type not in {tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE}
            or member.issparse()
            or (member.isdir() and member.size)
        ):
            raise build_conversion_validation_error(
                "The TAR archive contains an unsupported member type."
            )
        paths.add(member.name, is_directory=member.isdir())
        yield member
        if archive.planning_budget.expanded_bytes > limits.max_expanded_bytes:
            raise PayloadTooLargeError("Archive content exceeds its expanded byte limit.")


def _tar_members(
    source: BufferedReader,
    container: ArchiveContainer,
    limits: ArchiveResourceLimits,
    visit: Callable[[ArchiveMember, Iterator[bytes]], None],
    checkpoint: Callable[[], None],
) -> bool:
    with _tar_input(source, container, limits, checkpoint) as (archive, reader):
        build_tar_extraction_plan(
            _safe_tar_members(archive, limits),
            budget=archive.planning_budget,
            progress_check=checkpoint,
        )
        reader.drain()
    with _tar_input(source, container, limits, checkpoint) as (archive, reader):
        for info in archive:
            checkpoint()
            directory = info.isdir()
            name = info.name.rstrip("/") + ("/" if directory else "")
            member = ArchiveMember(
                name,
                directory,
                info.size,
                info.mode & 0o777,
                float(info.mtime),
                bool(
                    info.mode & 0o7000
                    or info.uid
                    or info.gid
                    or info.uname
                    or info.gname
                    or info.pax_headers.keys() - {"path", "size", "mtime"}
                ),
            )
            if directory:
                visit(member, iter(()))
            else:
                content = archive.extractfile(info)
                if content is None:
                    raise ValidationError("The TAR member has no readable content.")
                with content:
                    visit(member, iter_reader_chunks(content.read, chunk_size=CHUNK_READ_SIZE))
        reader.drain()
        return bool(archive.pax_headers.keys() - {"path", "size", "mtime"})


def stream_archive_members(
    source: BufferedReader,
    container: ArchiveContainer,
    limits: ArchiveResourceLimits,
    visit: Callable[[ArchiveMember, Iterator[bytes]], None],
    checkpoint: Callable[[], None],
) -> bool:
    if container == "zip":
        return _zip_members(source, limits, visit, checkpoint)
    return _tar_members(source, container, limits, visit, checkpoint)
