"""SoAI - Temporary directory tree removal [backend/core/filesystem/directory_removal.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import shutil

__all__ = ("remove_directory_tree_if_present",)


def remove_directory_tree_if_present(path: str) -> bool:
    try:
        shutil.rmtree(path)
    except FileNotFoundError:
        return False
    return True
