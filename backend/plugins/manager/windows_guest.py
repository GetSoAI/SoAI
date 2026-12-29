"""SoAI - Managed Windows guest prerequisites [backend/plugins/manager/windows_guest.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable, Coroutine
from contextlib import AsyncExitStack, ExitStack
from typing import TYPE_CHECKING, Literal

from core.concurrency.cancellation_cleanup import cancellation_cleanup
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.backend_lifecycle import (
    BackendGuestCleanupError,
    BackendRebootRequired,
    BackendRemovalRestartRequired,
)
from core.errors.exceptions import ProcessError, SecurityError, StateError, ValidationError
from core.files.temp_directory_scope import scoped_temp_directory
from core.files.windows_managed_path_handles import retain_windows_path_ancestors
from core.hardware.reservation_claims import scoped_disk_reservation
from core.meta.paths import get_repo_root
from core.plugins.windows_guest_layout import (
    windows_guest_command,
    windows_guest_plugin_names,
    windows_guest_storage_exists,
)
from core.runtime.platform import get_runtime_platform
from core.state.access import AccessAction
from core.system.async_process_capture import run_argv_capture_async
from core.system.subprocess_env import build_minimal_subprocess_env
from core.system.windows_ctypes import windows_system_directory
from plugins.manager.windows_guest_acquisition import (
    GUEST_PROVISION_OPERATION,
    download_guest_artifact,
    guest_import_reservation,
    install_guest_dependencies,
    require_active_install,
    require_guest_capacity,
)
from plugins.manager.windows_guest_manifest import GuestArtifact, guest_platform
from plugins.manager.windows_guest_staging import (
    guest_ownership_path,
    publish_guest_file,
    record_guest_scratch,
    recover_guest_publications,
)

if TYPE_CHECKING:
    from core.database.mutation_requests import MutationClaim
    from core.hardware.protocols_storage import DiskSpaceReservationLeaseProtocol
    from core.plugins.protocols_manager_dependencies import PluginManagerDependenciesProtocol
    from core.plugins.windows_guest_layout import GuestOperation
    from core.runtime.request_context import RequestContext
    from plugins.manager.windows_guest_acquisition import GuestProgress
    from plugins.manager.windows_guest_dependencies import GuestPlan

__all__ = (
    "GuestPlatformPendingError",
    "prepare_windows_guest",
    "retire_installed_guests",
    "retire_windows_guest",
    "retire_orphaned_guest",
    "verify_windows_guest_platform",
)

_ARCHIVE_REQUIRED = 1612
_INSTALLER_REQUIRED = 0x20000001
_VIRTUALIZATION_UNAVAILABLE = 0x20000002


class GuestPlatformPendingError(ProcessError):
    is_transient = True


async def _run_launcher(operation: GuestOperation, plugin_name: str) -> int:
    root = get_repo_root()
    enable = operation in {"enable-platform", "install-runtime"}
    result = await cancellation_cleanup(
        run_argv_capture_async(
            windows_guest_command(plugin_name, operation),
            cwd=root,
            env=build_minimal_subprocess_env(),
            timeout={
                "enable-platform": 2130.0,
                "install-runtime": 3060.0,
                "provision": 1650.0,
                "retire": 660.0,
            }.get(operation, 180.0),
            max_stdout_bytes=4096,
            stderr_tail_bytes=4096,
        ),
        propagate_cancellation=True,
        retain_resources_until_complete=True,
    )
    if result.timed_out or result.startup_failure is not None:
        raise ProcessError(f"Windows guest operation {operation} could not complete.")
    servicing = enable or operation == "verify-platform"
    if servicing and result.return_code == _VIRTUALIZATION_UNAVAILABLE:
        raise ValidationError(
            "WSL 2 requires SLAT and firmware virtualization. Check the host firmware settings."
        )
    if operation == "remove-service" and result.return_code == 3010:
        raise BackendRemovalRestartRequired("Windows still holds the retired guest profile.")
    if enable and result.return_code == 3010:
        raise BackendRebootRequired(BackendRebootRequired.reason_code)
    if operation == "verify-platform" and result.return_code in {3010, 1060}:
        raise GuestPlatformPendingError(
            f"Windows guest prerequisites are not ready ({result.return_code})."
        )
    if operation == "enable-platform" and result.return_code == _INSTALLER_REQUIRED:
        return _INSTALLER_REQUIRED
    if result.return_code != 0 and not (
        operation == "provision" and result.return_code == _ARCHIVE_REQUIRED
    ):
        raise ProcessError(f"Windows guest operation {operation} failed ({result.return_code}).")
    return result.return_code


async def _stage_guest_artifact(
    dependencies: PluginManagerDependenciesProtocol,
    claim: MutationClaim,
    plugin_name: str,
    operation: Literal["provision", "install-runtime", "bootstrap"],
    directory: str,
    reservation: DiskSpaceReservationLeaseProtocol,
    *,
    artifact: GuestArtifact | None = None,
    plan: GuestPlan | None = None,
    install: Callable[[], Coroutine[None, None, bool]] | None = None,
    output_callback: GuestProgress | None = None,
) -> None:
    with ExitStack() as retained:
        await run_joined_thread_call(
            retain_windows_path_ancestors,
            directory,
            retained,
            task_name="retain-guest-storage",
            retain_resources_until_complete=True,
        )
        async with (
            AsyncExitStack() as cleanup,
            scoped_temp_directory(
                directory=directory, prefix=".guest-", operation_label=GUEST_PROVISION_OPERATION
            ) as scratch,
        ):
            await record_guest_scratch(directory, scratch, cleanup)
            if operation == "bootstrap":
                if plan is None or install is None or output_callback is None:
                    raise StateError("A guest installation requires an installation callback.")
                await install_guest_dependencies(
                    dependencies,
                    claim,
                    directory,
                    scratch,
                    reservation,
                    plan.dependencies,
                    cleanup,
                    install,
                    output_callback,
                )
                return
            if artifact is None:
                raise StateError("A verified guest artifact is required.")
            destination = os.path.join(
                scratch, "rootfs.tar" if operation == "provision" else "wsl.msi"
            )
            staged = await download_guest_artifact(
                dependencies,
                claim,
                reservation,
                destination,
                artifact.url,
                artifact.digest,
                artifact.archive_bytes,
            )
            await publish_guest_file(destination, directory, staged, cleanup, artifact.digest)
            if operation == "provision":
                await require_guest_capacity(dependencies, directory)
            else:
                await require_guest_capacity(
                    dependencies, directory, await asyncio.to_thread(windows_system_directory)
                )
            await require_active_install(dependencies, claim)
            if await _run_launcher(operation, plugin_name) == _ARCHIVE_REQUIRED:
                raise StateError("The verified guest artifact did not reach the service.")


async def _install_runtime(
    dependencies: PluginManagerDependenciesProtocol,
    claim: MutationClaim,
    plugin_name: str,
    directory: str,
    installer: GuestArtifact,
) -> None:
    storage = dependencies.infrastructure.storage_manager
    async with (
        scoped_disk_reservation(
            storage,
            path=directory,
            required_bytes=installer.archive_bytes,
            operation=GUEST_PROVISION_OPERATION,
            pool=None,
            deadline=None,
        ) as staging,
        scoped_disk_reservation(
            storage,
            path=await asyncio.to_thread(windows_system_directory),
            required_bytes=installer.installed_bytes,
            operation=GUEST_PROVISION_OPERATION,
            pool=None,
            deadline=None,
        ),
    ):
        await _stage_guest_artifact(
            dependencies,
            claim,
            plugin_name,
            "install-runtime",
            directory,
            staging,
            artifact=installer,
        )


def _require_supported_host() -> None:
    platform = get_runtime_platform()
    if not platform.is_windows or platform.architecture_id != "x64":
        raise StateError("Unsupported Windows guest platform.")


async def verify_windows_guest_platform(plugin_name: str) -> None:
    _require_supported_host()
    await _run_launcher("verify-platform", plugin_name)


async def prepare_windows_guest(
    dependencies: PluginManagerDependenciesProtocol,
    plan: GuestPlan,
    *,
    plugin_name: str,
    claim: MutationClaim,
    install: Callable[[], Coroutine[None, None, bool]],
    output_callback: GuestProgress,
) -> None:
    _require_supported_host()
    platform = await asyncio.to_thread(guest_platform)
    if claim.execution_phase not in {"preparing_windows_guest", "execution_started"}:
        raise StateError("Invalid Windows guest installation phase.")
    await require_active_install(dependencies, claim)
    directory = await recover_guest_publications(
        plugin_name, validate_install=lambda: require_active_install(dependencies, claim)
    )
    defer_import = await asyncio.to_thread(os.path.isfile, guest_ownership_path(directory))
    required_bytes = plan.required_bytes
    if not defer_import:
        required_bytes += platform.filesystem.required_bytes
    async with scoped_disk_reservation(
        dependencies.infrastructure.storage_manager,
        path=directory,
        required_bytes=required_bytes,
        operation=GUEST_PROVISION_OPERATION,
        pool=None,
        deadline=None,
    ) as reservation:
        await require_active_install(dependencies, claim)
        if claim.execution_phase == "preparing_windows_guest":
            if await _run_launcher("enable-platform", plugin_name) == _INSTALLER_REQUIRED:
                await require_active_install(dependencies, claim)
                await _install_runtime(
                    dependencies, claim, plugin_name, directory, platform.installer
                )
        else:
            await _run_launcher("verify-platform", plugin_name)
        await require_active_install(dependencies, claim)
        await _run_launcher("check", plugin_name)
        await require_active_install(dependencies, claim)
        await require_guest_capacity(dependencies, directory)
        if await _run_launcher("provision", plugin_name) == _ARCHIVE_REQUIRED:
            async with guest_import_reservation(
                dependencies, directory, platform.filesystem, None if defer_import else reservation
            ) as staging:
                await _stage_guest_artifact(
                    dependencies,
                    claim,
                    plugin_name,
                    "provision",
                    directory,
                    staging,
                    artifact=platform.filesystem,
                )
        await require_active_install(dependencies, claim)
        await _stage_guest_artifact(
            dependencies,
            claim,
            plugin_name,
            "bootstrap",
            directory,
            reservation,
            plan=plan,
            install=install,
            output_callback=output_callback,
        )


async def retire_windows_guest(plugin_name: str) -> None:
    if not get_runtime_platform().is_windows:
        raise SecurityError("Windows guest retirement is unavailable on this host.")
    await _run_launcher("retire", plugin_name)
    await recover_guest_publications(plugin_name)
    await _run_launcher("remove-service", plugin_name)


async def retire_installed_guests(stop_backend: Callable[[str], Awaitable[bool]]) -> None:
    if not get_runtime_platform().is_windows:
        return
    for plugin_name in await asyncio.to_thread(windows_guest_plugin_names, get_repo_root()):
        try:
            if not await stop_backend(plugin_name):
                raise ProcessError(f"The {plugin_name} guest backend is still running.")
            await retire_windows_guest(plugin_name)
        except BackendRemovalRestartRequired:
            continue
        except (OSError, ProcessError) as exception:
            raise BackendGuestCleanupError(
                f"Private Windows guest cleanup failed: {exception}"
            ) from exception


async def retire_orphaned_guest(plugin_name: str, context: RequestContext | None) -> None:
    if not get_runtime_platform().is_windows or not await asyncio.to_thread(
        windows_guest_storage_exists, plugin_name
    ):
        return
    if (
        context is None
        or context.user_id <= 0
        or AccessAction.PLUGIN_ADMIN not in context.access_actions
    ):
        raise StateError("An administrator must confirm cleanup of the private Windows guest.")
    try:
        await retire_windows_guest(plugin_name)
    except (OSError, ProcessError) as exception:
        raise StateError(
            "Private Windows guest cleanup failed. Retry plugin removal."
        ) from exception
