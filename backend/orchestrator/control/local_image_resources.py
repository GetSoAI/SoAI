"""SoAI - Shared resources for public local image admission [backend/orchestrator/control/local_image_resources.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.concurrency.deadlines import deadline_after
from core.config.protocols import ConfigProtocol
from core.di.validation import require_dependencies
from core.studio.admission_allowance import ImageAdmissionAllowance
from core.studio.image_file_resources import ImageFileOperationResources
from core.studio.image_storage_paths import ImageStoragePaths
from core.studio.protocols import (
    ImageAssetsLeaseProtocol,
    ImageInputCleanupProtocol,
    ImageInputFilesProtocol,
    ImageReceiptReadProtocol,
    ImageRuntimeContextProtocol,
)
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from orchestrator.internal_protocols import OrchestratorCapacityProtocol

__all__ = ("LocalImageAdmissionDependencies",)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from core.orchestrator.protocols_lifecycle import InferenceAdmissionReceipt
    from core.studio.admission_inputs import ImageAdmissionInputs
    from core.tasks.task import Task

    type LocalImageAdmission = Callable[
        [Task, Callable[[], None], Task], Awaitable[InferenceAdmissionReceipt]
    ]


@dataclass(frozen=True, slots=True)
class LocalImageAdmissionDependencies:
    config: ConfigProtocol
    runtime: ImageRuntimeContextProtocol
    inputs: ImageInputFilesProtocol
    paths: ImageStoragePaths
    resources: ImageFileOperationResources
    cleanup: ImageInputCleanupProtocol
    lease: ImageAssetsLeaseProtocol
    admission: ImageAdmissionAllowance
    preflight: ImageAdmissionAllowance
    capacity: OrchestratorCapacityProtocol
    read_receipt: ImageReceiptReadProtocol
    temporary_directory: str | None

    async def acknowledge_capture(self, captured: ImageAdmissionInputs | None) -> None:
        if captured is not None and captured.assets.inputs:
            await self.inputs.acknowledge_image_capture(
                captured.assets,
                pool=self.resources.pool,
                deadline=deadline_after(LOCAL_IO_TIMEOUT_SEC),
            )

    def __post_init__(self) -> None:
        require_dependencies(
            owner="LocalImageAdmissionDependencies",
            config=self.config,
            runtime=self.runtime,
            inputs=self.inputs,
            paths=self.paths,
            resources=self.resources,
            cleanup=self.cleanup,
            lease=self.lease,
            admission=self.admission,
            preflight=self.preflight,
            capacity=self.capacity,
            read_receipt=self.read_receipt,
        )
