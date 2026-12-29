"""SoAI - Static managed Python runtime contracts [backend/plugins/manifest/managed_runtime_resources.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ast
import zipfile
from collections.abc import Sequence

from packaging.requirements import InvalidRequirement, Requirement

from core.archives.zip_plan import ValidatedZipPlan
from core.errors.exceptions import ValidationError
from core.types.json import is_str_list
from plugins.manifest.ast_contracts import (
    eval_required_literal,
    extract_class_assignments,
    get_plugin_class_node,
)
from plugins.manifest.class_field_contract import PLUGIN_FIELD_MANAGED_RUNTIME_PYTHON
from plugins.manifest.static_resources import read_verified_static_resource
from plugins.package_content import ManagedRuntimePython, PluginPackageMemberDigest

__all__ = ("read_managed_runtime_resources",)


def read_managed_runtime_resources(
    tree: ast.Module,
    archive: zipfile.ZipFile,
    plan: ValidatedZipPlan,
    digests: Sequence[PluginPackageMemberDigest],
) -> tuple[ManagedRuntimePython, ...]:
    classes = [
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "Plugin"
    ]
    if len(classes) != 1:
        return ()
    assignments = extract_class_assignments(get_plugin_class_node(tree))
    if PLUGIN_FIELD_MANAGED_RUNTIME_PYTHON not in assignments:
        return ()
    declarations = eval_required_literal(assignments, PLUGIN_FIELD_MANAGED_RUNTIME_PYTHON)
    if not isinstance(declarations, dict):
        raise ValidationError("Managed runtime declarations must be a literal object.")
    runtimes: list[ManagedRuntimePython] = []
    claimed: set[str] = set()
    cached_packages: dict[str, tuple[str, ...]] = {}
    requirements_bytes = 0
    python_paths = {
        member.archive_path
        for member in plan.members
        if member.archive_path.endswith(".py") and not member.is_directory
    }
    for name, declaration in declarations.items():
        if (
            not name
            or not isinstance(declaration, dict)
            or set(declaration) != {"modules", "requirements"}
        ):
            raise ValidationError("Managed runtime declaration fields are invalid.")
        modules = declaration["modules"]
        resources = declaration["requirements"]
        if not is_str_list(modules) or not modules or len(modules) != len(set(modules)):
            raise ValidationError("Managed runtime modules must be a nonempty unique list.")
        if (
            not set(modules) <= python_paths
            or "__init__.py" in modules
            or claimed.intersection(modules)
        ):
            raise ValidationError(
                "Managed runtime modules are missing, shared or include the host entrypoint."
            )
        if not is_str_list(resources) or not resources or len(resources) != len(set(resources)):
            raise ValidationError("Managed runtime requirements must be a nonempty unique list.")
        packages: list[str] = []
        for resource in resources:
            cached = cached_packages.get(resource)
            if cached is not None:
                packages.extend(cached)
                continue
            content = read_verified_static_resource(
                archive,
                plan,
                digests,
                resource,
                max_bytes=1048576,
                invalid_message="Managed runtime requirements are missing, invalid or exceed 1 MiB.",
                changed_message="Managed runtime requirements changed during package inspection.",
            )
            requirements_bytes += len(content)
            if requirements_bytes > 1048576:
                raise ValidationError(
                    "Managed runtime requirements exceed the aggregate 1 MiB limit."
                )
            resource_packages: list[str] = []
            try:
                lines = content.decode("utf-8", errors="strict").splitlines()
            except UnicodeDecodeError as exception:
                raise ValidationError(
                    "Managed runtime requirements contain invalid text."
                ) from exception
            for line in lines:
                candidate = line.strip()
                if not candidate or candidate.startswith("#"):
                    continue
                try:
                    Requirement(candidate)
                except InvalidRequirement as exception:
                    raise ValidationError(
                        "Managed runtime requirements must contain explicit package specifications."
                    ) from exception
                resource_packages.append(candidate)
            cached_packages[resource] = tuple(resource_packages)
            packages.extend(resource_packages)
        if not packages:
            raise ValidationError("Managed runtime requirements contain no package specifications.")
        claimed.update(modules)
        runtimes.append(ManagedRuntimePython(name, tuple(modules), tuple(packages)))
    return tuple(runtimes)
