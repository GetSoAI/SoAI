"""SoAI - Terminal shell environment [backend/terminal/shell.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os

from terminal.environment import build_terminal_environment

__all__ = ("get_pty_env",)


def get_pty_env() -> dict[str, str]:
    return build_terminal_environment(
        {
            "TERM": "xterm-256color",
            "COLORTERM": "truecolor",
            "LANG": os.environ.get("LANG", "en_US.UTF-8"),
            "LC_ALL": os.environ.get("LC_ALL", ""),
            "PYTHONUNBUFFERED": "1",
        },
    )
