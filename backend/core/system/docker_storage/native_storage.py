"""SoAI - Host-native Docker daemon storage validation [backend/core/system/docker_storage/native_storage.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import fnmatch
import ntpath
import os
import platform
import posixpath
import re
import socket
import stat
import tomllib

import psutil

from core.errors.backend_lifecycle import BackendPrerequisiteError
from core.errors.exceptions import SoAIError
from core.files.mount_points import resolve_mount_device_for_path, resolve_mount_points
from core.platform.os import is_linux, is_windows
from core.runtime.process_identity_signals import read_process_create_time_ms
from core.system.commands import run_argv_capture
from core.system.docker_storage.daemon import DockerDaemonIdentity
from core.system.docker_storage.location import (
    DOCKER_STORAGE_ACCESS_DENIED,
    DOCKER_STORAGE_UNAVAILABLE,
    DOCKER_STORAGE_UNMAPPED,
    DockerStorageLocation,
    observe_host_path,
    reject_docker_storage,
)
from core.timing.constants import INTERACTIVE_TIMEOUT_SEC

__all__ = (
    "DOCKER_DESKTOP_OPERATING_SYSTEM",
    "resolve_native_docker_storage",
)

DOCKER_DESKTOP_OPERATING_SYSTEM = "Docker Desktop"
_DEFAULT_CONTAINERD_CONFIG_PARTS = ("etc", "containerd", "config.toml")
_CONTAINERD_GRPC_PLUGIN = "io.containerd.server.v1.grpc"
_OVERLAYFS_PLUGIN = "io.containerd.snapshotter.v1.overlayfs"


def resolve_native_docker_storage(daemon: DockerDaemonIdentity) -> DockerStorageLocation:
    if is_linux():
        _require_native_linux_daemon(daemon)
        absolute = posixpath.isabs(daemon.root_directory)
    elif is_windows():
        _require_native_windows_daemon(daemon)
        absolute = ntpath.isabs(daemon.root_directory)
    else:
        reject_docker_storage(DOCKER_STORAGE_UNMAPPED, "host_platform_unsupported")
    if not absolute:
        reject_docker_storage(DOCKER_STORAGE_UNMAPPED, "root_directory_not_host_path")
    observation = observe_host_path(daemon.root_directory)
    if observation is None or not observation.is_directory:
        reject_docker_storage(DOCKER_STORAGE_UNMAPPED, "root_directory_missing")
    if observation.is_remote:
        reject_docker_storage(DOCKER_STORAGE_UNMAPPED, "root_directory_remote")
    additional_storage: tuple[tuple[str, tuple[int, int]], ...] = ()
    if is_linux() and daemon.containerd_snapshotter is not None:
        try:
            additional_storage = _resolve_containerd_storage(daemon)
        except BackendPrerequisiteError as exception:
            if exception.code != DOCKER_STORAGE_ACCESS_DENIED:
                raise
            additional_storage = _resolve_service_containerd_volume(daemon)
    return DockerStorageLocation(
        endpoint=daemon.endpoint,
        daemon_id=daemon.daemon_id,
        daemon_os_type=daemon.os_type,
        storage_type="native_directory",
        host_storage_path=observation.real_path,
        host_storage_identity=observation.identity,
        backing_image_path=None,
        backing_image_identity=None,
        additional_storage=additional_storage,
    )


def _require_native_linux_daemon(daemon: DockerDaemonIdentity) -> None:
    if not daemon.endpoint.startswith("unix://"):
        reject_docker_storage(DOCKER_STORAGE_UNMAPPED, "endpoint_not_local_socket")
    if daemon.os_type != "linux" or daemon.operating_system == DOCKER_DESKTOP_OPERATING_SYSTEM:
        reject_docker_storage(DOCKER_STORAGE_UNMAPPED, "daemon_runs_in_virtual_machine")
    if daemon.kernel_version != platform.release() or daemon.name != socket.gethostname():
        reject_docker_storage(DOCKER_STORAGE_UNMAPPED, "daemon_host_differs")


def _require_native_windows_daemon(daemon: DockerDaemonIdentity) -> None:
    if not daemon.endpoint.lower().startswith("npipe:////./pipe/"):
        reject_docker_storage(DOCKER_STORAGE_UNMAPPED, "endpoint_not_local_pipe")
    if daemon.os_type != "windows":
        reject_docker_storage(DOCKER_STORAGE_UNMAPPED, "daemon_runs_in_virtual_machine")
    if daemon.name.casefold() != socket.gethostname().casefold():
        reject_docker_storage(DOCKER_STORAGE_UNMAPPED, "daemon_host_differs")


def _resolve_containerd_storage(
    daemon: DockerDaemonIdentity,
) -> tuple[tuple[str, tuple[int, int]], ...]:
    address = daemon.containerd_socket
    snapshotter = daemon.containerd_snapshotter
    if address is None or not os.path.isabs(address) or not snapshotter:
        reject_docker_storage(DOCKER_STORAGE_UNMAPPED, "containerd_endpoint_unmapped")
    components = (
        ("io.containerd.content.v1", "content", "root"),
        ("io.containerd.snapshotter.v1", snapshotter, "root"),
        ("io.containerd.metadata.v1", "bolt", "path"),
    )
    result = run_argv_capture(
        (
            "ctr",
            "--address",
            address,
            "plugins",
            "ls",
            "--detailed",
            *(f"type=={type_name},id=={plugin_id}" for type_name, plugin_id, _export in components),
        ),
        timeout=INTERACTIVE_TIMEOUT_SEC,
    )
    if result.return_code != 0:
        if "permission denied" in result.stderr.lower():
            reject_docker_storage(DOCKER_STORAGE_ACCESS_DENIED, "containerd_socket_access_denied")
        reject_docker_storage(DOCKER_STORAGE_UNAVAILABLE, "containerd_storage_query_failed")
    sections = re.split(r"(?m)(?=^Type:)", result.stdout)
    storage: list[tuple[str, tuple[int, int]]] = []
    for type_name, plugin_id, export in components:
        identity = re.compile(
            rf"^Type:[ \t]+{re.escape(type_name)}\s*\nID:[ \t]+{re.escape(plugin_id)}[ \t]*$",
            re.MULTILINE,
        )
        matching = [section for section in sections if identity.search(section)]
        if len(matching) != 1 or re.search(r"(?m)^Error:", matching[0]):
            reject_docker_storage(DOCKER_STORAGE_UNMAPPED, "containerd_storage_plugin_unmapped")
        paths = re.findall(rf"(?m)^[ \t]+{export}[ \t]+(/[^\r\n]+)$", matching[0])
        if len(paths) != 1:
            reject_docker_storage(DOCKER_STORAGE_UNMAPPED, "containerd_storage_path_unmapped")
        path = paths[0].rstrip()
        if export == "path":
            path = os.path.dirname(path)
        observation = observe_host_path(path) or observe_host_path(os.path.dirname(path))
        if observation is None or not observation.is_directory or observation.is_remote:
            reject_docker_storage(DOCKER_STORAGE_UNMAPPED, "containerd_storage_path_unmapped")
        storage.append((observation.real_path, observation.identity))
    return tuple(storage)


def _containerd_service_pid() -> int:
    result = run_argv_capture(
        ("systemctl", "show", "containerd.service", "--property=MainPID", "--value"),
        timeout=INTERACTIVE_TIMEOUT_SEC,
    )
    pid_text = result.stdout.strip()
    if result.return_code != 0 or not pid_text.isdecimal() or int(pid_text) < 1:
        reject_docker_storage(DOCKER_STORAGE_UNMAPPED, "containerd_service_unverified")
    return int(pid_text)


def _verify_config_imports_are_inactive(imports: list[str], config_path: str) -> None:
    for pattern in imports:
        absolute = os.path.join(os.path.dirname(config_path), pattern)
        directory, name = os.path.split(absolute)
        if any(character in directory for character in "*?["):
            reject_docker_storage(DOCKER_STORAGE_UNMAPPED, "containerd_config_import_unverified")
        try:
            with os.scandir(directory) as entries:
                if any(fnmatch.fnmatchcase(entry.name, name) for entry in entries):
                    reject_docker_storage(
                        DOCKER_STORAGE_UNMAPPED, "containerd_config_import_unverified"
                    )
        except FileNotFoundError:
            continue


def _resolve_service_containerd_volume(
    daemon: DockerDaemonIdentity,
) -> tuple[tuple[str, tuple[int, int]], ...]:
    if daemon.containerd_snapshotter != "overlayfs" or daemon.containerd_socket is None:
        reject_docker_storage(DOCKER_STORAGE_UNMAPPED, "containerd_snapshotter_unverified")
    pid = _containerd_service_pid()
    try:
        process = psutil.Process(pid)
        started_ms = read_process_create_time_ms(process)
        arguments = process.cmdline()
        if process.uids().effective != 0 or not arguments or not os.path.isabs(arguments[0]):
            reject_docker_storage(DOCKER_STORAGE_UNMAPPED, "containerd_service_unverified")
        executable = arguments[0]
        if os.path.basename(executable) != "containerd" or len(arguments) != 1:
            reject_docker_storage(DOCKER_STORAGE_UNMAPPED, "containerd_invocation_unverified")
        config_path = os.path.join(os.sep, *_DEFAULT_CONTAINERD_CONFIG_PARTS)
        try:
            config_stat = os.stat(config_path, follow_symlinks=False)
        except FileNotFoundError:
            config_stat = None
        if config_stat is not None and (
            not stat.S_ISREG(config_stat.st_mode)
            or config_stat.st_uid != 0
            or config_stat.st_ctime_ns // 1_000_000 > started_ms
        ):
            reject_docker_storage(DOCKER_STORAGE_UNMAPPED, "containerd_config_unverified")
        result = run_argv_capture((executable, "config", "dump"), timeout=INTERACTIVE_TIMEOUT_SEC)
        if result.return_code != 0:
            reject_docker_storage(DOCKER_STORAGE_UNAVAILABLE, "containerd_config_query_failed")
        config = tomllib.loads(result.stdout)
        imports: list[str] = config.get("imports", [])
        _verify_config_imports_are_inactive(imports, config_path)
        plugins = config.get("plugins", {})
        grpc = plugins.get(_CONTAINERD_GRPC_PLUGIN, config.get("grpc", {}))
        grpc_address: str = grpc.get("address", "")
        if not grpc_address or not os.path.samefile(grpc_address, daemon.containerd_socket):
            reject_docker_storage(DOCKER_STORAGE_UNMAPPED, "containerd_socket_unverified")
        snapshotter_root: str = plugins.get(_OVERLAYFS_PLUGIN, {}).get("root_path", "")
        root: str = config.get("root", "")
        if snapshotter_root or not os.path.isabs(root):
            reject_docker_storage(DOCKER_STORAGE_UNMAPPED, "containerd_storage_path_unmapped")
        observation = observe_host_path(root)
        if observation is None or not observation.is_directory or observation.is_remote:
            reject_docker_storage(DOCKER_STORAGE_UNMAPPED, "containerd_storage_path_unmapped")
        mountinfo = f"/proc/{pid}/mountinfo"
        root_path = observation.real_path
        process_device = resolve_mount_device_for_path(root_path, mountinfo_path=mountinfo)
        device = observation.identity[0]
        if process_device != f"{os.major(device)}:{os.minor(device)}" or any(
            mount.startswith(root_path + os.sep) for mount in resolve_mount_points(mountinfo)
        ):
            reject_docker_storage(DOCKER_STORAGE_UNMAPPED, "containerd_storage_mount_unverified")
        if read_process_create_time_ms(psutil.Process(pid)) != started_ms:
            reject_docker_storage(DOCKER_STORAGE_UNMAPPED, "containerd_service_changed")
    except BackendPrerequisiteError:
        raise
    except (OSError, psutil.Error, SoAIError, tomllib.TOMLDecodeError) as exception:
        raise BackendPrerequisiteError(
            DOCKER_STORAGE_UNMAPPED, details={"reason": "containerd_service_unverified"}
        ) from exception
    return ((root_path, observation.identity),)
