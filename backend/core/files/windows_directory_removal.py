"""SoAI - Remove contents through an anchored Windows directory [backend/core/files/windows_directory_removal.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import stat
from contextlib import ExitStack
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exceptions import SecurityError, ValidationError
from core.files.workspace_descriptor import is_disallowed_workspace_link

if TYPE_CHECKING:
    from collections.abc import Iterator

    from core.files.windows_anchored_directory import WindowsAnchoredDirectory

__all__ = ("clear_windows_anchored_directory", "windows_tree_entry_is_directory")


def windows_tree_entry_is_directory(path: str) -> bool:
    information = os.lstat(path)
    if is_disallowed_workspace_link(information):
        raise SecurityError("Windows directory traversal refuses symbolic links and junctions.")
    if not stat.S_ISDIR(information.st_mode) and not stat.S_ISREG(information.st_mode):
        raise ValidationError("Windows directory operations require regular files and directories.")
    return stat.S_ISDIR(information.st_mode)


@dataclass(slots=True)
class _RemovalFrame:
    directory: WindowsAnchoredDirectory
    path: str
    names: Iterator[str]
    ownership: ExitStack
    parent: WindowsAnchoredDirectory | None = None
    name: str = ""


def clear_windows_anchored_directory(directory: WindowsAnchoredDirectory, path: str) -> None:
    frames = [_RemovalFrame(directory, path, iter(directory.names()), ExitStack())]
    try:
        while frames:
            current = frames[-1]
            name = next(current.names, None)
            if name is None:
                current.directory.flush()
                identity = current.directory.identity
                frames.pop().ownership.close()
                if current.parent is not None:
                    current.parent.remove_directory(current.name, expected_identity=identity)
                continue
            child_path = os.path.join(current.path, name)
            if windows_tree_entry_is_directory(child_path):
                with ExitStack() as ownership:
                    child = current.directory.open_directory(name)
                    ownership.callback(child.close)
                    names = iter(child.names())
                    frames.append(
                        _RemovalFrame(
                            child, child_path, names, ownership.pop_all(), current.directory, name
                        )
                    )
            else:
                current.directory.remove_file(name)
    finally:
        with ExitStack() as cleanup:
            for frame in frames:
                cleanup.callback(frame.ownership.close)
