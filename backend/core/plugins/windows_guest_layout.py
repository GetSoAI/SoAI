"""SoAI - Per-plugin managed Windows guest identities and launcher contract [backend/core/plugins/windows_guest_layout.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
import os
import re
from contextlib import ExitStack
from typing import TYPE_CHECKING, Literal

from core.errors.exceptions import SecurityError, StateError, ValidationError
from core.files.path_policy import safe_join_relative_under_base_lexical
from core.filesystem.local_file_trust import retain_trusted_local_path
from core.filesystem.open_files import open_regular_binary_no_symlink
from core.meta.paths import get_repo_root, join_data_abs, join_data_relative

__all__ = (
    "is_guest_plugin_name",
    "require_guest_plugin_name",
    "require_windows_guest_model_storage",
    "windows_guest_command",
    "windows_guest_directory",
    "windows_guest_ownership",
    "windows_guest_plugin_names",
    "windows_guest_retirement_journal_parts",
    "windows_guest_retirement_pending",
    "windows_guest_storage_exists",
)

if TYPE_CHECKING:
    type GuestOperation = Literal[
        "enable-platform",
        "install-runtime",
        "verify-platform",
        "check",
        "provision",
        "bootstrap",
        "serve",
        "idle",
        "retire",
        "remove-service",
    ]

_PLUGIN_NAME = r"[a-z][a-z0-9_]{0,26}"


def is_guest_plugin_name(plugin_name: str) -> bool:
    return re.fullmatch(_PLUGIN_NAME, plugin_name) is not None


def require_guest_plugin_name(plugin_name: str) -> str:
    if not is_guest_plugin_name(plugin_name):
        raise ValidationError("This plugin name cannot own a managed Windows guest.")
    return plugin_name


def windows_guest_directory(plugin_name: str, root: str | None = None) -> str:
    return safe_join_relative_under_base_lexical(
        base_path=get_repo_root() if root is None else root,
        relative_path=join_data_relative(f"wsl-{require_guest_plugin_name(plugin_name)}"),
        description="Windows guest storage",
        error_cls=SecurityError,
    )


def windows_guest_storage_exists(plugin_name: str) -> bool:
    return is_guest_plugin_name(plugin_name) and os.path.isdir(windows_guest_directory(plugin_name))


def windows_guest_plugin_names(root: str) -> tuple[str, ...]:
    try:
        with os.scandir(join_data_abs(root)) as entries:
            return tuple(
                sorted(
                    entry.name.removeprefix("wsl-")
                    for entry in entries
                    if entry.name.startswith("wsl-")
                    and re.fullmatch(_PLUGIN_NAME, entry.name.removeprefix("wsl-"))
                    and entry.is_dir(follow_symlinks=False)
                )
            )
    except FileNotFoundError:
        return ()


def windows_guest_retirement_journal_parts(root: str) -> tuple[tuple[str, str], ...]:
    try:
        with os.scandir(join_data_abs(root, "state")) as entries:
            return tuple(
                sorted(
                    ("state", entry.name)
                    for entry in entries
                    if re.fullmatch(rf"wsl-{_PLUGIN_NAME}-profile-retirement", entry.name)
                )
            )
    except FileNotFoundError:
        return ()


def windows_guest_command(plugin_name: str, operation: GuestOperation) -> list[str]:
    root = get_repo_root()
    return [
        os.path.join(root, "soai.exe"),
        f"--soai-wsl-{operation}",
        require_guest_plugin_name(plugin_name),
    ]


def windows_guest_ownership(plugin_name: str) -> tuple[str, str]:
    path = os.path.join(windows_guest_directory(plugin_name), "runtime", "ownership")
    try:
        with open_regular_binary_no_symlink(path) as source:
            record = source.read(513)
    except (OSError, ValidationError) as exception:
        raise StateError("The managed Windows guest is unavailable.") from exception
    fields = record.split(b"|")
    if (
        len(record) > 512
        or len(fields) != 5
        or fields[0] != b"owned"
        or not re.fullmatch(rb"SoAI-" + plugin_name.encode("ascii") + rb"-[a-f0-9]{32}", fields[1])
    ):
        raise StateError("The managed Windows guest distribution is not ready.")
    return fields[1].decode("ascii"), hashlib.sha256(record).hexdigest()


def windows_guest_retirement_pending(plugin_name: str) -> bool:
    if not is_guest_plugin_name(plugin_name):
        return False
    path = safe_join_relative_under_base_lexical(
        base_path=get_repo_root(),
        relative_path=join_data_relative(
            "state", f"wsl-{require_guest_plugin_name(plugin_name)}-profile-retirement"
        ),
        description="Windows guest retirement journal",
        error_cls=SecurityError,
    )
    return os.path.lexists(path)


def require_windows_guest_model_storage(model_path: str) -> None:
    directory = (
        model_path
        if not model_path.lower().endswith(".gguf") or os.path.isdir(model_path)
        else os.path.dirname(model_path)
    )
    with ExitStack() as resources:
        try:
            retain_trusted_local_path(directory, resources)
        except SecurityError as exception:
            error = ValidationError(
                " ".join(
                    (
                        "The model folder is on storage that other Windows users can change, so the managed",
                        "guest cannot load it. Move the model into the plugin's default model folder, or allow",
                        "only administrators to modify the model folder and its parent folders, then retry.",
                    )
                )
            )
            error.public_message = str(error)
            raise error from exception
