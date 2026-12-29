"""SoAI - Identity-bound pinned model file verification receipts [backend/core/models/verified_artifact.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import time
from collections.abc import Callable
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.files.content_hashing import hash_descriptor_content
from core.files.file_identity import FileIdentity
from core.files.windows_change_journal import WindowsChangeJournal
from core.files.windows_file_change import windows_file_change
from core.filesystem.open_files import open_binary, open_regular_binary_no_symlink
from core.models.artifact_observation import model_discovery_artifact_id
from core.platform.os import is_windows
from core.serialization.sha256_hexdigest import require_canonical_sha256_hexdigest
from core.types.json import JSONDict, JSONValue
from core.validation.strict_integer import is_strict_int

if TYPE_CHECKING:
    from core.models.discovery_context import ModelDiscoveryContext

__all__ = ("ModelChecksumEvidence", "verify_model_artifact_file")


class ModelChecksumEvidence:
    def __init__(self) -> None:
        self._journal = WindowsChangeJournal()

    def observe(self, path: str, source: FileIdentity, target: FileIdentity) -> JSONDict | None:
        witness: JSONDict = {"entry": source.to_dict()}
        if source.is_symlink:
            witness["target"] = target.to_dict()
        if is_windows():
            if source.is_symlink:
                return None
            change = windows_file_change(path, target)
            if change is None:
                return None
            witness["change"] = change
        else:
            observed = time.time_ns()
            if not source.is_settled_at(observed) or not target.is_settled_at(observed):
                return None
        return witness

    def still_proves(
        self, path: str, target: FileIdentity, saved: JSONValue, current: JSONDict
    ) -> bool:
        if saved == current:
            return True
        change = current.get("change")
        if (
            not isinstance(saved, dict)
            or not isinstance(change, dict)
            or {**saved, "change": change} != current
        ):
            return False
        earlier = saved.get("change")
        since = earlier.get("usn") if isinstance(earlier, dict) else None
        until = change.get("usn")
        if not is_strict_int(since) or not is_strict_int(until):
            return False
        try:
            return self._journal.only_permissions_changed(path, target.inode, since, until)
        except OSError:
            return False


def verify_model_artifact_file(
    path: str,
    expected_sha256: str,
    *,
    receipt: JSONDict | None = None,
    progress: Callable[[int, int], None] | None = None,
    allow_file_symlinks: bool = False,
    discovery_context: ModelDiscoveryContext | None = None,
) -> JSONDict:
    check_cancellation = (
        discovery_context.raise_if_cancelled if discovery_context is not None else None
    )
    if check_cancellation is not None:
        check_cancellation()
    expected = require_canonical_sha256_hexdigest(expected_sha256, label="Model manifest digest")
    source_identity = FileIdentity.from_stat(os.stat(path, follow_symlinks=False))
    identity = FileIdentity.from_stat(os.stat(path)) if allow_file_symlinks else source_identity
    source_witness = None if source_identity.is_regular_file else source_identity.to_dict()
    if not identity.is_regular_file:
        raise ValidationError("Model verification requires a regular file.")
    artifact_id = model_discovery_artifact_id(path)
    observed_at_ns = time.time_ns()
    identity_is_settled = identity.is_settled_at(observed_at_ns) and source_identity.is_settled_at(
        observed_at_ns
    )
    if (
        not identity_is_settled
        or (receipt is not None and receipt.get("reusable") is not True)
        or (discovery_context is not None and discovery_context.artifact_is_invalidated(path))
    ):
        receipt = None
    if (
        receipt is not None
        and receipt.get("artifact_id") == artifact_id
        and receipt.get("sha256") == expected
        and receipt.get("identity") == identity.to_dict()
        and receipt.get("source_identity") == source_witness
    ):
        return receipt
    opener = (
        open_binary(path, mode="rb")
        if allow_file_symlinks
        else open_regular_binary_no_symlink(path)
    )
    with opener as handle:
        descriptor_identity = FileIdentity.from_stat(os.fstat(handle.fileno()))
        if not identity.matches_path_snapshot(descriptor_identity):
            raise ValidationError("Model file changed before verification.")
        if progress is not None:
            progress(0, identity.size)
        result = hash_descriptor_content(
            handle.fileno(),
            maximum_bytes=identity.size,
            check_cancellation=check_cancellation,
            progress=(
                (lambda processed: progress(processed, identity.size))
                if progress is not None
                else None
            ),
        )
        if not descriptor_identity.matches_descriptor_snapshot(
            FileIdentity.from_stat(os.fstat(handle.fileno()))
        ):
            raise ValidationError("Model file changed during verification.")
    if not source_identity.matches_descriptor_snapshot(
        FileIdentity.from_stat(os.stat(path, follow_symlinks=False))
    ) or not identity.matches_descriptor_snapshot(FileIdentity.from_stat(os.stat(path))):
        raise ValidationError("Model file was replaced during verification.")
    if result.sha256_hex != expected or result.size_bytes != identity.size:
        raise ValidationError(
            "Model file does not match its pinned manifest checksum.",
            details={"reason": "invalid_artifact"},
        )
    verified: JSONDict = {
        "artifact_id": artifact_id,
        "identity": identity.to_dict(),
        "sha256": expected,
        "reusable": identity_is_settled,
    }
    if source_witness is not None:
        verified["source_identity"] = source_witness
    return verified
