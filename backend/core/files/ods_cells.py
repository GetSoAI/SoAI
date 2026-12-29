"""SoAI - Bounded OpenDocument spreadsheet cell decoding [backend/core/files/ods_cells.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import PayloadTooLargeError
from core.files.content_errors import build_conversion_validation_error

if TYPE_CHECKING:
    from xml.etree.ElementTree import Element

__all__ = (
    "ODF_OFFICE_NAMESPACE",
    "ODF_TABLE_NAMESPACE",
    "ODF_TEXT_NAMESPACE",
    "ods_cell_value",
    "ods_repeat",
)

ODF_TABLE_NAMESPACE = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
ODF_OFFICE_NAMESPACE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
ODF_TEXT_NAMESPACE = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"


def ods_repeat(element: Element, attribute: str) -> int:
    repeat = element.get(f"{{{ODF_TABLE_NAMESPACE}}}{attribute}", "1")
    if not repeat.isascii() or not repeat.isdecimal() or len(repeat) > 8 or int(repeat) <= 0:
        raise build_conversion_validation_error("The worksheet has an invalid repetition count.")
    return int(repeat)


def _open_document_text(element: Element, maximum: int, depth: int) -> str:
    if depth > 64:
        raise PayloadTooLargeError("The worksheet text exceeds its nesting limit.")
    parts = [element.text or ""]
    gathered = len(parts[0])
    if gathered > maximum:
        raise PayloadTooLargeError("The worksheet text exceeds the cell limit.")
    for child in element:
        if child.tag == f"{{{ODF_TEXT_NAMESPACE}}}s":
            count = child.get(f"{{{ODF_TEXT_NAMESPACE}}}c", "1")
            if not count.isascii() or not count.isdecimal() or len(count) > 8:
                raise build_conversion_validation_error(
                    "The worksheet contains an invalid space count."
                )
            if not 1 <= int(count) <= maximum - gathered:
                raise PayloadTooLargeError("The worksheet text exceeds the cell limit.")
            value = " " * int(count)
        elif child.tag == f"{{{ODF_TEXT_NAMESPACE}}}tab":
            value = "\t"
        elif child.tag == f"{{{ODF_TEXT_NAMESPACE}}}line-break":
            value = "\n"
        elif child.tag in (f"{{{ODF_TEXT_NAMESPACE}}}span", f"{{{ODF_TEXT_NAMESPACE}}}a"):
            value = _open_document_text(child, maximum - gathered, depth + 1)
        else:
            raise build_conversion_validation_error(
                "The worksheet contains unsupported embedded cell text."
            )
        tail = child.tail or ""
        gathered += len(value) + len(tail)
        if gathered > maximum:
            raise PayloadTooLargeError("The worksheet text exceeds the cell limit.")
        parts.extend((value, tail))
    return "".join(parts)


def ods_cell_value(cell: Element, maximum: int) -> str:
    value_type = cell.get(f"{{{ODF_OFFICE_NAMESPACE}}}value-type")
    if value_type in (None, "string"):
        direct = cell.get(f"{{{ODF_OFFICE_NAMESPACE}}}string-value")
        if direct is not None:
            return direct
        paragraphs = cell.findall(f"{{{ODF_TEXT_NAMESPACE}}}p")
        if cell.get(f"{{{ODF_TABLE_NAMESPACE}}}formula") is not None and not paragraphs:
            raise build_conversion_validation_error(
                "The worksheet contains a formula without a cached value."
            )
        parts: list[str] = []
        remaining = maximum
        for paragraph in paragraphs:
            part = _open_document_text(paragraph, remaining, 0)
            remaining -= len(part) + 1
            parts.append(part)
        return "\n".join(parts)
    attribute = {
        "float": "value",
        "percentage": "value",
        "currency": "value",
        "boolean": "boolean-value",
        "date": "date-value",
        "time": "time-value",
    }.get(value_type)
    result = cell.get(f"{{{ODF_OFFICE_NAMESPACE}}}{attribute}") if attribute else None
    if result is None:
        raise build_conversion_validation_error(
            "The worksheet contains an unsupported or unspecified cell value."
        )
    return result
