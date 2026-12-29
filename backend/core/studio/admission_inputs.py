"""SoAI - Owned prospective image inputs across candidate admission [backend/core/studio/admission_inputs.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import wait_for_task_completion
from core.errors.exceptions import StateError, ValidationError

if TYPE_CHECKING:
    from collections.abc import Callable

    from core.concurrency.protocols import CancellationTokenProtocol
    from core.studio.capture_candidate import ImageCaptureCandidate
    from core.studio.image_capture import ImageCaptureOutcome
    from core.studio.input_assets import ImageTaskAssets
    from core.studio.resource_budget import ImageCapturePolicy

__all__ = ("ImageAdmissionInputs", "await_image_input_capture")


async def await_image_input_capture(
    capture: asyncio.Task[ImageCaptureOutcome], cancellation: CancellationTokenProtocol
) -> tuple[ImageCaptureOutcome, asyncio.CancelledError | None]:
    try:
        return await asyncio.shield(capture), None
    except asyncio.CancelledError as interruption:
        cancellation.cancel("Image input capture cancelled.")
        await wait_for_task_completion(capture, retain_resources_until_complete=True)
        if capture.cancelled():
            raise
        failure = capture.exception()
        if failure is not None:
            raise failure from interruption
        return capture.result(), interruption


class ImageAdmissionInputs:
    __slots__ = ("_assets", "_prepared", "_rejected", "candidates", "policies")

    def __init__(
        self,
        candidates: tuple[ImageCaptureCandidate, ...],
        policies: tuple[ImageCapturePolicy, ...],
        assets: ImageTaskAssets,
        prepared: int,
    ) -> None:
        constraints = tuple(policy.constraints for policy in policies)
        if (
            not candidates
            or constraints != tuple(dict.fromkeys(item.constraints for item in candidates))
            or not 0 <= prepared < len(policies)
        ):
            raise ValidationError("Image admission inputs contradict their candidate policies.")
        self.candidates = candidates
        self.policies = policies
        self._assets = assets
        self._prepared: int | None = prepared
        self._rejected = frozenset(range(prepared))

    @classmethod
    def from_capture(
        cls,
        candidates: tuple[ImageCaptureCandidate, ...],
        policies: tuple[ImageCapturePolicy, ...],
        outcome: ImageCaptureOutcome,
        defer_recovery: Callable[[ImageTaskAssets], None],
    ) -> ImageAdmissionInputs:
        try:
            return cls(candidates, policies, outcome.assets, outcome.policy)
        except (StateError, ValidationError):
            defer_recovery(outcome.assets)
            raise

    @property
    def assets(self) -> ImageTaskAssets:
        return self._assets

    @property
    def prepared(self) -> int | None:
        return self._prepared

    def policy_index(self, candidate: int) -> int:
        constraints = self.candidates[candidate].constraints
        return next(
            index for index, policy in enumerate(self.policies) if policy.constraints == constraints
        )

    def is_rejected(self, policy: int) -> bool:
        return policy in self._rejected

    def needs_preparation(self, policy: int) -> bool:
        return bool(self._assets.inputs) and self._prepared != policy

    def record_prepared(self, assets: ImageTaskAssets, policy: int) -> None:
        self._require_successor(assets)
        self._assets = assets
        self._prepared = policy

    def record_released(self, assets: ImageTaskAssets) -> None:
        self._require_successor(assets)
        self._assets = assets
        self._prepared = None

    def reject(self, policy: int) -> None:
        self._rejected = self._rejected | {policy}

    def _require_successor(self, assets: ImageTaskAssets) -> None:
        if tuple(snapshot.original for snapshot in assets.inputs) != tuple(
            snapshot.original for snapshot in self._assets.inputs
        ):
            raise StateError("Prospective image inputs must keep their verified originals.")
