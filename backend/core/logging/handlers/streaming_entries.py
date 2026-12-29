"""SoAI - Streaming log entry shaping helpers [backend/core/logging/handlers/streaming_entries.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import logging
from collections.abc import Mapping
from copy import copy
from typing import TYPE_CHECKING

from core.logging.formatter_support import normalize_component_name, strip_ansi_codes
from core.logging.formatters import UnifiedFormatter
from core.logging.log_record import SoAILogRecord
from core.runtime.soai_identifiers import is_valid_trace_id
from core.security.public_text_redaction import sanitize_public_diagnostic_text
from core.security.sensitive_detection import looks_like_sensitive_string
from core.timing.formatting import timestamp_to_utc_log_format

if TYPE_CHECKING:
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "build_streaming_log_entry",
    "clone_streaming_log_entry",
    "prepare_streaming_log_record",
)


def clone_streaming_log_entry(entry: Mapping[str, JSONValue], *, scoped: bool = False) -> JSONDict:
    return {
        entry_key: entry_value if scoped and entry_key == "sequence" else str(entry_value)
        for entry_key, entry_value in entry.items()
        if scoped or entry_key != "sequence"
    }


def _extract_record_trace_id(record: logging.LogRecord) -> str | None:
    if isinstance(record, SoAILogRecord):
        payload = record.soai_error
        payload_trace_id = payload.get("trace_id") if isinstance(payload, dict) else None
        for trace_id in (record.trace_id, payload_trace_id):
            if (
                isinstance(trace_id, str)
                and is_valid_trace_id(trace_id)
                and not looks_like_sensitive_string(trace_id)
            ):
                return trace_id
    return None


def prepare_streaming_log_record(record: logging.LogRecord) -> logging.LogRecord:
    error_payload = record.soai_error if isinstance(record, SoAILogRecord) else None
    if error_payload is None and not (record.exc_info or record.exc_text or record.stack_info):
        return record

    summary_record = copy(record)
    summary = (
        sanitize_public_diagnostic_text(record.getMessage()) if error_payload is not None else None
    )
    summary_record.msg = summary or "Backend error. See the diagnostic log for details."
    summary_record.args = ()
    summary_record.exc_info = None
    summary_record.exc_text = None
    summary_record.stack_info = None
    if isinstance(summary_record, SoAILogRecord) and error_payload is not None:
        public_metadata: dict[str, SoAILogRecord.SoAIErrorPayloadValue] = {}
        for key in ("code", "operation", "error_class"):
            value = error_payload.get(key)
            if isinstance(value, str):
                sanitized = sanitize_public_diagnostic_text(value)
                if sanitized is not None:
                    public_metadata[key] = sanitized
            elif key == "code" and isinstance(value, int):
                public_metadata[key] = value
        trace_id = _extract_record_trace_id(record)
        summary_record.trace_id = trace_id
        if trace_id is not None:
            public_metadata["trace_id"] = trace_id
        summary_record.soai_error = public_metadata
    return summary_record


def build_streaming_log_entry(
    record: logging.LogRecord,
    *,
    formatted_text: str,
    logger_name: str,
    formatter: logging.Formatter | None,
) -> JSONDict:
    use_colors = False
    if isinstance(formatter, UnifiedFormatter):
        use_colors = bool(formatter.use_colors)
    clean_text = strip_ansi_codes(formatted_text) if not use_colors else str(formatted_text)
    entry: JSONDict = {
        "timestamp": timestamp_to_utc_log_format(record.created),
        "component": normalize_component_name(logger_name),
        "level": str(record.levelname or "").upper(),
        "message": strip_ansi_codes(record.getMessage()),
        "text": clean_text,
    }
    trace_id_value = _extract_record_trace_id(record)
    if trace_id_value:
        entry["trace_id"] = trace_id_value
    return entry
