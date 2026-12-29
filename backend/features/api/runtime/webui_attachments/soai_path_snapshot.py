"""SoAI - Verified SoAI path provider snapshots [backend/features/api/runtime/webui_attachments/soai_path_snapshot.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import ValidationError
from core.files.content_blocks import require_verified_content_blocks
from core.files.content_errors import FileContentChangedError
from core.files.workspace_descriptor import open_workspace_file_descriptor
from core.files.workspace_listing import (
    WorkspaceDirectoryEntry,
    list_workspace_directory,
)
from core.validation.integers import is_non_negative_strict_int
from core.workspaces.soai_path_fingerprints import (
    build_soai_path_folder_listing_fingerprint_value,
)
from core.workspaces.soai_path_part_fields import (
    source_reference_value,
    target_fingerprint_value,
)

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.files.content_blocks import VerifiedContentBlocks
    from core.types.json import JSONDict

__all__ = (
    "VerifiedSoaiPathFile",
    "close_verified_soai_path_file",
    "load_verified_soai_path_folder_entries",
    "open_verified_soai_path_file_descriptor",
    "verify_soai_path_file",
)


@dataclass(frozen=True, slots=True)
class VerifiedSoaiPathFile:
    descriptor: int
    blocks: VerifiedContentBlocks


def close_verified_soai_path_file(opened: VerifiedSoaiPathFile | None) -> None:
    if opened is not None:
        os.close(opened.descriptor)


def open_verified_soai_path_file_descriptor(
    *,
    effective_root: str,
    canonical: JSONDict,
    deadline: MonotonicDeadline | None = None,
) -> VerifiedSoaiPathFile | None:
    if deadline is not None and deadline.expired():
        raise TimeoutError("Linked file verification exceeded its operation deadline.")
    size_bytes = canonical.get("size_bytes")
    if not is_non_negative_strict_int(size_bytes):
        raise ValidationError("Linked file size is invalid.")
    expected_digest = target_fingerprint_value(canonical).removeprefix("sha256:")
    opened = open_workspace_file_descriptor(
        effective_root,
        source_reference_value(canonical),
        error_cls=ValidationError,
    )
    completed = False
    try:
        blocks = require_verified_content_blocks(
            opened.descriptor,
            expected_size=size_bytes,
            expected_sha256=expected_digest,
            deadline=deadline,
        )
        completed = True
        return VerifiedSoaiPathFile(descriptor=opened.descriptor, blocks=blocks)
    except FileContentChangedError:
        return None
    finally:
        if not completed:
            os.close(opened.descriptor)


async def verify_soai_path_file(
    *,
    pool: BoundedBlockingPool,
    effective_root: str,
    canonical: JSONDict,
    deadline: MonotonicDeadline,
) -> VerifiedSoaiPathFile | None:
    return await run_joined_thread_call(
        partial(
            open_verified_soai_path_file_descriptor,
            effective_root=effective_root,
            canonical=canonical,
            deadline=deadline,
        ),
        task_name="webui-soai-path-file-verification",
        pool=pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        cancelled_result_cleanup=close_verified_soai_path_file,
    )


def load_verified_soai_path_folder_entries(
    *,
    effective_root: str,
    canonical: JSONDict,
    deadline: MonotonicDeadline | None = None,
) -> list[WorkspaceDirectoryEntry] | None:
    entries = list_workspace_directory(
        effective_root,
        source_reference_value(canonical),
        error_cls=ValidationError,
        deadline=deadline,
    )
    if build_soai_path_folder_listing_fingerprint_value(entries) != target_fingerprint_value(
        canonical,
    ):
        return None
    return entries
