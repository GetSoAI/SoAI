"""SoAI - Uvicorn log filters [backend/core/logging/uvicorn_config.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import logging
from typing import override

from core.errors.exceptions import ReportedHttpResponseError

__all__ = ("UvicornConnectionDemoteFilter",)

_DEMOTED_MESSAGES = frozenset({"connection open", "connection closed"})
_DEMOTED_MESSAGE_TEMPLATES = ('%s - "WebSocket %s" [accepted]', "Started server process [%d]")


class UvicornConnectionDemoteFilter(logging.Filter):
    @override
    def filter(self, record: logging.LogRecord) -> bool:
        if (
            record.msg == "Exception in ASGI application\n"
            and record.exc_info
            and isinstance(record.exc_info[1], ReportedHttpResponseError)
        ):
            return False
        if record.getMessage() in _DEMOTED_MESSAGES or record.msg in _DEMOTED_MESSAGE_TEMPLATES:
            record.levelno = logging.DEBUG
            record.levelname = "DEBUG"
        return True
