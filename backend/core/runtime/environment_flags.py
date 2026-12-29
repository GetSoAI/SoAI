"""SoAI - Runtime environment flag readers [backend/core/runtime/environment_flags.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from core.errors.exceptions import ConfigurationError
from core.filesystem.open_files import open_binary
from core.runtime.platform import get_runtime_platform
from core.validation.booleans import parse_bool_token_or_none

if TYPE_CHECKING:
    from psutil import Process

__all__ = (
    "REQUIRE_EXTERNAL_API_AUTH_ENV",
    "is_soai_gui_launched",
    "is_soai_no_browser",
    "is_soai_stay_offline",
    "parse_require_openai_api_key",
    "read_env_flag_is_one",
    "read_env_stripped_flag_is_one",
    "read_process_openai_api_key_requirement",
    "read_require_openai_api_key",
)

REQUIRE_EXTERNAL_API_AUTH_ENV = "SOAI_REQUIRE_OPENAI_API_KEY"


def parse_require_openai_api_key(value: str | None) -> bool:
    if value is None:
        return False
    parsed = parse_bool_token_or_none(value)
    if parsed is None:
        raise ConfigurationError(f"{REQUIRE_EXTERNAL_API_AUTH_ENV} must be a boolean setting.")
    return parsed


def read_require_openai_api_key() -> bool:
    return parse_require_openai_api_key(os.environ.get(REQUIRE_EXTERNAL_API_AUTH_ENV, "0"))


def read_process_openai_api_key_requirement(process: Process) -> bool | None:
    platform = get_runtime_platform()
    if not platform.is_linux:
        requires_keys = parse_require_openai_api_key(
            process.environ().get(REQUIRE_EXTERNAL_API_AUTH_ENV)
        )
        return requires_keys if requires_keys or platform.is_windows else None
    prefix = os.fsencode(REQUIRE_EXTERNAL_API_AUTH_ENV) + b"="
    with open_binary(f"/proc/{process.pid}/environ") as environment:
        for entry in environment.read().split(b"\0"):
            if entry.startswith(prefix):
                return parse_require_openai_api_key(os.fsdecode(entry[len(prefix) :]))
    return False


def read_env_flag_is_one(name: str) -> bool:
    return os.environ.get(name, "") == "1"


def read_env_stripped_flag_is_one(name: str) -> bool:
    return os.environ.get(name, "0").strip() == "1"


def is_soai_no_browser() -> bool:
    return bool(os.environ.get("SOAI_NO_BROWSER", ""))


def is_soai_gui_launched() -> bool:
    return bool(os.environ.get("SOAI_GUI_LAUNCHED", ""))


def is_soai_stay_offline() -> bool:
    return read_env_stripped_flag_is_one("SOAI_STAY_OFFLINE")
