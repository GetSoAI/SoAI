"""SoAI - Deterministic read_video job identity helpers [backend/mcp/tools/read_video_identity.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import hashlib
import os
from contextlib import ExitStack, asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import cancellation_cleanup, deliver_pending_cancellation
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import StateError
from core.files.content_errors import FileContentChangedError
from core.files.content_verification import require_descriptor_snapshot_identity
from core.files.file_identity import FileIdentity
from core.files.protected_subtrees import require_unprotected_file_path
from core.filesystem.open_files import open_regular_file_descriptor_no_symlink
from core.read_video.records import ReadVideoSourceSignature
from core.serialization.json import serialize_json_compact_stable_strict
from mcp.tools.error import MCPToolError

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Callable

    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.types.json import JSONDict
    from mcp.tools.read_video_config import ReadVideoConfig

__all__ = (
    "ReadVideoSource",
    "open_read_video_source",
    "compute_config_signature",
    "compute_job_key",
    "compute_source_signature",
    "source_signature_from_stat",
    "require_unchanged_source_signature",
)


@dataclass(frozen=True, slots=True)
class ReadVideoSource:
    path: str
    descriptor: int
    identity: FileIdentity
    signature: ReadVideoSourceSignature
    pool: BoundedBlockingPool | None

    def _require_current(self) -> None:
        require_descriptor_snapshot_identity(self.descriptor, self.identity)
        try:
            path_identity = FileIdentity.from_stat(os.stat(self.path, follow_symlinks=False))
        except FileNotFoundError as error:
            raise FileContentChangedError("The video source was removed.") from error
        if not path_identity.matches_path_snapshot(self.identity):
            raise FileContentChangedError("The video source was replaced or changed.")

    def _rewind(self) -> int:
        self._require_current()
        os.lseek(self.descriptor, 0, os.SEEK_SET)
        return self.descriptor

    async def prepare_input(self, deadline: MonotonicDeadline) -> int:
        return await run_joined_thread_call(
            self._rewind,
            task_name="prepare-read-video-input",
            pool=self.pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
        )

    async def verify(self) -> None:
        await run_joined_thread_call(
            self._require_current,
            task_name="verify-read-video-input",
            pool=self.pool,
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
        )


def _open_source(
    path: str, workspace: str, protected_paths: tuple[str, ...], pool: BoundedBlockingPool | None
) -> ReadVideoSource:
    require_unprotected_file_path(path, protected_paths, operation="mcp.tools.read_video")
    descriptor = open_regular_file_descriptor_no_symlink(path, storage_root=workspace)
    with ExitStack() as resources:
        resources.callback(os.close, descriptor)
        status = os.fstat(descriptor)
        source = ReadVideoSource(
            path,
            descriptor,
            FileIdentity.from_stat(status),
            source_signature_from_stat(status),
            pool,
        )
        resources.pop_all()
    return source


@asynccontextmanager
async def open_read_video_source(
    path: str,
    *,
    workspace: Callable[[], str] | None,
    protected_paths: tuple[str, ...],
    pool: BoundedBlockingPool | None,
    deadline: MonotonicDeadline,
    expected: ReadVideoSourceSignature | None = None,
) -> AsyncGenerator[ReadVideoSource]:
    if workspace is None:
        raise StateError("Video reading requires a workspace.")
    source = await run_joined_thread_call(
        _open_source,
        path,
        workspace(),
        protected_paths,
        pool,
        task_name="open-read-video-input",
        pool=pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
        cancelled_result_cleanup=lambda result: os.close(result.descriptor),
        cancelled_result_cleanup_pool=pool,
    )
    try:
        if expected is not None and source.signature != expected:
            raise MCPToolError(-32602, "read_video source changed; start a new job.")
        yield source
    finally:
        await cancellation_cleanup(
            run_joined_thread_call(
                os.close,
                source.descriptor,
                task_name="close-read-video-input",
                pool=pool,
                retain_resources_until_complete=True,
            ),
            retain_resources_until_complete=True,
        )
    await deliver_pending_cancellation()


def source_signature_from_stat(stat: os.stat_result) -> ReadVideoSourceSignature:
    return ReadVideoSourceSignature(
        dev=stat.st_dev,
        inode=stat.st_ino,
        mtime_ns=stat.st_mtime_ns,
        size_bytes=stat.st_size,
    )


async def compute_source_signature(resolved_path: str) -> ReadVideoSourceSignature:
    try:
        stat = await asyncio.to_thread(os.stat, resolved_path)
    except OSError as exception:
        raise MCPToolError(-32602, "read_video could not read the source file.") from exception
    return source_signature_from_stat(stat)


async def require_unchanged_source_signature(
    resolved_path: str,
    expected: ReadVideoSourceSignature,
) -> None:
    if await compute_source_signature(resolved_path) != expected:
        raise MCPToolError(-32602, "read_video source changed; start a new job.")


def compute_config_signature(config: ReadVideoConfig) -> str:
    mapping: JSONDict = {
        "version": "v1",
        "max_frame_pixels": config.max_frame_pixels,
        "jpeg_quality": config.jpeg_quality,
        "audio_chunk_seconds": config.audio_chunk_seconds,
        "whisper_model": config.whisper_model,
    }
    payload = serialize_json_compact_stable_strict(mapping).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def compute_job_key(
    *,
    config_signature: str,
    resolved_path: str,
    source_signature: ReadVideoSourceSignature,
    range_start_seconds: float,
    range_end_seconds: float,
    frames_per_second: float,
    include_audio: bool,
    user_id: str | None = None,
) -> str:
    start_ms = round(range_start_seconds * 1000)
    end_ms = round(range_end_seconds * 1000)
    fps = round(float(frames_per_second), 4)
    mapping: JSONDict = {
        "version": "v1",
        "config_signature": config_signature,
        "resolved_path": resolved_path,
        "source": {
            "dev": source_signature.dev,
            "inode": source_signature.inode,
            "mtime_ns": source_signature.mtime_ns,
            "size_bytes": source_signature.size_bytes,
        },
        "range_start_ms": start_ms,
        "range_end_ms": end_ms,
        "frames_per_second": fps,
        "include_audio": bool(include_audio),
    }
    if user_id is not None:
        mapping["user_id"] = user_id
    payload = serialize_json_compact_stable_strict(mapping).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()
