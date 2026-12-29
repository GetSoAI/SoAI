"""SoAI - Private managed file roots and shared leases [backend/core/files/private_storage.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from dataclasses import dataclass

from core.concurrency.bounded_blocking import BoundedBlockingPool
from core.concurrency.path_tree_lock import AsyncPathTreeLock


def people_storage_root(managed_root: str) -> str:
    return os.path.join(managed_root, ".soai-people")


@dataclass(frozen=True, slots=True)
class PrivateStorage:
    people_root: str
    protected_paths: tuple[str, ...]
    locks: AsyncPathTreeLock
    pool: BoundedBlockingPool


__all__ = ("people_storage_root", "PrivateStorage")
