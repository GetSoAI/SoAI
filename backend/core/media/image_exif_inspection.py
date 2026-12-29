"""SoAI - Bounded structured EXIF inspection [backend/core/media/image_exif_inspection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from PIL.ExifTags import GPSTAGS, TAGS
from PIL.TiffImagePlugin import IFDRational

from core.errors.exceptions import ValidationError
from core.media.image_exif_tiff import EXIF_HEADER
from core.serialization.json import serialize_json_compact_stable_strict
from core.types.json import JSONDict, JSONValue
from core.types.json_value import copy_json_dict
from core.validation.integers import is_strict_int

if TYPE_CHECKING:
    from PIL.Image import Image

    type ExifValue = JSONValue | bytes | IFDRational | tuple[ExifValue, ...] | dict[int, ExifValue]

__all__ = ("inspect_image_exif", "fit_image_exif_to_framing")

_OPTIONAL_TAG_ERRORS = (
    OSError,
    SyntaxError,
    TypeError,
    ValueError,
    KeyError,
    ZeroDivisionError,
    OverflowError,
)


def _declared_directory_entries(image: Image, offset: int | None = None) -> int | None:
    raw = image.info.get("exif")
    if not isinstance(raw, bytes):
        return None
    data = raw.removeprefix(EXIF_HEADER)
    if len(data) < 8 or data[:2] not in (b"II", b"MM"):
        raise ValidationError("The EXIF directory header is truncated or invalid.")
    order: Literal["little", "big"] = "little" if data[:2] == b"II" else "big"
    signature = int.from_bytes(data[2:4], order)
    if signature == 42:
        minimum_offset, count_width, entry_width, offset_width = 8, 2, 12, 4
        initial_offset = int.from_bytes(data[4:8], order)
    elif signature == 43 and len(data) >= 16 and data[4:8] == (8).to_bytes(2, order) + b"\x00\x00":
        minimum_offset, count_width, entry_width, offset_width = 16, 8, 20, 8
        initial_offset = int.from_bytes(data[8:16], order)
    else:
        raise ValidationError("The EXIF directory header is unsupported or invalid.")
    position = initial_offset if offset is None else offset
    if position == 0:
        return 0
    if not minimum_offset <= position <= len(data) - count_width:
        raise ValidationError("The EXIF directory offset is outside its container.")
    count = int.from_bytes(data[position : position + count_width], order)
    if position + count_width + count * entry_width + offset_width > len(data):
        raise ValidationError("The EXIF directory entries are truncated.")
    return count


def fit_image_exif_to_framing(metadata: JSONDict, *, maximum_bytes: int) -> JSONDict:
    bounded = copy_json_dict(metadata)
    directories = bounded.get("directories")
    while len(serialize_json_compact_stable_strict(bounded).encode("utf-8")) > maximum_bytes:
        if not isinstance(directories, dict):
            raise ValidationError("EXIF inspection metadata cannot fit the worker framing limit.")
        for entries in reversed(directories.values()):
            if isinstance(entries, dict) and entries:
                entries.popitem()
                omitted = bounded.get("omitted_tags", 0)
                if not isinstance(omitted, int) or isinstance(omitted, bool) or omitted < 0:
                    raise ValidationError("EXIF inspection omission accounting is invalid.")
                bounded.update(status="partial", omitted_tags=omitted + 1, metadata_truncated=True)
                break
        else:
            raise ValidationError("EXIF inspection metadata cannot fit the worker framing limit.")
    return bounded


@dataclass(slots=True)
class _MetadataBudget:
    remaining_values: int = 512
    omitted_values: int = 0

    def value(self, value: ExifValue, depth: int = 0) -> JSONValue:
        if self.remaining_values <= 0 or depth >= 4:
            self.omitted_values += 1
            return {"type": "omitted"}
        self.remaining_values -= 1
        if isinstance(value, IFDRational):
            numerator = value.numerator
            return {
                "numerator": self.value(
                    numerator if isinstance(numerator, int | float) else int(numerator), depth + 1
                ),
                "denominator": self.value(int(value.denominator), depth + 1),
            }
        if isinstance(value, bytes):
            return {"type": "binary", "size_bytes": len(value)}
        if isinstance(value, str):
            if len(value) > 1024:
                self.omitted_values += 1
            return value[:1024]
        if isinstance(value, float) and not math.isfinite(value):
            return {"type": "non_finite", "value": str(value)}
        if value is None or isinstance(value, bool | int | float):
            return value
        if isinstance(value, dict):
            result: JSONDict = {}
            for index, (key, entry) in enumerate(value.items()):
                if index >= 128 or self.remaining_values <= 0:
                    self.omitted_values += len(value) - index
                    break
                result[str(key)[:1024]] = self.value(entry, depth + 1)
            return result
        result_values: list[JSONValue] = []
        for index, entry in enumerate(value):
            if index >= 128 or self.remaining_values <= 0:
                self.omitted_values += len(value) - index
                break
            result_values.append(self.value(entry, depth + 1))
        return result_values


def inspect_image_exif(image: Image) -> JSONDict:
    result: JSONDict = {
        "status": "empty",
        "directories": {},
        "omitted_tags": 0,
        "omitted_values": 0,
        "malformed_directories": 0,
    }
    directories: JSONDict = {}
    result["directories"] = directories
    malformed = 0
    try:
        root_count = _declared_directory_entries(image)
    except ValidationError:
        root_count = None
        malformed = 1
    try:
        exif = image.getexif()
    except _OPTIONAL_TAG_ERRORS:
        result.update(status="partial", malformed_directories=max(1, malformed))
        return result
    if not exif:
        if malformed:
            result.update(status="partial", malformed_directories=malformed)
        return result
    budget = _MetadataBudget()
    tags = 0
    omitted_tags = 0
    exif_directory: dict[int, ExifValue] = {}
    for directory_id, name in (
        (0, "ifd0"),
        (34665, "exif"),
        (34853, "gps"),
        (40965, "interoperability"),
    ):
        if directory_id == 40965 and 34665 not in exif:
            continue
        directory_malformed = directory_id == 0 and malformed > 0
        declared_count = root_count if directory_id == 0 else None
        pointer = (
            exif_directory.get(directory_id) if directory_id == 40965 else exif.get(directory_id)
        )
        if directory_id != 0 and pointer is not None:
            try:
                if not is_strict_int(pointer) or pointer < 0:
                    raise ValidationError("The EXIF directory pointer is invalid.")
                declared_count = _declared_directory_entries(image, pointer)
            except ValidationError:
                malformed += 1
                directory_malformed = True
        try:
            fields: dict[int, ExifValue] = (
                dict(exif) if directory_id == 0 else exif.get_ifd(directory_id)
            )
        except _OPTIONAL_TAG_ERRORS:
            if not directory_malformed:
                malformed += 1
            continue
        if directory_id == 34665:
            exif_directory = fields
        if declared_count is not None:
            omitted_tags += max(0, declared_count - len(fields))
        entries: JSONDict = {}
        directories[name] = entries
        for tag_id, value in fields.items():
            if tags >= 128:
                omitted_tags += 1
                continue
            tags += 1
            try:
                entry: JSONDict = {"value": budget.value(value)}
                tag_name = (GPSTAGS if directory_id == 34853 else TAGS).get(tag_id)
                if isinstance(tag_name, str):
                    entry["name"] = tag_name
                entries[str(tag_id)] = entry
                if (
                    len(
                        serialize_json_compact_stable_strict(result, ensure_ascii=False).encode(
                            "utf-8"
                        )
                    )
                    > 7680
                ):
                    del entries[str(tag_id)]
                    omitted_tags += 1
            except _OPTIONAL_TAG_ERRORS:
                entries.pop(str(tag_id), None)
                omitted_tags += 1
    result.update(
        status="partial" if malformed or omitted_tags or budget.omitted_values else "complete",
        omitted_tags=omitted_tags,
        omitted_values=budget.omitted_values,
        malformed_directories=malformed,
    )
    return result
