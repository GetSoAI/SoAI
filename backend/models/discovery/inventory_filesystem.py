"""SoAI - Filesystem observations for model inventory [backend/models/discovery/inventory_filesystem.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os

from watchfiles import Change

from core.errors.exceptions import ValidationError
from core.files.file_identity import FileIdentity
from core.files.path_policy import is_path_inside_directory
from core.models.artifact_observation import capture_model_artifact_observation
from core.types.json import JSONDict, JSONValue

__all__ = ("ModelRootInventory", "event_paths", "existing_roots", "observe_model_root")


def observe_model_root(root: str) -> JSONDict:
    try:
        target = os.path.realpath(root, strict=True)
        observation = capture_model_artifact_observation(
            target, inspection_identity="inventory", allow_file_symlinks=True
        )
        if os.path.realpath(root, strict=True) != target:
            raise ValidationError("The configured model directory changed during inventory.")
        observation["target"] = target
        return observation
    except FileNotFoundError:
        if not os.path.exists(root):
            return {}
        raise


class ModelRootInventory:
    def __init__(self, root: str) -> None:
        self._root = root
        self._previous: JSONDict | None = None

    def scan(self) -> tuple[bool, set[str]]:
        current = observe_model_root(self._root)
        previous = self._previous
        changed: set[str] = (
            _changed_paths(self._root, previous, current) if previous is not None else set()
        )
        self._previous = current
        return previous is None, changed


def _changed_paths(root: str, previous: JSONDict, current: JSONDict) -> set[str]:
    if not previous or not current:
        return {root} if bool(previous) != bool(current) else set()
    if previous.get("target") != current.get("target"):
        return {root}
    old_root, new_root = previous.get("root"), current.get("root")
    old_entries, new_entries = previous.get("entries"), current.get("entries")
    if not isinstance(old_root, dict) or not isinstance(new_root, dict):
        raise ValidationError("Model inventory root identity is invalid.")
    if not FileIdentity.from_dict(old_root).matches_file_object(FileIdentity.from_dict(new_root)):
        return {root}
    if previous.get("fingerprint") == current.get("fingerprint"):
        return set()
    if not isinstance(old_entries, dict) or not isinstance(new_entries, dict):
        raise ValidationError("Model inventory entries are invalid.")
    return {
        os.path.join(root, path)
        for path in old_entries.keys() | new_entries.keys()
        if old_entries.get(path) != new_entries.get(path)
        and not _only_directory_metadata_changed(old_entries.get(path), new_entries.get(path))
    }


def _only_directory_metadata_changed(previous: JSONValue, current: JSONValue) -> bool:
    if not isinstance(previous, dict) or not isinstance(current, dict):
        return False
    old_entry, new_entry = previous.get("entry"), current.get("entry")
    if not isinstance(old_entry, dict) or not isinstance(new_entry, dict):
        return False
    return (
        FileIdentity.from_dict(old_entry).is_directory
        and FileIdentity.from_dict(new_entry).is_directory
    )


def existing_roots(roots: tuple[str, ...]) -> tuple[tuple[str, ...], dict[str, str]]:
    watched: set[str] = set()
    aliases: dict[str, str] = {}
    for root in roots:
        target = os.path.realpath(root)
        target_exists = os.path.isdir(target)
        if target_exists:
            watched.add(target)
            if target != root:
                aliases[root] = target
        if os.path.islink(root) or not target_exists:
            parent = os.path.dirname(root)
            if parent != os.path.dirname(parent) and os.path.isdir(parent):
                watched.add(parent)
    return tuple(sorted(watched)), aliases


def event_paths(changes: set[tuple[Change, str]], aliases: dict[str, str]) -> set[str]:
    paths = {
        path
        for change, path in changes
        if change != Change.modified or os.path.islink(path) or not os.path.isdir(path)
    }
    return paths | {
        os.path.normpath(os.path.join(root, os.path.relpath(path, target)))
        for path in paths
        for root, target in aliases.items()
        if is_path_inside_directory(target, path)
    }
