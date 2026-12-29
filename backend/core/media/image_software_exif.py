"""SoAI - Lossless software EXIF stamping of inspected image outputs [backend/core/media/image_software_exif.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
from dataclasses import replace
from io import BytesIO
from zlib import crc32

from PIL.PngImagePlugin import PngImageFile

from core.errors.exceptions import PayloadTooLargeError, ValidationError
from core.media.image_container_chunks import iter_image_container_chunks
from core.media.image_exif_tiff import EXIF_HEADER, replace_exif_software
from core.media.image_runtime_result import ImageProducedOutput
from core.meta.versioning import get_core_version

__all__ = ("stamp_image_software",)


def _jpeg(data: bytes, software: bytes) -> bytes:
    position = 2
    insertion = position
    exif_range: tuple[int, int] | None = None
    existing = None
    while position + 1 < len(data) and data[position] == 255:
        start = position
        while position < len(data) and data[position] == 255:
            position += 1
        if position == len(data) or data[position] in (0xDA, 0xD9):
            break
        marker = data[position]
        position += 1
        length = int.from_bytes(data[position : position + 2], "big")
        end = position + length
        if length < 2 or end > len(data):
            raise ValidationError("The generated JPEG contains a truncated segment.")
        if marker == 0xE0 and insertion == start:
            insertion = end
        if marker == 0xE1 and data.startswith(EXIF_HEADER, position + 2, end):
            if exif_range is not None:
                raise ValidationError("The generated JPEG has multiple EXIF segments.")
            exif_range = (start, end)
            existing = data[position + 2 + len(EXIF_HEADER) : end]
        position = end
    payload = replace_exif_software(existing, software)
    if payload == existing:
        return data
    length = len(payload) + len(EXIF_HEADER) + 2
    if length > 65535:
        raise PayloadTooLargeError("The generated JPEG has no room for the EXIF software stamp.")
    start, end = exif_range if exif_range is not None else (insertion, insertion)
    return b"".join(
        (
            memoryview(data)[:start],
            b"\xff\xe1",
            length.to_bytes(2, "big"),
            EXIF_HEADER,
            payload,
            memoryview(data)[end:],
        )
    )


_PNG_RAW_EXIF_KEY = "Raw profile type exif"


def _read_legacy_png_exif(data: bytes) -> bytes | None:
    try:
        with PngImageFile(BytesIO(data)) as image:
            profile = image.text.get(_PNG_RAW_EXIF_KEY)
            direct = image.info.get("exif")
            if isinstance(direct, bytes):
                return direct.removeprefix(EXIF_HEADER)
            if profile is None:
                return None
            lines = profile.split("\n", 3)
            return (
                bytes.fromhex(lines[3]).removeprefix(EXIF_HEADER) or None
                if len(lines) == 4
                else None
            )
    except (OSError, SyntaxError, ValueError) as exception:
        raise ValidationError(
            "The generated PNG has an invalid legacy EXIF profile."
        ) from exception


def _png(data: bytes, software: bytes) -> bytes:
    insertion = 33
    exif_range: tuple[int, int] | None = None
    existing = None
    legacy = False
    for name, start, body, end, next_position in iter_image_container_chunks(data, webp=False):
        if name == b"eXIf":
            if exif_range is not None:
                raise ValidationError("The generated PNG has multiple EXIF chunks.")
            exif_range = (start, next_position)
            existing = data[body:end]
        elif name in (b"tEXt", b"zTXt", b"iTXt") and (
            data.startswith(b"Raw profile type exif\0", body, end)
            or data.startswith(b"exif\0", body, end)
        ):
            legacy = True
        if name == b"IEND":
            break
    if existing is None and legacy:
        existing = _read_legacy_png_exif(data)
    payload = replace_exif_software(existing, software)
    if exif_range is not None and payload == existing:
        return data
    start, end = exif_range if exif_range is not None else (insertion, insertion)
    chunk_body = b"eXIf" + payload
    return b"".join(
        (
            memoryview(data)[:start],
            len(payload).to_bytes(4, "big"),
            chunk_body,
            crc32(chunk_body).to_bytes(4, "big"),
            memoryview(data)[end:],
        )
    )


def _riff_chunk(name: bytes, payload: bytes) -> bytes:
    return name + len(payload).to_bytes(4, "little") + payload + b"\x00" * (len(payload) % 2)


def _webp(output: ImageProducedOutput, software: bytes) -> bytes:
    data = output.image_bytes
    if int.from_bytes(data[4:8], "little") + 8 != len(data):
        raise ValidationError("The generated WebP has an invalid container size.")
    features = 0x08
    header_end = 12
    extended = None
    exif_range: tuple[int, int] | None = None
    existing = None
    insertion = len(data)
    for name, start, body, end, next_position in iter_image_container_chunks(data, webp=True):
        if name == b"VP8X":
            if start != 12 or end - body != 10:
                raise ValidationError("The generated WebP has an invalid extended header.")
            extended = data[body:end]
            header_end = next_position
        elif name == b"EXIF":
            if exif_range is not None:
                raise ValidationError("The generated WebP has multiple EXIF chunks.")
            exif_range = (start, next_position)
            existing = data[body:end].removeprefix(EXIF_HEADER)
        elif name == b"ICCP":
            features |= 0x20
        elif name == b"XMP ":
            features |= 0x04
            insertion = min(insertion, start)
        elif name == b"VP8L" and end - body >= 5 and data[body + 4] & 0x10:
            features |= 0x10
    payload = replace_exif_software(existing, software)
    if payload == existing and extended is not None and extended[0] & 0x08:
        return data
    extended = (
        bytes((extended[0] | 0x08,)) + extended[1:]
        if extended is not None
        else bytes((features, 0, 0, 0))
        + (output.geometry.width - 1).to_bytes(3, "little")
        + (output.geometry.height - 1).to_bytes(3, "little")
    )
    header = _riff_chunk(b"VP8X", extended)
    metadata = _riff_chunk(b"EXIF", payload)
    start, end = exif_range if exif_range is not None else (insertion, insertion)
    riff_size = 4 + len(header) + start - header_end + len(metadata) + len(data) - end
    return b"".join(
        (
            b"RIFF",
            riff_size.to_bytes(4, "little"),
            b"WEBP",
            header,
            memoryview(data)[header_end:start],
            metadata,
            memoryview(data)[end:],
        )
    )


def stamp_image_software(output: ImageProducedOutput, maximum_bytes: int) -> ImageProducedOutput:
    software = f"SoAI v{get_core_version()}\x00".encode("ascii")
    match output.content_type:
        case "image/jpeg":
            data = _jpeg(output.image_bytes, software)
        case "image/png":
            data = _png(output.image_bytes, software)
        case "image/webp":
            data = _webp(output, software)
        case _:
            raise ValidationError(
                "The generated image format does not support the EXIF software stamp."
            )
    if len(data) > maximum_bytes:
        failure = PayloadTooLargeError("The stamped image exceeds its output byte budget.")
        failure.public_message = "The image with its SoAI version tag exceeds the size limit. Request smaller or fewer images."
        raise failure
    if data is output.image_bytes:
        return output
    return replace(output, image_bytes=data, sha256_hex=hashlib.sha256(data).hexdigest())
