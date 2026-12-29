"""SoAI - Native pip installation commands for managed dependencies [backend/core/bootstrap/python_dependency_installation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ntpath
import os
import re
from importlib import invalidate_caches
from importlib.metadata import Distribution, distributions

from core.bootstrap.command_streaming import run_bootstrap_command
from core.bootstrap.install_diagnostics import InstallDiagnostics
from core.bootstrap.runtime_directories import ensure_runtime_directory_environment
from core.bootstrap.stage0_disk_space import require_stage0_disk_space
from core.bootstrap.venv_paths import get_venv_path, get_venv_site_package_paths
from core.concurrency.deadlines import deadline_after
from core.config.byte_sizes import GIB_BYTES
from core.errors.exceptions import StateError
from core.files.path_policy import is_path_inside_directory, is_same_path
from core.filesystem.path_coercion import remove_windows_path_namespace
from core.platform.os import is_windows
from core.system.native_runtime_probes import interpreter_probe_budget, run_native_probe
from core.timing.constants import LONG_REQUEST_TIMEOUT_SEC

__all__ = ("install_python_dependencies", "remove_retired_ocr_dependencies")

_RETIRED_OCR_DISTRIBUTIONS = frozenset(
    {"opencv-python", "rapidocr-onnxruntime", "pyclipper", "shapely"}
)


def _retired_ocr_names(installed: tuple[Distribution, ...], runtime: str) -> tuple[str, ...]:
    retired_paths: set[str] = set()
    names: set[str] = set()
    retained: list[Distribution] = []
    for distribution in installed:
        installed_name = distribution.metadata.get("Name")
        if not installed_name:
            raise StateError("An installed distribution has no package name in its metadata.")
        name = re.sub(r"[-_.]+", "-", installed_name.lower())
        if name not in _RETIRED_OCR_DISTRIBUTIONS:
            retained.append(distribution)
            continue
        files = distribution.files
        if (
            name in names
            or (distribution.read_text("INSTALLER") or "").strip() != "pip"
            or not files
        ):
            raise StateError(f"Managed runtime package ownership could not be verified: {name}.")
        names.add(name)
        for entry in files:
            path = os.path.realpath(str(distribution.locate_file(entry)))
            if not is_path_inside_directory(runtime, path):
                raise StateError(
                    f"Managed runtime package escapes its protected directory: {name}."
                )
            retired_paths.add(os.path.normcase(path))
    if retired_paths:
        for distribution in retained:
            if any(
                os.path.normcase(os.path.realpath(str(distribution.locate_file(entry))))
                in retired_paths
                for entry in (distribution.files or ())
            ):
                raise StateError(
                    f"Retired OCR files overlap installed package {distribution.name}."
                )
    return tuple(sorted(names))


def remove_retired_ocr_dependencies(
    runtime: str,
    python_executable: str,
    protected_runtime: str,
    *,
    diagnostics: InstallDiagnostics | None = None,
) -> bool:
    runtime = os.path.realpath(runtime)
    if not is_same_path(runtime, os.path.realpath(protected_runtime)):
        raise StateError("Retired OCR dependency removal requires the protected managed runtime.")
    site_packages = list(get_venv_site_package_paths(runtime))
    invalidate_caches()
    names = _retired_ocr_names(tuple(distributions(path=site_packages)), runtime)
    if not names:
        return False
    budget = interpreter_probe_budget(
        python_executable,
        ordinary_seconds=LONG_REQUEST_TIMEOUT_SEC,
        probe_count=2,
        environment=True,
    )
    isolated_python = [python_executable, "-I", "-X", "utf8", "-B"]
    prefix = run_native_probe(
        [*isolated_python, "-c", "import os, sys; print(os.fsencode(sys.prefix).hex())"],
        budget=budget,
        encoding="utf-8",
    )
    if diagnostics is not None:
        diagnostics.record_probe("managed runtime prefix", prefix)
    try:
        child_runtime = os.fsdecode(bytes.fromhex(prefix.stdout))
    except ValueError as exception:
        raise StateError(
            "Retired OCR dependency removal could not decode the managed interpreter prefix."
        ) from exception
    if (
        prefix.return_code != 0
        or not child_runtime
        or not is_same_path(os.path.realpath(child_runtime), runtime)
    ):
        raise StateError("Retired OCR dependency removal could not verify the managed interpreter.")
    result = run_native_probe(
        [*isolated_python, "-m", "pip", "--isolated", "uninstall", "--yes", *names],
        budget=budget,
        encoding="utf-8",
        errors="replace",
    )
    if diagnostics is not None:
        diagnostics.record_command_result(f"pip uninstall {' '.join(names)}", result)
    if result.return_code != 0:
        outcome = "timed out" if result.timed_out else f"exited with status {result.return_code}"
        raise StateError(f"Removing retired OCR packages ({', '.join(names)}) {outcome}.")
    invalidate_caches()
    remaining = _retired_ocr_names(tuple(distributions(path=site_packages)), runtime)
    if remaining:
        raise StateError(f"Retired OCR packages remain installed: {', '.join(remaining)}.")
    return True


def install_python_dependencies(
    *,
    repo_root_path: str,
    python_executable: str,
    requirements_path: str,
    diagnostics: InstallDiagnostics | None = None,
) -> None:
    install_deadline = deadline_after(7200) if is_windows() else None
    install_command = _dependency_install_command(repo_root_path, python_executable)
    commands = (
        [
            *install_command,
            "--force-reinstall",
            "--no-deps",
            "--only-binary=:all:",
            "--require-hashes",
            "-r",
            os.path.join(
                repo_root_path, "backend", "core", "bootstrap", "tls_bootstrap_requirements.txt"
            ),
        ],
        [*install_command, "wheel"],
        [*install_command, "--upgrade-strategy", "eager", "-r", requirements_path],
    )
    _require_dependency_installation_space(repo_root_path)
    for command in commands:
        if install_deadline is not None:
            run_bootstrap_command(
                command,
                log_prefix="pip: ",
                cwd=repo_root_path,
                diagnostics=diagnostics,
                deadline=install_deadline,
            )
        elif diagnostics is None:
            run_bootstrap_command(command, log_prefix="pip: ", cwd=repo_root_path)
        else:
            run_bootstrap_command(
                command, log_prefix="pip: ", cwd=repo_root_path, diagnostics=diagnostics
            )


def _require_dependency_installation_space(repo_root_path: str) -> None:
    runtime_directories = ensure_runtime_directory_environment(repo_root_path)
    require_stage0_disk_space(
        (
            (get_venv_path(repo_root_path), 4 * GIB_BYTES),
            (runtime_directories.temp_path, 2 * GIB_BYTES),
            (runtime_directories.pip_cache_path, 2 * GIB_BYTES),
        ),
        repo_root_path=repo_root_path,
        operation="core.bootstrap.python_dependencies.install",
    )


def _dependency_install_command(repo_root_path: str, python_executable: str) -> list[str]:
    command = [python_executable, "-m", "pip", "install", "--root-user-action=ignore", "--upgrade"]
    if is_windows():
        prefix = remove_windows_path_namespace(get_venv_path(repo_root_path))
        volume, _relative = ntpath.splitdrive(prefix)
        if not volume or not ntpath.isabs(prefix) or prefix.startswith("\\\\.\\"):
            raise StateError("The managed Python install prefix must be a drive or UNC path.")
        command.extend(("--prefix", prefix))
    return command
