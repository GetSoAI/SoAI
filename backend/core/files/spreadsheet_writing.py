"""SoAI - Bounded text-valued Excel and OpenDocument workbook writing [backend/core/files/spreadsheet_writing.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
import re
from typing import TYPE_CHECKING
from xml.sax.saxutils import escape, quoteattr
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from core.errors.exceptions import PayloadTooLargeError, StateError, ValidationError
from core.files.conversion_staging import ConversionStageStream
from core.files.ods_cells import ODF_OFFICE_NAMESPACE, ODF_TABLE_NAMESPACE, ODF_TEXT_NAMESPACE
from core.files.spreadsheet_rows import (
    PACKAGE_RELATIONSHIPS,
    XLSX_NAMESPACE,
    XLSX_RELATIONSHIPS,
    read_spreadsheet_rows,
)
from core.files.spreadsheet_xml_package import MAX_SPREADSHEET_MEMBER_BYTES
from core.serialization.json import serialize_json_compact_stable_strict

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from core.files.conversion_staging import ConversionStageWriter
    from core.files.spreadsheet_rows import SpreadsheetFormat, SpreadsheetLimits

__all__ = ("write_text_spreadsheet",)

_ODF_MANIFEST_NAMESPACE = "urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"
_ODF_CONTENT_TYPE = "application/vnd.oasis.opendocument.spreadsheet"
_OFFICE_CONTENT_TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
_XLSX_MIME_PREFIX = "application/vnd.openxmlformats-officedocument.spreadsheetml"
_SHEET = "Sheet1"


def _column_name(position: int) -> str:
    letters: list[str] = []
    while position:
        position, remainder = divmod(position - 1, 26)
        letters.append(chr(ord("A") + remainder))
    return "".join(reversed(letters))


def _excel_content_types() -> str:
    return "".join(
        (
            f'<Types xmlns="{_OFFICE_CONTENT_TYPES}">',
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
            '<Default Extension="xml" ContentType="application/xml"/>',
            f'<Override PartName="/xl/workbook.xml" ContentType="{_XLSX_MIME_PREFIX}.sheet.main+xml"/>',
            f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{_XLSX_MIME_PREFIX}.worksheet+xml"/>',
            "</Types>",
        )
    )


def _excel_relationship(target: str, relationship: str) -> str:
    return "".join(
        (
            f'<Relationships xmlns="{PACKAGE_RELATIONSHIPS}">',
            f'<Relationship Id="rel1" Type="{XLSX_RELATIONSHIPS}/{relationship}" Target="{target}"/>',
            "</Relationships>",
        )
    )


def _excel_package(archive: ZipFile) -> tuple[str, str, str]:
    archive.writestr("[Content_Types].xml", _excel_content_types())
    archive.writestr("_rels/.rels", _excel_relationship("xl/workbook.xml", "officeDocument"))
    archive.writestr(
        "xl/workbook.xml",
        "".join(
            (
                f'<workbook xmlns="{XLSX_NAMESPACE}" xmlns:r="{XLSX_RELATIONSHIPS}">',
                f'<sheets><sheet name="{_SHEET}" sheetId="1" r:id="rel1"/></sheets></workbook>',
            )
        ),
    )
    archive.writestr(
        "xl/_rels/workbook.xml.rels", _excel_relationship("worksheets/sheet1.xml", "worksheet")
    )
    return (
        "xl/worksheets/sheet1.xml",
        f'<worksheet xmlns="{XLSX_NAMESPACE}"><sheetData>',
        "</sheetData></worksheet>",
    )


def _open_document_package(archive: ZipFile) -> tuple[str, str, str]:
    archive.writestr("mimetype", _ODF_CONTENT_TYPE, compress_type=ZIP_STORED)
    archive.writestr(
        "META-INF/manifest.xml",
        "".join(
            (
                f'<manifest:manifest xmlns:manifest="{_ODF_MANIFEST_NAMESPACE}" manifest:version="1.3">',
                f'<manifest:file-entry manifest:full-path="/" manifest:media-type="{_ODF_CONTENT_TYPE}"/>',
                '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>',
                "</manifest:manifest>",
            )
        ),
    )
    return (
        "content.xml",
        "".join(
            (
                f'<office:document-content xmlns:office="{ODF_OFFICE_NAMESPACE}" ',
                f'xmlns:table="{ODF_TABLE_NAMESPACE}" xmlns:text="{ODF_TEXT_NAMESPACE}" office:version="1.3">',
                f'<office:body><office:spreadsheet><table:table table:name="{_SHEET}">',
            )
        ),
        "</table:table></office:spreadsheet></office:body></office:document-content>",
    )


def _open_document_whitespace(match: re.Match[str]) -> str:
    value = match.group()
    if value == "\t":
        return "<text:tab/>"
    if value == "\n":
        return "<text:line-break/>"
    if value == "\r":
        return "&#13;"
    return f'<text:s text:c="{len(value)}"/>'


def _row_xml(row: list[str], row_number: int, target: SpreadsheetFormat) -> bytes:
    if target == "xlsx":
        values = [f'<row r="{row_number}">']
        for column, value in enumerate(row, start=1):
            protected = re.sub(
                r"_x[0-9a-fA-F]{4}_",
                lambda marker: f"_x005F_{marker.group()[1:]}",
                value,
            )
            text = escape(protected, {"\r": "&#13;"})
            values.append(
                f'<c r="{_column_name(column)}{row_number}" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'
            )
        values.append("</row>")
    else:
        values = ["<table:table-row>"]
        for value in row:
            text = re.sub(r"[\r\n\t]| +", _open_document_whitespace, escape(value))
            values.append(
                f'<table:table-cell office:value-type="string" office:string-value={quoteattr(value)}>'
                + f"<text:p>{text}</text:p></table:table-cell>"
            )
        values.append("</table:table-row>")
    return "".join(values).encode("utf-8")


def _check_row(row: list[str], limits: SpreadsheetLimits, row_number: int, columns: int) -> None:
    if row_number > limits.rows or columns > limits.columns or row_number * columns > limits.cells:
        raise PayloadTooLargeError("The generated workbook exceeds its table limits.")
    if not columns or len(row) != columns:
        raise ValidationError("A workbook requires nonempty rows with a consistent width.")
    for cell in row:
        if len(cell) > 32767 or len(cell.encode("utf-8")) > limits.cell_bytes:
            raise PayloadTooLargeError("A workbook cell exceeds its text limit.")
        if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", cell):
            raise ValidationError("A workbook cell contains a character unsupported by XML.")


def _row_payload(row: list[str]) -> bytes:
    return serialize_json_compact_stable_strict(row).encode("utf-8") + b"\n"


def write_text_spreadsheet(
    rows: Iterator[list[str]],
    output: ConversionStageWriter,
    output_path: str,
    target: SpreadsheetFormat,
    limits: SpreadsheetLimits,
    checkpoint: Callable[[], None],
) -> None:
    expected = hashlib.sha256()
    columns = 0
    with (
        ConversionStageStream(output, checkpoint) as stream,
        ZipFile(stream, mode="w", compression=ZIP_DEFLATED) as archive,
    ):
        path, start, end = (
            _excel_package(archive) if target == "xlsx" else _open_document_package(archive)
        )
        with archive.open(path, "w") as member:
            written = member.write(start.encode()) + len(end.encode())
            for row_number, row in enumerate(rows, start=1):
                checkpoint()
                if row_number == 1:
                    columns = len(row)
                _check_row(row, limits, row_number, columns)
                encoded = _row_xml(row, row_number, target)
                if written + len(encoded) > MAX_SPREADSHEET_MEMBER_BYTES:
                    raise PayloadTooLargeError("The generated sheet XML exceeds its byte limit.")
                written += member.write(encoded)
                expected.update(_row_payload(row))
            member.write(end.encode())
    output.handle.flush()
    observed = hashlib.sha256()
    for row in read_spreadsheet_rows(output_path, target, _SHEET, limits, checkpoint):
        checkpoint()
        observed.update(_row_payload(row))
    if observed.digest() != expected.digest():
        raise StateError("The generated workbook values differ from their source.")
