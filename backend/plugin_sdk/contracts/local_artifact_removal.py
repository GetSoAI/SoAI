"""SoAI - Recoverable deletion of selected local model files [backend/plugin_sdk/contracts/local_artifact_removal.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import errno
import os
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial

from core.concurrency.cancellation import CancellationToken, check_cancellation_deadline
from core.concurrency.deadlines import MonotonicDeadline, deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.config.byte_sizes import MIB_BYTES
from core.errors.exceptions import SoAIError, StateError, ValidationError
from core.files.anchored_directory import (
    open_anchored_workspace_parent,
    require_anchored_directory_identity,
)
from core.files.commit_receipt import FileCleanupIncompleteError
from core.files.file_identity import FileIdentity
from core.files.managed_file_deletion import delete_managed_file, sync_managed_file_removals
from core.files.path_policy import (
    ensure_path_within_base_lexical,
    is_same_path,
    safe_join_relative_under_base_lexical,
)
from core.filesystem.atomic_writes import atomic_create_text_content_exclusive
from core.filesystem.descriptor_io import read_exclusive_regular_descriptor
from core.serialization.json import serialize_json_compact_stable_strict
from core.serialization.json_parsing import parse_json_dict
from core.timing.constants import LONG_REQUEST_TIMEOUT_SEC
from core.types.json import JSONDict
from plugin_sdk.contracts.artifact_directory import (
    LOCAL_MODEL_DELETION_MANIFEST,
    walk_artifact_directory,
)
from plugin_sdk.contracts.metadata import ModelMetadataStore
from plugin_sdk.contracts.model_artifacts import (
    RemoteArtifactFile,
    group_remote_artifact_files,
)

__all__ = ("delete_local_model_artifact",)

_MAX_MANIFEST_BYTES = 4 * MIB_BYTES
_DELETION_OPERATION = "models.delete_artifact"


@dataclass(frozen=True, slots=True)
class _StorageIdentity:
    root: tuple[int, int]
    artifact: tuple[int, int]


@dataclass(frozen=True, slots=True)
class _DeletionControl:
    deadline: MonotonicDeadline
    cancellation: CancellationToken

    def check(self) -> None:
        check_cancellation_deadline(
            self.cancellation.thread_event, self.deadline, operation=_DELETION_OPERATION
        )

    def cancel(self) -> None:
        self.cancellation.cancel("Model artifact deletion was cancelled.")


def _model_members(
    directory: str,
    file_suffix: str,
    ignored_directory_names: tuple[str, ...],
    control: _DeletionControl,
) -> dict[str, str]:
    paths: dict[str, str] = {}
    for current, _directories, filenames in walk_artifact_directory(
        directory,
        directory_suffix=file_suffix,
        file_suffix=file_suffix,
        ignored_directory_names=ignored_directory_names,
        for_deletion=True,
    ):
        control.check()
        for name in sorted(filenames):
            if name.lower().endswith(file_suffix):
                path = os.path.join(current, name)
                paths[os.path.relpath(path, directory)] = path
    return paths


def _prepare_deletion(
    root: str,
    journal_path: str,
    storage: _StorageIdentity,
    control: _DeletionControl,
    *,
    file_suffix: str,
    ignored_directory_names: tuple[str, ...],
    metadata_store: ModelMetadataStore,
    is_auxiliary_filename: Callable[[str], bool] | None,
) -> tuple[FileIdentity, dict[str, FileIdentity]] | None:
    directory = os.path.dirname(journal_path)
    with open_anchored_workspace_parent(
        root,
        journal_path,
        deadline=control.deadline,
        cancellation=control.cancellation,
        expected_root_identity=storage.root,
    ) as (_root, anchored):
        if anchored.identity != storage.artifact:
            raise StateError("The model directory changed before deletion was accepted.")
        identity = FileIdentity.from_stat(os.lstat(directory))
        require_anchored_directory_identity(directory, anchored.identity)
        try:
            descriptor = anchored.open_file(LOCAL_MODEL_DELETION_MANIFEST)
        except FileNotFoundError:
            recorded_deletion = None
        else:
            try:
                journal_identity = FileIdentity.from_stat(os.fstat(descriptor))
                payload = read_exclusive_regular_descriptor(descriptor, _MAX_MANIFEST_BYTES)
            finally:
                os.close(descriptor)
            recorded_deletion = (
                journal_identity,
                parse_json_dict(
                    payload, field="model deletion manifest", reject_duplicate_keys=True
                ),
            )
        paths = _model_members(directory, file_suffix, ignored_directory_names, control)
        if recorded_deletion is None and not paths:
            return None
        if recorded_deletion is None and (
            is_same_path(root, directory) or not directory.lower().endswith(file_suffix)
        ):
            artifacts = group_remote_artifact_files(
                [
                    RemoteArtifactFile(name, None, None)
                    for name in paths
                    if is_auxiliary_filename is None or not is_auxiliary_filename(name)
                ],
                file_suffix=file_suffix,
            )
            if len(artifacts) != 1:
                error = ValidationError(
                    "Model deletion ownership is ambiguous. Move independent models into separate directories before retrying."
                )
                error.public_message = error.message
                raise error
        if not is_same_path(root, directory):
            metadata = metadata_store.resolve(directory)
            if os.path.lexists(metadata):
                paths[os.path.basename(metadata)] = metadata
        if recorded_deletion is not None:
            journal_identity, stored = recorded_deletion
            recorded = stored.get("members")
            if (
                not isinstance(recorded, dict)
                or not recorded
                or not identity.matches_file_object(FileIdentity.from_dict(stored.get("directory")))
            ):
                raise StateError("The pending model deletion no longer matches its directory.")
            files: dict[str, FileIdentity] = {}
            for relative, value in recorded.items():
                control.check()
                path = safe_join_relative_under_base_lexical(
                    base_path=directory,
                    relative_path=relative,
                    description="Model deletion member",
                    error_cls=ValidationError,
                )
                member = FileIdentity.from_dict(value)
                if not _is_removable_member(member, relative, file_suffix) or (
                    path != paths.get(relative) and os.path.lexists(path)
                ):
                    raise StateError(
                        "An entry from the pending model deletion has changed ownership."
                    )
                files[path] = member
            return journal_identity, files
        members: dict[str, FileIdentity] = {}
        member_objects: set[tuple[int, int]] = set()
        for relative, path in paths.items():
            control.check()
            member = FileIdentity.from_stat(os.lstat(path))
            if not _is_removable_member(member, relative, file_suffix):
                raise ValidationError("Model deletion requires regular files or model file links.")
            file_object = (member.device, member.inode)
            if file_object in member_objects:
                error = ValidationError(
                    "Selected model files share a hard link. Replace one linked member with an independent copy before retrying deletion."
                )
                error.public_message = error.message
                raise error
            member_objects.add(file_object)
            members[relative] = member
        manifest: JSONDict = {
            "directory": identity.to_dict(),
            "members": {relative: member.to_dict() for relative, member in members.items()},
        }
        content = serialize_json_compact_stable_strict(manifest)
        if len(content.encode("utf-8")) > _MAX_MANIFEST_BYTES:
            raise StateError("The model deletion manifest exceeds its storage limit.")
        control.check()
        atomic_create_text_content_exclusive(
            journal_path, content, ensure_parent=False, file_mode=0o600
        )
        anchored.flush()
        return FileIdentity.from_stat(os.lstat(journal_path)), {
            paths[relative]: member for relative, member in members.items()
        }


def _is_removable_member(member: FileIdentity, relative: str, file_suffix: str) -> bool:
    return member.is_regular_file or (member.is_symlink and relative.lower().endswith(file_suffix))


def _deletion_directory(
    root: str, journal_path: str, control: _DeletionControl
) -> _StorageIdentity | None:
    try:
        with open_anchored_workspace_parent(
            root, journal_path, deadline=control.deadline, cancellation=control.cancellation
        ) as (workspace, anchored):
            return _StorageIdentity(workspace.identity, anchored.identity)
    except FileNotFoundError:
        if os.path.lexists(os.path.dirname(journal_path)):
            raise
        return None


def _sync_member_removals(
    root: str,
    journal: str,
    storage: _StorageIdentity,
    files: dict[str, FileIdentity],
    control: _DeletionControl,
) -> None:
    sync_managed_file_removals(
        os.path.dirname(journal),
        files,
        expected_root_identity=storage.artifact,
        deadline=control.deadline,
        cancellation=control.cancellation,
    )
    if _deletion_directory(root, journal, control) != storage:
        raise StateError("The accepted model storage is unavailable.")


def _remove_empty_directory(
    root: str, directory: str, identity: tuple[int, int], control: _DeletionControl
) -> None:
    if is_same_path(root, directory):
        return
    try:
        with open_anchored_workspace_parent(
            root, directory, deadline=control.deadline, cancellation=control.cancellation
        ) as (_root, parent):
            parent.remove_directory(os.path.basename(directory), expected_identity=identity)
    except FileNotFoundError:
        return
    except OSError as exception:
        if exception.errno not in {errno.ENOTEMPTY, errno.EEXIST}:
            raise


async def delete_local_model_artifact(
    storage_root: str,
    artifact_directory: str,
    *,
    file_suffix: str,
    metadata_store: ModelMetadataStore,
    is_auxiliary_filename: Callable[[str], bool] | None = None,
    ignored_directory_names: tuple[str, ...] = (),
) -> bool:
    root = os.path.abspath(storage_root)
    directory = ensure_path_within_base_lexical(
        root, artifact_directory, description="Model artifact", error_cls=ValidationError
    )
    journal = os.path.join(directory, LOCAL_MODEL_DELETION_MANIFEST)
    control = _DeletionControl(
        deadline_after(LONG_REQUEST_TIMEOUT_SEC), CancellationToken(_DELETION_OPERATION)
    )
    storage = await run_joined_thread_call(
        _deletion_directory,
        root,
        journal,
        control,
        task_name="resolve-model-deletion-directory",
        retain_resources_until_complete=True,
        on_cancel=control.cancel,
    )
    if storage is None:
        return False
    deletion = await run_joined_thread_call(
        partial(
            _prepare_deletion,
            root,
            journal,
            storage,
            control,
            file_suffix=file_suffix,
            ignored_directory_names=ignored_directory_names,
            metadata_store=metadata_store,
            is_auxiliary_filename=is_auxiliary_filename,
        ),
        task_name="prepare-model-file-deletion",
        retain_resources_until_complete=True,
        on_cancel=control.cancel,
    )
    if deletion is None:
        return False
    journal_identity, files = deletion
    try:
        for path, expected in files.items():
            control.check()
            await delete_managed_file(root, path, expected_identity=expected)
        await run_joined_thread_call(
            _sync_member_removals,
            root,
            journal,
            storage,
            files,
            control,
            task_name="sync-model-file-deletion",
            retain_resources_until_complete=True,
            on_cancel=control.cancel,
        )
        control.check()
        if not await delete_managed_file(root, journal, expected_identity=journal_identity):
            raise StateError("The accepted model deletion journal disappeared.")
    except (OSError, SoAIError) as exception:
        failure = FileCleanupIncompleteError(
            "Part of the model deletion remains pending.", cause=exception
        )
        failure.public_message = "Model cleanup is incomplete. Check storage access and retry deletion to finish the remaining files."
        raise failure from exception
    await run_joined_thread_call(
        _remove_empty_directory,
        root,
        directory,
        storage.artifact,
        control,
        task_name="remove-empty-model-directory",
        retain_resources_until_complete=True,
        on_cancel=control.cancel,
    )
    return True
