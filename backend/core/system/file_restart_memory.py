"""SoAI - File-backed values kept until the next restart [backend/core/system/file_restart_memory.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.filesystem.atomic_writes import atomic_write_json_content
from core.filesystem.open_files import open_text
from core.serialization.json_parsing import parse_json_value
from core.system.host_boot import read_host_boot

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("FileRestartMemory",)


class FileRestartMemory:
    def __init__(self, path: str) -> None:
        self._path = path
        self._lock = threading.Lock()

    def remember_until_restart(self, name: str, value: str) -> str:
        host_boot = str(read_host_boot())
        with self._lock:
            values = self._read_values(host_boot)
            stored = values.get(name)
            if isinstance(stored, str):
                return stored
            payload: JSONDict = {"host_boot": host_boot, "values": {**values, name: value}}
            atomic_write_json_content(self._path, payload)
            return value

    def _read_values(self, host_boot: str) -> JSONDict:
        try:
            with open_text(self._path, encoding="utf-8") as stream:
                payload = parse_json_value(stream.read(), field="Values kept until restart")
        except (FileNotFoundError, UnicodeDecodeError, ValidationError):
            return {}
        if not isinstance(payload, dict) or payload.get("host_boot") != host_boot:
            return {}
        values = payload.get("values")
        return values if isinstance(values, dict) else {}
