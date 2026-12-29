"""SoAI - Protected offline provisioning configuration [backend/app/cli/initial_user_configuration.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from collections.abc import Mapping
from contextlib import ExitStack
from dataclasses import dataclass, field

from app.cli.offline_mode import resolve_config_path
from app.config.schema_disk_reconciliation import (
    load_config_yaml_or_create,
    reconcile_config_payload,
)
from core.bootstrap.lock import acquire_interprocess_lock
from core.bootstrap.runtime_record_path import resolve_runtime_record_path
from core.config.default_schema.schema import build_default_config_schema
from core.config.locks import get_lock_path
from core.config.runtime_config import Config
from core.config.value_types import ConfigDict, ConfigValue
from core.errors.exceptions import ConflictError, ValidationError
from core.files.file_identity import FileIdentity
from core.files.locking import guarded_file_lock
from core.filesystem.local_file_trust import retain_trusted_local_path
from core.filesystem.open_files import read_regular_file_snapshot_no_symlink
from core.logging.protocols import LoggerProtocol
from core.runtime.instance_record import read_verified_runtime_instance_record
from core.timing.constants import CONTROL_TIMEOUT_SEC


@dataclass(frozen=True, slots=True)
class InitialUserConfiguration:
    config: Config = field(repr=False)
    config_path: str
    content: bytes = field(repr=False)
    identity: FileIdentity
    database_path: str
    upgrade_lock_path: str
    runtime_record_path: str


def _validate_explicit_paths(payload: ConfigDict) -> None:
    for dotted_path in (
        "DATA.DATABASE.PATHS.SYSTEM_DB",
        "SYSTEM.PATHS.LOCKS",
        "SYSTEM.PATHS.SYSTEM_DATA",
        "SYSTEM.PATHS.TEMP",
    ):
        current: ConfigValue = payload
        for component in dotted_path.split("."):
            if not isinstance(current, Mapping):
                raise ValidationError(f"Configuration section for {dotted_path} must be a mapping.")
            if component not in current:
                break
            current = current[component]
        else:
            if not isinstance(current, str) or not current.strip():
                raise ValidationError(f"Configuration {dotted_path} must be a non-empty path.")


def _load_configuration(
    config_path: str, *, base_dir: str, logger: LoggerProtocol, create_missing: bool
) -> Config:
    if not os.path.exists(config_path) and not create_missing:
        payload = build_default_config_schema()
    else:
        try:
            payload, _created = load_config_yaml_or_create(
                config_path=config_path, logger=logger, create_missing=create_missing
            )
        except ValueError as exception:
            raise ValidationError(
                "Configuration must contain valid YAML with a mapping of supported values. Correct it before provisioning."
            ) from exception
    _validate_explicit_paths(payload)
    reconciled = reconcile_config_payload(
        payload=payload,
        schema=build_default_config_schema(),
        logger=logger,
        migration_message="Offline configuration migrations applied in memory: %s",
    )
    return Config(reconciled.data, main_app_base_dir=base_dir)


def prepare_initial_user_configuration(
    *, base_dir: str, edition: str, logger: LoggerProtocol, resources: ExitStack
) -> InitialUserConfiguration:
    explicit_path = "SOAI_CONFIG_PATH" in os.environ
    if explicit_path and not os.environ["SOAI_CONFIG_PATH"].strip():
        raise ValidationError(
            "SOAI_CONFIG_PATH is empty. Set an existing configuration path or unset it."
        )
    config_path = resolve_config_path(base_dir)
    retain_trusted_local_path(config_path, resources)
    retain_trusted_local_path(f"{config_path}.backup", resources)
    if explicit_path and not os.path.isfile(config_path):
        raise ValidationError(
            "Explicit configuration is missing. Correct SOAI_CONFIG_PATH before provisioning."
        )
    tentative = _load_configuration(
        config_path, base_dir=base_dir, logger=logger, create_missing=False
    )
    lock_directory = tentative.require_str("SYSTEM.PATHS.LOCKS")
    lock_path = get_lock_path(config_path, lock_directory=lock_directory)
    retain_trusted_local_path(lock_path, resources)
    os.makedirs(lock_directory, mode=0o700, exist_ok=True)
    resources.enter_context(
        guarded_file_lock(lock_path, timeout=CONTROL_TIMEOUT_SEC, preserve_lock_file=True)
    )
    if explicit_path and not os.path.isfile(config_path):
        raise ValidationError(
            "Explicit configuration disappeared. Correct SOAI_CONFIG_PATH before provisioning."
        )
    config = _load_configuration(
        config_path, base_dir=base_dir, logger=logger, create_missing=not explicit_path
    )
    if config.require_str("SYSTEM.PATHS.LOCKS") != lock_directory:
        raise ConflictError("Configuration lock binding changed. Inspect configuration and retry.")
    content, identity = read_regular_file_snapshot_no_symlink(config_path)
    database_path = config.require_str("DATA.DATABASE.PATHS.SYSTEM_DB")
    upgrade_lock_path = os.path.join(lock_directory, "soai.db_upgrade.lock")
    retain_trusted_local_path(database_path, resources)
    retain_trusted_local_path(upgrade_lock_path, resources)
    resources.enter_context(
        acquire_interprocess_lock(upgrade_lock_path, timeout_sec=CONTROL_TIMEOUT_SEC)
    )
    runtime_record_path = os.path.join(config.require_str("SYSTEM.PATHS.TEMP"), "soai.pid")
    if resolve_runtime_record_path(base_dir, logger=logger) != runtime_record_path:
        raise ConflictError(
            "Runtime record binding differs from configuration. Correct it before provisioning."
        )
    retain_trusted_local_path(runtime_record_path, resources)
    if (
        read_verified_runtime_instance_record(
            runtime_record_path, base_dir=base_dir, expected_edition=edition
        )
        is not None
    ):
        raise ConflictError(
            "The backend is running. Stop the installed edition before provisioning."
        )
    return InitialUserConfiguration(
        config,
        config_path,
        content,
        identity,
        database_path,
        upgrade_lock_path,
        runtime_record_path,
    )


def require_unchanged_initial_configuration(snapshot: InitialUserConfiguration) -> None:
    content, identity = read_regular_file_snapshot_no_symlink(snapshot.config_path)
    if content != snapshot.content or not snapshot.identity.matches_descriptor_snapshot(identity):
        raise ConflictError(
            "Configuration changed during credential input. Nothing was submitted; inspect it and retry."
        )


__all__ = (
    "InitialUserConfiguration",
    "prepare_initial_user_configuration",
    "require_unchanged_initial_configuration",
)
