"""SoAI - Content-based file MIME metadata [backend/core/files/file_mime_metadata.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.files.content_types import content_type_is_text, normalize_content_type
from core.files.descriptor_reading import read_descriptor_at
from core.files.mime_detection import detect_mime_type
from core.files.text_decoding import (
    MIME_SAMPLE_BYTES,
    AmbiguousTextEncodingError,
    BinaryContentError,
    UnsupportedTextEncodingError,
    decode_text_preview,
    has_unicode_mark,
    inspect_text,
)
from core.files.text_extensions import resolve_text_file_content_type_from_name
from core.filesystem.open_files import open_binary
from core.media_preview.media_preview_classification import classify_mime_type_for_file_preview

__all__ = (
    "MIME_SAMPLE_BYTES",
    "resolve_file_content_type",
    "resolve_file_preview_type",
    "native_preview_signature",
    "read_file_content_type",
    "read_descriptor_content_type",
)


def resolve_file_content_type(sample: bytes, filename: str, declared: str | None) -> str:
    normalized = normalize_content_type(declared)
    detected = detect_mime_type(sample)
    if detected is not None and detected not in {"text/plain", "application/zip"}:
        return detected
    hinted = detect_mime_type(sample, filename=filename)
    if detected == "application/zip":
        return hinted or detected
    if detected == "text/plain":
        if hinted is not None and content_type_is_text(hinted) and hinted != "text/plain":
            return hinted
        if normalized.startswith("text/"):
            return normalized
    if detected is not None:
        return detected
    if normalized and normalized not in {"application/octet-stream", "binary/octet-stream"}:
        return normalized
    return hinted or normalized or "application/octet-stream"


def read_file_content_type(path: str, filename: str, declared: str | None) -> str:
    with open_binary(path, mode="rb") as handle:
        sample = handle.read(MIME_SAMPLE_BYTES)
    return resolve_file_content_type(sample, filename, declared)


def read_descriptor_content_type(descriptor: int, filename: str, declared: str | None) -> str:
    return resolve_file_content_type(
        read_descriptor_at(descriptor, MIME_SAMPLE_BYTES, 0), filename, declared
    )


def resolve_file_preview_type(
    sample: bytes, filename: str, declared: str | None, *, truncated: bool
) -> str:
    hint = resolve_text_file_content_type_from_name(filename)
    binary = "application/octet-stream"
    if not sample:
        return binary if truncated else hint or binary
    if native_preview_signature(sample):
        return resolve_file_content_type(sample, filename, declared)
    marked = has_unicode_mark(sample)
    detected = resolve_file_content_type(sample, filename, declared)
    try:
        decoded = decode_text_preview(sample, truncated=truncated)
    except AmbiguousTextEncodingError:
        return hint or "text/plain"
    except UnsupportedTextEncodingError:
        return hint or "text/plain" if marked or hint else binary
    except BinaryContentError:
        return binary
    if decoded.encoding != "utf-8":
        return hint or "text/plain"
    if classify_mime_type_for_file_preview(detected) == "text":
        return hint if hint and detected == "text/plain" else detected
    return hint or "text/plain"


def native_preview_signature(sample: bytes, *, allow_svg_text: bool = False) -> bool:
    if has_unicode_mark(sample):
        return sample.startswith(b"\xff\xfe") and _consecutive_layer_one_frames(sample)
    if sample.startswith(
        (b"BM", b"ID3", b"ADIF", b"fLaC", b"OggS", b"BZh")
    ) and _printable_collision(sample):
        return False
    signature = detect_mime_type(sample)
    if allow_svg_text and signature == "image/svg+xml":
        return False
    return signature is not None and classify_mime_type_for_file_preview(signature) != "text"


def _consecutive_layer_one_frames(sample: bytes) -> bool:
    if len(sample) < 4:
        return False
    bitrate = sample[2] >> 4
    frequency = (sample[2] >> 2) & 3
    if bitrate in (0, 15) or frequency == 3:
        return False
    rate = (44100, 48000, 32000)[frequency]
    offset = 4 * (12 * bitrate * 32000 // rate + ((sample[2] >> 1) & 1))
    return (
        len(sample) >= offset + 4
        and sample[offset : offset + 2] in (b"\xff\xfe", b"\xff\xff")
        and (sample[offset + 2] >> 2) & 3 == frequency
    )


def _printable_collision(data: bytes) -> bool:
    if data.startswith(b"BZh") and len(data) > 3 and 49 <= data[3] <= 57:
        return False
    if data.startswith(b"ID3") and data[3:4] in (b"\x02", b"\x03", b"\x04"):
        return False
    if len(data) <= 4 or any(value < 32 and value not in (9, 10, 13) for value in data[:64]):
        return False
    return inspect_text(data, truncated=True)
