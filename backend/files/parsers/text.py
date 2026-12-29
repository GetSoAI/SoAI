"""SoAI - Text file parser [backend/files/parsers/text.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from functools import partial
from typing import TYPE_CHECKING, override

from charset_normalizer import from_path

from core.errors.exceptions import StateError, ValidationError
from core.files.parse_execution import raise_if_parse_cancelled
from core.files.types import ParsedDocument, ParseExecutionContext
from core.filesystem.open_files import open_text
from core.imports.availability import require_module
from core.serialization.json_parsing import parse_json_value
from core.text.utf8_budget import Utf8OutputBudget
from core.types.json_value import coerce_json_dict
from core.web.markdown_inline import code_fence
from files.parsers.blocking_parser import BlockingParser

if TYPE_CHECKING:
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "IPYNBParser",
    "TextParser",
)


def _detect_file_encoding(file_path: str) -> tuple[str, JSONDict]:
    require_module("charset_normalizer", feature="Text parsing")
    metadata: JSONDict = {}
    file_size = os.path.getsize(file_path)
    if file_size == 0:
        metadata["empty_file"] = True
        return ("utf-8", metadata)
    detection_result = from_path(file_path)
    best_match = detection_result.best()
    if not best_match or not best_match.encoding:
        raise StateError("Unable to detect file encoding")
    detected_encoding = best_match.encoding
    encoding_lower = detected_encoding.lower()
    if encoding_lower == "utf-8-sig":
        metadata["has_bom"] = True
    elif encoding_lower != "utf-8":
        metadata["detected_encoding"] = detected_encoding
    return (detected_encoding, metadata)


def read_text_file_with_encoding_detection(
    file_path: str,
) -> tuple[str, JSONDict]:
    detected_encoding, metadata = _detect_file_encoding(file_path)
    with open_text(file_path, encoding=detected_encoding, errors="replace") as file_handle:
        content = file_handle.read()
    return (content, metadata)


class TextParser(BlockingParser):

    @override
    def parse_blocking(self, file_path: str) -> ParsedDocument:
        content, metadata = read_text_file_with_encoding_detection(file_path)
        return ParsedDocument(content=content, metadata=metadata or None)


class IPYNBParser(BlockingParser):

    @override
    def parse_blocking(self, file_path: str) -> ParsedDocument:
        return self._render_notebook(file_path, None)

    @override
    def _parse_context_blocking(self, context: ParseExecutionContext) -> ParsedDocument:
        return self._render_notebook(context.source_path, context)

    def _render_notebook(
        self, file_path: str, context: ParseExecutionContext | None
    ) -> ParsedDocument:
        def _as_text(value: JSONValue) -> str:
            if value is None:
                return ""
            if isinstance(value, str):
                return value
            if isinstance(value, list | tuple):
                return "".join(str(item) for item in value)
            return str(value)

        raw_content, metadata = read_text_file_with_encoding_detection(file_path)
        notebook = coerce_json_dict(parse_json_value(raw_content))
        if notebook is None:
            raise ValidationError("Invalid notebook format (expected JSON object)")
        content_parts: list[str] = []
        output_budget = Utf8OutputBudget(
            context.maximum_output_bytes if context is not None else None,
            "Notebook Markdown exceeds the conversion output limit.",
        )

        append_part = partial(output_budget.append, content_parts, separator=self.content_separator)

        cells = notebook.get("cells")
        if not isinstance(cells, list):
            raise ValidationError("Invalid notebook format (cells must be a list)")
        for cell in cells:
            if context is not None:
                raise_if_parse_cancelled(context)
            cell_dict = coerce_json_dict(cell)
            if cell_dict is None:
                raise ValidationError("Invalid notebook format (cell must be an object)")
            cell_type = cell_dict.get("cell_type", "")
            source = _as_text(cell_dict.get("source", []))
            if cell_type == "markdown":
                append_part(source)
            elif cell_type == "code":
                fence = code_fence(source)
                append_part(f"{fence}python\n{source}\n{fence}")
                outputs = cell_dict.get("outputs", []) or []
                if not isinstance(outputs, list):
                    raise ValidationError("Invalid notebook format (outputs must be a list)")
                output_texts: list[str] = []
                remaining = (
                    None
                    if output_budget.maximum_bytes is None
                    else output_budget.maximum_bytes - output_budget.used_bytes
                )
                cell_budget = Utf8OutputBudget(remaining, output_budget.limit_message)

                append_output = partial(cell_budget.append, output_texts, separator="\n")

                for output in outputs:
                    if context is not None:
                        raise_if_parse_cancelled(context)
                    output_dict = coerce_json_dict(output)
                    if output_dict is None:
                        raise ValidationError("Invalid notebook format (output must be an object)")
                    output_type = output_dict.get("output_type", "")
                    if output_type == "stream":
                        text = _as_text(output_dict.get("text", ""))
                        if text.strip():
                            append_output(text.strip())
                    elif output_type in {"execute_result", "display_data"}:
                        data = coerce_json_dict(output_dict.get("data")) or {}
                        if "text/plain" in data:
                            text = _as_text(data.get("text/plain"))
                            if text.strip():
                                append_output(text.strip())
                    elif output_type == "error":
                        ename = output_dict.get("ename", "Error")
                        evalue = output_dict.get("evalue", "")
                        traceback_lines = output_dict.get("traceback", [])
                        rendered_traceback = _as_text(traceback_lines).strip()
                        if rendered_traceback:
                            append_output(f"{ename}: {evalue}\n{rendered_traceback}")
                        else:
                            append_output(f"{ename}: {evalue}")
                if output_texts:
                    joined_output_texts = "\n".join(output_texts)
                    fence = code_fence(joined_output_texts)
                    append_part(f"Output:\n{fence}\n{joined_output_texts}\n{fence}")
            elif cell_type == "raw" and source.strip():
                fence = code_fence(source)
                append_part(f"{fence}\n{source}\n{fence}")
        return ParsedDocument(content=self._join_content(content_parts), metadata=metadata or None)
