"""SoAI - Policy-bound Windows guest downloads [backend/plugins/manager/windows_guest_acquisition.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Coroutine
from contextlib import AsyncExitStack, asynccontextmanager
from typing import TYPE_CHECKING

import httpx2

from core.concurrency.cancellation import CancellationToken
from core.concurrency.cancellation_cleanup import cancellation_cleanup
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.config.byte_sizes import GIB_BYTES
from core.errors.exceptions import ApiError, ProcessError, SecurityError, StateError
from core.errors.public_projection import apply_public_error_payload
from core.files.file_identity import FileIdentity
from core.formatting.bytes import format_bytes
from core.hardware.disk_space_validation import require_disk_space_available
from core.hardware.reservation_claims import scoped_disk_reservation
from core.network.errors import NetworkPolicyResolutionError
from core.network.http_download import download_http_stream_to_file
from core.network.policy import resolve_url_network_policy_addresses
from core.network.transfer_retry import build_http_transfer_retry_policy
from core.runtime.network_policy import get_dns_validation_timeout_sec, require_online_mode
from core.timing.constants import RESPONSIVE_TIMEOUT_SEC
from core.timing.epoch import epoch_ms
from plugins.manager.windows_guest_dependencies import GuestDependency, write_guest_content
from plugins.manager.windows_guest_images import RegistryBlob
from plugins.manager.windows_guest_staging import publish_guest_file
from plugins.state.download_failures import (
    classify_plugin_http_failure,
    project_plugin_download_failure,
)

if TYPE_CHECKING:
    from core.database.mutation_requests import MutationClaim
    from core.hardware.protocols_storage import DiskSpaceReservationLeaseProtocol
    from core.plugins.protocols_manager_dependencies import PluginManagerDependenciesProtocol
    from core.types.json import JSONValue
    from plugins.manager.windows_guest_manifest import GuestArtifact

    type GuestProgress = Callable[[JSONValue], Awaitable[None] | None]

__all__ = (
    "GUEST_PROVISION_OPERATION",
    "guest_import_reservation",
    "download_guest_artifact",
    "run_guest_bootstrap",
    "install_guest_dependencies",
    "require_guest_capacity",
    "require_active_install",
)

GUEST_PROVISION_OPERATION = "plugins.windows_guest.provision"


_GUEST_DOWNLOAD_TIMEOUT_SEC = 1800


@asynccontextmanager
async def guest_import_reservation(
    dependencies: PluginManagerDependenciesProtocol,
    directory: str,
    filesystem: GuestArtifact,
    reservation: DiskSpaceReservationLeaseProtocol | None,
) -> AsyncGenerator[DiskSpaceReservationLeaseProtocol, None]:
    if reservation is None:
        async with scoped_disk_reservation(
            dependencies.infrastructure.storage_manager,
            path=directory,
            required_bytes=filesystem.required_bytes,
            operation=GUEST_PROVISION_OPERATION,
            pool=None,
            deadline=None,
        ) as staging:
            yield staging
        return

    yield reservation

    def commit() -> None:
        with reservation.claim_write_bytes(filesystem.installed_bytes) as claim:
            claim.commit()

    await run_joined_thread_call(
        commit, task_name="account-guest-import", retain_resources_until_complete=True
    )


async def require_guest_capacity(
    dependencies: PluginManagerDependenciesProtocol, *paths: str
) -> None:
    storage = dependencies.infrastructure.storage_manager
    volumes = await asyncio.to_thread(storage.inspect_disk_headroom, paths)
    if not volumes:
        raise StateError("Windows guest storage is unavailable.")
    for volume in volumes:
        require_disk_space_available(
            check_path=volume.target.check_path,
            disk_usage_path=volume.target.disk_usage_path,
            available_bytes=volume.target.free_bytes,
            required_bytes=volume.active_reserved_bytes,
            tolerance_bytes=volume.tolerance_bytes,
            operation=GUEST_PROVISION_OPERATION,
        )


async def require_active_install(
    dependencies: PluginManagerDependenciesProtocol, claim: MutationClaim
) -> None:
    registry = dependencies.infrastructure.task_registry
    task = await registry.get(claim.task_id, force_refresh=True)
    if task is None or not await registry.database_tasks.validate_mutation_claim(
        claim.task_id, claim.fencing_token, now_ms=epoch_ms()
    ):
        raise StateError("Windows guest installation ownership changed.")
    if task.cancellation_requested_at_ms is not None:
        raise asyncio.CancelledError
    require_online_mode(dependencies.infrastructure.runtime_flags, source=GUEST_PROVISION_OPERATION)


async def download_guest_artifact(
    dependencies: PluginManagerDependenciesProtocol,
    claim: MutationClaim,
    reservation: DiskSpaceReservationLeaseProtocol,
    destination: str,
    source: str | RegistryBlob,
    digest: str,
    size: int | None,
) -> FileIdentity:
    flags = dependencies.infrastructure.runtime_flags

    next_validation = 0.0

    async def check_transfer(
        written: int, total: int | None, _speed: float, _remaining: float
    ) -> None:
        nonlocal next_validation
        if written == total or time.monotonic() >= next_validation:
            await require_active_install(dependencies, claim)
            next_validation = time.monotonic() + 1.0

    async def validate_url(url: str) -> tuple[str, ...]:
        await require_active_install(dependencies, claim)
        return await resolve_url_network_policy_addresses(
            url,
            block_private_networks=True,
            dns_timeout_sec=get_dns_validation_timeout_sec(flags),
            source=GUEST_PROVISION_OPERATION,
        )

    if await asyncio.to_thread(os.path.lexists, destination):
        raise SecurityError("The Windows guest download target is occupied.")
    try:
        async with asyncio.timeout(_GUEST_DOWNLOAD_TIMEOUT_SEC):
            headers = None
            if isinstance(source, RegistryBlob):
                url, headers = await source.download_request(
                    dependencies.core.http_client, validate_url
                )
                size = source.size
            else:
                url = source
            await download_http_stream_to_file(
                dependencies.core.http_client,
                url,
                destination,
                cancellation_token=CancellationToken(
                    claim.task_id, owner=GUEST_PROVISION_OPERATION
                ),
                retry_policy=build_http_transfer_retry_policy("artifact"),
                max_bytes=size if size is not None else 4 * GIB_BYTES,
                expected_size=size,
                expected_sha256=digest,
                request_headers=headers,
                url_validator=validate_url,
                on_progress=check_transfer,
                reservation_provider=dependencies.infrastructure.storage_manager,
                reservation=reservation,
                reservation_operation=GUEST_PROVISION_OPERATION,
            )
    except (
        httpx2.HTTPStatusError,
        httpx2.RequestError,
        NetworkPolicyResolutionError,
        TimeoutError,
    ) as exception:
        code, status = classify_plugin_http_failure(exception)
        failure = ApiError(
            f"Guest dependency transfer failed (status={status}, sha256={digest}).",
            code=code,
            http_status=status,
        )
        apply_public_error_payload(failure, project_plugin_download_failure(code, trace_id=None))
        raise failure from exception
    staged = FileIdentity.from_stat(await asyncio.to_thread(os.lstat, destination))
    if not staged.is_regular_file or (size is not None and staged.size != size):
        raise SecurityError("The staged artifact changed before installation.")
    return staged


async def install_guest_dependencies(
    dependencies: PluginManagerDependenciesProtocol,
    claim: MutationClaim,
    directory: str,
    scratch: str,
    reservation: DiskSpaceReservationLeaseProtocol,
    packages: tuple[GuestDependency, ...],
    cleanup: AsyncExitStack,
    launch: Callable[[], Coroutine[None, None, bool]],
    output_callback: GuestProgress,
) -> None:
    staged_bytes = 0
    next_report = 0.0
    for completed, package in enumerate(packages, start=1):
        path = os.path.join(scratch, f"dependency-{package.digest}")
        if isinstance(package.source, bytes):
            receipt = await write_guest_content(path, package.source, reservation)
        else:
            receipt = await download_guest_artifact(
                dependencies,
                claim,
                reservation,
                path,
                package.source,
                package.digest,
                None,
            )
        await publish_guest_file(path, directory, receipt, cleanup, package.digest)
        staged_bytes += receipt.size
        if completed == len(packages) or time.monotonic() >= next_report:
            await require_active_install(dependencies, claim)
            publication = output_callback(
                {
                    "percent": completed * 50 // len(packages),
                    "message": f"WSL2 · {completed}/{len(packages)} · {format_bytes(staged_bytes)}",
                }
            )
            if publication is not None:
                await publication
            next_report = time.monotonic() + 2.0
    catalog = os.path.join(scratch, "dependencies.json")
    receipt = await write_guest_content(catalog, packages, reservation)
    await publish_guest_file(catalog, directory, receipt, cleanup)
    await run_guest_bootstrap(dependencies, claim, directory, scratch, reservation, launch)


async def run_guest_bootstrap(
    dependencies: PluginManagerDependenciesProtocol,
    claim: MutationClaim,
    directory: str,
    scratch: str,
    reservation: DiskSpaceReservationLeaseProtocol,
    launch: Callable[[], Coroutine[None, None, bool]],
) -> None:
    path = os.path.join(scratch, "bootstrap.active")
    receipt = await write_guest_content(path, os.urandom(32), reservation)
    async with AsyncExitStack() as lease:
        await publish_guest_file(path, directory, receipt, lease)
        await require_guest_capacity(dependencies, directory)
        await require_active_install(dependencies, claim)
        worker = create_ephemeral_task(
            launch(), name="windows-guest-bootstrap", log_exceptions=False
        )
        try:
            while not worker.done():
                await asyncio.wait((worker,), timeout=RESPONSIVE_TIMEOUT_SEC)
                await require_active_install(dependencies, claim)
        finally:
            try:
                await cancellation_cleanup(
                    lease.aclose(),
                    propagate_cancellation=True,
                    retain_resources_until_complete=True,
                )
            finally:
                await cancellation_cleanup(
                    worker, propagate_cancellation=True, retain_resources_until_complete=True
                )
        if worker.result() is not True:
            raise ProcessError("Windows guest installation stopped without an active request.")
