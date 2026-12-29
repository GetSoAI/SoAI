"""SoAI - Dispatch validated file conversion pairs to local engines [backend/files/conversion_dispatch.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, TypeGuard

from core.archives.archive_conversion import ArchiveConversionLimits, convert_archive
from core.config.byte_sizes import MIB_BYTES
from core.errors.exceptions import ValidationError
from core.errors.public_projection import project_specific_public_exception
from core.files.content_errors import (
    build_conversion_consent_error,
    build_conversion_validation_error,
)
from core.files.conversion_source import convert_original_file
from core.files.data_conversion import DataConversionLimits, convert_data
from core.files.pdf_image_conversion import PdfImageConversion, PdfImageLimits, convert_pdf_to_image
from core.media.audio_encoding import (
    AudioEncoding,
    audio_channels_supported,
    audio_encoding_profile,
    is_audio_format,
)
from core.media.embedded_subtitles import extract_embedded_subtitles
from core.media.probing import probe_audio
from core.media.staged_media_conversion import convert_audio_file, convert_image_file
from core.media.subtitle_conversion import SubtitleConversionLimits, convert_subtitles
from core.media.video_conversion import VideoConversionLimits, convert_video
from files.conversion_options import resolve_video_output_profile
from files.parsers.document_conversion import DocumentConversionLimits, convert_document

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator
    from contextlib import AbstractAsyncContextManager

    from core.archives.archive_conversion import ArchiveFormat
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.files.conversion_staging import ConversionResources, ConvertedFile
    from core.files.data_conversion import DataFormat
    from core.media.audio_encoding import AudioFormat
    from core.media.image_encoding import ImageEncodedFormat
    from core.media.media_source import MediaFileSource
    from core.media.subtitle_conversion import SubtitleFormat
    from core.media.video_encoding import VideoInputProfile
    from core.runtime.request_context import RequestContext
    from files.conversion_formats import ConversionPair
    from files.conversion_options import ConversionOptions
    from files.parsers.document_conversion import DocumentConversionResources
    from files.parsers.document_conversion_formats import DocumentTargetFormat

__all__ = (
    "CONVERSION_INPUT_BYTES",
    "ConversionWork",
    "prepare_conversion",
)

CONVERSION_INPUT_BYTES = 1024 * MIB_BYTES
_OUTPUT_BYTES = 4096 * MIB_BYTES
_TEXT_BYTES = 32 * MIB_BYTES
_PIXELS = 48_000_000


@dataclass(frozen=True, slots=True)
class ConversionWork:
    source: MediaFileSource
    source_name: str
    source_content_type: str
    pair: ConversionPair
    options: ConversionOptions
    cancellation: CancellationTokenProtocol
    deadline: MonotonicDeadline
    context: RequestContext
    resources: ConversionResources
    documents: DocumentConversionResources


def _archive(value: str) -> TypeGuard[ArchiveFormat]:
    return value in ("binary", "gzip", "zstd", "zip", "tar", "tar_gz", "tar_zst")


def _data(value: str) -> TypeGuard[DataFormat]:
    return value in ("csv", "tsv", "json", "jsonl", "yaml", "xlsx", "ods")


def _subtitle(value: str) -> TypeGuard[SubtitleFormat]:
    return value in ("srt", "vtt")


def _image(value: str) -> TypeGuard[ImageEncodedFormat]:
    return value in ("image/jpeg", "image/png", "image/webp")


def _document(value: str) -> TypeGuard[DocumentTargetFormat]:
    return value in ("html", "markdown", "pdf", "txt")


def _video_input_profile(source: str) -> VideoInputProfile:
    return "mp4_mov" if source in ("mp4", "mov") else "webm_matroska"


async def _prepare_audio(work: ConversionWork, target: AudioFormat) -> tuple[AudioEncoding, bool]:
    probed = await probe_audio(
        work.source, timeout_seconds=work.deadline.remaining_seconds(), inspect_metadata=True
    )
    sample_rate = work.options.sample_rate_hz or probed.sample_rate_hz
    channels = work.options.channels or probed.channels
    if not sample_rate or not channels:
        raise build_conversion_validation_error(
            "Set the sample rate and channel count for this source explicitly."
        )
    profile = audio_encoding_profile(target)
    if not profile.supports_sample_rate(sample_rate):
        raise build_conversion_validation_error("Choose a supported output sample rate.")
    if not audio_channels_supported(channels):
        raise build_conversion_validation_error("Choose one or two output channels.")
    metadata_changed = (
        probed.authored_metadata is not False
        or probed.stream_count > 1
        or (target == "wav" and (probed.sample_depth_bits or 0) > 16)
    )
    if metadata_changed and not work.options.allow_metadata_loss:
        raise build_conversion_consent_error(
            "Audio conversion can omit metadata, additional streams or sample precision."
        )
    bitrate = work.options.bitrate_kbps
    if bitrate is None and probed.bit_rate is not None:
        source_bitrate, remainder = divmod(probed.bit_rate, 1000)
        if not remainder and profile.supports_bitrate(source_bitrate):
            bitrate = source_bitrate
    await work.source.prepare_input(work.deadline)
    return AudioEncoding(target, sample_rate, bitrate, channels), metadata_changed


@asynccontextmanager
async def prepare_conversion(work: ConversionWork) -> AsyncGenerator[ConvertedFile, None]:
    async with AsyncExitStack() as retained:
        try:
            converted = await retained.enter_async_context(_open_conversion(work))
        except ValidationError as exception:
            if project_specific_public_exception(exception) is not None:
                raise
            raise build_conversion_validation_error(
                "The source file could not be converted. Check that it is intact, matches its file type, and stays within the supported size and content."
            ) from exception
        yield converted


def _open_conversion(work: ConversionWork) -> AbstractAsyncContextManager[ConvertedFile]:
    source, target = work.pair.source, work.pair.target
    image_content_type = f"image/{target}"
    match work.pair.family:
        case "original":
            return convert_original_file(
                work.source.descriptor,
                suffix=work.pair.output_suffix,
                content_type=work.source_content_type,
                maximum_bytes=CONVERSION_INPUT_BYTES,
                deadline=work.deadline,
                cancellation=work.cancellation,
                resources=work.resources,
            )
        case "archive" if _archive(target):
            return convert_archive(
                work.source.descriptor,
                source_format=source if _archive(source) else "binary",
                target_format=target,
                limits=ArchiveConversionLimits(
                    CONVERSION_INPUT_BYTES, _OUTPUT_BYTES, _OUTPUT_BYTES
                ),
                deadline=work.deadline,
                cancellation=work.cancellation,
                resources=work.resources,
                allow_metadata_loss=work.options.allow_metadata_loss,
            )
        case "data" if _data(source) and _data(target):
            return convert_data(
                work.source.descriptor,
                source_format=source,
                target_format=target,
                limits=DataConversionLimits(_TEXT_BYTES, _OUTPUT_BYTES, 500_000, 4096, MIB_BYTES),
                deadline=work.deadline,
                cancellation=work.cancellation,
                resources=work.resources,
                worksheet=work.options.worksheet,
                allow_metadata_loss=work.options.allow_metadata_loss,
            )
        case "subtitle" if _subtitle(source) and _subtitle(target):
            return convert_subtitles(
                work.source.descriptor,
                source_format=source,
                target_format=target,
                limits=SubtitleConversionLimits(_TEXT_BYTES, _TEXT_BYTES, 250_000),
                deadline=work.deadline,
                cancellation=work.cancellation,
                resources=work.resources,
                allow_metadata_loss=work.options.allow_metadata_loss,
            )
        case "video_subtitle" if _subtitle(target):
            return extract_embedded_subtitles(
                work.source,
                source_profile=_video_input_profile(source),
                target=target,
                track_number=work.options.subtitle_track,
                limits=SubtitleConversionLimits(CONVERSION_INPUT_BYTES, _TEXT_BYTES, 250_000),
                deadline=work.deadline,
                cancellation=work.cancellation,
                resources=work.resources,
            )
        case "image" if _image(image_content_type):
            return convert_image_file(
                work.source.descriptor,
                content_type=image_content_type,
                maximum_input_bytes=128 * MIB_BYTES,
                maximum_decoded_pixels=_PIXELS,
                maximum_output_bytes=128 * MIB_BYTES,
                deadline=work.deadline,
                cancellation=work.cancellation,
                resources=work.resources,
                resize=work.options.geometry,
                quality=work.options.image_quality,
                allow_metadata_loss=work.options.allow_metadata_loss,
            )
        case "document_image" if _image(image_content_type):
            return convert_pdf_to_image(
                work.source.descriptor,
                options=PdfImageConversion(
                    image_content_type, work.options.pdf_page, work.options.pdf_dpi or 144
                ),
                limits=PdfImageLimits(128 * MIB_BYTES, 128 * MIB_BYTES, _PIXELS),
                deadline=work.deadline,
                cancellation=work.cancellation,
                resources=work.resources,
            )
        case "audio" if is_audio_format(source) and is_audio_format(target):
            return convert_audio_file(
                work.source.descriptor,
                input_format=source,
                target_format=target,
                prepare_encoding=partial(_prepare_audio, work, target),
                maximum_input_bytes=CONVERSION_INPUT_BYTES,
                maximum_output_bytes=_OUTPUT_BYTES,
                deadline=work.deadline,
                cancellation=work.cancellation,
                resources=work.resources,
            )
        case "video":
            return convert_video(
                work.source.descriptor,
                input_profile=_video_input_profile(source),
                output_profile=resolve_video_output_profile(target, work.options.video_codec),
                resize=work.options.geometry,
                allow_metadata_loss=work.options.allow_metadata_loss,
                limits=VideoConversionLimits(CONVERSION_INPUT_BYTES, 7200, _PIXELS, _OUTPUT_BYTES),
                deadline=work.deadline,
                cancellation=work.cancellation,
                resources=work.resources,
            )
        case "document" if _document(target):
            return convert_document(
                work.source.descriptor,
                source_name=work.source_name if source != "pdf" else "source.pdf",
                target_format=target,
                limits=DocumentConversionLimits(CONVERSION_INPUT_BYTES, _TEXT_BYTES, _TEXT_BYTES),
                deadline=work.deadline,
                cancellation=work.cancellation,
                resources=work.documents,
                request_context=work.context,
                allow_metadata_loss=work.options.allow_metadata_loss,
            )
        case _:
            raise build_conversion_validation_error(
                "The source and target format pair is unsupported."
            )
