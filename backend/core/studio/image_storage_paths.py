"""SoAI - Private image storage locations within existing user-data coverage [backend/core/studio/image_storage_paths.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import partial
from threading import Lock

from core.errors.exceptions import ValidationError
from core.files.protocols import FilesPathResolverProtocol
from core.runtime.soai_identifiers import create_prefixed_hex_id
from core.workspaces.user_workspace_path import managed_user_workspace_root

__all__ = ("ImageStoragePaths", "resolve_image_storage_paths")


@dataclass(frozen=True, slots=True)
class ImageStoragePaths:
    accepted: str
    staging: str
    capture_session: str = field(
        default_factory=partial(create_prefixed_hex_id, "capture", separator="-"),
        init=False,
        compare=False,
    )
    _deferred_captures: set[str] = field(
        default_factory=set[str], init=False, compare=False, repr=False
    )
    _capture_lock: Lock = field(default_factory=Lock, init=False, compare=False, repr=False)

    def __post_init__(self) -> None:
        for path in self.protected_paths:
            if not os.path.isabs(path) or os.path.normpath(path) != path:
                raise ValidationError("Private image storage requires canonical absolute paths.")
        if self.accepted == self.staging or os.path.dirname(self.accepted) != os.path.dirname(
            self.staging
        ):
            raise ValidationError("Private image storage roots must be distinct siblings.")

    @property
    def removals(self) -> str:
        return os.path.join(os.path.dirname(self.accepted), ".soai-image-removals")

    @property
    def protected_paths(self) -> tuple[str, ...]:
        return self.accepted, self.staging, self.removals

    def _is_current_capture(self, name: str) -> bool:
        return name.startswith(
            (f"input-{self.capture_session}-", f"output-{self.capture_session}-")
        )

    def defer_capture_recovery(self, name: str) -> None:
        if self._is_current_capture(name):
            with self._capture_lock:
                self._deferred_captures.add(name)

    def capture_can_recover(self, name: str) -> bool:
        if not self._is_current_capture(name):
            return True
        with self._capture_lock:
            return name in self._deferred_captures

    def deferred_capture_names(self) -> frozenset[str]:
        with self._capture_lock:
            return frozenset(self._deferred_captures)

    def finish_capture_recovery(self, name: str) -> None:
        with self._capture_lock:
            self._deferred_captures.discard(name)


def resolve_image_storage_paths(files: FilesPathResolverProtocol) -> ImageStoragePaths:
    root = os.path.abspath(files.resolve_path(managed_user_workspace_root()))
    return ImageStoragePaths(
        accepted=os.path.join(root, ".soai-image-assets"),
        staging=os.path.join(root, ".soai-image-staging"),
    )
