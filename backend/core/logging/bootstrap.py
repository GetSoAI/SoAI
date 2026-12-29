"""SoAI - Bootstrap logging helpers [backend/core/logging/bootstrap.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import logging
import sys
from typing import override

from core.errors.trace_logging import ensure_trace_logging
from core.logging.configuration_constants import DEFAULT_LOG_DATE_FORMAT
from core.logging.palette import get_palette_colors
from core.logging.redaction import format_redacted_exception
from core.logging.soai_error_log_formatting import (
    build_soai_error_log_suffix,
    extract_soai_error_payload,
)
from core.runtime.environment_flags import is_soai_gui_launched
from core.timing.formatting import timestamp_to_utc_format, utc_now

__all__ = (
    "emit_gui_status",
    "setup_bootstrap_logger",
    "transition_bootstrap_loggers_to_runtime_logging",
)

BOOTSTRAP_LOGGER_NAMES: tuple[str, ...] = ("SoAI.Bootstrap", "SoAI.Lifecycle")


def setup_bootstrap_logger(name: str, level: int = logging.INFO) -> logging.Logger:
    ensure_trace_logging()
    logger = logging.getLogger(name)
    if not logger.handlers:
        gui_launched = is_soai_gui_launched()
        handler = logging.StreamHandler(sys.stderr)
        palette = get_palette_colors()
        color_map = (
            {}
            if gui_launched
            else {
                "DEBUG": palette["grey"],
                "INFO": palette["green"],
                "WARNING": palette["orange"],
                "ERROR": palette["red"],
                "CRITICAL": palette["ruby"],
            }
        )
        tag_color = "" if gui_launched else palette["component"]
        timestamp_color = "" if gui_launched else palette["timestamp"]
        separator_color = "" if gui_launched else palette["grey"]
        reset = "" if gui_launched else palette["white"].replace("[97m", "[0m")

        class _ColorFormatter(logging.Formatter):
            @override
            def format(self, record: logging.LogRecord) -> str:
                color = color_map.get(record.levelname, "")
                created = timestamp_to_utc_format(record.created, DEFAULT_LOG_DATE_FORMAT)
                message = record.getMessage()
                error_suffix = build_soai_error_log_suffix(extract_soai_error_payload(record))
                tag_name = record.name.replace(".", "/")
                result = (
                    f"{timestamp_color}{created}{reset} "
                    f"{separator_color}-{reset} "
                    f"{tag_color}[{tag_name}]{reset} "
                    f"{separator_color}-{reset} "
                    f"{color}{record.levelname}{reset} "
                    f"{separator_color}-{reset} "
                    f"{message}{error_suffix}"
                )
                exception_info = record.exc_info
                if exception_info and exception_info[1] is not None:
                    diagnostic = format_redacted_exception(exception_info[1], exception_info[2])
                    result = f"{result}\n{diagnostic}"
                return result

        handler.setFormatter(_ColorFormatter("%(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.CRITICAL if gui_launched else level)
    logger.propagate = False
    return logger


def transition_bootstrap_loggers_to_runtime_logging() -> None:
    for logger_name in BOOTSTRAP_LOGGER_NAMES:
        logger = logging.getLogger(logger_name)
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()
        logger.setLevel(logging.NOTSET)
        logger.propagate = True


def emit_gui_status(message: str) -> None:
    if is_soai_gui_launched():
        created = utc_now().strftime(DEFAULT_LOG_DATE_FORMAT)
        sys.stdout.write(f"{created} - [SoAI/Bootstrap] - INFO - {message}\n")
        sys.stdout.flush()
