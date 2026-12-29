"""SoAI - Validated plugin package archive access [backend/plugins/package_archive.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import io
import os
import zipfile
from collections.abc import Generator
from contextlib import contextmanager

from core.archives.resource_limits import ArchivePlanningBudget
from core.archives.zip_bounded_read import read_bounded_zip_member
from core.archives.zip_directory_budget import validate_zip_directory_budget
from core.archives.zip_plan import ValidatedZipPlan, ZipPlanPolicy, build_validated_zip_plan
from core.concurrency.deadlines import MonotonicDeadline
from core.config.byte_sizes import MIB_BYTES
from core.errors.exceptions import StateError
from core.files.content_verification import require_descriptor_content
from core.files.file_identity import FileIdentity
from core.filesystem.open_files import open_regular_binary_no_symlink

__all__ = ("open_validated_plugin_package", "read_revision_resource")


@contextmanager
def open_validated_plugin_package(
    file_handle: io.BufferedIOBase | io.RawIOBase,
) -> Generator[tuple[zipfile.ZipFile, ValidatedZipPlan]]:
    file_handle.seek(0)
    policy = ZipPlanPolicy.plugin_package()
    validate_zip_directory_budget(file_handle, policy.resource_limits)
    with zipfile.ZipFile(file_handle, "r") as zip_file:
        yield zip_file, build_validated_zip_plan(zip_file, policy=policy)


def read_revision_resource(
    archive_path: str, archive_hash: str, member_path: str, deadline: MonotonicDeadline
) -> bytes | None:
    with open_regular_binary_no_symlink(archive_path) as source:
        identity = FileIdentity.from_stat(os.fstat(source.fileno()))
        require_descriptor_content(
            source.fileno(),
            expected_size=identity.size,
            expected_sha256=archive_hash,
            deadline=deadline,
        )
        with open_validated_plugin_package(source) as (archive, plan):
            member = next(
                (member for member in plan.members if member.archive_path == member_path), None
            )
            if member is None or member.is_directory:
                return None
            if member.file_size > MIB_BYTES or member.zip_info.compress_size > 2 * MIB_BYTES:
                return None
            if deadline.expired():
                raise TimeoutError("Plugin resource deadline expired.")
            content = read_bounded_zip_member(
                source,
                archive,
                member.zip_info,
                metadata_budget=ArchivePlanningBudget(
                    ZipPlanPolicy.plugin_package().resource_limits
                ),
                maximum_bytes=MIB_BYTES,
                maximum_decoder_memory_bytes=8 * MIB_BYTES,
            )
        if deadline.expired():
            raise TimeoutError("Plugin resource deadline expired.")
        if not identity.matches_descriptor_snapshot(
            FileIdentity.from_stat(os.fstat(source.fileno()))
        ) or identity != FileIdentity.from_stat(os.stat(archive_path, follow_symlinks=False)):
            raise StateError("Plugin resource source changed during reading.")
    return content
