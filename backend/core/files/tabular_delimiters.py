"""SoAI - Bounded reading and writing of delimited table rows [backend/core/files/tabular_delimiters.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import csv
import io
from typing import TYPE_CHECKING

from core.errors.exceptions import PayloadTooLargeError
from core.filesystem.open_files import open_text

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

__all__ = ("read_delimited_rows", "write_delimited_rows")


def read_delimited_rows(
    path: str, delimiter: str, rows: int, columns: int, record_bytes: int
) -> Iterator[list[str]]:
    with open_text(path, encoding="utf-8-sig", newline="") as source:
        for row_number, row in enumerate(csv.reader(source, delimiter=delimiter, strict=True)):
            if row_number > rows or len(row) > columns:
                raise PayloadTooLargeError("The table exceeds its row or column limit.")
            if sum(len(cell.encode("utf-8")) for cell in row) > record_bytes:
                raise PayloadTooLargeError("The table exceeds its record byte limit.")
            yield row


def write_delimited_rows(
    rows: Iterator[list[str]],
    delimiter: str,
    output: Callable[[bytes], int],
    checkpoint: Callable[[], None],
    record_bytes: int,
) -> None:
    with io.StringIO(newline="") as row_buffer:
        writer = csv.writer(row_buffer, delimiter=delimiter)
        for row in rows:
            checkpoint()
            writer.writerow(row)
            encoded = row_buffer.getvalue().encode("utf-8")
            if len(encoded) > record_bytes:
                raise PayloadTooLargeError("The converted table row exceeds its byte limit.")
            output(encoded)
            row_buffer.seek(0)
            row_buffer.truncate()
