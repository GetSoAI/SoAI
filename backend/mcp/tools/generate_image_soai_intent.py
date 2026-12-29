"""SoAI - Local image tool request preparation [backend/mcp/tools/generate_image_soai_intent.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import TYPE_CHECKING

from core.errors.exceptions import ServiceUnavailableError, SoAIError, SoAITimeoutError
from core.mcp.image_tool_parameters import IMAGE_TOOL_DELIVERY_FIELDS, IMAGE_TOOL_MAX_SEED
from core.media.image_contracts import (
    ImageEditIntent,
    ImageUpscaleIntent,
)
from core.media.image_request_codec import decode_image_request
from core.media.image_request_errors import (
    build_image_request_validation_error,
    image_request_failure_role,
    image_source_failure_param,
)
from core.media.image_request_fields import require_image_request_fields
from core.studio.operation_policy import (
    resolve_image_admission_deadline,
    resolve_image_execution_duration_ms,
)
from core.studio.original_edit_delivery import OriginalEditDelivery
from core.studio.recipe_provenance import validate_studio_provenance_references
from core.studio.tool_intent import StudioToolIntent, tool_arguments_fingerprint
from core.studio.tool_operations import IMAGE_TOOL_PARAMETER_ROLES, image_tool_operation
from core.timing.epoch import epoch_ms
from core.types.dict import freeze_json_dict
from core.types.json import JSONDict, is_json_dict
from mcp.tools.argument_fields import (
    require_allowed_keys,
    require_bounded_string,
)
from mcp.tools.argument_scalars import parse_optional_int_strict
from mcp.tools.generate_image_arguments import parse_generate_image_arguments
from mcp.tools.generate_image_config import resolve_generate_image_engine

if TYPE_CHECKING:
    from core.config.protocols import ConfigProtocol
    from core.media.image_contracts import ImageRequest
    from core.studio.protocols import StudioImageSubmissionProtocol
    from core.studio.tool_intent import StudioConversationLineage

__all__ = ("prepare_soai_image_intent", "project_image_tool_failure_param")


def project_image_tool_failure_param(failure: SoAIError, tool_name: str) -> None:
    param, details = failure.public_param, failure.public_details or {}
    if param is None:
        return
    operation = image_tool_operation(tool_name)
    role = image_request_failure_role(param, details)
    if role is None and param.startswith("parameters."):
        role = param.removeprefix("parameters.")
    if param == "image":
        failure.public_param = image_source_failure_param(operation, details)
    elif param == "size":
        failure.public_param = "target" if operation == "image_upscale" else "width"
    else:
        failure.public_param = next(
            (field for field, tool_role in IMAGE_TOOL_PARAMETER_ROLES if tool_role == role), param
        )


async def _infer_conversation_source(
    submission: StudioImageSubmissionProtocol,
    lineage: StudioConversationLineage,
    request: ImageEditIntent | ImageUpscaleIntent,
    provenance: JSONDict,
) -> tuple[ImageRequest, JSONDict]:
    reference = request.references[0] if isinstance(request, ImageEditIntent) else request.source
    inferred = await submission.infer_conversation_source(lineage, reference.workspace_path)
    if inferred is None:
        return request, provenance
    sha256 = str(inferred["sha256"])
    if reference.expected_sha256 is not None and reference.expected_sha256 != sha256:
        field = "references[0]" if isinstance(request, ImageEditIntent) else "source"
        raise build_image_request_validation_error(
            f"{field}.expected_sha256 differs from the saved conversation result at that path. Use the recorded SHA-256 or select the intended file.",
            param=f"{field}.expected_sha256",
            reason="source_output_mismatch",
        )
    effective = replace(reference, expected_sha256=sha256)
    adopted = validate_studio_provenance_references(
        {
            **provenance,
            "source_output": {"task_id": inferred["task_id"], "index": inferred["index"]},
        }
    )
    if isinstance(request, ImageEditIntent):
        return replace(request, references=(effective, *request.references[1:])), adopted
    return replace(request, source=effective), adopted


async def prepare_soai_image_intent(
    config: ConfigProtocol,
    submission: StudioImageSubmissionProtocol | None,
    arguments: JSONDict,
    *,
    tool_name: str = "generate_image",
    lineage: StudioConversationLineage | None = None,
) -> StudioToolIntent | None:
    operation = image_tool_operation(tool_name)
    if tool_name == "generate_image" and resolve_generate_image_engine(config, arguments) != "soai":
        return None
    if submission is None:
        unavailable = ServiceUnavailableError(
            "Local image admission is unavailable. Retry after server startup."
        )
        unavailable.public_message = unavailable.message
        raise unavailable
    allowed = {
        "model",
        "prompt",
        "negative_prompt",
        "width",
        "height",
        "steps",
        "cfg_scale",
        "seed",
        *IMAGE_TOOL_DELIVERY_FIELDS,
    }
    if operation == "image_generation":
        allowed.add("engine")
    elif operation == "image_edit":
        allowed.update({"references", "mask", "strength", "source_output"})
    else:
        allowed = {"model", "source", "target", "scale_factor", "seed", "source_output"}
    require_allowed_keys(arguments, allowed_keys=frozenset(allowed), tool_name=tool_name)
    model = require_bounded_string(arguments.get("model"), field="model", max_length=1024)
    parameters: JSONDict = {}
    original_delivery = None
    request_payload: JSONDict = {
        "operation": operation,
        "model": model,
        "parameters": parameters,
        "overrides": {},
    }
    if operation == "image_upscale":
        request_payload.update(source=arguments.get("source"), target=arguments.get("target"))
        if "scale_factor" in arguments:
            parameters["scale_factor"] = arguments["scale_factor"]
        if "seed" in arguments:
            parameters["image_seed"] = parse_optional_int_strict(
                arguments["seed"], field_name="seed", min_value=0, max_value=IMAGE_TOOL_MAX_SEED
            )
    else:
        supplied = parse_generate_image_arguments(arguments, local=True)
        request_payload.update(
            {field: arguments[field] for field in IMAGE_TOOL_DELIVERY_FIELDS if field in arguments}
        )
        parameters["image_count"] = 1
        request_payload["prompt"] = supplied.prompt
        supplied_values: JSONDict = {
            "width": arguments.get("width"),
            "height": arguments.get("height"),
            "steps": supplied.steps,
            "cfg_scale": supplied.cfg_scale,
            "seed": supplied.seed,
            "negative_prompt": arguments.get("negative_prompt"),
        }
        for field, role in IMAGE_TOOL_PARAMETER_ROLES:
            if field in supplied_values and field in arguments:
                parameters[role] = supplied_values[field]
        if operation == "image_edit":
            request_payload.update(
                references=arguments.get("references"), mask=arguments.get("mask")
            )
            if "strength" in arguments:
                parameters["strength"] = arguments["strength"]
            follow_up = request_payload.get("follow_up_upscale")
            if "output_size" not in request_payload:
                if is_json_dict(follow_up) and "output_size" not in follow_up:
                    require_image_request_fields(
                        follow_up, frozenset({"model"}), "follow_up_upscale"
                    )
                    original_delivery = OriginalEditDelivery(
                        require_bounded_string(
                            follow_up["model"], field="follow_up_upscale.model", max_length=1024
                        )
                    )
                    del request_payload["follow_up_upscale"]
                elif not {"width", "height", "follow_up_upscale"} & arguments.keys():
                    original_delivery = OriginalEditDelivery()
    request = decode_image_request(request_payload)
    provenance = validate_studio_provenance_references(
        {"source_output": arguments["source_output"]} if "source_output" in arguments else {}
    )
    fingerprint = tool_arguments_fingerprint(arguments, tool_name=tool_name)
    deadline = resolve_image_admission_deadline(config)
    execution_duration_ms = resolve_image_execution_duration_ms(config)
    try:
        async with asyncio.timeout_at(
            deadline.restore_execution_budget(now_ms=epoch_ms()).deadline.deadline_monotonic
        ):
            runtime_id = await submission.current_runtime_id()
            if (
                lineage is not None
                and "source_output" not in arguments
                and isinstance(request, ImageEditIntent | ImageUpscaleIntent)
            ):
                request, provenance = await _infer_conversation_source(
                    submission, lineage, request, provenance
                )
    except TimeoutError as exception:
        failure = SoAITimeoutError(
            "Image runtime context preparation exceeded its admission deadline.", cause=exception
        )
        failure.public_message = (
            "Image runtime context preparation timed out. Retry after server startup completes."
        )
        raise failure from exception
    return StudioToolIntent(
        runtime_id,
        request,
        fingerprint,
        deadline,
        tool_name,
        execution_duration_ms,
        freeze_json_dict(provenance),
        original_delivery,
    )
