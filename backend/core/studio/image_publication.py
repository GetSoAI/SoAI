"""SoAI - Canonical owned image publication destinations [backend/core/studio/image_publication.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
from dataclasses import replace
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError, ValidationError
from core.files.content_types import content_type_extension
from core.runtime.soai_identifiers import safe_or_hashed_segment
from core.studio.image_artifacts import ImageProducedArtifact
from core.studio.image_execution import ImageExecutionPolicy
from core.studio.output_count import require_studio_output_index
from core.timing.formatting import timestamp_ms_to_utc_format

if TYPE_CHECKING:
    from core.files.commit_receipt import FileCommitReceipt
    from core.studio.image_execution import ImageExecutionRecord
    from core.studio.workspace_binding import ImageWorkspaceBinding

__all__ = (
    "image_output_relative_path",
    "image_receipt_workspace_path",
    "global_image_artifact",
    "validate_image_publication_receipt",
    "studio_image_download_filename",
    "studio_output_receipt",
)


def global_image_artifact(
    execution: ImageExecutionRecord, output: ImageProducedArtifact
) -> ImageProducedArtifact:
    index = execution.global_output_index(output.index)
    return output if index == output.index else replace(output, index=index)


def image_output_relative_path(task_id: str, output: ImageProducedArtifact) -> str:
    extension = content_type_extension(output.content_type)
    if extension is None:
        raise StateError("Accepted image output has no validated file extension.")
    return f"Studio/Generations/{safe_or_hashed_segment(task_id)}/{output.index + 1}.{extension}"


def studio_image_download_filename(
    task_id: str, created_at_ms: int, output_index: int, content_type: str
) -> str:
    require_studio_output_index(
        output_index, error_message="Studio download output index is invalid."
    )
    extension = content_type_extension(content_type)
    if extension not in {"png", "jpg", "webp"}:
        raise StateError("Saved Studio image has no supported download extension.")
    timestamp = timestamp_ms_to_utc_format(created_at_ms, "%Y-%m-%dT%H-%M-%SZ")
    task_digest = hashlib.sha256(task_id.encode("utf-8")).hexdigest()
    return f"soai-studio-{timestamp}-{task_digest}-{output_index + 1}.{extension}"


def validate_image_publication_receipt(
    task_id: str,
    policy: ImageExecutionPolicy,
    workspace: ImageWorkspaceBinding | None,
    output: ImageProducedArtifact,
    receipt: FileCommitReceipt,
) -> None:
    if policy is ImageExecutionPolicy.STUDIO:
        if not _matches_studio_publication(task_id, workspace, output, receipt):
            raise ValidationError(
                "Image publication receipt differs from its accepted workspace intent."
            )
    elif receipt != output.staged:
        raise ValidationError(
            "Public image results cannot acquire workspace publication authority."
        )


def _matches_studio_publication(
    task_id: str,
    workspace: ImageWorkspaceBinding | None,
    output: ImageProducedArtifact,
    receipt: FileCommitReceipt,
) -> bool:
    return (
        workspace is not None
        and receipt.root_path == workspace.root_path
        and receipt.root_identity == (workspace.identity.device, workspace.identity.inode)
        and receipt.relative_path.replace("\\", "/") == image_output_relative_path(task_id, output)
    )


def studio_output_receipt(
    task_id: str,
    workspace: ImageWorkspaceBinding | None,
    output: ImageProducedArtifact,
) -> FileCommitReceipt | None:
    receipt = output.receipt
    if receipt is not None and _matches_studio_publication(task_id, workspace, output, receipt):
        return receipt
    return None


def image_receipt_workspace_path(receipt: FileCommitReceipt) -> str:
    path = receipt.relative_path.replace("\\", "/")
    return f"/{path}"
