"""SoAI - Accepted source and workspace authority for file commits [backend/core/files/commit_preconditions.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from core.concurrency.cancellation import check_cancellation_deadline
from core.concurrency.deadlines import MonotonicDeadline
from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import ValidationError
from core.files.anchored_directory import (
    open_anchored_workspace,
    require_anchored_directory_identity,
)
from core.files.commit_receipt import FileCleanupIncompleteError, FileCommitReceipt
from core.files.content_errors import FileContentChangedError
from core.files.file_identity import FileIdentity
from core.files.managed_storage_traversal import close_file_descriptor_stack
from core.files.posix_anchored_directory import PosixAnchoredDirectory
from core.files.windows_anchored_directory import WindowsAnchoredDirectory
from core.files.windows_handle_operations import mark_windows_file_descriptor_for_deletion
from core.filesystem.path_coercion import require_direct_entry_name
from core.serialization.json import serialize_json_compact_stable_strict
from core.serialization.json_parsing import parse_json_dict
from core.types.json import JSONDict

if TYPE_CHECKING:
    from core.files.protocols_anchored import AnchoredDirectoryProtocol

__all__ = (
    "FileCommitPreconditions",
    "FileCopyPublicationProof",
    "FilePublicationRecovery",
    "file_copy_proof_name",
)


class FilePublicationRecovery(StrEnum):
    NEW = "new"
    RESUME = "resume"
    VERIFY = "verify"


def file_copy_proof_name(source: FileCommitReceipt) -> str:
    return f"{source.relative_path}.publication.json"


@dataclass(frozen=True, slots=True)
class FileCopyPublicationProof:
    identity: FileIdentity
    relative_name: str | None = None

    def __post_init__(self) -> None:
        if not self.identity.is_regular_file:
            raise ValidationError("Publication copy proof requires a regular file.")
        if self.relative_name is not None:
            require_direct_entry_name(self.relative_name)

    def to_dict(self) -> JSONDict:
        if self.relative_name is None:
            return self.identity.to_dict()
        return {"identity": self.identity.to_dict(), "relative_name": self.relative_name}

    @classmethod
    def from_dict(cls, value: JSONDict) -> FileCopyPublicationProof:
        if set(value) == {"identity", "relative_name"}:
            name = value["relative_name"]
            if not isinstance(name, str):
                raise ValidationError("Publication copy proof has an invalid entry name.")
            return cls(FileIdentity.from_dict(value["identity"]), name)
        return cls(FileIdentity.from_dict(value))


@dataclass(frozen=True, slots=True)
class FileCommitPreconditions:
    source: FileCommitReceipt
    destination_root: FileIdentity
    deadline: MonotonicDeadline
    recovery: FilePublicationRecovery | None = None
    recovery_deadline: MonotonicDeadline | None = None
    destination_parent: tuple[int, int] | None = None

    def __post_init__(self) -> None:
        if (
            self.recovery_deadline is not None
            and self.recovery is not FilePublicationRecovery.RESUME
        ):
            raise ValidationError("A verification deadline requires a recorded publication intent.")
        if not self.destination_root.is_directory:
            raise ValidationError("File commit requires an accepted workspace directory.")
        if os.path.basename(self.source.relative_path) != self.source.relative_path:
            raise ValidationError("Owned file commit requires its direct private staging receipt.")

    @property
    def publication_verification_deadline(self) -> MonotonicDeadline | None:
        return self.deadline if self.recovery is not None else None

    def validate_source(
        self, path: str, identity: FileIdentity, parent_identity: tuple[int, int]
    ) -> None:
        if (
            os.path.normcase(os.path.abspath(path))
            != os.path.normcase(self.source.destination_path)
            or parent_identity != self.source.root_identity
            or not self.source.file_identity.matches_descriptor_snapshot(identity)
        ):
            raise FileContentChangedError("The accepted staged file was replaced before commit.")

    def validate_destination_root(
        self, identity: tuple[int, int], cancellation: CancellationTokenProtocol
    ) -> None:
        check_cancellation_deadline(
            cancellation.thread_event, self.deadline, operation="file_commit.validate"
        )
        if identity != (self.destination_root.device, self.destination_root.inode):
            raise FileContentChangedError("The accepted publication workspace was replaced.")

    def validate_destination_parent(
        self, path: str, identity: tuple[int, int], cancellation: CancellationTokenProtocol | None
    ) -> None:
        if self.destination_parent is None:
            return
        if identity != self.destination_parent:
            raise FileContentChangedError("The accepted destination folder was replaced.")
        require_anchored_directory_identity(
            path,
            identity,
            deadline=self.deadline if cancellation is not None else None,
            cancellation=cancellation,
        )

    def record_copy_identity(
        self, identity: FileIdentity, *, relative_name: str | None = None
    ) -> None:
        if self.recovery is None:
            return
        source = self.source
        name = file_copy_proof_name(source)
        with open_anchored_workspace(source.root_path, deadline=self.deadline) as root:
            if root.identity != source.root_identity:
                raise FileContentChangedError("The private publication directory changed.")
            if self.recovery is FilePublicationRecovery.RESUME and name in root.names():
                root.remove_file(name)
            proof = FileCopyPublicationProof(identity, relative_name)
            root.write_file(name, serialize_json_compact_stable_strict(proof.to_dict()).encode())
            root.flush()

    def read_copy_proof(self) -> FileCopyPublicationProof | None:
        source = self.source
        try:
            with open_anchored_workspace(source.root_path, deadline=self.deadline) as root:
                if root.identity != source.root_identity:
                    raise FileContentChangedError("The private publication directory changed.")
                value = root.read_file(file_copy_proof_name(source), 4096)
        except FileNotFoundError:
            return None
        return FileCopyPublicationProof.from_dict(
            parse_json_dict(value, reject_duplicate_keys=True)
        )

    def copy_abort_recorded(self, *, record: bool = False) -> bool:
        source = self.source
        name = f"{file_copy_proof_name(source)}.aborted"
        with open_anchored_workspace(source.root_path, deadline=self.deadline) as root:
            if root.identity != source.root_identity:
                raise FileContentChangedError("The private publication directory changed.")
            try:
                value = root.read_file(name, 1)
            except FileNotFoundError:
                if not record:
                    return False
                root.write_file(name, b"")
                root.flush()
            else:
                if value:
                    raise ValidationError("The file publication abort marker is invalid.")
            return True

    def retire_unpublished_copy(
        self,
        parent: AnchoredDirectoryProtocol,
        destination_name: str,
        *,
        aborted: bool = False,
    ) -> bool:
        proof = self.read_copy_proof()
        if proof is None or proof.relative_name is None or proof.relative_name == destination_name:
            if aborted:
                raise FileCleanupIncompleteError("The aborted copy's cleanup proof is unavailable.")
            return False
        try:
            descriptor = parent.open_file(proof.relative_name, delete=True)
        except FileNotFoundError:
            if aborted:
                parent.flush()
            return aborted
        try:
            if not proof.identity.matches_file_object(FileIdentity.from_stat(os.fstat(descriptor))):
                if aborted:
                    raise FileCleanupIncompleteError("The aborted copy's entry was replaced.")
                return False
            if not aborted:
                self.copy_abort_recorded(record=True)
            if isinstance(parent, WindowsAnchoredDirectory):
                mark_windows_file_descriptor_for_deletion(descriptor)
            elif isinstance(parent, PosixAnchoredDirectory):
                parent.remove_file(proof.relative_name, expected_identity=proof.identity)
        finally:
            close_file_descriptor_stack([descriptor])
        parent.flush()
        return True
