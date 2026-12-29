"""SoAI - Managed Python dependency bootstrap [backend/core/bootstrap/python_dependencies.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
import os

from core.bootstrap.dependency_verification import (
    record_verified_environment,
    verified_environment_is_current,
)
from core.bootstrap.files import (
    compute_sha256,
    compute_source_directory_sha256,
    read_text_file,
    write_text_file_atomic,
)
from core.bootstrap.install_diagnostics import InstallDiagnostics
from core.bootstrap.lock import acquire_interprocess_lock
from core.bootstrap.python_dependency_installation import (
    install_python_dependencies,
    remove_retired_ocr_dependencies,
)
from core.bootstrap.runtime_directories import (
    LOCKS_PATH_ENV,
    ensure_runtime_directory_environment,
)
from core.bootstrap.stage0_environment import is_stage0_offline_mode_enabled
from core.bootstrap.venv_markers import (
    DEPENDENCY_CHECK_MARKER_FILENAME,
    REQUIREMENTS_HASH_FILENAME,
)
from core.bootstrap.venv_paths import get_venv_path, get_venv_python_executable
from core.errors.exceptions import StateError
from core.meta.paths import join_data_abs
from core.system.commands import CommandResult
from core.system.native_runtime_probes import (
    NativeProbeBudget,
    interpreter_probe_budget,
    run_native_probe,
)
from core.timing.constants import LONG_REQUEST_TIMEOUT_SEC
from core.timing.epoch import epoch_seconds_float

__all__ = (
    "LOCKS_PATH_ENV",
    "PYTHON_DEPS_LOCK_FILENAME",
    "REQUIREMENTS_FILENAME",
    "bootstrap_python_dependencies_if_needed",
    "ensure_pip_ready",
    "runtime_dependencies_need_install",
)

REQUIREMENTS_FILENAME = "requirements.txt"
PYTHON_DEPS_LOCK_FILENAME = "soai.python_deps.lock"
DEPENDENCY_PROBE_IMPORTS: tuple[str, ...] = (
    "backports.zstd",
    "fastapi",
    "httpx2",
    "numpy",
    "pydantic",
    "playwright",
    "uvicorn",
)
X64_NATIVE_DEPENDENCY_PROBE_IMPORTS: tuple[str, ...] = ("onnxruntime",)


def ensure_pip_ready(
    python_executable: str, *, diagnostics: InstallDiagnostics | None = None
) -> None:
    pip_probe = run_native_probe(
        [python_executable, "-B", "-m", "pip", "--version"],
        budget=interpreter_probe_budget(
            python_executable, ordinary_seconds=30, probe_count=1, environment=False
        ),
        encoding="utf-8",
        errors="replace",
    )
    if diagnostics is not None:
        diagnostics.record_probe("pip --version", pip_probe, terminal=True)
    if pip_probe.return_code == 0:
        return
    raise StateError(
        "pip is missing or broken inside the managed runtime environment. Delete the managed env directory and re-run bootstrap.",
    )


def runtime_dependencies_need_install(source_root: str, *, runtime_path: str) -> bool:
    python_executable = get_venv_python_executable(runtime_path)
    if not os.path.isfile(python_executable):
        raise StateError(
            "The installed managed Python runtime is unavailable for update preparation."
        )
    requirements_path = os.path.join(source_root, REQUIREMENTS_FILENAME)
    requirements_hash = _runtime_dependency_source_hash(
        repo_root_path=source_root,
        requirements_path=requirements_path,
    )
    return _python_dependencies_need_install(
        venv_path=runtime_path,
        python_executable=python_executable,
        requirements_hash=requirements_hash,
    )


def bootstrap_python_dependencies_if_needed(
    repo_root_path: str,
    *,
    python_executable: str | None = None,
    offline_mode: bool | None = None,
    diagnostics: InstallDiagnostics | None = None,
    environment_is_mutable: bool = True,
    protected_runtime: str | None = None,
    verify_environment: bool = False,
) -> bool:
    repo_root = os.path.abspath(repo_root_path)
    venv_path = get_venv_path(repo_root)
    resolved_python = python_executable or get_venv_python_executable(venv_path)
    requirements_path = os.path.join(repo_root, REQUIREMENTS_FILENAME)
    if not os.path.isfile(requirements_path):
        raise FileNotFoundError(
            f"Required file '{requirements_path}' does not exist; cannot bootstrap deps.",
        )
    runtime_directories = ensure_runtime_directory_environment(repo_root)
    lock_path = os.path.join(runtime_directories.locks_path, PYTHON_DEPS_LOCK_FILENAME)
    with acquire_interprocess_lock(lock_path, timeout_sec=1200.0):
        if not os.path.exists(resolved_python):
            raise FileNotFoundError(
                f"SoAI managed environment is missing. Start SoAI via soai.sh or soai.exe to create it. Expected python at '{resolved_python}'.",
            )
        requirements_hash = _runtime_dependency_source_hash(
            repo_root_path=repo_root,
            requirements_path=requirements_path,
        )
        if (
            not verify_environment
            and diagnostics is None
            and protected_runtime is None
            and _dependency_markers_match(venv_path, requirements_hash)
            and verified_environment_is_current(venv_path, requirements_hash)
        ):
            return False
        if diagnostics is None:
            ensure_pip_ready(resolved_python)
        else:
            ensure_pip_ready(resolved_python, diagnostics=diagnostics)
        needs_install = _python_dependencies_need_install(
            venv_path=venv_path,
            python_executable=resolved_python,
            requirements_hash=requirements_hash,
            diagnostics=diagnostics,
        )
        if not environment_is_mutable:
            if needs_install:
                raise StateError(
                    "Managed Python dependencies require repair outside the protected update state. Restore this update and rerun the installer to protect the complete runtime before repairing it."
                )
            return False
        if needs_install:
            resolved_offline_mode = (
                is_stage0_offline_mode_enabled(repo_root)
                if offline_mode is None
                else bool(offline_mode)
            )
            if resolved_offline_mode:
                raise StateError(
                    "SYSTEM.RUNTIME.STAY_OFFLINE is enabled but required Python dependencies are missing or out of date. Disable SYSTEM.RUNTIME.STAY_OFFLINE and run once online.",
                )
            install_python_dependencies(
                repo_root_path=repo_root,
                python_executable=resolved_python,
                requirements_path=requirements_path,
                diagnostics=diagnostics,
            )
        removed = protected_runtime is not None and remove_retired_ocr_dependencies(
            venv_path, resolved_python, protected_runtime, diagnostics=diagnostics
        )
        if needs_install or removed:
            dependency_probe_failure = _runtime_dependency_probe_failure(
                resolved_python, diagnostics=diagnostics
            )
            if dependency_probe_failure is not None:
                raise StateError(
                    f"Managed Python dependency preparation failed its runtime validation: {dependency_probe_failure}"
                )
        if needs_install:
            _write_dependency_markers(venv_path=venv_path, requirements_hash=requirements_hash)
        else:
            record_verified_environment(venv_path, requirements_hash)
        return needs_install or removed


def _python_dependencies_need_install(
    *,
    venv_path: str,
    python_executable: str,
    requirements_hash: str,
    diagnostics: InstallDiagnostics | None = None,
) -> bool:
    if not _dependency_markers_match(venv_path, requirements_hash):
        return True
    if diagnostics is None:
        return not _runtime_dependency_probes_pass(python_executable)
    return (
        _runtime_dependency_probe_failure(
            python_executable, diagnostics=diagnostics, terminal=False
        )
        is not None
    )


def _dependency_markers_match(venv_path: str, requirements_hash: str) -> bool:
    stored_hash = read_text_file(os.path.join(venv_path, REQUIREMENTS_HASH_FILENAME))
    marker_value = read_text_file(os.path.join(venv_path, DEPENDENCY_CHECK_MARKER_FILENAME))
    return stored_hash == requirements_hash and bool(marker_value)


def _runtime_dependency_probes_pass(python_executable: str) -> bool:
    return _runtime_dependency_probe_failure(python_executable) is None


def _runtime_dependency_probe_failure(
    python_executable: str, *, diagnostics: InstallDiagnostics | None = None, terminal: bool = True
) -> str | None:
    probe_groups = (
        (X64_NATIVE_DEPENDENCY_PROBE_IMPORTS, True),
        (DEPENDENCY_PROBE_IMPORTS, False),
    )
    budget = interpreter_probe_budget(
        python_executable,
        ordinary_seconds=LONG_REQUEST_TIMEOUT_SEC,
        probe_count=len(X64_NATIVE_DEPENDENCY_PROBE_IMPORTS) + len(DEPENDENCY_PROBE_IMPORTS) + 1,
        environment=True,
    )
    for module_names, x64_only in probe_groups:
        for module_name in module_names:
            import_probe = run_native_probe(
                [
                    python_executable,
                    "-B",
                    "-c",
                    _build_dependency_probe_script(module_name, x64_only=x64_only),
                ],
                budget=budget,
                encoding="utf-8",
                errors="replace",
            )
            if diagnostics is not None:
                diagnostics.record_probe(f"import '{module_name}'", import_probe, terminal=terminal)
            if import_probe.return_code != 0:
                return _format_dependency_probe_failure(
                    f"module '{module_name}' could not be imported",
                    import_probe,
                    budget,
                )
    pip_check = run_native_probe(
        [python_executable, "-B", "-m", "pip", "check"],
        budget=budget,
        encoding="utf-8",
        errors="replace",
    )
    if diagnostics is not None:
        diagnostics.record_probe("pip check", pip_check, terminal=terminal)
    if pip_check.return_code != 0:
        return _format_dependency_probe_failure("pip check failed", pip_check, budget)
    return None


def _format_dependency_probe_failure(
    label: str, result: CommandResult, budget: NativeProbeBudget
) -> str:
    if result.timed_out:
        return f"{label} (timed out after {math.ceil(budget.phase_seconds())} seconds)."
    detail = result.stderr.strip() or result.stdout.strip()
    if detail:
        detail_line = detail.splitlines()[-1].strip()
        if len(detail_line) > 240:
            detail_line = f"{detail_line[:237]}..."
        return f"{label} (exit code {result.return_code}): {detail_line}"
    return f"{label} (exit code {result.return_code})."


def _runtime_dependency_source_hash(*, repo_root_path: str, requirements_path: str) -> str:
    requirements_hash = compute_sha256(requirements_path)
    bootstrap_hash = compute_sha256(
        os.path.join(
            repo_root_path, "backend", "core", "bootstrap", "tls_bootstrap_requirements.txt"
        )
    )
    local_tika_root = join_data_abs(repo_root_path, "vendor", "tika")
    local_tika_hash = "\n".join(
        (
            f"pyproject:{compute_sha256(os.path.join(local_tika_root, 'pyproject.toml'))}",
            f"license:{compute_sha256(os.path.join(local_tika_root, 'LICENSE.txt'))}",
            f"package:{compute_source_directory_sha256(os.path.join(local_tika_root, 'tika'))}",
        ),
    )
    security_artifacts = compute_source_directory_sha256(
        join_data_abs(repo_root_path, "vendor", "security")
    )
    return (
        f"requirements:{requirements_hash}\nbootstrap:{bootstrap_hash}\nlocal-tika:{local_tika_hash}"
        f"\nlocal-security-artifacts:{security_artifacts}"
    )


def _build_dependency_probe_script(module_name: str, *, x64_only: bool = False) -> str:
    if not x64_only:
        return f"import {module_name}\n"
    return "\n".join(
        (
            "import platform",
            'if platform.machine() in ("AMD64", "x86_64"):',
            f"    import {module_name}",
            "",
        )
    )


def _write_dependency_markers(*, venv_path: str, requirements_hash: str) -> None:
    write_text_file_atomic(os.path.join(venv_path, REQUIREMENTS_HASH_FILENAME), requirements_hash)
    write_text_file_atomic(
        os.path.join(venv_path, DEPENDENCY_CHECK_MARKER_FILENAME),
        str(epoch_seconds_float()),
    )
    record_verified_environment(venv_path, requirements_hash)
