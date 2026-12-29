"""SoAI - TIFF EXIF software tag replacement [backend/core/media/image_exif_tiff.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import Literal

from PIL.ExifTags import Base
from PIL.Image import Exif
from PIL.TiffTags import lookup

from core.errors.exceptions import ValidationError

__all__ = ("EXIF_HEADER", "replace_exif_software")


EXIF_HEADER = b"Exif\x00\x00"


_FIELD_WIDTHS = (0, 1, 1, 2, 4, 8, 1, 1, 2, 4, 8, 4, 8)
_OFFSET_TAGS = frozenset({273, 288, 324, 330, 513, 519, 520, 521, 34665, 34853, 37500, 40965})


def _can_replace_value(
    existing: bytes,
    entries: dict[int, int],
    directory_end: int,
    value_start: int,
    value_end: int,
    order: Literal["little", "big"],
) -> bool:
    if (
        not directory_end <= value_start < value_end <= len(existing)
        or int.from_bytes(existing[directory_end - 4 : directory_end], order) != 0
    ):
        return False
    for tag, position in entries.items():
        if tag == Base.Software:
            continue
        field_type = int.from_bytes(existing[position + 2 : position + 4], order)
        if (
            not 0 < field_type < len(_FIELD_WIDTHS)
            or tag in _OFFSET_TAGS
            or lookup(tag).name == "unknown"
        ):
            return False
        size = (
            int.from_bytes(existing[position + 4 : position + 8], order) * _FIELD_WIDTHS[field_type]
        )
        if size > 4:
            start = int.from_bytes(existing[position + 8 : position + 12], order)
            if start < value_end and value_start < start + size:
                return False
    return True


def _software_entry(length: int, value_offset: int, order: Literal["little", "big"]) -> bytes:
    return (
        Base.Software.to_bytes(2, order)
        + (2).to_bytes(2, order)
        + length.to_bytes(4, order)
        + value_offset.to_bytes(4, order)
    )


def replace_exif_software(existing: bytes | None, software: bytes) -> bytes:
    if existing is None:
        exif = Exif()
        exif[Base.Software] = software[:-1].decode("ascii")
        return exif.tobytes().removeprefix(EXIF_HEADER)
    if len(existing) < 14 or existing[:2] not in (b"II", b"MM"):
        raise ValidationError("The generated image has an invalid EXIF header.")
    little = existing[:2] == b"II"
    order: Literal["little", "big"] = "little" if little else "big"
    if int.from_bytes(existing[2:4], order) != 42:
        raise ValidationError("The generated image has an unsupported EXIF directory.")
    offset = int.from_bytes(existing[4:8], order)
    if not 8 <= offset <= len(existing) - 6 or offset % 2:
        raise ValidationError("The generated image has an invalid EXIF directory offset.")
    count = int.from_bytes(existing[offset : offset + 2], order)
    end = offset + 2 + count * 12
    if end + 4 > len(existing):
        raise ValidationError("The generated image has a truncated EXIF directory.")
    entries: dict[int, int] = {}
    for index in range(offset + 2, end, 12):
        tag = int.from_bytes(existing[index : index + 2], order)
        if tag in entries:
            raise ValidationError("The generated image has duplicate EXIF entries.")
        entries[tag] = index
    previous = entries.get(Base.Software)
    alignment = b"\x00" if len(existing) % 2 else b""
    if previous is not None:
        previous_type = int.from_bytes(existing[previous + 2 : previous + 4], order)
        previous_count = int.from_bytes(existing[previous + 4 : previous + 8], order)
        previous_offset = int.from_bytes(existing[previous + 8 : previous + 12], order)
        if previous_type == 2 and previous_count >= len(software) and previous_offset >= 8:
            previous_end = previous_offset + previous_count
            if (
                previous_count == len(software)
                and existing[previous_offset:previous_end] == software
            ):
                return existing
            if _can_replace_value(existing, entries, end + 4, previous_offset, previous_end, order):
                return b"".join(
                    (
                        memoryview(existing)[:previous],
                        _software_entry(len(software), previous_offset, order),
                        memoryview(existing)[previous + 12 : previous_offset],
                        software,
                        memoryview(existing)[previous_offset + len(software) :],
                    )
                )
        return b"".join(
            (
                memoryview(existing)[:previous],
                _software_entry(len(software), len(existing) + len(alignment), order),
                memoryview(existing)[previous + 12 :],
                alignment,
                software,
            )
        )
    if count == 65535:
        raise ValidationError("The generated image has no room for an EXIF software entry.")
    new_offset = len(existing) + len(alignment)
    new_count = count + 1
    value_offset = new_offset + 6 + new_count * 12
    return b"".join(
        (
            existing[:4],
            new_offset.to_bytes(4, order),
            memoryview(existing)[8:],
            alignment,
            new_count.to_bytes(2, order),
            *(
                (
                    _software_entry(len(software), value_offset, order)
                    if tag == Base.Software
                    else existing[entries[tag] : entries[tag] + 12]
                )
                for tag in sorted((*entries, Base.Software))
            ),
            existing[end : end + 4],
            software,
        )
    )
