"""SoAI - Value-level worksheet selection and bounded row extraction [backend/core/files/spreadsheet_rows.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from core.config.byte_sizes import MIB_BYTES
from core.errors.exceptions import PayloadTooLargeError
from core.files.content_errors import build_conversion_validation_error
from core.files.ods_cells import (
    ODF_OFFICE_NAMESPACE,
    ODF_TABLE_NAMESPACE,
    ods_cell_value,
    ods_repeat,
)
from core.files.spreadsheet_xml_package import open_spreadsheet_package

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from typing import Literal
    from xml.etree.ElementTree import Element

    from core.files.spreadsheet_xml_package import SpreadsheetXmlPackage

    type SpreadsheetFormat = Literal["xlsx", "ods"]

__all__ = (
    "PACKAGE_RELATIONSHIPS",
    "SpreadsheetLimits",
    "XLSX_NAMESPACE",
    "XLSX_RELATIONSHIPS",
    "read_spreadsheet_rows",
)

XLSX_NAMESPACE = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
XLSX_RELATIONSHIPS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE_RELATIONSHIPS = "http://schemas.openxmlformats.org/package/2006/relationships"
_CELL_ADDRESS_PATTERN = r"([A-Z]{1,3})([1-9][0-9]{0,6})"


@dataclass(frozen=True, slots=True)
class SpreadsheetLimits:
    rows: int
    columns: int
    cell_bytes: int
    cells: int = 1_000_000
    row_bytes: int = MIB_BYTES


@dataclass(slots=True)
class _WorksheetValues:
    limits: SpreadsheetLimits
    values: dict[int, dict[int, str]] = field(default_factory=dict[int, dict[int, str]])
    row_sizes: dict[int, int] = field(default_factory=dict[int, int])
    column_count: int = 0
    row_count: int = 0
    cell_count: int = 0

    def set_cell(self, row: int, column: int, value: str, byte_count: int) -> None:
        if not (0 <= row < self.limits.rows and 0 <= column < self.limits.columns):
            raise PayloadTooLargeError("The worksheet exceeds the row or column limit.")
        if byte_count > self.limits.cell_bytes:
            raise PayloadTooLargeError("The worksheet contains a cell above the text limit.")
        if self.cell_count >= self.limits.cells:
            raise PayloadTooLargeError("The worksheet exceeds the cell limit.")
        if row not in self.values:
            self.values[row] = {}
        row_values = self.values[row]
        if column in row_values:
            raise build_conversion_validation_error(
                "The worksheet stores the same coordinate more than once."
            )
        row_size = self.row_sizes.get(row, 0) + byte_count
        if row_size > self.limits.row_bytes:
            raise PayloadTooLargeError("The expanded worksheet row exceeds the record byte limit.")
        self.row_sizes[row] = row_size
        row_values[column] = value
        self.cell_count += 1
        self.column_count = max(self.column_count, column + 1)
        self.row_count = max(self.row_count, row + 1)

    def rows(self) -> Iterator[list[str]]:
        if self.row_count * self.column_count > self.limits.cells:
            raise PayloadTooLargeError("The populated worksheet rectangle exceeds the cell limit.")
        for index in range(self.row_count):
            row = self.values.get(index, {})
            yield [row.get(column, "") for column in range(self.column_count)]


def _sheet_index(names: list[str], sheet: str | None) -> int:
    if not names or any(not name for name in names) or len(names) != len(set(names)):
        raise build_conversion_validation_error(
            "The workbook contains no unambiguous worksheet names."
        )
    if sheet is None:
        if len(names) != 1:
            raise build_conversion_validation_error(
                "Choose a worksheet name for a workbook with multiple sheets."
            )
        return 0
    if sheet not in names:
        raise build_conversion_validation_error("The selected worksheet does not exist.")
    return names.index(sheet)


def _excel_sheet_path(package: SpreadsheetXmlPackage, sheet: str | None) -> str:
    workbook = package.xml("xl/workbook.xml")
    if workbook.tag != f"{{{XLSX_NAMESPACE}}}workbook":
        raise build_conversion_validation_error("The source is not a supported Excel workbook.")
    definitions = workbook.findall(f"./{{{XLSX_NAMESPACE}}}sheets/{{{XLSX_NAMESPACE}}}sheet")
    index = _sheet_index([element.get("name", "") for element in definitions], sheet)
    relationship_id = definitions[index].get(f"{{{XLSX_RELATIONSHIPS}}}id")
    relationships = package.xml("xl/_rels/workbook.xml.rels")
    candidates = [
        item
        for item in relationships.findall(f"./{{{PACKAGE_RELATIONSHIPS}}}Relationship")
        if item.get("Id") == relationship_id
    ]
    if len(candidates) != 1 or relationship_id is None:
        raise build_conversion_validation_error("The selected worksheet relationship is invalid.")
    candidate = candidates[0]
    target = candidate.get("Target", "")
    target_path = target[1:] if target.startswith("/") else posixpath.join("xl", target)
    if (
        candidate.get("TargetMode", "Internal") != "Internal"
        or candidate.get("Type") != f"{XLSX_RELATIONSHIPS}/worksheet"
        or not target_path.startswith("xl/worksheets/")
        or target_path not in package.members
    ):
        raise build_conversion_validation_error(
            "The selected worksheet cannot be read from its workbook."
        )
    return target_path


def _excel_text(element: Element) -> str:
    text = "".join(
        part
        for item in element
        for part in (
            (item.text or "",)
            if item.tag == f"{{{XLSX_NAMESPACE}}}t"
            else (
                tuple(child.text or "" for child in item.findall(f"{{{XLSX_NAMESPACE}}}t"))
                if item.tag == f"{{{XLSX_NAMESPACE}}}r"
                else ()
            )
        )
    )
    if "_x" not in text:
        return text
    unescaped = re.sub(r"_x([0-9a-fA-F]{4})_", lambda value: chr(int(value.group(1), 16)), text)
    try:
        return unescaped.encode("utf-16-le", errors="surrogatepass").decode("utf-16-le")
    except UnicodeError as error:
        raise build_conversion_validation_error(
            "The worksheet contains invalid encoded text."
        ) from error


def _excel_cell(element: Element, shared_values: list[str]) -> str:
    format_type = element.get("t", "n")
    value = element.findtext(f"{{{XLSX_NAMESPACE}}}v")
    if element.find(f"{{{XLSX_NAMESPACE}}}f") is not None and (
        value is None or (format_type == "n" and not value.strip())
    ):
        raise build_conversion_validation_error(
            "The worksheet contains a formula without a cached value."
        )
    if format_type == "s":
        if value is None or not value.isascii() or not value.isdecimal() or len(value) > 8:
            raise build_conversion_validation_error(
                "The worksheet has an invalid shared text reference."
            )
        index = int(value)
        if index >= len(shared_values):
            raise build_conversion_validation_error(
                "The worksheet shared text reference is out of range."
            )
        return shared_values[index]
    if format_type == "inlineStr":
        inline = element.find(f"{{{XLSX_NAMESPACE}}}is")
        return _excel_text(inline) if inline is not None else ""
    if format_type == "b":
        if value not in ("0", "1"):
            raise build_conversion_validation_error("The worksheet has an invalid boolean value.")
        return "true" if value == "1" else "false"
    if format_type in ("n", "str", "e", "d"):
        return value or ""
    raise build_conversion_validation_error("The worksheet contains an unsupported cell type.")


def _excel_values(
    package: SpreadsheetXmlPackage, sheet: str | None, table: _WorksheetValues
) -> None:
    source = package.xml(_excel_sheet_path(package, sheet))
    if source.tag != f"{{{XLSX_NAMESPACE}}}worksheet":
        raise build_conversion_validation_error("The selected Excel member is not a worksheet.")
    shared = (
        package.xml("xl/sharedStrings.xml").findall(f"{{{XLSX_NAMESPACE}}}si")
        if "xl/sharedStrings.xml" in package.members
        else ()
    )
    if len(shared) > table.limits.cells:
        raise PayloadTooLargeError("The worksheet has too many shared text entries.")
    shared_values = [_excel_text(entry) for entry in shared]
    shared_sizes = {value: len(value.encode("utf-8")) for value in shared_values}
    for cell in source.iterfind(
        f"./{{{XLSX_NAMESPACE}}}sheetData/{{{XLSX_NAMESPACE}}}row/{{{XLSX_NAMESPACE}}}c"
    ):
        package.checkpoint()
        address = re.fullmatch(_CELL_ADDRESS_PATTERN, cell.get("r", ""))
        if address is None:
            raise build_conversion_validation_error("The worksheet has an invalid cell coordinate.")
        column = 0
        for character in address.group(1):
            column = 26 * column + ord(character) - ord("A") + 1
        value = _excel_cell(cell, shared_values)
        if value or cell.get("t") in ("s", "inlineStr", "str"):
            byte_count = shared_sizes[value] if cell.get("t") == "s" else len(value.encode("utf-8"))
            table.set_cell(int(address.group(2)) - 1, column - 1, value, byte_count)


def _open_document_values(
    package: SpreadsheetXmlPackage, sheet: str | None, table: _WorksheetValues
) -> None:
    if package.read("mimetype") != b"application/vnd.oasis.opendocument.spreadsheet":
        raise build_conversion_validation_error("The source is not an OpenDocument spreadsheet.")
    root = package.xml("content.xml")
    sheets = root.findall(
        f"./{{{ODF_OFFICE_NAMESPACE}}}body/{{{ODF_OFFICE_NAMESPACE}}}spreadsheet/{{{ODF_TABLE_NAMESPACE}}}table"
    )
    index = _sheet_index([item.get(f"{{{ODF_TABLE_NAMESPACE}}}name", "") for item in sheets], sheet)
    row_index = 0
    for row in sheets[index].iter(f"{{{ODF_TABLE_NAMESPACE}}}table-row"):
        package.checkpoint()
        repeat_rows = ods_repeat(row, "number-rows-repeated")
        column_index = 0
        populated: list[tuple[int, int, str, int]] = []
        for cell in row:
            if cell.tag not in (
                f"{{{ODF_TABLE_NAMESPACE}}}table-cell",
                f"{{{ODF_TABLE_NAMESPACE}}}covered-table-cell",
            ):
                continue
            repeat_columns = ods_repeat(cell, "number-columns-repeated")
            value = (
                ods_cell_value(cell, table.limits.cell_bytes)
                if cell.tag == f"{{{ODF_TABLE_NAMESPACE}}}table-cell"
                else ""
            )
            if value or cell.get(f"{{{ODF_OFFICE_NAMESPACE}}}value-type") == "string":
                populated.append((column_index, repeat_columns, value, len(value.encode("utf-8"))))
            column_index += repeat_columns
        if populated:
            if (
                row_index + repeat_rows > table.limits.rows
                or any(start + count > table.limits.columns for start, count, _, _ in populated)
                or table.cell_count + repeat_rows * sum(count for _, count, _, _ in populated)
                > table.limits.cells
            ):
                raise PayloadTooLargeError("The repeated worksheet values exceed the cell limit.")
            for repeated_row in range(row_index, row_index + repeat_rows):
                package.checkpoint()
                for start, count, value, byte_count in populated:
                    for column in range(start, start + count):
                        table.set_cell(repeated_row, column, value, byte_count)
        row_index += repeat_rows


def read_spreadsheet_rows(
    path: str,
    source_format: SpreadsheetFormat,
    sheet: str | None,
    limits: SpreadsheetLimits,
    checkpoint: Callable[[], None],
) -> Iterator[list[str]]:
    table = _WorksheetValues(limits)
    with open_spreadsheet_package(path, checkpoint) as package:
        if source_format == "xlsx":
            _excel_values(package, sheet, table)
        else:
            _open_document_values(package, sheet, table)
    return table.rows()
