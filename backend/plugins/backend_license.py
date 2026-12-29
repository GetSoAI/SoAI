"""SoAI - Optional revision-bound backend license reading [backend/plugins/backend_license.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.bounded_blocking import run_bounded_blocking_call
from core.concurrency.deadlines import deadline_after
from core.serialization.sha256_hexdigest import require_canonical_sha256_hexdigest
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from plugins.identity import require_plugin_identifier
from plugins.package_archive import read_revision_resource
from plugins.path_safety import get_plugin_file_path

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from plugins.protocols_internal.runtime.internal_protocols import PluginManagerRuntimeProtocol

__all__ = ("read_backend_license",)

LICENSE_MEMBER = "LICENSES/LICENSE_MANAGED_BACKEND.txt"


def _read_license(archive_path: str, archive_hash: str, deadline: MonotonicDeadline) -> str | None:
    content = read_revision_resource(archive_path, archive_hash, LICENSE_MEMBER, deadline)
    if content is None:
        return None
    text = content.decode("utf-8")
    return text if text.strip() and "\x00" not in text else None


async def read_backend_license(
    manager: PluginManagerRuntimeProtocol, plugin_name: str, archive_hash: str
) -> str | None:
    require_plugin_identifier(
        plugin_name, invalid_message="Invalid backend license plugin identifier."
    )
    require_canonical_sha256_hexdigest(archive_hash, label="Plugin archive revision")
    infrastructure = manager.dependencies.infrastructure
    database = manager.dependencies.databases.plugins
    deadline = deadline_after(LOCAL_IO_TIMEOUT_SEC)
    async with asyncio.timeout(LOCAL_IO_TIMEOUT_SEC):
        if infrastructure.lifecycle.shutdown_event.is_set():
            return None
        records = await database.get_all_listable_plugins(plugin_name)
        if not records or records[0].get("file_hash") != archive_hash:
            return None
        result = await run_bounded_blocking_call(
            infrastructure.backend_license_pool,
            partial(
                _read_license, get_plugin_file_path(manager, plugin_name), archive_hash, deadline
            ),
            total_timeout_sec=deadline.remaining_seconds(),
        )
        current = await database.get_all_listable_plugins(plugin_name)
        if (
            infrastructure.lifecycle.shutdown_event.is_set()
            or not current
            or current[0].get("file_hash") != archive_hash
        ):
            return None
        return result
