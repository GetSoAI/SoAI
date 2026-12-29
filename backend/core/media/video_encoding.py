"""SoAI - FFmpeg video encoding profiles [backend/core/media/video_encoding.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exceptions import ServiceUnavailableError, ValidationError
from core.media.ffmpeg_arguments import build_ffmpeg_extraction_prefix

if TYPE_CHECKING:
    from typing import Literal

    type VideoOutputProfile = Literal["mp4_h264", "mp4_h265", "webm_vp9"]
    type VideoInputProfile = Literal["mp4_mov", "webm_matroska"]


__all__ = (
    "VideoEncoding",
    "build_preview_argv",
    "aac_audio_arguments",
    "h264_video_arguments",
    "select_h264_encoder",
    "video_descriptor_input",
    "video_encoding",
    "require_video_input_profile",
    "require_video_output_profile",
)


_MP4_STREAM_ARGUMENTS = (
    "-movflags",
    "+delay_moov+frag_keyframe+default_base_moof",
    "-frag_duration",
    "1000000",
    "-frag_size",
    "4194304",
)


@dataclass(frozen=True, slots=True)
class VideoEncoding:
    muxer: str
    video_codec: str
    audio_codec: str
    video_arguments: tuple[str, ...]
    audio_encoder: str
    muxing_arguments: tuple[str, ...]

    def require_audio_encoder(self, encoders: frozenset[str]) -> None:
        if self.audio_encoder not in encoders:
            raise ServiceUnavailableError(
                "The selected video profile's audio encoder is unavailable in the managed FFmpeg runtime."
            )


def select_h264_encoder(encoders: frozenset[str]) -> Literal["libx264", "libopenh264"] | None:
    if "libx264" in encoders:
        return "libx264"
    return "libopenh264" if "libopenh264" in encoders else None


def h264_video_arguments(
    crf: int, *, encoder: Literal["libx264", "libopenh264"] = "libx264", preview: bool = False
) -> tuple[str, ...]:
    prefix = ("-c:v", encoder, "-pix_fmt", "yuv420p")
    if encoder == "libx264":
        return (*prefix, "-crf", str(crf), "-preset", "veryfast")
    if preview:
        quantizer = str(max(1, min(51, crf)))
        return (*prefix, "-rc_mode", "quality", "-qmin", quantizer, "-qmax", quantizer)
    return (*prefix, "-b:v", "2M")


def aac_audio_arguments(bitrate: str) -> tuple[str, ...]:
    return ("-c:a", "aac", "-b:a", bitrate)


def require_video_input_profile(profile: VideoInputProfile) -> None:
    if profile not in ("mp4_mov", "webm_matroska"):
        raise ValidationError("The video input profile is unsupported.")


def require_video_output_profile(profile: VideoOutputProfile) -> None:
    if profile not in ("mp4_h264", "mp4_h265", "webm_vp9"):
        raise ValidationError("The video output profile is unsupported.")


def video_encoding(profile: VideoOutputProfile, encoders: frozenset[str]) -> VideoEncoding:
    encoder: str
    if profile == "mp4_h264":
        selected = select_h264_encoder(encoders)
        if selected is None:
            raise ServiceUnavailableError(
                "The requested video encoder is unavailable in the managed FFmpeg runtime."
            )
        encoder = selected
        arguments = h264_video_arguments(23, encoder=selected)
        result = VideoEncoding("mp4", "h264", "aac", arguments, "aac", _MP4_STREAM_ARGUMENTS)
    elif profile == "mp4_h265":
        encoder = "libx265"
        result = VideoEncoding(
            "mp4",
            "hevc",
            "aac",
            (
                "-c:v",
                encoder,
                "-pix_fmt",
                "yuv420p",
                "-tag:v",
                "hvc1",
                "-preset",
                "fast",
                "-x265-params",
                "pools=none:frame-threads=1:log-level=error",
            ),
            "aac",
            _MP4_STREAM_ARGUMENTS,
        )
    elif profile == "webm_vp9":
        encoder = "libvpx-vp9"
        result = VideoEncoding(
            "webm",
            "vp9",
            "opus",
            ("-c:v", encoder, "-pix_fmt", "yuv420p", "-crf", "32", "-b:v", "0", "-cpu-used", "4"),
            "libopus",
            ("-cluster_time_limit", "1000", "-cluster_size_limit", "4194304"),
        )
    else:
        raise ValidationError("The video output profile is unsupported.")
    if encoder not in encoders:
        message = (
            "H.265 (HEVC) encoding is unavailable in the managed FFmpeg runtime. Choose H.264 MP4 or VP9 WebM."
            if profile == "mp4_h265"
            else "The requested video encoder is unavailable in the managed FFmpeg runtime."
        )
        raise ServiceUnavailableError(message)
    return result


def video_descriptor_input(profile: VideoInputProfile, maximum_pixels: int) -> tuple[str, ...]:
    demuxer: tuple[str, ...]
    if profile == "mp4_mov":
        demuxer = ("-f", "mov", "-enable_drefs", "0", "-use_absolute_path", "0")
    elif profile == "webm_matroska":
        demuxer = ("-f", "matroska")
    else:
        raise ValidationError("The video input profile is unsupported.")
    return ("-protocol_whitelist", "fd", "-max_pixels", str(maximum_pixels), *demuxer)


def build_preview_argv(
    start_seconds: float,
    *,
    duration_seconds: float,
    target_width: int,
    target_height: int,
    crf: int,
    executable: str,
    encoder: Literal["libx264", "libopenh264"],
    video_index: int,
    audio_index: int | None,
) -> list[str]:
    return [
        *build_ffmpeg_extraction_prefix(start_seconds, executable=executable),
        "-xerror",
        "-map",
        f"0:{video_index}",
        "-t",
        f"{duration_seconds:.6f}",
        "-vf",
        f"scale={target_width}:{target_height}:flags=bilinear,setsar=1",
        *h264_video_arguments(crf, encoder=encoder, preview=True),
        *(
            ("-map", f"0:{audio_index}", *aac_audio_arguments("96k"))
            if audio_index is not None
            else ("-an",)
        ),
        *_MP4_STREAM_ARGUMENTS,
        "-f",
        "mp4",
        "pipe:1",
    ]
