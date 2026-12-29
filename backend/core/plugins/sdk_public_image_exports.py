"""SoAI - Public image contract export names [backend/core/plugins/sdk_public_image_exports.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

__all__ = (
    "IMAGE_CODEC_EXPORTS",
    "IMAGE_CONTRACT_EXPORTS",
    "IMAGE_PARAMETER_EXPORTS",
    "IMAGE_RESULT_EXPORTS",
    "IMAGE_IMPORT_MODULES",
)

IMAGE_CODEC_EXPORTS: tuple[str, ...] = (
    "decode_image_request",
    "encode_image_request",
    "decode_image_runtime_result",
    "encode_image_runtime_result",
    "decode_image_model_descriptor",
    "encode_image_model_descriptor",
)

IMAGE_CONTRACT_EXPORTS: tuple[str, ...] = (
    "ImageInputReference",
    "ImageGenerationIntent",
    "ImageEditIntent",
    "ImageUpscaleIntent",
    "ImageGeometry",
    "ImageFixedSizes",
    "ImageDimensionGrid",
    "ImageSourcePreparation",
    "ImageReferenceConstraint",
    "ImageMaskConstraint",
    "ImageTokenizerBudget",
    "ImagePromptConstraint",
    "ImageOutputConstraint",
    "ImageUpscaleConstraint",
    "ImageOperationDescriptor",
    "ImageModelDescriptor",
)

IMAGE_PARAMETER_EXPORTS: tuple[str, ...] = (
    "ImageParameterProfile",
    "resolve_image_parameter_profile",
)

IMAGE_RESULT_EXPORTS: tuple[str, ...] = (
    "ImageExecutionProvenance",
    "ImageProducedOutput",
    "ImageBlockedOutput",
    "ImageFailedOutput",
    "ImageRuntimeResult",
)


IMAGE_IMPORT_MODULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("core.streaming.bounded_stream", ("bounded_byte_stream",)),
    ("core.files.inline_image_payload", ("estimate_inline_image_base64_chars",)),
    ("core.ipc.settings", ("resolve_ipc_max_message_bytes_from_env",)),
    ("core.serialization.json_parsing", ("parse_json_value",)),
    ("core.serialization.json", ("serialize_json_compact_stable",)),
    ("core.studio.image_attempt_authority", ("ImageAttemptAuthority",)),
    ("core.studio.image_non_execution", ("ImageNonExecutionProof",)),
    ("core.media.image_local_execution", ("LocalImageExecutionDeclaration",)),
    ("core.media.image_execution_binding", ("image_descriptor_fingerprint",)),
    ("core.media.image_geometry", ("encode_image_size_constraint",)),
    (
        "core.media.image_source_constraints",
        ("encode_image_source_preparation", "preserved_image_source_preparation"),
    ),
    (
        "core.models.image_request_parameters",
        ("project_image_role_parameters", "validate_image_operation_parameters"),
    ),
    ("core.serialization.base64_values", ("decode_base64_ascii",)),
    ("core.concurrency.cancellation", ("CancellationToken",)),
    ("core.errors.public_projection", ("project_public_error",)),
    ("core.media.image_outcome_fields", ("encode_image_failure",)),
    ("core.media.image_request_errors", ("build_image_request_validation_error",)),
    ("core.media.image_contracts", IMAGE_CONTRACT_EXPORTS),
    ("core.media.image_runtime_result", IMAGE_RESULT_EXPORTS),
    ("core.media.image_request_codec", ("decode_image_request", "encode_image_request")),
    (
        "core.media.image_result_codec",
        ("decode_image_runtime_result", "encode_image_runtime_result"),
    ),
    ("core.models.image_parameter_profile", IMAGE_PARAMETER_EXPORTS),
    ("core.media.image_descriptor_decoding", ("decode_image_model_descriptor",)),
    ("core.media.image_descriptor_encoding", ("encode_image_model_descriptor",)),
)
