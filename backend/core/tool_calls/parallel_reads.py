"""SoAI - Assistant parallel read execution scope [backend/core/tool_calls/parallel_reads.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.types.json import JSONValue

__all__ = ("ParallelReadBatch", "ParallelReadResult", "PARALLEL_READ_LIMIT")

PARALLEL_READ_LIMIT = 10


@dataclass(frozen=True, slots=True)
class ParallelReadBatch:
    workspace_path: str
    ripgrep_binary: str | None
    file_admission: asyncio.Lock = field(default_factory=asyncio.Lock)
    grep_admission: asyncio.Lock = field(default_factory=asyncio.Lock)


@dataclass(frozen=True, slots=True)
class ParallelReadResult:
    result: JSONValue
    started_at_ms: int
    duration_ms: int
