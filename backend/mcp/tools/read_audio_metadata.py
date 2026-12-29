"""SoAI - MCP read_audio source and container metadata [backend/mcp/tools/read_audio_metadata.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from core.concurrency.joined_thread_call import run_joined_thread_call
from core.files.document_type_detection import detect_mime_from_descriptor

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.media.media_source import MediaFileSource
    from core.media.types import AudioProbeResult
    from core.types.json import JSONDict

__all__ = ("build_audio_container_metadata", "build_audio_source_metadata")


async def build_audio_source_metadata(
    source: MediaFileSource, deadline: MonotonicDeadline
) -> JSONDict:
    mime_type = await run_joined_thread_call(
        detect_mime_from_descriptor,
        source.descriptor,
        source.path,
        task_name="identify-audio-source-mime",
        pool=source.pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
    )
    filename = os.path.basename(source.path)
    _root, extension = os.path.splitext(filename)
    return {
        "path": source.path,
        "filename": filename,
        "extension": extension.lower(),
        "mime_type": mime_type or "application/octet-stream",
        "size_bytes": source.identity.size,
    }


def build_audio_container_metadata(probe: AudioProbeResult) -> JSONDict:
    metadata: JSONDict = {"metadata_available": True, "duration_seconds": probe.duration_seconds}
    metadata.update(probe.tags)
    bit_rate = probe.bit_rate or probe.single_stream_container_bit_rate
    if bit_rate is not None and bit_rate >= 1000:
        metadata["bitrate_kbps"] = bit_rate // 1000
    if probe.sample_rate_hz is not None:
        metadata["sample_rate_hz"] = probe.sample_rate_hz
    if probe.channels is not None:
        metadata["channels"] = probe.channels
    return metadata
