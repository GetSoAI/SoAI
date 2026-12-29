"""SoAI - Accepted image parameter snapshot integrity [backend/core/studio/accepted_parameters.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.media.image_execution_binding import ImageExecutionBinding
from core.media.image_request_errors import build_image_request_validation_error
from core.studio.accepted_candidate import ImageAcceptedCandidate
from core.tasks.orchestration_context import build_startup_param_fingerprint
from core.tasks.protocols_serialization import ImageParameterSnapshotSurfaceProtocol
from core.types.json import JSONDict
from core.validation.integers import is_strict_int

__all__ = ("require_accepted_image_parameters", "require_accepted_image_member_parameters")


def require_accepted_image_parameters(
    context: ImageParameterSnapshotSurfaceProtocol,
    *,
    accepted: ImageAcceptedCandidate | None = None,
) -> tuple[JSONDict, int]:
    execution = context.image_execution
    snapshot = context.parameter_snapshot
    if execution is None or snapshot is None:
        raise build_image_request_validation_error(
            "The accepted image parameter snapshot is missing. Submit a new request.",
            reason="image_contract_changed",
        )
    parameters, version = snapshot
    if (
        not is_strict_int(version)
        or version < 0
        or context.parameter_version != version
        or context.image_binding != execution.snapshot.binding
        or context.execution_universal_ids[:1] != (execution.snapshot.universal_id,)
    ):
        raise build_image_request_validation_error(
            "The accepted image parameter version or model binding changed. Submit a new request.",
            reason="image_contract_changed",
        )
    if (
        not set(context.startup_params).isdisjoint(context.inference_params)
        or {**context.startup_params, **context.inference_params} != parameters
        or context.startup_param_fingerprint
        != build_startup_param_fingerprint(context.startup_params)
    ):
        raise build_image_request_validation_error(
            "The accepted image parameters no longer match their model binding. Submit a new request.",
            reason="image_contract_changed",
        )
    if accepted is not None:
        require_accepted_image_member_parameters(
            accepted, execution.snapshot.binding, parameters, version
        )
    return parameters, version


def require_accepted_image_member_parameters(
    accepted: ImageAcceptedCandidate,
    binding: ImageExecutionBinding,
    parameters: JSONDict,
    version: int,
) -> None:
    if (
        accepted.snapshot.binding != binding
        or accepted.parameters != parameters
        or accepted.parameter_version != version
    ):
        raise build_image_request_validation_error(
            "The accepted image member parameters changed. Submit a new request.",
            reason="image_contract_changed",
        )
