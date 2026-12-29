"""SoAI - Bounded structured data conversion [backend/core/files/data_conversion.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import csv
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Literal

from core.errors.exceptions import PayloadTooLargeError
from core.files.content_errors import build_conversion_validation_error
from core.files.conversion_source import convert_staged_descriptor
from core.files.spreadsheet_rows import SpreadsheetLimits, read_spreadsheet_rows
from core.files.spreadsheet_writing import write_text_spreadsheet
from core.files.staged_transfer import STAGED_TRANSFER_CHUNK_SIZE
from core.files.tabular_delimiters import read_delimited_rows, write_delimited_rows
from core.filesystem.open_files import open_binary
from core.serialization.json_decimal_serialization import serialize_json_preserving_decimal_tokens
from core.serialization.json_parsing import MAX_JSON_NESTING_DEPTH, parse_strict_json
from core.serialization.yaml_json_data import (
    read_yaml_json_data,
    write_yaml_json_data,
    write_yaml_json_records,
)
from core.streaming.byte_chunks import iter_batched_byte_chunks
from core.types.json import is_json_dict, is_json_list
from core.validation.strict_numbers import (
    require_non_negative_int_strict,
    require_positive_int_strict,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from contextlib import AbstractAsyncContextManager

    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.files.conversion_staging import (
        ConversionResources,
        ConversionStageWriter,
        ConvertedFile,
    )
    from core.types.json import JSONValue

    type DataFormat = Literal["csv", "tsv", "json", "jsonl", "yaml", "xlsx", "ods"]

__all__ = ("DataConversionLimits", "convert_data")

_OPERATION = "structured data conversion"


@dataclass(frozen=True, slots=True)
class DataConversionLimits:
    input_bytes: int
    output_bytes: int
    rows: int
    columns: int
    record_bytes: int

    def __post_init__(self) -> None:
        for limit in (
            self.input_bytes,
            self.output_bytes,
            self.rows,
            self.columns,
            self.record_bytes,
        ):
            require_positive_int_strict(
                limit, error_message="Data conversion limits must be positive."
            )


def _format_properties(data_format: DataFormat) -> tuple[str, str, str]:
    match data_format:
        case "csv":
            return ".csv", "text/csv", ","
        case "tsv":
            return ".tsv", "text/tab-separated-values", "\t"
        case "json":
            return ".json", "application/json", ""
        case "jsonl":
            return ".jsonl", "application/x-ndjson", ""
        case "yaml":
            return ".yaml", "application/yaml", ""
        case "xlsx":
            return ".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ""
        case "ods":
            return ".ods", "application/vnd.oasis.opendocument.spreadsheet", ""
        case _:
            raise build_conversion_validation_error("The requested data format is unsupported.")


def _read_json(raw: bytes) -> JSONValue:
    return parse_strict_json(
        raw,
        field="structured data",
        max_depth=MAX_JSON_NESTING_DEPTH,
        strict_utf8=True,
        reject_duplicate_keys=True,
        preserve_decimal_tokens=True,
    )


def _json_records(
    path: str, data_format: DataFormat, limits: DataConversionLimits, checkpoint: Callable[[], None]
) -> Iterator[JSONValue]:
    with open_binary(path) as source:
        if data_format in ("json", "yaml"):
            value = _read_data_root(
                source.read(limits.input_bytes + 1), data_format, limits, checkpoint
            )
            if not is_json_list(value):
                raise build_conversion_validation_error(
                    "This conversion requires an array of records."
                )
            if len(value) > limits.rows:
                raise PayloadTooLargeError("The data exceeds its row limit.")
            yield from value
            return
        for row_number in range(limits.rows + 1):
            line = source.readline(limits.record_bytes + 1)
            if not line:
                return
            if row_number == limits.rows or len(line) > limits.record_bytes:
                raise PayloadTooLargeError("JSON Lines exceeds the row or record byte limit.")
            yield _read_json(line)


def _read_data_root(
    raw: bytes,
    source_format: DataFormat,
    limits: DataConversionLimits,
    checkpoint: Callable[[], None],
) -> JSONValue:
    if source_format == "yaml":
        return read_yaml_json_data(
            raw, checkpoint=checkpoint, maximum_events=min(limits.input_bytes + 8, 2_000_000)
        )
    return _read_json(raw)


def _serialized_record_bytes(record: JSONValue) -> bytes:
    return serialize_json_preserving_decimal_tokens(record, sort_keys=False).encode("utf-8")


def _table_records(rows: Iterator[list[str]]) -> Iterator[JSONValue]:
    columns = next(rows, None)
    if not columns or any(not name for name in columns) or len(columns) != len(set(columns)):
        raise build_conversion_validation_error(
            "JSON conversion requires unique, nonempty column names."
        )
    for row in rows:
        if len(row) != len(columns):
            raise build_conversion_validation_error(
                "A table row does not match the header column count."
            )
        yield dict(zip(columns, row, strict=True))


def _json_rows(records: Iterator[JSONValue], columns_limit: int) -> Iterator[list[str]]:
    try:
        first = next(records)
    except StopIteration as error:
        raise build_conversion_validation_error(
            "Delimited conversion requires a record to establish columns."
        ) from error
    if not is_json_dict(first) or not first or any(not column for column in first):
        raise build_conversion_validation_error(
            "Delimited conversion requires flat records with named columns."
        )
    columns = list(first)
    if len(columns) > columns_limit:
        raise PayloadTooLargeError("The table exceeds its column limit.")
    yield columns
    expected = set(columns)
    yield _json_row(first, columns, expected)
    for record in records:
        yield _json_row(record, columns, expected)


def _json_row(record: JSONValue, columns: list[str], expected: set[str]) -> list[str]:
    if not is_json_dict(record) or record.keys() != expected:
        raise build_conversion_validation_error("Every record must have the same columns.")
    row: list[str] = []
    for column in columns:
        cell = record[column]
        if not isinstance(cell, str):
            raise build_conversion_validation_error(
                "Delimited output requires string values in every column."
            )
        row.append(cell)
    return row


def _json_chunks(
    records: Iterator[JSONValue],
    target_format: DataFormat,
    checkpoint: Callable[[], None],
    record_bytes: int,
) -> Iterator[bytes]:
    array = target_format == "json"
    if array:
        yield b"["
    for index, record in enumerate(records):
        checkpoint()
        serialized = _serialized_record_bytes(record)
        if len(serialized) > record_bytes:
            raise PayloadTooLargeError("The converted record exceeds its byte limit.")
        if array and index:
            yield b","
        yield serialized if array else serialized + b"\n"
    if array:
        yield b"]\n"


def _bounded_records(records: Iterator[JSONValue], maximum: int) -> Iterator[JSONValue]:
    for record in records:
        if len(_serialized_record_bytes(record)) > maximum:
            raise PayloadTooLargeError("The converted record exceeds its byte limit.")
        yield record


def _convert(
    source: str,
    output: ConversionStageWriter,
    output_path: str,
    checkpoint: Callable[[], None],
    *,
    source_format: DataFormat,
    target_format: DataFormat,
    limits: DataConversionLimits,
    worksheet: str | None,
) -> bool:
    _, _, input_delimiter = _format_properties(source_format)
    _, _, output_delimiter = _format_properties(target_format)
    try:
        if {source_format, target_format} == {"json", "yaml"}:
            with open_binary(source) as handle:
                root = _read_data_root(
                    handle.read(limits.input_bytes + 1), source_format, limits, checkpoint
                )
            if target_format == "yaml":
                write_yaml_json_data(root, output.write_from_worker, checkpoint)
            else:
                output.write_from_worker(_serialized_record_bytes(root) + b"\n")
            return source_format == "yaml"
        rows: Iterator[list[str]] | None = None
        spreadsheet = source_format in ("xlsx", "ods")
        sheet_limits = SpreadsheetLimits(
            limits.rows, limits.columns, limits.record_bytes, row_bytes=limits.record_bytes
        )
        if source_format in ("xlsx", "ods"):
            rows = read_spreadsheet_rows(
                source,
                source_format,
                worksheet,
                sheet_limits,
                checkpoint,
            )
        elif input_delimiter:
            rows = read_delimited_rows(
                source, input_delimiter, limits.rows, limits.columns, limits.record_bytes
            )
        if target_format in ("xlsx", "ods"):
            table_rows = (
                rows
                if rows is not None
                else _json_rows(
                    _json_records(source, source_format, limits, checkpoint), limits.columns
                )
            )
            write_text_spreadsheet(
                table_rows, output, output_path, target_format, sheet_limits, checkpoint
            )
            return spreadsheet or source_format == "yaml"
        if output_delimiter:
            if rows is None:
                rows = _json_rows(
                    _json_records(source, source_format, limits, checkpoint), limits.columns
                )
            write_delimited_rows(
                rows, output_delimiter, output.write_from_worker, checkpoint, limits.record_bytes
            )
            checkpoint()
            return spreadsheet or source_format == "yaml"
        records = (
            _table_records(rows)
            if rows is not None
            else _json_records(source, source_format, limits, checkpoint)
        )
        if target_format == "yaml":
            write_yaml_json_records(
                _bounded_records(records, limits.record_bytes), output.write_from_worker, checkpoint
            )
        else:
            chunks = _json_chunks(records, target_format, checkpoint, limits.record_bytes)
            for chunk in iter_batched_byte_chunks(chunks, chunk_size=STAGED_TRANSFER_CHUNK_SIZE):
                output.write_from_worker(chunk)
    except (ValueError, csv.Error) as error:
        raise build_conversion_validation_error(
            "The source contains invalid structured data."
        ) from error
    checkpoint()
    return spreadsheet or source_format == "yaml"


def convert_data(
    source_descriptor: int,
    *,
    source_format: DataFormat,
    target_format: DataFormat,
    limits: DataConversionLimits,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    resources: ConversionResources,
    worksheet: str | None = None,
    allow_metadata_loss: bool = False,
) -> AbstractAsyncContextManager[ConvertedFile]:
    descriptor = require_non_negative_int_strict(
        source_descriptor, error_message="Data conversion requires a readable descriptor."
    )
    _format_properties(source_format)
    suffix, content_type, _ = _format_properties(target_format)
    if source_format == target_format:
        raise build_conversion_validation_error("Unsupported data conversion pair.")
    if source_format in ("xlsx", "ods") and not allow_metadata_loss:
        raise build_conversion_validation_error(
            "Confirm that export can omit formatting and formula expressions."
        )
    if worksheet is not None and source_format not in ("xlsx", "ods"):
        raise build_conversion_validation_error(
            "A worksheet can be selected only for a workbook source."
        )
    return convert_staged_descriptor(
        descriptor,
        (suffix, content_type),
        _OPERATION,
        partial(
            _convert,
            source_format=source_format,
            target_format=target_format,
            limits=limits,
            worksheet=worksheet,
        ),
        limits=limits,
        resources=resources,
        deadline=deadline,
        cancellation=cancellation,
    )
