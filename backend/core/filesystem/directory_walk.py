"""SoAI - Strict directory traversal error and link handling [backend/core/filesystem/directory_walk.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os

__all__ = ("raise_directory_walk_error", "take_directory_links")


def raise_directory_walk_error(error: OSError) -> None:
    raise error


def take_directory_links(
    directory: str, directory_names: list[str], file_names: list[str]
) -> list[str]:
    links = {
        name
        for name in (*directory_names, *file_names)
        if os.path.islink(path := os.path.join(directory, name)) or os.path.isjunction(path)
    }
    directory_names[:] = sorted(name for name in directory_names if name not in links)
    file_names[:] = sorted(name for name in file_names if name not in links)
    return sorted(links)
