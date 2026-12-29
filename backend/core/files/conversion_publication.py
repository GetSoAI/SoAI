"""SoAI - Durable authority for publishing converted files [backend/core/files/conversion_publication.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.files.anchored_directory import (
    open_anchored_workspace,
    open_anchored_workspace_parent,
    require_anchored_directory_identity,
)
from core.files.commit_preconditions import FileCommitPreconditions, FilePublicationRecovery
from core.files.commit_receipt import FileCommitReceipt
from core.files.content_hashing import hash_descriptor_content
from core.files.file_identity import FileIdentity
from core.files.path_policy import ensure_path_within_base_lexical
from core.files.windows_anchored_directory import WindowsAnchoredDirectory
from core.files.workspace_descriptor import stat_workspace_entry
from core.filesystem.atomic_binary_writes import atomic_write_binary_content
from core.filesystem.path_coercion import require_direct_entry_name
from core.serialization.json import serialize_json_compact_stable_strict
from core.serialization.json_parsing import parse_json_dict
from core.types.json import is_json_dict
from core.validation.record_fields import require_bool, require_int, require_non_empty_str
from core.workspaces.user_workspace_path import managed_user_workspace_root

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.files.conversion_staging import ConvertedFile
    from core.files.protocols import FilesPathResolverProtocol
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "ConversionDestination",
    "ConversionPublication",
    "capture_conversion_receipt",
    "resolve_conversion_storage_root",
)

_RECEIPT_NAME = "publication.json"


def resolve_conversion_storage_root(paths: FilesPathResolverProtocol) -> str:
    return os.path.join(
        os.path.abspath(paths.resolve_path(managed_user_workspace_root())),
        ".soai-conversion-staging",
    )


@dataclass(frozen=True, slots=True)
class ConversionDestination:
    workspace_path: str
    workspace_identity: FileIdentity
    virtual_path: str
    parent_identity: tuple[int, int]

    def __post_init__(self) -> None:
        if not os.path.isabs(self.workspace_path) or not self.workspace_identity.is_directory:
            raise ValidationError("Conversion destination requires an accepted workspace.")
        if not self.virtual_path.startswith("/"):
            raise ValidationError("Conversion destination must be a canonical workspace path.")
        for component in self.virtual_path[1:].split("/"):
            require_direct_entry_name(component)

    @classmethod
    def capture(
        cls,
        workspace_path: str,
        virtual_path: str,
        deadline: MonotonicDeadline,
        cancellation: CancellationTokenProtocol,
    ) -> ConversionDestination:
        target = ensure_path_within_base_lexical(
            workspace_path,
            os.path.join(workspace_path, virtual_path.lstrip("/")),
            description="Conversion destination",
            error_cls=ValidationError,
        )
        with open_anchored_workspace_parent(
            workspace_path, target, deadline=deadline, cancellation=cancellation
        ) as (root, parent):
            root_identity = FileIdentity.from_stat(os.stat(workspace_path, follow_symlinks=False))
            if (root_identity.device, root_identity.inode) != root.identity:
                raise ValidationError("The conversion workspace was replaced.")
            try:
                stat_workspace_entry(workspace_path, virtual_path, error_cls=ValidationError)
            except ValidationError as error:
                if not isinstance(error.__cause__, FileNotFoundError):
                    raise
            else:
                raise ValidationError("A file or directory already exists at the destination.")
            return cls(workspace_path, root_identity, virtual_path, parent.identity)

    def to_dict(self) -> JSONDict:
        return {
            "workspace_path": self.workspace_path,
            "workspace_identity": self.workspace_identity.to_dict(),
            "virtual_path": self.virtual_path,
            "parent_identity": list(self.parent_identity),
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> ConversionDestination:
        if not is_json_dict(value) or set(value) != {
            "workspace_path",
            "workspace_identity",
            "virtual_path",
            "parent_identity",
        }:
            raise ValidationError("Conversion destination record has invalid fields.")
        workspace_path = value["workspace_path"]
        virtual_path = value["virtual_path"]
        parent = value["parent_identity"]
        if not isinstance(workspace_path, str) or not isinstance(virtual_path, str):
            raise ValidationError("Conversion destination record has invalid paths.")
        if not isinstance(parent, list) or len(parent) != 2:
            raise ValidationError("Conversion destination record has an invalid parent identity.")
        return cls(
            workspace_path,
            FileIdentity.from_dict(value["workspace_identity"]),
            virtual_path,
            (
                require_int(parent[0], label="device", build_error=ValidationError),
                require_int(parent[1], label="inode", build_error=ValidationError),
            ),
        )


@dataclass(frozen=True, slots=True)
class ConversionPublication:
    destination: ConversionDestination
    staged: FileCommitReceipt
    content_type: str
    metadata_changed: bool

    def result(self, receipt: FileCommitReceipt) -> JSONDict:
        return {
            "status": "completed",
            "file_path": receipt.virtual_path.removeprefix("/"),
            "size_bytes": receipt.file_identity.size,
            "sha256": receipt.sha256_hex,
            "content_type": self.content_type,
            "metadata_changed": self.metadata_changed,
        }

    def preconditions(
        self, deadline: MonotonicDeadline, recovery: FilePublicationRecovery
    ) -> FileCommitPreconditions:
        return FileCommitPreconditions(
            self.staged,
            self.destination.workspace_identity,
            deadline,
            recovery=recovery,
            destination_parent=self.destination.parent_identity,
        )

    def record(self, journal_directory: str, deadline: MonotonicDeadline) -> None:
        content = serialize_json_compact_stable_strict(
            {
                "destination": self.destination.to_dict(),
                "staged": self.staged.to_dict(),
                "content_type": self.content_type,
                "metadata_changed": self.metadata_changed,
            }
        ).encode("utf-8")
        with open_anchored_workspace(journal_directory, deadline=deadline) as journal:
            atomic_write_binary_content(
                os.path.join(journal_directory, _RECEIPT_NAME),
                content,
                ensure_parent=False,
                file_mode=0o600,
            )
            require_anchored_directory_identity(journal_directory, journal.identity)
            journal.flush()

    @classmethod
    def read(cls, journal_directory: str, deadline: MonotonicDeadline) -> ConversionPublication:
        with open_anchored_workspace(journal_directory, deadline=deadline) as journal:
            content = journal.read_file(_RECEIPT_NAME, 32768)
        value = parse_json_dict(content, reject_duplicate_keys=True)
        if set(value) != {"destination", "staged", "content_type", "metadata_changed"}:
            raise ValidationError("Conversion publication record has invalid fields.")
        return cls(
            ConversionDestination.from_dict(value["destination"]),
            FileCommitReceipt.from_dict(value["staged"]),
            require_non_empty_str(
                value["content_type"], label="content_type", build_error=ValidationError
            ),
            require_bool(
                value["metadata_changed"], label="metadata_changed", build_error=ValidationError
            ),
        )


def capture_conversion_receipt(
    converted: ConvertedFile, deadline: MonotonicDeadline, cancellation: CancellationTokenProtocol
) -> FileCommitReceipt:
    directory, name = os.path.split(converted.file_path)
    with open_anchored_workspace(directory, deadline=deadline, cancellation=cancellation) as root:
        descriptor = (
            root.open_file(name, writable=True)
            if isinstance(root, WindowsAnchoredDirectory)
            else root.open_file(name)
        )
        try:
            before = FileIdentity.from_stat(os.fstat(descriptor))
            if converted.receipt is not None:
                receipt = converted.receipt
                if (
                    receipt.destination_path != converted.file_path
                    or receipt.root_identity != root.identity
                    or not receipt.file_identity.matches_descriptor_snapshot(before)
                    or before.size != converted.size_bytes
                ):
                    raise ValidationError("The converted file changed before publication.")
                return receipt
            content = hash_descriptor_content(
                descriptor,
                maximum_bytes=converted.size_bytes,
                check_cancellation=cancellation.raise_if_cancelled,
                deadline=deadline,
            )
            after = FileIdentity.from_stat(os.fstat(descriptor))
            if (
                not before.matches_descriptor_snapshot(after)
                or content.size_bytes != converted.size_bytes
            ):
                raise ValidationError("The converted file changed before publication.")
            os.fsync(descriptor)
            root.flush()
            return FileCommitReceipt(directory, name, root.identity, after, content.sha256_hex)
        finally:
            os.close(descriptor)
