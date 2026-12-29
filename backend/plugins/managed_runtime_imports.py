"""SoAI - Isolated host and managed runtime imports [backend/plugins/managed_runtime_imports.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ast

from core.errors.exceptions import SecurityError
from plugins.package_content import PluginPackageContent, PluginPythonMemberAudit
from plugins.package_dependency_validation import (
    ensure_declared_package_dependencies,
    ensure_managed_package_dependencies,
)
from plugins.security import ensure_import_tree_has_no_forbidden_imports

__all__ = ("audit_python_import_domains",)


def _namespace_members(namespace: str, available: frozenset[str]) -> set[str]:
    parts = namespace.split("/") if namespace else []
    candidates: set[str] = {f"{namespace}.py"} if namespace else set()
    for length in range(1, len(parts) + 1):
        candidates.add(f"{'/'.join(parts[:length])}/__init__.py")
    return candidates.intersection(available)


def _local_imports(member: PluginPythonMemberAudit, available: frozenset[str]) -> set[str]:
    targets: set[str] = set()
    for node in ast.walk(member.parsed_source):
        if isinstance(node, ast.Import):
            for alias in node.names:
                targets.update(_namespace_members(alias.name.replace(".", "/"), available))
        elif isinstance(node, ast.ImportFrom):
            parent = member.logical_path.split("/")[:-1]
            if node.level:
                steps = node.level - 1
                if steps > len(parent):
                    raise SecurityError("Managed runtime imports cannot escape the plugin package.")
                prefix = parent[: len(parent) - steps]
                if not prefix:
                    targets.add("__init__.py")
            else:
                prefix = []
            namespace = "/".join(
                (*prefix, *((node.module or "").split(".") if node.module else []))
            )
            targets.update(_namespace_members(namespace, available))
            for alias in node.names:
                child = "/".join(value for value in (namespace, alias.name) if value)
                targets.update(_namespace_members(child, available))
    return targets


def audit_python_import_domains(
    plugin_name: str,
    content: PluginPackageContent,
    host_packages: list[str],
    *,
    enforce_safety_validation: bool = True,
) -> None:
    owners = {
        path: runtime.name for runtime in content.managed_runtimes for path in runtime.modules
    }
    runtimes = {runtime.name: runtime for runtime in content.managed_runtimes}
    available = frozenset(member.logical_path for member in content.python_members)
    for member in content.python_members:
        tree = member.parsed_source
        if enforce_safety_validation:
            ensure_import_tree_has_no_forbidden_imports(plugin_name, tree)
        owner = owners.get(member.logical_path)
        if owners:
            for target in _local_imports(member, available):
                if owners.get(target) != owner:
                    raise SecurityError(
                        "Plugin host and managed Python runtimes cannot import each other's modules."
                    )
        if owner is None:
            ensure_declared_package_dependencies(plugin_name, tree, host_packages)
        else:
            runtime = runtimes[owner]
            local_roots = frozenset(
                path.split("/")[0].removesuffix(".py") for path in runtime.modules
            )
            ensure_managed_package_dependencies(plugin_name, tree, runtime.packages, local_roots)
