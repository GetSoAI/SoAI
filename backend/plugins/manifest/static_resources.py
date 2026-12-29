"""SoAI - Verified bounded static plugin resources [backend/plugins/manifest/static_resources.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
import zipfile
from collections.abc import Sequence

from core.archives.zip_plan import ValidatedZipPlan
from core.errors.exceptions import ValidationError
from plugins.package_content import PluginPackageMemberDigest

__all__ = ("read_verified_static_resource",)


def read_verified_static_resource(
    archive: zipfile.ZipFile,
    plan: ValidatedZipPlan,
    digests: Sequence[PluginPackageMemberDigest],
    name: str,
    *,
    max_bytes: int,
    invalid_message: str,
    changed_message: str,
) -> bytes:
    member = next((member for member in plan.members if member.archive_path == name), None)
    if member is None or member.is_directory or member.file_size > max_bytes:
        raise ValidationError(invalid_message)
    with archive.open(member.zip_info) as source:
        content = source.read(max_bytes + 1)
    digest = next((digest for digest in digests if digest.logical_path == name), None)
    if (
        digest is None
        or len(content) != digest.file_size
        or hashlib.sha256(content).hexdigest() != digest.sha256_hex
    ):
        raise ValidationError(changed_message)
    return content
