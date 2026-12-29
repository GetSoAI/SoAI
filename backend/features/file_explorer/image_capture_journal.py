"""SoAI - Durable ownership journal for private image transfers [backend/features/file_explorer/image_capture_journal.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import SoAIError, ValidationError
from core.files.anchored_directory import (
    open_anchored_workspace,
    require_anchored_directory_identity,
)
from core.files.commit_receipt import FileCommitReceipt
from core.files.file_identity import FileIdentity
from core.filesystem.atomic_writes import atomic_write_json_content
from core.filesystem.path_coercion import require_direct_entry_name
from core.logging.trace import get_logger
from core.serialization.json_parsing import parse_json_dict
from core.studio.input_assets import ImageTaskAssets
from core.types.json import JSONValue, is_json_dict
from core.validation.record_fields import require_int
from features.file_explorer.image_private_storage import ImagePrivateAllocation

if TYPE_CHECKING:
    from core.files.protocols_anchored import AnchoredDirectoryProtocol
    from core.studio.image_storage_paths import ImageStoragePaths

__all__ = (
    "ImageCaptureJournal",
    "ImageCaptureRecord",
    "image_capture_record_name",
    "is_image_capture_record_name",
    "open_relocated_capture",
    "read_image_capture_record",
    "retire_relocated_capture",
)

_RECORD_SUFFIX = ".capture-cleanup.json"
_RECORD_LIMIT = 262_144
LOGGER_NAME = "SoAI.features.file_explorer.image_capture_journal"
OPERATION_RETIRE_IMAGE_CAPTURE = "file_explorer.retire_image_capture"


def is_image_capture_record_name(name: str) -> bool:
    return name.startswith(("input-", "output-")) and name.endswith(_RECORD_SUFFIX)


def image_capture_record_name(directory: str) -> str:
    return os.path.basename(directory) + _RECORD_SUFFIX


def _identity(value: JSONValue) -> tuple[int, int]:
    if not isinstance(value, list) or len(value) != 2:
        raise ValidationError("Private image capture identity is invalid.")
    return (
        require_int(value[0], label="device", build_error=ValidationError),
        require_int(value[1], label="inode", build_error=ValidationError),
    )


@dataclass(frozen=True, slots=True)
class ImageCaptureJournal:
    allocation: ImagePrivateAllocation
    writes: dict[str, FileIdentity]

    @property
    def name(self) -> str:
        return image_capture_record_name(self.allocation.staging_directory)

    def checkpoint(
        self,
        receipts: list[FileCommitReceipt],
        relocation: ImageTaskAssets | FileCommitReceipt | None = None,
    ) -> None:
        allocation = self.allocation
        parent = os.path.dirname(allocation.staging_directory)
        require_anchored_directory_identity(parent, allocation.staging_parent_identity)
        atomic_write_json_content(
            os.path.join(parent, self.name),
            {
                "directory": list(allocation.directory_identity),
                "staging_parent": list(allocation.staging_parent_identity),
                "accepted_parent": list(allocation.accepted_parent_identity),
                "receipts": [receipt.to_dict() for receipt in receipts],
                "relocation": relocation.to_dict() if relocation is not None else None,
                "pending_writes": {
                    name: identity.to_dict()
                    for name, identity in self.pending_writes(receipts).items()
                },
            },
            fsync_parent_directory=True,
        )
        require_anchored_directory_identity(parent, allocation.staging_parent_identity)

    def pending_writes(self, receipts: list[FileCommitReceipt]) -> dict[str, FileIdentity]:
        finalized = {receipt.relative_path for receipt in receipts}
        return {name: identity for name, identity in self.writes.items() if name not in finalized}

    def record_write(
        self,
        receipts: list[FileCommitReceipt],
        relocation: ImageTaskAssets | FileCommitReceipt | None,
        name: str,
        identity: FileIdentity,
    ) -> None:
        self.writes[name] = identity
        self.checkpoint(receipts, relocation)

    def checkpoint_relocation(self, assets: ImageTaskAssets) -> None:
        self.checkpoint(
            [
                replace(receipt, root_path=self.allocation.staging_directory)
                for receipt in assets.owned_receipts
            ],
            assets,
        )

    def complete(self) -> None:
        allocation = self.allocation
        parent = os.path.dirname(allocation.staging_directory)
        with open_anchored_workspace(parent) as root:
            if root.identity != allocation.staging_parent_identity:
                raise ValidationError("The private image recovery root changed.")
            try:
                root.remove_file(self.name)
            except FileNotFoundError:
                return
            root.flush()


@dataclass(frozen=True, slots=True)
class ImageCaptureRecord:
    journal: ImageCaptureJournal
    staged: list[FileCommitReceipt]
    relocated: tuple[FileCommitReceipt, ...]


def read_image_capture_record(
    root: AnchoredDirectoryProtocol, paths: ImageStoragePaths, name: str
) -> ImageCaptureRecord | None:
    if not is_image_capture_record_name(name):
        raise ValidationError("Private image capture record has an invalid name.")
    allocation_name = require_direct_entry_name(name.removesuffix(_RECORD_SUFFIX))
    try:
        content = root.read_file(name, _RECORD_LIMIT)
    except FileNotFoundError:
        return None
    record = parse_json_dict(content, reject_duplicate_keys=True)
    receipts = record.get("receipts")
    pending = record.get("pending_writes", {})
    if (
        not isinstance(receipts, list)
        or not is_json_dict(pending)
        or set(record) - {"pending_writes"}
        != {"directory", "staging_parent", "accepted_parent", "receipts", "relocation"}
    ):
        raise ValidationError("The private image recovery record is invalid.")
    allocation = ImagePrivateAllocation(
        os.path.join(paths.staging, allocation_name),
        os.path.join(paths.accepted, allocation_name),
        _identity(record["directory"]),
        _identity(record["staging_parent"]),
        _identity(record["accepted_parent"]),
        (),
    )
    if root.identity != allocation.staging_parent_identity:
        raise ValidationError("The private image recovery root changed.")
    require_anchored_directory_identity(paths.accepted, allocation.accepted_parent_identity)
    writes = {
        require_direct_entry_name(name): FileIdentity.from_dict(identity)
        for name, identity in pending.items()
    }
    staged = [FileCommitReceipt.from_dict(receipt) for receipt in receipts]
    relocation = record["relocation"]
    relocated: tuple[FileCommitReceipt, ...] = ()
    if relocation is not None:
        relocated = (
            (FileCommitReceipt.from_dict(relocation),)
            if allocation_name.startswith("output-")
            else ImageTaskAssets.from_dict(relocation).owned_receipts
        )
        if not relocated:
            raise ValidationError("The private image relocation has no ownership receipts.")
        if allocation_name.startswith("output-") and (
            len(staged) != 1
            or replace(staged[0], root_path=allocation.accepted_directory) != relocated[0]
        ):
            raise ValidationError(
                "Private image output relocation differs from its staging receipt."
            )
    for receipt_set, directory in (
        (staged, allocation.staging_directory),
        (relocated, allocation.accepted_directory),
    ):
        if any(
            receipt.root_path != directory
            or receipt.root_identity != allocation.directory_identity
            or require_direct_entry_name(receipt.relative_path) in writes
            for receipt in receipt_set
        ):
            raise ValidationError("The private image capture receipts are invalid.")
    if any(
        not leaf.startswith("soai-transfer-") or not identity.is_regular_file or identity.size != 0
        for leaf, identity in writes.items()
    ):
        raise ValidationError("Private image write ownership is invalid.")
    return ImageCaptureRecord(ImageCaptureJournal(allocation, writes), staged, relocated)


def open_relocated_capture(
    paths: ImageStoragePaths, directory: str, identity: tuple[int, int]
) -> ImageCaptureJournal | None:
    if os.path.dirname(directory) != paths.accepted:
        raise ValidationError("Relocated image capture has an invalid allocation.")
    name = image_capture_record_name(directory)
    with open_anchored_workspace(paths.staging) as staging:
        record = read_image_capture_record(staging, paths, name)
    if record is None:
        return None
    if record.journal.allocation.directory_identity != identity or not record.relocated:
        raise ValidationError("Relocated image capture lost its recovery authority.")
    return record.journal


def retire_relocated_capture(
    paths: ImageStoragePaths, directory: str, identity: tuple[int, int]
) -> None:
    name = image_capture_record_name(directory)
    if not is_image_capture_record_name(name):
        return
    try:
        journal = open_relocated_capture(paths, directory, identity)
        if journal is not None:
            if journal.writes:
                paths.defer_capture_recovery(name)
                return
            journal.complete()
        paths.finish_capture_recovery(name)
    except (SoAIError, OSError) as exception:
        paths.defer_capture_recovery(name)
        log_handled_exception(
            get_logger(LOGGER_NAME),
            exception,
            message="The settled image capture record could not be retired.",
            operation=OPERATION_RETIRE_IMAGE_CAPTURE,
            details={"capture_id": name},
            level="warning",
        )
