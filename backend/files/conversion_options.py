"""SoAI - Local file conversion options and consent [backend/files/conversion_options.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from core.archives.archive_conversion import is_archive_container
from core.files.content_errors import (
    build_conversion_consent_error,
    build_conversion_validation_error,
)
from core.media.audio_encoding import (
    audio_channels_supported,
    audio_encoding_profile,
    is_audio_format,
)
from files.parsers.document_conversion_formats import is_office_document_reflow

if TYPE_CHECKING:
    from core.media.conversion_geometry import ConversionGeometry
    from core.media.video_encoding import VideoOutputProfile
    from core.types.json import JSONDict
    from files.conversion_formats import ConversionPair

__all__ = (
    "ConversionOptions",
    "describe_conversion_losses",
    "resolve_video_output_profile",
    "validate_conversion_options",
)


@dataclass(frozen=True, slots=True)
class ConversionOptions:
    allow_metadata_loss: bool = False
    sample_rate_hz: int | None = None
    channels: int | None = None
    bitrate_kbps: int | None = None
    video_codec: Literal["h264", "hevc", "vp9"] | None = None
    geometry: ConversionGeometry | None = None
    image_quality: int | None = None
    pdf_page: int | None = None
    pdf_dpi: int | None = None
    worksheet: str | None = None
    subtitle_track: int | None = None


def resolve_video_output_profile(
    target: str, codec: Literal["h264", "hevc", "vp9"] | None
) -> VideoOutputProfile:
    if target == "mp4" and codec in {None, "h264"}:
        return "mp4_h264"
    if target == "mp4" and codec == "hevc":
        return "mp4_h265"
    if target == "webm" and codec in {None, "vp9"}:
        return "webm_vp9"
    raise build_conversion_validation_error(
        "The selected video codec is incompatible with the output container."
    )


def _is_workbook_export(pair: ConversionPair) -> bool:
    return pair.family == "data" and pair.source in ("xlsx", "ods")


def _required_conversion_consent(pair: ConversionPair) -> str | None:
    if pair.family == "video_subtitle":
        return "Subtitle export can omit track metadata and styling."
    if is_office_document_reflow(pair.source, pair.target):
        return "Office reflow can omit original layout and media."
    if _is_workbook_export(pair):
        return "Workbook export keeps one worksheet and can omit its formatting and formula expressions."
    return None


def _source_dependent_loss(pair: ConversionPair) -> str | None:
    match pair.family:
        case "image":
            if pair.target == "jpeg":
                return "Image conversion can omit transparency or ancillary image metadata."
            return "Image conversion can omit ancillary metadata, including color profiles it cannot preserve."
        case "audio":
            if pair.target == "wav":
                return "WAV conversion can omit metadata, additional streams or sample precision above 16 bits."
            return "Audio conversion can omit metadata or additional streams."
        case "video":
            return "Video conversion can omit additional tracks, chapters or metadata."
        case "subtitle":
            if pair.source == "vtt":
                return "SRT can omit WebVTT identifiers, positioning, markup, header metadata, styles, regions or notes."
            return "WebVTT conversion can omit SRT font markup."
        case "archive":
            if pair.source == "gzip":
                return "Conversion can omit authored gzip header metadata."
            if pair.target == "zip":
                return "Archive conversion can omit extra metadata or change member timestamps to fit ZIP."
            if is_archive_container(pair.source):
                return "Archive conversion can omit extra archive or member metadata."
            return None
        case "data" | "document" | "document_image" | "original" | "video_subtitle":
            return None


def describe_conversion_losses(pair: ConversionPair) -> list[JSONDict]:
    required_consent = _required_conversion_consent(pair)
    if required_consent is not None:
        return [{"description": required_consent, "consent": "required"}]
    source_dependent_loss = _source_dependent_loss(pair)
    if source_dependent_loss is not None:
        return [{"description": source_dependent_loss, "consent": "source_dependent"}]
    return []


def validate_conversion_options(
    pair: ConversionPair, options: ConversionOptions, *, planning: bool
) -> None:
    if pair.family == "original" and options != ConversionOptions():
        raise build_conversion_validation_error(
            "The original target accepts no options that change the file."
        )
    if options.subtitle_track is not None and pair.family != "video_subtitle":
        raise build_conversion_validation_error(
            "A subtitle track can be selected only for embedded subtitle export."
        )
    if not planning and not options.allow_metadata_loss:
        consent = _required_conversion_consent(pair)
        if consent is not None:
            raise build_conversion_consent_error(consent)
    if options.worksheet is not None and not _is_workbook_export(pair):
        raise build_conversion_validation_error(
            "A worksheet can be selected only for a workbook export."
        )
    if (
        options.pdf_page is not None or options.pdf_dpi is not None
    ) and pair.family != "document_image":
        raise build_conversion_validation_error("PDF page and DPI apply only to PDF page images.")
    if options.geometry is not None and pair.family not in ("image", "video"):
        raise build_conversion_validation_error("Width and height apply only to images and video.")
    if options.image_quality is not None and pair.family != "image":
        raise build_conversion_validation_error("image_quality applies only to images.")
    if options.video_codec is not None and pair.family != "video":
        raise build_conversion_validation_error("video_codec applies only to video conversions.")
    if pair.family == "video":
        resolve_video_output_profile(pair.target, options.video_codec)
    if pair.family != "audio":
        if any(
            value is not None
            for value in (options.sample_rate_hz, options.channels, options.bitrate_kbps)
        ):
            raise build_conversion_validation_error(
                "Sample rate, channel count and bitrate apply only to audio."
            )
        return
    if not is_audio_format(pair.target):
        raise build_conversion_validation_error("The target audio format is unsupported.")
    profile = audio_encoding_profile(pair.target)
    if options.sample_rate_hz is not None and not profile.supports_sample_rate(
        options.sample_rate_hz
    ):
        raise build_conversion_validation_error(
            "The sample rate is unsupported by the target audio format."
        )
    if options.channels is not None and not audio_channels_supported(options.channels):
        raise build_conversion_validation_error("Specify one or two audio channels.")
    if options.bitrate_kbps is not None and not profile.supports_bitrate(options.bitrate_kbps):
        raise build_conversion_validation_error(
            "The bitrate is unsupported by the target audio format."
        )
