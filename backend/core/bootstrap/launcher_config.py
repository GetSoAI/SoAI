"""SoAI - Bootstrap launcher config preparation [backend/core/bootstrap/launcher_config.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from collections.abc import Sequence

from core.bootstrap.files import read_text_file, write_text_file_atomic
from core.bootstrap.install_arguments import contains_install_command_or_option
from core.bootstrap.install_deps_flags import contains_install_deps_flag
from core.bootstrap.install_payload import INSTALL_MANIFEST_FILENAME
from core.bootstrap.offline_mode import read_yaml_boolean_key
from core.config.file_permissions import (
    runtime_config_atomic_file_mode,
    secure_runtime_config_paths,
)
from core.config.path_resolution import resolve_default_config_schema_path
from core.filesystem.open_files import read_regular_file_no_symlink
from core.meta.paths import get_config_yaml_path, get_database_path, join_data_abs
from core.meta.version import __version__
from core.platform.os import is_linux, is_macos
from core.runtime.process_identity import is_management_process_command
from core.serialization.json_parsing import parse_json_dict
from core.validation.integers import is_strict_int

__all__ = (
    "atomic_copy_text_file",
    "detect_config_path",
    "ensure_config_yaml_exists",
    "is_fresh_core_archive_initialization",
    "is_offline_mode_enabled",
    "is_pristine_core_archive",
)


def detect_config_path(repo_root_path: str) -> str:
    base_path = os.path.abspath(repo_root_path)
    configured_path = os.environ.get("SOAI_CONFIG_PATH", "").strip()
    if configured_path:
        expanded = os.path.expanduser(os.path.expandvars(configured_path))
        resolved = expanded if os.path.isabs(expanded) else os.path.join(base_path, expanded)
        return os.path.abspath(os.path.normpath(resolved))
    return get_config_yaml_path(base_path)


def is_fresh_core_archive_initialization(repo_root_path: str, arguments: Sequence[str]) -> bool:
    if is_management_process_command(arguments):
        return False
    if contains_install_command_or_option(arguments) and not contains_install_deps_flag(arguments):
        return False
    return is_pristine_core_archive(repo_root_path)


def is_pristine_core_archive(repo_root_path: str) -> bool:
    if not (is_linux() or is_macos()):
        return False
    release_info = os.path.join(repo_root_path, "release-info-v1.json")
    config_path = get_config_yaml_path(repo_root_path)
    database_path = get_database_path(repo_root_path)
    if not os.path.lexists(release_info) or detect_config_path(repo_root_path) != config_path:
        return False
    existing_state = (
        config_path,
        f"{config_path}.backup",
        join_data_abs(repo_root_path, "secret.key"),
        os.path.join(repo_root_path, INSTALL_MANIFEST_FILENAME),
        os.path.join(repo_root_path, ".soai_install_in_progress"),
        *(f"{database_path}{suffix}" for suffix in ("", "-journal", "-wal", "-shm")),
    )
    if any(os.path.lexists(path) for path in existing_state):
        return False
    default_config = resolve_default_config_schema_path(config_path)
    if not os.path.isfile(default_config) or any(
        os.path.islink(path)
        for path in (
            default_config,
            join_data_abs(repo_root_path),
            os.path.dirname(config_path),
            os.path.dirname(database_path),
            join_data_abs(repo_root_path, "locks"),
        )
    ):
        return False
    metadata = parse_json_dict(
        read_regular_file_no_symlink(release_info, max_bytes=65536),
        field="archive release identity",
        reject_duplicate_keys=True,
    )
    return is_strict_int(metadata.get("schema_version")) and metadata == {
        "schema_version": 1,
        "product": "SoAI",
        "artifact_type": "complete",
        "edition": "soai-core",
        "version": __version__,
        "core_version": __version__,
    }


def atomic_copy_text_file(source: str, target: str) -> None:
    target_parent = os.path.dirname(target)
    if target_parent:
        os.makedirs(target_parent, exist_ok=True)
    payload = read_text_file(source) or ""
    write_text_file_atomic(target, payload, file_mode=runtime_config_atomic_file_mode())
    secure_runtime_config_paths(target)


def ensure_config_yaml_exists(repo_root_path: str) -> None:
    config_yaml = detect_config_path(repo_root_path)
    if os.path.isfile(config_yaml):
        secure_runtime_config_paths(config_yaml, f"{config_yaml}.backup")
        return
    default_config = join_data_abs(repo_root_path, "config", "config.default.yaml")
    if not os.path.isfile(default_config):
        return
    try:
        config_dir = os.path.dirname(config_yaml)
        if config_dir:
            os.makedirs(config_dir, exist_ok=True)
    except OSError:
        return
    atomic_copy_text_file(default_config, config_yaml)


def is_offline_mode_enabled(repo_root_path: str) -> bool:
    config_path = detect_config_path(repo_root_path)
    return bool(read_yaml_boolean_key(config_path, key="SYSTEM.RUNTIME.STAY_OFFLINE"))
