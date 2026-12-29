"""SoAI - Runtime dependency preparation contracts [backend/core/bootstrap/protocols.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from core.bootstrap.install_diagnostics import InstallDiagnostics

__all__ = ("PythonDependencyPreparer",)


class PythonDependencyPreparer(Protocol):
    def __call__(
        self,
        repo_root_path: str,
        *,
        python_executable: str | None = None,
        offline_mode: bool | None = None,
        diagnostics: InstallDiagnostics | None = None,
    ) -> bool: ...
